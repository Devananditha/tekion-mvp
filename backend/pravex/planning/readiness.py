"""Rule-governed readiness: UNKNOWN > BLOCKED > AT_RISK > READY."""

from __future__ import annotations

from dataclasses import dataclass

from pravex.domain.models import Operation, OperationState, PartInventory, ReadinessState, RepairOrder, RooftopSnapshot, VehiclePhysicalState


@dataclass(frozen=True)
class ReadinessAssessment:
    ro_id: str
    state: ReadinessState
    reasons: tuple[str, ...]
    latest_feasible_start_min: int
    slack_min: int
    remaining_duration_min: int


_INDEX: dict[int, tuple[object, object, dict[str, list[Operation]], dict[str, PartInventory]]] = {}


def _index(snapshot: RooftopSnapshot) -> tuple[dict[str, list[Operation]], dict[str, PartInventory]]:
    """Open jobs per RO and parts by id, built once per snapshot (readiness runs for every RO on a screen)."""
    hit = _INDEX.get(id(snapshot))
    if hit is None or hit[0] is not snapshot.operations or hit[1] is not snapshot.parts:
        if len(_INDEX) > 16:
            _INDEX.clear()
        by_ro: dict[str, list[Operation]] = {}
        for o in snapshot.operations:
            if o.state != OperationState.COMPLETED:
                by_ro.setdefault(o.ro_id, []).append(o)
        hit = (snapshot.operations, snapshot.parts, by_ro, {p.part_id: p for p in snapshot.parts})
        _INDEX[id(snapshot)] = hit
    return hit[2], hit[3]


def classify_readiness(ro: RepairOrder, snapshot: RooftopSnapshot, at_risk_slack_threshold_min: int = 45) -> ReadinessAssessment:
    open_by_ro, parts_by_id = _index(snapshot)
    ops = open_by_ro.get(ro.ro_id, [])
    remaining_dur = sum(o.duration_min for o in ops)
    lfs = ro.promise_min - remaining_dur
    slack = lfs - snapshot.now_min

    unknown_reasons: list[str] = []
    if not ro.telemetry_fresh:
        unknown_reasons.append("STALE_OR_MISSING_TELEMETRY")
    if ro.vehicle_state == VehiclePhysicalState.UNKNOWN:
        unknown_reasons.append("UNKNOWN_VEHICLE_PHYSICAL_STATE")
    for op in ops:
        for req in op.required_parts:
            inv = parts_by_id.get(req.part_id)
            if not req.fitment_verified or (inv is not None and not inv.fitment_verified):
                unknown_reasons.append(f"UNRESOLVED_FITMENT:{req.part_id}")
            if not req.quote_fresh or (inv is not None and not inv.quote_fresh):
                unknown_reasons.append(f"STALE_PART_QUOTE:{req.part_id}")
    if unknown_reasons:
        return ReadinessAssessment(ro.ro_id, ReadinessState.UNKNOWN, tuple(unknown_reasons), lfs, slack, remaining_dur)

    blocked_reasons: list[str] = []
    online_bays = [b for b in snapshot.bays if b.online]
    for op in ops:
        if not [
            t
            for t in snapshot.technicians
            if op.required_skill in t.skills
            and (op.required_cert is None or op.required_cert in t.certifications)
            and t.available_to - t.available_from >= op.duration_min
        ]:
            blocked_reasons.append(f"NO_ELIGIBLE_TECH:{op.op_id}")
        if not [b for b in online_bays if op.required_bay_capability in b.capabilities and b.max_lift_kg >= op.vehicle_weight_kg]:
            blocked_reasons.append(f"NO_ELIGIBLE_BAY:{op.op_id}")
        for req in op.required_parts:
            inv = parts_by_id.get(req.part_id)
            avail = max(0, inv.qty_on_hand - inv.qty_reserved) if inv else 0
            offers = [f for f in snapshot.supplier_offers if f.part_id == req.part_id and f.fitment_verified and f.quote_fresh and f.qty_available >= req.qty]
            if avail < req.qty and not offers:
                blocked_reasons.append(f"PART_UNAVAILABLE:{req.part_id}")
    if blocked_reasons:
        return ReadinessAssessment(ro.ro_id, ReadinessState.BLOCKED, tuple(blocked_reasons), lfs, slack, remaining_dur)

    at_risk_reasons: list[str] = []
    if slack < 0:
        at_risk_reasons.append("NEGATIVE_SLACK_INFEASIBLE_PROMISE")
    elif slack <= at_risk_slack_threshold_min:
        at_risk_reasons.append("LOW_SLACK")
    for op in ops:
        for req in op.required_parts:
            inv = parts_by_id.get(req.part_id)
            eta_p90 = req.eta_p90_min if req.eta_p90_min is not None else (inv.ready_at_min if inv else snapshot.now_min)
            if eta_p90 + op.duration_min > ro.promise_min:
                at_risk_reasons.append(f"ETA_P90_THREATENS_PROMISE:{req.part_id}")
    if at_risk_reasons:
        return ReadinessAssessment(ro.ro_id, ReadinessState.AT_RISK, tuple(at_risk_reasons), lfs, slack, remaining_dur)
    return ReadinessAssessment(ro.ro_id, ReadinessState.READY, ("ALL_HARD_GATES_SATISFIED",), lfs, slack, remaining_dur)
