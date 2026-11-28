from __future__ import annotations

import time

from app.domain.models import SolverEngine, SolverStatus, TerminationReason
from app.services.ledger import (
    orders_to_baseline_actions,
    reconcile_decision_ledger,
    scenario_currency,
)
from app.services.recovery import (
    _cp_sat_plan,
    _part_ready_map,
    create_recovery,
    greedy_schedule,
)
from app.services.verifier import verify_actions


def _evaluate_planner_result(
    name: str,
    state: dict,
    comparator_baseline: dict,
    baseline_actions: list[dict],
    actions: list[dict] | None,
    *,
    engine: str,
    solver_status: str,
    termination_reason: str,
    fallback_reason: str | None = None,
    solve_time_ms: float | None = None,
    supplier: dict | None = None,
    supplier_ids: dict[str, str] | None = None,
    selected_suppliers: list[dict] | None = None,
) -> dict:
    if actions is None:
        return {
            "name": name,
            "status": "INFEASIBLE",
            "verification_verdict": "NOT_RUN",
            "violations": ["No feasible schedule within operating hours and hard constraints"],
            "engine": engine,
            "solver_status": solver_status,
            "termination_reason": termination_reason,
            "fallback_reason": fallback_reason,
            "solve_time_ms": solve_time_ms,
            "actions": [],
            "metrics": None,
            "ledger": None,
        }

    sup_id = supplier["supplier_id"] if supplier else None
    ver = verify_actions(
        f"baseline-{name.lower()}",
        actions,
        state,
        sup_id,
        supplier_ids=supplier_ids,
    )
    if ver.verdict != "PASS":
        return {
            "name": name,
            "status": "INFEASIBLE",
            "verification_verdict": "FAIL",
            "violations": ver.violations,
            "engine": engine,
            "solver_status": solver_status,
            "termination_reason": termination_reason,
            "fallback_reason": fallback_reason,
            "solve_time_ms": solve_time_ms,
            "actions": [],
            "metrics": None,
            "ledger": None,
        }

    ledger_supplier = supplier
    if selected_suppliers and len(selected_suppliers) > 1 and supplier is not None:
        ledger_supplier = {
            **supplier,
            "freight": round(sum(float(o.get("freight", 0.0)) for o in selected_suppliers), 2),
            "freight_inr": round(
                sum(float(o.get("freight_inr", o.get("freight", 0.0))) for o in selected_suppliers),
                2,
            ),
        }

    ledger = reconcile_decision_ledger(
        state,
        baseline_actions,
        actions,
        selected_supplier=ledger_supplier,
        baseline_state=comparator_baseline,
    )
    rec = ledger["recovered"]
    return {
        "name": name,
        "status": "FEASIBLE",
        "verification_verdict": "PASS",
        "violations": [],
        "engine": engine,
        "solver_status": solver_status,
        "termination_reason": termination_reason,
        "fallback_reason": fallback_reason,
        "solve_time_ms": solve_time_ms,
        "actions": actions,
        "metrics": {
            "currency": ledger["currency"],
            "critical_ro_id": rec["critical_ro_id"],
            "critical_completion_min": rec["critical_completion_min"],
            "on_time_orders": rec["on_time_orders"],
            "total_orders": rec["total_orders"],
            "on_time_promise_pct": rec["on_time_promise_pct"],
            "weighted_lateness_min": rec["weighted_lateness_min"],
            "total_late_min": rec["total_late_min"],
            "heavy_bay_blocked_min": rec["heavy_bay_blocked_min"],
            "freight_cost": rec["freight_cost"],
            "overtime_cost": rec["overtime_cost"],
            "net_objective": rec["net_objective"],
            "churn_min": ledger["churn"]["churn_min"],
        },
        "ledger": ledger,
    }


