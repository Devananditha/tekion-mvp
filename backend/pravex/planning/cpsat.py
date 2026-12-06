"""Decomposed OR-Tools CP-SAT scheduler with provably safe sequential lexicographic optimisation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pravex.domain.models import Operation, OperationState, RooftopSnapshot, VehiclePhysicalState
from pravex.planning.objective import ObjectiveTuple, compute_objective


@dataclass(frozen=True)
class CpSatResult:
    feasible: bool
    solver_status: str
    stage_statuses: dict[str, str]
    scheduled_ops: list[Operation]
    objective: ObjectiveTuple | None


def solve_lexicographic_cpsat(
    snapshot: RooftopSnapshot,
    *,
    part_eta_override: dict[str, int] | None = None,
    sourcing_cost_usd: float = 0.0,
    frozen_op_ids: set[str] | None = None,
    warm_start_ops: list[Operation] | None = None,
    time_limit_s: float = 1.5,
    seed: int = 1,
    num_workers: int = 1,
) -> CpSatResult:
    try:
        from ortools.sat.python import cp_model
    except ImportError:
        return CpSatResult(False, "ORTOOLS_UNAVAILABLE", {}, [], None)

    eta_override = part_eta_override or {}
    frozen = frozen_op_ids or set()
    warm_by_id = {o.op_id: o for o in (warm_start_ops or [])}
    ros = {r.ro_id: r for r in snapshot.repair_orders}
    parts = {p.part_id: p for p in snapshot.parts}
    cal = snapshot.calendar
    max_close = cal.overtime_close_min if cal.overtime_approved else cal.close_min

    eligible_bays: dict[str, list[str]] = {}
    eligible_techs: dict[str, list[str]] = {}
    part_ready_map: dict[str, int] = {}

    for op in snapshot.operations:
        ro = ros[op.ro_id]
        bays = [
            b.bay_id
            for b in snapshot.bays
            if b.online
            and op.required_bay_capability in b.capabilities
            and b.max_lift_kg >= op.vehicle_weight_kg
            and (ro.vehicle_state != VehiclePhysicalState.IMMOBILISED or not ro.immobilised_bay_id or b.bay_id == ro.immobilised_bay_id)
        ]
        techs = [
            t.tech_id
            for t in snapshot.technicians
            if op.required_skill in t.skills
            and (op.required_cert is None or op.required_cert in t.certifications)
            and t.available_to - t.available_from >= op.duration_min
        ]
        if op.state not in (OperationState.COMPLETED, OperationState.IN_PROGRESS) and (not bays or not techs):
            return CpSatResult(False, "INFEASIBLE_ELIGIBILITY", {}, [], None)
        eligible_bays[op.op_id] = bays
        eligible_techs[op.op_id] = techs
        p_ready = snapshot.now_min
        for req in op.required_parts:
            inv = parts.get(req.part_id)
            p_ready = max(
                p_ready, eta_override.get(req.part_id, req.eta_p90_min if req.eta_p90_min is not None else (inv.ready_at_min if inv else max_close + 1))
            )
        part_ready_map[op.op_id] = p_ready

    tech_map = {t.tech_id: t for t in snapshot.technicians}

    def build_model() -> tuple[cp_model.CpModel, dict[str, Any]]:
        m = cp_model.CpModel()
        start_v: dict[str, Any] = {}
        end_v: dict[str, Any] = {}
        yb_v: dict[tuple[str, str], Any] = {}
        yt_v: dict[tuple[str, str], Any] = {}
        bay_ivs: dict[str, list[Any]] = {b.bay_id: [] for b in snapshot.bays}
        tech_ivs: dict[str, list[Any]] = {t.tech_id: [] for t in snapshot.technicians}

        for op in snapshot.operations:
            is_fixed = op.state in (OperationState.COMPLETED, OperationState.IN_PROGRESS) or (
                op.op_id in frozen and op.start_min is not None and op.bay_id and op.tech_id
            )
            if is_fixed and op.start_min is not None and op.end_min is not None:
                s = m.new_int_var(op.start_min, op.start_min, f"s_{op.op_id}")
                e = m.new_int_var(op.end_min, op.end_min, f"e_{op.op_id}")
                start_v[op.op_id], end_v[op.op_id] = s, e
                if op.bay_id in bay_ivs:
                    bay_ivs[op.bay_id].append(m.new_interval_var(s, op.duration_min, e, f"fb_{op.op_id}"))
                if op.tech_id in tech_ivs:
                    tech_ivs[op.tech_id].append(m.new_interval_var(s, op.duration_min, e, f"ft_{op.op_id}"))
                continue

            earliest = max(snapshot.now_min, cal.open_min, part_ready_map[op.op_id])
            if earliest + op.duration_min > max_close:
                s = m.new_int_var(0, 0, f"s_{op.op_id}")
                m.add(s == 1)
                e = m.new_int_var(0, 0, f"e_{op.op_id}")
                start_v[op.op_id], end_v[op.op_id] = s, e
                continue
            s = m.new_int_var(earliest, max_close - op.duration_min, f"s_{op.op_id}")
            e = m.new_int_var(earliest + op.duration_min, max_close, f"e_{op.op_id}")
            m.add(e == s + op.duration_min)
            start_v[op.op_id], end_v[op.op_id] = s, e

            b_lits = []
            for bid in eligible_bays[op.op_id]:
                lit = m.new_bool_var(f"yb_{op.op_id}_{bid}")
                yb_v[(op.op_id, bid)] = lit
                b_lits.append(lit)
                bay_ivs[bid].append(m.new_optional_interval_var(s, op.duration_min, e, lit, f"ib_{op.op_id}_{bid}"))
            m.add_exactly_one(b_lits)

            t_lits = []
            for tid in eligible_techs[op.op_id]:
                lit = m.new_bool_var(f"yt_{op.op_id}_{tid}")
                yt_v[(op.op_id, tid)] = lit
                t_lits.append(lit)
                t_obj = tech_map[tid]
                m.add(s >= t_obj.available_from).only_enforce_if(lit)
                m.add(e <= min(t_obj.available_to, t_obj.cert_valid_until_min)).only_enforce_if(lit)
                tech_ivs[tid].append(m.new_optional_interval_var(s, op.duration_min, e, lit, f"it_{op.op_id}_{tid}"))
            m.add_exactly_one(t_lits)

        for ivs in bay_ivs.values():
            if len(ivs) > 1:
                m.add_no_overlap(ivs)
        for ivs in tech_ivs.values():
            if len(ivs) > 1:
                m.add_no_overlap(ivs)
        for op in snapshot.operations:
            for dep in op.depends_on:
                if dep in end_v:
                    m.add(start_v[op.op_id] >= end_v[dep])

        late_terms = []
        for ro in snapshot.repair_orders:
            ro_ops = [o.op_id for o in snapshot.operations if o.ro_id == ro.ro_id]
            if ro_ops:
                comp = m.new_int_var(0, max_close, f"comp_{ro.ro_id}")
                m.add_max_equality(comp, [end_v[oid] for oid in ro_ops])
                late = m.new_int_var(0, max_close, f"late_{ro.ro_id}")
                m.add_max_equality(late, [0, comp - ro.promise_min])
                late_terms.append(ro.priority * late)
        lateness_expr = sum(late_terms) if late_terms else 0

        blocked_terms = []
        for ro in snapshot.repair_orders:
            if ro.vehicle_state == VehiclePhysicalState.IMMOBILISED:
                ro_ops = [o.op_id for o in snapshot.operations if o.ro_id == ro.ro_id]
                if ro_ops:
                    fs = m.new_int_var(snapshot.now_min, max_close, f"fs_{ro.ro_id}")
                    m.add_min_equality(fs, [start_v[oid] for oid in ro_ops])
                    blocked_terms.append(fs - snapshot.now_min)
        blocked_expr = sum(blocked_terms) if blocked_terms else 0

        churn_terms = []
        for op in snapshot.operations:
            if op.state != OperationState.COMPLETED and op.start_min is not None:
                diff = m.new_int_var(0, max_close, f"ch_{op.op_id}")
                m.add_abs_equality(diff, start_v[op.op_id] - op.start_min)
                churn_terms.append(diff)
        churn_expr = sum(churn_terms) if churn_terms else 0

        return m, {"start": start_v, "end": end_v, "yb": yb_v, "yt": yt_v, "lateness": lateness_expr, "blocked": blocked_expr, "churn": churn_expr}

    stages = [("lateness", time_limit_s * 0.55), ("blocked", time_limit_s * 0.25), ("churn", time_limit_s * 0.20)]
    frozen_bounds: list[tuple[str, int]] = []
    stage_statuses: dict[str, str] = {}
    hint_starts = {op.op_id: op.start_min for op in warm_by_id.values() if op.start_min is not None}
    last_solution: list[Operation] = []

    for stage_name, budget in stages:
        m, v = build_model()
        for bname, bval in frozen_bounds:
            expr = v[bname]
            if not isinstance(expr, int):
                m.add(expr <= bval)
        target = v[stage_name]
        if not isinstance(target, int):
            m.minimize(target)
        for oid, s_val in hint_starts.items():
            if oid in v["start"]:
                m.add_hint(v["start"][oid], s_val)

        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = max(0.05, budget)
        solver.parameters.random_seed = seed
        solver.parameters.num_search_workers = num_workers
        status = solver.solve(m)
        status_name = solver.status_name(status)
        stage_statuses[stage_name] = status_name
        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            return CpSatResult(False, status_name, stage_statuses, [], None)
        if not isinstance(target, int):
            frozen_bounds.append((stage_name, int(round(solver.objective_value))))

        hint_starts = {oid: int(solver.value(var)) for oid, var in v["start"].items()}
        extracted = []
        for op in snapshot.operations:
            s_val = int(solver.value(v["start"][op.op_id]))
            e_val = int(solver.value(v["end"][op.op_id]))
            bay_id = next((bid for bid in eligible_bays[op.op_id] if (op.op_id, bid) in v["yb"] and solver.value(v["yb"][(op.op_id, bid)]) == 1), op.bay_id)
            tech_id = next((tid for tid in eligible_techs[op.op_id] if (op.op_id, tid) in v["yt"] and solver.value(v["yt"][(op.op_id, tid)]) == 1), op.tech_id)
            extracted.append(op.model_copy(update={"start_min": s_val, "end_min": e_val, "bay_id": bay_id, "tech_id": tech_id}))
        last_solution = extracted

    overall = "OPTIMAL" if all(s == "OPTIMAL" for s in stage_statuses.values()) else "FEASIBLE"
    return CpSatResult(True, overall, stage_statuses, last_solution, compute_objective(snapshot, last_solution, sourcing_cost_usd=sourcing_cost_usd))
