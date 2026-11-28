from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
import time
from typing import Any

from app.domain.models import FallbackReason, SolverEngine, SolverStatus, TerminationReason
from app.planner import selection
from app.planner.dispatch import Plan, schedule
from app.planner.ensemble import plan_ensemble
from app.planner.model import Bay, Job, PRIORITY_W, Tech, finalize_flex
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
from app.services.recovery import _bay_supports_skills, _find_disrupted_part_ids, _offer_freight, eligible_supplier_offers, pareto_frontier


def _build_v4_resources(
    state: dict[str, Any],
) -> tuple[list[Tech], list[Bay], dict[str, int], dict[str, int], int, int]:
    cal = state.get("operating_calendar", {})
    open_min = int(cal.get("open_min", 480))
    close_min = int(cal.get("overtime_close_min", cal.get("close_min", 1080)) if cal.get("overtime_approved") else cal.get("close_min", 1080))
    tech_outages, bay_outages = resource_disruption_windows(state)

    techs: list[Tech] = []
    tech_idx_by_id: dict[str, int] = {}
    for t in state["technicians"]:
        tid = t["id"]
        offers = frozenset(t.get("skills", [])) | frozenset(f"cert:{c}" for c in t.get("certifications", []))
        blocks = [(int(s), int(e)) for s, e in tech_outages.get(tid, [])]
        tech_idx_by_id[tid] = len(techs)
        techs.append(
            Tech(
                id=tid,
                offers=offers,
                start=max(open_min, int(t.get("available_from", open_min))),
                end=min(close_min, int(t.get("available_to", close_min))),
                blocks=blocks,
            )
        )

    bays: list[Bay] = []
    bay_idx_by_id: dict[str, int] = {}
    for b in state["bays"]:
        bid = b["id"]
        caps = set(b.get("capabilities", []))
        if "standard" in caps:
            caps.add("general")
        equip = set(b.get("equipment", []))
        offers = frozenset(caps | equip | {f"equip:{e}" for e in equip})
        blocks = [(int(s), int(e)) for s, e in bay_outages.get(bid, [])]
        if not b.get("online", True):
            blocks.append((0, 10**6))
        bay_idx_by_id[bid] = len(bays)
        bays.append(
            Bay(
                id=bid,
                offers=offers,
                lift=int(b.get("lift_capacity_kg", 0)),
                start=open_min,
                end=close_min,
                blocks=blocks,
            )
        )

    finalize_flex(techs, bays)
    return techs, bays, tech_idx_by_id, bay_idx_by_id, open_min, close_min