def run_baseline_comparison(
    state: dict,
    *,
    baseline_state: dict | None = None,
    stage_time_limit_sec: float = 3.0,
    total_time_limit_sec: float | None = None,
) -> dict:
    """Compare FIFO, EDD, CP_SAT_NO_SOURCING, and PRAVEX_INTEGRATED on the identical snapshot."""
    eff_total_sec = (
        float(total_time_limit_sec)
        if total_time_limit_sec is not None
        else max(float(stage_time_limit_sec) * 2.0, 6.0)
    )
    comparator_baseline = baseline_state or state
    baseline_actions = orders_to_baseline_actions(comparator_baseline)
    currency = scenario_currency(state)
    ro_rank = {o["id"]: idx for idx, o in enumerate(state.get("repair_orders", []))}
    ready_no_sourcing = _part_ready_map(state, {})

    def _status_rank(u: dict) -> int:
        return 0 if u.get("status") == "COMPLETED" else (1 if u.get("status") == "IN_PROGRESS" else 2)

    fifo_actions = greedy_schedule(
        state,
        ready_no_sourcing,
        sort_key_fn=lambda u: (
            _status_rank(u),
            int(u["earliest_start_min"]),
            ro_rank.get(u["repair_order_id"], 0),
            int(u.get("sequence", 1)),
            u["operation_id"],
        ),
    )
    fifo = _evaluate_planner_result(
        "FIFO",
        state,
        comparator_baseline,
        baseline_actions,
        fifo_actions,
        engine="DETERMINISTIC_HEURISTIC",
        solver_status="NOT_RUN",
        termination_reason="HEURISTIC_FIFO",
    )

    edd_actions = greedy_schedule(
        state,
        ready_no_sourcing,
        sort_key_fn=lambda u: (
            _status_rank(u),
            int(u["promise_min"]),
            int(u["earliest_start_min"]),
            ro_rank.get(u["repair_order_id"], 0),
            int(u.get("sequence", 1)),
            u["operation_id"],
        ),
    )
    edd = _evaluate_planner_result(
        "EDD",
        state,
        comparator_baseline,
        baseline_actions,
        edd_actions,
        engine="DETERMINISTIC_HEURISTIC",
        solver_status="NOT_RUN",
        termination_reason="HEURISTIC_EDD",
    )

    no_src_solved = _cp_sat_plan(
        state,
        ready_no_sourcing,
        supplier_freight_cost=0.0,
        stage_time_limit_sec=stage_time_limit_sec,
        deadline=time.perf_counter() + eff_total_sec,
    )
    cp_no_src = _evaluate_planner_result(
        "CP_SAT_NO_SOURCING",
        state,
        comparator_baseline,
        baseline_actions,
        no_src_solved["actions"],
        engine=no_src_solved["engine"],
        solver_status=no_src_solved["solver_status"],
        termination_reason=no_src_solved["termination_reason"],
        fallback_reason=no_src_solved["fallback_reason"],
        solve_time_ms=no_src_solved["solve_time_ms"],
    )

    rec = create_recovery(
        state,
        baseline_state=comparator_baseline,
        stage_time_limit_sec=stage_time_limit_sec,
        total_time_limit_sec=eff_total_sec,
    )
    pravex = _evaluate_planner_result(
        "PRAVEX_INTEGRATED",
        state,
        comparator_baseline,
        baseline_actions,
        rec["actions"] if rec["status"] == "FEASIBLE" else None,
        engine=rec["engine"],
        solver_status=rec["solver_status"],
        termination_reason=rec["termination_reason"],
        fallback_reason=rec.get("fallback_reason"),
        solve_time_ms=rec.get("solver_runtime_ms"),
        supplier=rec.get("selected_supplier"),
        supplier_ids=rec.get("selected_supplier_ids"),
        selected_suppliers=rec.get("selected_suppliers"),
    )

    planners = {
        "FIFO": fifo,
        "EDD": edd,
        "CP_SAT_NO_SOURCING": cp_no_src,
        "PRAVEX_INTEGRATED": pravex,
    }

    def _diff_metric(other_key: str, metric: str) -> int | None:
        if pravex["status"] != "FEASIBLE" or planners[other_key]["status"] != "FEASIBLE":
            return None
        return int(planners[other_key]["metrics"][metric]) - int(pravex["metrics"][metric])

    return {
        "scenario_id": state.get("scenario_id") or state.get("metadata", {}).get("scenario_id"),
        "currency": currency,
        "snapshot_hash": state.get("snapshot_hash") or state.get("metadata", {}).get("dataset_hash"),
        "planners": planners,
        "comparison": {
            "pravex_vs_fifo_weighted_late_min_saved": _diff_metric("FIFO", "weighted_lateness_min"),
            "pravex_vs_edd_weighted_late_min_saved": _diff_metric("EDD", "weighted_lateness_min"),
            "pravex_vs_no_sourcing_weighted_late_min_saved": _diff_metric("CP_SAT_NO_SOURCING", "weighted_lateness_min"),
            "pravex_vs_fifo_blocked_min_saved": _diff_metric("FIFO", "heavy_bay_blocked_min"),
            "pravex_vs_no_sourcing_blocked_min_saved": _diff_metric("CP_SAT_NO_SOURCING", "heavy_bay_blocked_min"),
        },
    }
