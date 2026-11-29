from __future__ import annotations

from copy import deepcopy
import time
from typing import Any

from app.domain.models import FallbackReason, SolverStatus, TerminationReason
from app.planner.cpsat_recovery import solve_joint_cpsat
from app.planner.portfolio import _score_actions, solve_heuristic_portfolio
from app.planning.contracts import CandidatePlan, PlannerOptions, PlannerStrategy, PlanningSnapshot
from app.services.ledger import (
    TICK_MINUTES,
    active_disruptions,
    future_parts_delay_overrides,
    iter_schedulable_units,
    orders_to_baseline_actions,
    reconcile_decision_ledger,
    resource_disruption_windows,
    scenario_currency,
)
from app.services.recovery import (
    _find_disrupted_part_ids,
    _offer_freight,
    eligible_supplier_offers,
    pareto_frontier,
)
from app.services.verifier import verify_actions


def _windows_overlap(a_start: int, a_end: int, b_start: int, b_end: int) -> bool:
    return a_start < b_end and b_start < a_end


def _compute_part_ready_by_op(
    state: dict[str, Any],
    units: list[dict[str, Any]],
    selected_supplier: dict[str, Any] | None,
) -> dict[str, int]:
    """Compute exact per-operation part readiness matching verifier.py C2 semantics."""
    parts = state.get("parts", {})
    future_overrides = future_parts_delay_overrides(state)
    sup_part_id = selected_supplier.get("part_id") if selected_supplier else None
    ready_by_op: dict[str, int] = {}
    for u in units:
        op_ready = 0
        for pid in u.get("required_parts", []):
            if pid in future_overrides:
                r = int(future_overrides[pid])
            elif selected_supplier is not None and sup_part_id == pid:
                r = int(selected_supplier.get("eta_p50", selected_supplier.get("eta_p90", parts.get(pid, {}).get("ready_at", 0) or 0)))
            else:
                p = parts.get(pid, {})
                r = int(p.get("ready_at", 0) or 0)
            op_ready = max(op_ready, r)
        ready_by_op[u["operation_id"]] = op_ready
    return ready_by_op


def _compute_immutable_ops(
    state: dict[str, Any],
    units: list[dict[str, Any]],
    part_ready_by_op: dict[str, int],
    tech_outages: dict[str, list[tuple[int, int]]],
    bay_outages: dict[str, list[tuple[int, int]]],
) -> set[str]:
    """Identify immutable operations with exact causal disruption parity to verifier.py C5."""
    orders_by_id = {o["id"]: o for o in state.get("repair_orders", [])}
    unit_by_op = {u["operation_id"]: u for u in units}
    direct_disrupted: set[str] = set()
    for u in units:
        op_id = u["operation_id"]
        u_s = int(u.get("start_min", 0))
        u_e = int(u.get("end_min", u_s + int(u.get("duration_min", 0))))
        t_id = u.get("technician_id")
        b_id = u.get("bay_id")
        if (
            part_ready_by_op.get(op_id, 0) > u_s
            or (t_id and any(_windows_overlap(u_s, u_e, ws, we) for ws, we in tech_outages.get(t_id, [])))
            or (b_id and any(_windows_overlap(u_s, u_e, ws, we) for ws, we in bay_outages.get(b_id, [])))
        ):
            direct_disrupted.add(op_id)

    memo: dict[str, bool] = {}

    def _is_causally_disrupted(op_id: str, visited: set[str] | None = None) -> bool:
        if op_id in memo:
            return memo[op_id]
        if visited is None:
            visited = set()
        if op_id in visited:
            return False
        visited.add(op_id)
        if op_id in direct_disrupted:
            memo[op_id] = True
            return True
        u = unit_by_op.get(op_id)
        if not u:
            return False
        for dep_id in u.get("dependencies", []):
            if _is_causally_disrupted(dep_id, visited):
                memo[op_id] = True
                return True
        memo[op_id] = False
        return False

    immutable: set[str] = set()
    for u in units:
        op_id = u["operation_id"]
        order = orders_by_id.get(u["repair_order_id"], {})
        op_status = u.get("status") or order.get("status")
        if (
            op_status == "COMPLETED"
            or order.get("status") in {"COMPLETED", "AWAITING_APPROVAL"}
            or order.get("physical_state") in {"BLOCKED", "MOVEMENT_REQUIRED"}
        ):
            immutable.add(op_id)
        elif op_status == "IN_PROGRESS" and not _is_causally_disrupted(op_id):
            immutable.add(op_id)
    return immutable


