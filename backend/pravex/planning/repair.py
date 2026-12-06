"""Selective repair (LNS): blast-radius freeze + hop expansion + CP-SAT fallback."""

from __future__ import annotations

from pravex.domain.models import Operation, RooftopSnapshot
from pravex.planning.cpsat import solve_lexicographic_cpsat
from pravex.planning.heuristic import plan_heuristic
from pravex.planning.objective import ObjectiveTuple, compute_objective


def compute_blast_radius(snapshot: RooftopSnapshot, target_ro_id: str, hops: int = 1) -> set[str]:
    affected: set[str] = {o.op_id for o in snapshot.operations if o.ro_id == target_ro_id}
    for _ in range(hops):
        touched_bays = {o.bay_id for o in snapshot.operations if o.op_id in affected and o.bay_id}
        touched_techs = {o.tech_id for o in snapshot.operations if o.op_id in affected and o.tech_id}
        expanded = set(affected)
        for o in snapshot.operations:
            if o.bay_id in touched_bays or o.tech_id in touched_techs or any(d in affected for d in o.depends_on):
                expanded.add(o.op_id)
        affected = expanded
    return affected


def selective_repair(
    snapshot: RooftopSnapshot, target_ro_id: str, *, part_eta_override: dict[str, int] | None = None, sourcing_cost_usd: float = 0.0, max_hops: int = 2
) -> tuple[bool, str, list[Operation], ObjectiveTuple | None]:
    all_ops = {o.op_id for o in snapshot.operations}
    for hop in range(1, max_hops + 1):
        frozen = all_ops - compute_blast_radius(snapshot, target_ro_id, hops=hop)
        ok, ops = plan_heuristic(snapshot, strategy="slack", part_eta_override=part_eta_override, frozen_op_ids=frozen)
        if ok:
            obj = compute_objective(snapshot, ops, sourcing_cost_usd=sourcing_cost_usd)
            if obj.weighted_lateness_min == 0:
                return True, f"SELECTIVE_REPAIR_HOP_{hop}", ops, obj
    ok_h, h_ops = plan_heuristic(snapshot, strategy="slack", part_eta_override=part_eta_override)
    res = solve_lexicographic_cpsat(snapshot, part_eta_override=part_eta_override, sourcing_cost_usd=sourcing_cost_usd, warm_start_ops=h_ops if ok_h else None)
    return res.feasible, res.solver_status, res.scheduled_ops, res.objective