def _topological_waves(units: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    by_op = {u["operation_id"]: u for u in units}
    indeg: dict[str, int] = {}
    children: dict[str, list[str]] = defaultdict(list)
    for u in units:
        op_id = u["operation_id"]
        deps = [d for d in u.get("dependencies", []) if d in by_op]
        indeg[op_id] = len(deps)
        for d in deps:
            children[d].append(op_id)

    waves: list[list[dict[str, Any]]] = []
    ready = sorted([op_id for op_id, deg in indeg.items() if deg == 0])
    seen: set[str] = set()
    while ready:
        wave = [by_op[op_id] for op_id in ready]
        waves.append(wave)
        seen.update(ready)
        next_ready: list[str] = []
        for op_id in ready:
            for ch in children[op_id]:
                indeg[ch] -= 1
                if indeg[ch] == 0:
                    next_ready.append(ch)
        ready = sorted(next_ready)

    if len(seen) != len(units):
        raise ValueError("CYCLIC_OPERATION_DEPENDENCIES")
    return waves


class V4Planner:
    """Adapter running V4's Planner v3 engines (dispatch/ensemble/CP-SAT) behind PlannerPort."""

    planner_id = "v4-planner-v3"
    planner_version = "4.0.0"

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
                        diagnostics={"engine": "V4_ENSEMBLE", "disrupted_part_id": part_id},
                        input_snapshot_hash=snapshot.snapshot_hash,
                    )
                frontier, _ = pareto_frontier(accepted_offers)
                pool = frontier or accepted_offers
                selected_supplier = min(pool, key=lambda o: (o["eta_p50"], _offer_freight(o), o["supplier_id"]))

            techs, bays, tech_idx_by_id, bay_idx_by_id, open_min, close_min = _build_v4_resources(state)
            orders_by_id = {o["id"]: o for o in state["repair_orders"]}
            units = iter_schedulable_units(state)
            if not units:
                raise ValueError("EMPTY_SCHEDULABLE_UNITS")

            parts_delay_overrides = future_parts_delay_overrides(state)
            tick_minutes = int(state.get("operating_calendar", {}).get("tick_minutes", TICK_MINUTES))
            active_disruption_list = active_disruptions(state)

            # Check if any bay outage / physical block requires keeping immobile ROs in place
            waves = _topological_waves(units)
            use_cpsat = options.strategy in (PlannerStrategy.V4_ENSEMBLE, PlannerStrategy.V4_CPSAT)

            # Verify OR-Tools availability if CP-SAT explicitly requested
            if options.strategy == PlannerStrategy.V4_CPSAT:
                try:
                    import ortools  # noqa: F401
                except ImportError as exc:
                    raise RuntimeError("ORTOOLS_UNAVAILABLE") from exc

            plan_obj = Plan(techs, bays)
            frozen_items: list[tuple[Job, tuple[int, int, int]]] = []
            op_end_by_id: dict[str, int] = {}
            op_slot_by_id: dict[str, tuple[int, int, int]] = {}
            engine_logs: list[dict[str, Any]] = []

            tech_outages, bay_outages = resource_disruption_windows(state)

            unit_by_id = {u["operation_id"]: u for u in units}
            disrupted_memo: dict[str, bool] = {}

            def _is_op_disrupted(u: dict[str, Any], order: dict[str, Any], visited: set[str] | None = None) -> bool:
                op_id = u["operation_id"]
                if op_id in disrupted_memo:
                    return disrupted_memo[op_id]
                if visited is None:
                    visited = set()
                if op_id in visited:
                    return False
                visited.add(op_id)

                if op_id in parts_delay_overrides:
                    disrupted_memo[op_id] = True
                    return True
                for pid in (u.get("required_parts", []) or order.get("required_parts", [])):
                    if pid in disrupted_part_ids or state.get("parts", {}).get(pid, {}).get("status") == "DELAYED":
                        disrupted_memo[op_id] = True
                        return True
                s_min = int(u.get("start_min", order.get("start_min", open_min)))
                e_min = s_min + int(u["duration_min"])
                t_id = u.get("technician_id") or order.get("technician_id")
                b_id = u.get("bay_id") or order.get("bay_id")
                if t_id and any(s_min < oe and os_ < e_min for os_, oe in tech_outages.get(t_id, [])):
                    disrupted_memo[op_id] = True
                    return True
                if b_id and any(s_min < oe and os_ < e_min for os_, oe in bay_outages.get(b_id, [])):
                    disrupted_memo[op_id] = True
                    return True
                for dep_id in u.get("dependencies", []):
                    dep_u = unit_by_id.get(dep_id)
                    dep_order = orders_by_id.get(dep_u["repair_order_id"]) if dep_u else order
                    if dep_u and _is_op_disrupted(dep_u, dep_order, visited):
                        disrupted_memo[op_id] = True
                        return True
                disrupted_memo[op_id] = False
                return False

            # Pre-book ALL immutable/frozen operations across ALL waves BEFORE scheduling any wave
            for u in units:
                op_id = u["operation_id"]
                ro_id = u["repair_order_id"]
                order = orders_by_id.get(ro_id)
                if order is None:
                    raise ValueError(f"AMBIGUOUS_ORDER_MAPPING:{ro_id}")
                op_status = u.get("status") or order.get("status")
                undisrupted_in_progress = (op_status == "IN_PROGRESS" or order.get("status") == "IN_PROGRESS") and not _is_op_disrupted(u, order)
                is_immutable = (
                    op_status == "COMPLETED"
                    or order.get("status") in {"COMPLETED", "AWAITING_APPROVAL"}
                    or undisrupted_in_progress
                    or order.get("physical_state") in {"BLOCKED", "MOVEMENT_REQUIRED"}
                )
                orig_tech_id = u.get("technician_id") or order.get("technician_id")
                orig_bay_id = u.get("bay_id") or order.get("bay_id")
                if is_immutable and orig_bay_id in bay_idx_by_id and orig_tech_id in tech_idx_by_id:
                    req_skills = set(u.get("required_skills", []))
                    equip_req = set(req_skills) | {f"equip:{e}" for e in u.get("required_equipment", [])}
                    slot = (
                        int(u.get("start_min", order.get("start_min", open_min))),
                        tech_idx_by_id[orig_tech_id],
                        bay_idx_by_id[orig_bay_id],
                    )
                    j_blocked = Job(
                        id=op_id,
                        ready=int(u.get("start_min", order.get("start_min", open_min))),
                        dur=int(u["duration_min"]),
                        promise=int(order["promise_min"]),
                        w=PRIORITY_W.get(order.get("priority"), 1),
                        tech_req=frozenset(req_skills) | frozenset(f"cert:{c}" for c in u.get("required_certifications", [])),
                        equip_req=frozenset(equip_req),
                        lift=int(u.get("required_lift_capacity_kg", 0)),
                        day=0,
                        blocked=False,
                    )
                    plan_obj.place(j_blocked, slot)
                    frozen_items.append((j_blocked, slot))
                    op_slot_by_id[op_id] = slot
                    op_end_by_id[op_id] = slot[0] + int(u["duration_min"])

            for wave_idx, wave_units in enumerate(waves):
                wave_jobs: list[Job] = []
                unit_by_op: dict[str, dict[str, Any]] = {}
                for u in wave_units:
                    op_id = u["operation_id"]
                    if op_id in op_slot_by_id:
                        continue
                    ro_id = u["repair_order_id"]
                    order = orders_by_id.get(ro_id)
                    if order is None:
                        raise ValueError(f"AMBIGUOUS_ORDER_MAPPING:{ro_id}")
                    unit_by_op[op_id] = u

                    # Compute earliest ready time from order, parts readiness, and predecessor completions
                    ready_min = max(open_min, int(order.get("earliest_start_min", open_min)))
                    for dep_id in u.get("dependencies", []):
                        if dep_id in op_end_by_id:
                            ready_min = max(ready_min, op_end_by_id[dep_id])

                    # Check parts readiness for all required parts (whether WAITING_PART or AT_RISK)
                    req_parts = u.get("required_parts", []) or order.get("required_parts", [])
                    for pid in req_parts:
                        if selected_supplier is not None and pid in disrupted_part_ids:
                            ready_min = max(ready_min, int(selected_supplier["eta_p50"]))
                        else:
                            p = state.get("parts", {}).get(pid, {})
                            if p.get("ready_at") is not None:
                                ready_min = max(ready_min, int(p["ready_at"]))

                    if op_id in parts_delay_overrides:
                        ready_min = max(ready_min, int(parts_delay_overrides[op_id]))

                    blocked = False
                    if order.get("status") == "WAITING_PART" and selected_supplier is None:
                        if any(state.get("parts", {}).get(pid, {}).get("ready_at") is None for pid in req_parts):
                            blocked = True

                    req_skills = set(u.get("required_skills", []))
                    equip_req = set(req_skills) | {f"equip:{e}" for e in u.get("required_equipment", [])}

                    j = Job(
                        id=op_id,
                        ready=ready_min,
                        dur=int(u["duration_min"]),
                        promise=int(order["promise_min"]),
                        w=PRIORITY_W.get(order.get("priority"), 1),
                        tech_req=frozenset(req_skills)
                        | frozenset(f"cert:{c}" for c in u.get("required_certifications", [])),
                        equip_req=frozenset(equip_req),
                        lift=int(u.get("required_lift_capacity_kg", 0)),
                        day=0,
                        blocked=blocked,
                    )
                    wave_jobs.append(j)

                if not wave_jobs:
                    continue

                if options.strategy == PlannerStrategy.V4_HEURISTIC:
                    p_wave = schedule(
                        wave_jobs,
                        techs,
                        bays,
                        "EDD",
                        promise_first=True,
                        max_extra_days=0,
                        plan=plan_obj,
                    )
                    log_entry = {"wave": wave_idx, "chosen": "A (EDD-PF)", "jobs": len(wave_jobs)}
                elif options.strategy == PlannerStrategy.V4_CPSAT:
                    wave_budget = max(0.2, float(options.time_limit_sec) / max(1, len(waves)))
                    todo = [j for j in wave_jobs if not j.blocked]
                    r = selection.solve_day(
                        plan_obj,
                        todo,
                        hint={},
                        time_limit=wave_budget,
                        seed=options.seed,
                        compact_s=0.5,
                    )
                    p_wave = Plan(techs, bays)
                    for j in todo:
                        if j.id in r.get("sel", {}):
                            p_wave.place(j, r["sel"][j.id])
                    horizon = close_min
                    rest = sorted((j for j in todo if j.id not in p_wave.asg), key=lambda j: (j.promise, j.id))
                    for j in rest:
                        slot = p_wave.best_slot(j, limit=horizon)
                        if slot is not None:
                            p_wave.place(j, slot)
                    log_entry = {
                        "wave": wave_idx,
                        "chosen": "C (CP-SAT Standalone)",
                        "status": r.get("status"),
                        "selected": len(r.get("sel", {})),
                        "jobs": len(wave_jobs),
                    }
                else:
                    # Bounded per-wave time budget
                    wave_budget = max(0.2, float(options.time_limit_sec) / max(1, len(waves)))
                    res = plan_ensemble(
                        wave_jobs,
                        techs,
                        bays,
                        use_cpsat=True,
                        time_per_day=wave_budget,
                        max_extra_days=0,
                        frozen=frozen_items,
                    )
                    p_wave = res["plan"]
                    log_entry = {"wave": wave_idx, **res.get("log", {})}

                engine_logs.append(log_entry)
                for j in wave_jobs:
                    if j.id in p_wave.asg:
                        slot = p_wave.asg[j.id]
                        if j.id not in op_slot_by_id:
                            plan_obj.place(j, slot)
                            frozen_items.append((j, slot))
                            op_slot_by_id[j.id] = slot
                            op_end_by_id[j.id] = slot[0] + j.dur

            # Translate V4 assignments back to canonical V1 actions
            actions: list[dict[str, Any]] = []
            unassigned: list[str] = []
            for u in units:
                op_id = u["operation_id"]
                ro_id = u["repair_order_id"]
                order = orders_by_id[ro_id]
                if op_id not in op_slot_by_id:
                    unassigned.append(ro_id)
                    continue
                start_min, ti, bi = op_slot_by_id[op_id]
                dur = int(u["duration_min"])
                end_min = start_min + dur
                if end_min > close_min:
                    unassigned.append(ro_id)
                    continue
                actions.append(
                    {
                        "repair_order_id": ro_id,
                        "operation_id": op_id,
                        "technician_id": techs[ti].id,
                        "bay_id": bays[bi].id,
                        "start_min": start_min,
                        "end_min": end_min,
                        "duration_min": dur,
                        "physical_state": order.get("physical_state", "MOVEABLE"),
                        "status": "RESCHEDULED"
                        if (start_min != order.get("start_min") or bays[bi].id != order.get("bay_id") or techs[ti].id != order.get("technician_id"))
                        else "SCHEDULED",
                    }
                )

            runtime_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            if options.strategy == PlannerStrategy.V4_HEURISTIC:
                engine_name = "V4_HEURISTIC"
                diag_extras: dict[str, Any] = {"strategy": "heuristic_edd"}
            elif options.strategy == PlannerStrategy.V4_CPSAT:
                engine_name = "V4_CPSAT_STANDALONE"
                diag_extras = {"strategy": "cpsat_standalone_exact"}
            else:
                engine_name = "V4_ENSEMBLE"
                chosen_list = [str(entry.get("chosen")) for entry in engine_logs if "chosen" in entry]
                diag_extras = {
                    "strategy": "ensemble_composite",
                    "selection_reason": f"Ensemble wave selections: {', '.join(chosen_list)}",
                    "candidate_comparison": [
                        {
                            "wave": e.get("wave"),
                            "heuristic_a_value": e.get("A_on_time_value"),
                            "chosen": e.get("chosen"),
                        }
                        for e in engine_logs
                    ],
                }

            # Every schedulable unit must be assigned to be feasible
            all_assigned = len(unassigned) == 0 and len(actions) == len(units)
            if not all_assigned:
                return CandidatePlan(
                    planner_id=self.planner_id,
                    planner_version=self.planner_version,
                    strategy=options.strategy,
                    status="INFEASIBLE",
                    feasible=False,
                    assignments=actions,
                    unassigned_jobs=sorted(set(unassigned)),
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
                    reason=f"V4 planner left {len(unassigned)} operation(s) unassigned within operating window.",
                    diagnostics={"engine": engine_name, "engine_logs": engine_logs, "waves": len(waves), "active_disruptions": len(active_disruption_list), **diag_extras},
                    input_snapshot_hash=snapshot.snapshot_hash,
                )

            ledger = reconcile_decision_ledger(
                state,
                baseline_actions,
                actions,
                selected_supplier=selected_supplier,
                baseline_state=baseline_state,
            )
            raw_recovery = {
                "status": "FEASIBLE",
                "outcome": "RECOVERED",
                "currency": currency,
                "engine": engine_name,
                "solver_status": SolverStatus.OPTIMAL.value if use_cpsat else SolverStatus.FEASIBLE.value,
                "termination_reason": TerminationReason.PROVEN_OPTIMAL.value if use_cpsat else "FEASIBLE",
                "fallback_reason": None,
                "solver_runtime_ms": runtime_ms,
                "selected_supplier": selected_supplier,
                "accepted_offers": accepted_offers,
                "pareto_frontier": frontier,
                "rejected_offers": rejected_offers,
                "actions": actions,
                "ledger": ledger,
                "tick_minutes": tick_minutes,
            }
            return CandidatePlan(
                planner_id=self.planner_id,
                planner_version=self.planner_version,
                strategy=options.strategy,
                status="FEASIBLE",
                feasible=True,
                assignments=actions,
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
                solver_status=raw_recovery["solver_status"],
                termination_reason=raw_recovery["termination_reason"],
                diagnostics={"engine": engine_name, "engine_logs": engine_logs, "waves": len(waves), **diag_extras},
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