class V4Planner:
    """Reengineered V4 Planner supporting Portfolio Heuristic, Joint CP-SAT, and Hybrid Ensemble."""

    planner_id = "v4-planner-reengineered"
    planner_version = "4.1.0"

    def plan(self, snapshot: PlanningSnapshot, options: PlannerOptions) -> CandidatePlan:
        t0 = time.perf_counter()
        state = deepcopy(snapshot.raw_state)
        baseline_state = deepcopy(snapshot.baseline_state) if snapshot.baseline_state else state
        currency = scenario_currency(state)
        baseline_actions = orders_to_baseline_actions(baseline_state)

        try:
            disrupted_part_ids = _find_disrupted_part_ids(state)
            selected_supplier: dict[str, Any] | None = None
            accepted_offers: list[dict[str, Any]] = []
            frontier: list[dict[str, Any]] = []
            rejected_offers: list[dict[str, Any]] = []

            if len(disrupted_part_ids) == 1:
                part_id = disrupted_part_ids[0]
                accepted_offers, rejected_offers = eligible_supplier_offers(state, part_id)
                if not accepted_offers:
                    runtime_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                    return CandidatePlan(
                        planner_id=self.planner_id,
                        planner_version=self.planner_version,
                        strategy=options.strategy,
                        status="INFEASIBLE",
                        feasible=False,
                        assignments=[],
                        unassigned_jobs=[ro["id"] for ro in snapshot.repair_orders],
                        accepted_offers=[],
                        pareto_frontier=[],
                        rejected_offers=rejected_offers,
                        parameters={"strategy": options.strategy.value, "seed": options.seed},
                        seed=options.seed,
                        runtime_ms=runtime_ms,
                        solver_status=SolverStatus.NOT_RUN.value,
                        termination_reason=TerminationReason.NO_SOLUTION.value,
                        no_recovery_reason="NO_ELIGIBLE_SUPPLIER",
                        reason="No supplier offer passes fitment, quantity, stock, quote, freshness, receiving, and geography gates.",
                        diagnostics={"engine": options.strategy.value.upper(), "disrupted_part_id": part_id},
                        input_snapshot_hash=snapshot.snapshot_hash,
                    )
                frontier, _ = pareto_frontier(accepted_offers)
                pool = frontier or accepted_offers
                selected_supplier = min(pool, key=lambda o: (o["eta_p50"], _offer_freight(o), o["supplier_id"]))

            units = iter_schedulable_units(state)
            if not units:
                raise ValueError("EMPTY_SCHEDULABLE_UNITS")

            if options.strategy in (PlannerStrategy.V4_CPSAT, PlannerStrategy.V4_ENSEMBLE):
                try:
                    import ortools  # noqa: F401
                except ImportError as exc:
                    if options.strategy == PlannerStrategy.V4_CPSAT:
                        raise RuntimeError("ORTOOLS_UNAVAILABLE") from exc

            tech_outages, bay_outages = resource_disruption_windows(state)
            part_ready_by_op = _compute_part_ready_by_op(state, units, selected_supplier)
            immutable_ops = _compute_immutable_ops(state, units, part_ready_by_op, tech_outages, bay_outages)
            tick_minutes = int(state.get("operating_calendar", {}).get("tick_minutes", TICK_MINUTES))
            active_disruption_list = active_disruptions(state)
            orders_by_id = {o["id"]: o for o in state.get("repair_orders", [])}
            unit_by_op = {u["operation_id"]: u for u in units}
            sup_id = selected_supplier.get("supplier_id") if selected_supplier else None

            chosen_actions: list[dict[str, Any]] = []
            diag_extras: dict[str, Any] = {}
            solver_status = SolverStatus.UNKNOWN.value
            termination_reason = TerminationReason.NO_SOLUTION.value

            if options.strategy == PlannerStrategy.V4_HEURISTIC:
                engine_name = "V4_HEURISTIC"
                h_res = solve_heuristic_portfolio(
                    state=state,
                    units=units,
                    part_ready_by_op=part_ready_by_op,
                    immutable_ops=immutable_ops,
                    tech_outages=tech_outages,
                    bay_outages=bay_outages,
                )
                if h_res["feasible"]:
                    chosen_actions = h_res["actions"]
                    solver_status = SolverStatus.FEASIBLE.value
                    termination_reason = "FEASIBLE"
                diag_extras = {
                    "strategy": "heuristic_portfolio",
                    "best_policy": h_res.get("best_policy"),
                    "policy_results": h_res.get("policy_results"),
                }

            elif options.strategy == PlannerStrategy.V4_CPSAT:
                engine_name = "V4_CPSAT_STANDALONE"
                c_res = solve_joint_cpsat(
                    state=state,
                    units=units,
                    part_ready_by_op=part_ready_by_op,
                    immutable_ops=immutable_ops,
                    tech_outages=tech_outages,
                    bay_outages=bay_outages,
                    time_limit_sec=float(options.time_limit_sec),
                    seed=options.seed,
                    workers=1,
                    hint_actions=None,
                )
                if c_res["feasible"]:
                    chosen_actions = c_res["actions"]
                    solver_status = SolverStatus.OPTIMAL.value if c_res.get("status") == "OPTIMAL" else SolverStatus.FEASIBLE.value
                    termination_reason = TerminationReason.PROVEN_OPTIMAL.value if c_res.get("status") == "OPTIMAL" else "FEASIBLE"
                diag_extras = {
                    "strategy": "cpsat_joint_exact",
                    "cpsat_status": c_res.get("status"),
                    "cpsat_runtime_ms": c_res.get("runtime_ms"),
                    "cpsat_reason": c_res.get("reason"),
                }

            else:
                engine_name = "V4_ENSEMBLE"
                h_res = solve_heuristic_portfolio(
                    state=state,
                    units=units,
                    part_ready_by_op=part_ready_by_op,
                    immutable_ops=immutable_ops,
                    tech_outages=tech_outages,
                    bay_outages=bay_outages,
                )
                candidates: list[tuple[str, list[dict[str, Any]], tuple[int, int, int, int]]] = []
                if h_res["feasible"]:
                    v_h = verify_actions("v4-ens-h", h_res["actions"], state, supplier_id=sup_id)
                    if v_h.verdict == "PASS":
                        candidates.append(("heuristic_portfolio", h_res["actions"], _score_actions(h_res["actions"], orders_by_id, unit_by_op)))

                cpsat_budget = min(0.25 if h_res["feasible"] else 0.45, float(options.time_limit_sec))
                c_res = solve_joint_cpsat(
                    state=state,
                    units=units,
                    part_ready_by_op=part_ready_by_op,
                    immutable_ops=immutable_ops,
                    tech_outages=tech_outages,
                    bay_outages=bay_outages,
                    time_limit_sec=cpsat_budget,
                    seed=options.seed,
                    workers=1,
                    hint_actions=h_res["actions"] if h_res["feasible"] else None,
                )
                if c_res["feasible"]:
                    v_c = verify_actions("v4-ens-c", c_res["actions"], state, supplier_id=sup_id)
                    if v_c.verdict == "PASS":
                        candidates.append(("cpsat_warm", c_res["actions"], _score_actions(c_res["actions"], orders_by_id, unit_by_op)))

                if candidates:
                    candidates.sort(key=lambda item: item[2])
                    winner_name, chosen_actions, winner_score = candidates[0]
                    solver_status = (
                        SolverStatus.OPTIMAL.value
                        if (winner_name == "cpsat_warm" and c_res.get("status") == "OPTIMAL")
                        else SolverStatus.FEASIBLE.value
                    )
                    termination_reason = (
                        TerminationReason.PROVEN_OPTIMAL.value
                        if (winner_name == "cpsat_warm" and c_res.get("status") == "OPTIMAL")
                        else "FEASIBLE"
                    )
                    selection_reason = f"Selected {winner_name} (score={winner_score}) from {len(candidates)} verified candidate(s)."
                else:
                    winner_name = "none"
                    selection_reason = "Neither heuristic portfolio nor warm-started CP-SAT produced a verified feasible plan."

                diag_extras = {
                    "strategy": "ensemble_hybrid",
                    "selection_reason": selection_reason,
                    "winner": winner_name,
                    "candidate_comparison": [
                        {"candidate": name, "score": score} for name, _, score in candidates
                    ],
                    "heuristic_policy": h_res.get("best_policy"),
                    "heuristic_ms": h_res.get("runtime_ms"),
                    "cpsat_status": c_res.get("status"),
                    "cpsat_ms": c_res.get("runtime_ms"),
                }

            runtime_ms = round((time.perf_counter() - t0) * 1000.0, 2)

            if not chosen_actions or len(chosen_actions) != len(units):
                return CandidatePlan(
                    planner_id=self.planner_id,
                    planner_version=self.planner_version,
                    strategy=options.strategy,
                    status="INFEASIBLE",
                    feasible=False,
                    assignments=[],
                    unassigned_jobs=[ro["id"] for ro in snapshot.repair_orders],
                    selected_supplier=selected_supplier,
                    accepted_offers=accepted_offers,
                    pareto_frontier=frontier,
                    rejected_offers=rejected_offers,
                    parameters={"strategy": options.strategy.value, "seed": options.seed, "time_limit_sec": options.time_limit_sec},
                    seed=options.seed,
                    runtime_ms=runtime_ms,
                    solver_status=SolverStatus.UNKNOWN.value,
                    termination_reason=TerminationReason.NO_SOLUTION.value,
                    no_recovery_reason="V4_INCOMPLETE_ASSIGNMENT",
                    reason="V4 planner found no complete feasible schedule within operating window and hard constraints.",
                    diagnostics={"engine": engine_name, "active_disruptions": len(active_disruption_list), **diag_extras},
                    input_snapshot_hash=snapshot.snapshot_hash,
                )

            ledger = reconcile_decision_ledger(
                state,
                baseline_actions,
                chosen_actions,
                selected_supplier=selected_supplier,
                baseline_state=baseline_state,
            )
            raw_recovery = {
                "status": "FEASIBLE",
                "outcome": "RECOVERED",
                "currency": currency,
                "engine": engine_name,
                "solver_status": solver_status,
                "termination_reason": termination_reason,
                "fallback_reason": None,
                "solver_runtime_ms": runtime_ms,
                "selected_supplier": selected_supplier,
                "accepted_offers": accepted_offers,
                "pareto_frontier": frontier,
                "rejected_offers": rejected_offers,
                "actions": chosen_actions,
                "ledger": ledger,
                "tick_minutes": tick_minutes,
            }
            return CandidatePlan(
                planner_id=self.planner_id,
                planner_version=self.planner_version,
                strategy=options.strategy,
                status="FEASIBLE",
                feasible=True,
                assignments=chosen_actions,
                unassigned_jobs=[],
                selected_supplier=selected_supplier,
                accepted_offers=accepted_offers,
                pareto_frontier=frontier,
                rejected_offers=rejected_offers,
                objective_components=ledger.get("objective_components") or [],
                ledger=ledger,
                parameters={"strategy": options.strategy.value, "seed": options.seed, "time_limit_sec": options.time_limit_sec},
                seed=options.seed,
                runtime_ms=runtime_ms,
                solver_status=solver_status,
                termination_reason=termination_reason,
                diagnostics={"engine": engine_name, **diag_extras},
                input_snapshot_hash=snapshot.snapshot_hash,
                raw_recovery=raw_recovery,
            )
        except Exception as exc:
            runtime_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            return CandidatePlan(
                planner_id=self.planner_id,
                planner_version=self.planner_version,
                strategy=options.strategy,
                status="ERROR",
                feasible=False,
                assignments=[],
                unassigned_jobs=[ro["id"] for ro in snapshot.repair_orders],
                parameters={"strategy": options.strategy.value, "seed": options.seed},
                seed=options.seed,
                runtime_ms=runtime_ms,
                solver_status=SolverStatus.UNKNOWN.value,
                termination_reason="SOLVER_ERROR",
                fallback_reason=FallbackReason.SOLVER_EXCEPTION.value if hasattr(FallbackReason, "SOLVER_EXCEPTION") else "SOLVER_ERROR",
                no_recovery_reason="V4_PLANNER_ERROR",
                reason=str(exc),
                diagnostics={"error": repr(exc)},
                input_snapshot_hash=snapshot.snapshot_hash,
            )
