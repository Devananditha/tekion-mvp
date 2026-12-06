"""An independent feasibility checker for PRAVEX schedules.

Written from the domain rules, without importing ``pravex.verify`` or any planner code, so a bug in the
verifier and a bug in the planner cannot hide each other. It answers one question: could a real
workshop carry out this plan?
"""

from __future__ import annotations

from dataclasses import dataclass, field

from pravex.domain.models import Operation, OperationState, RooftopSnapshot, VehiclePhysicalState


@dataclass
class OracleReport:
    errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def check_plan(snap: RooftopSnapshot, ops: list[Operation], part_ready_override: dict[str, int] | None = None) -> OracleReport:
    rep = OracleReport()
    err = rep.errors.append
    techs = {t.tech_id: t for t in snap.technicians}
    bays = {b.bay_id: b for b in snap.bays}
    inv = {p.part_id: p for p in snap.parts}
    ros = {r.ro_id: r for r in snap.repair_orders}
    before = {o.op_id: o for o in snap.operations}
    plan = {o.op_id: o for o in ops}
    cal = snap.calendar
    horizon = cal.overtime_close_min if cal.overtime_approved else cal.close_min
    override = part_ready_override or {}

    if set(plan) != set(before):
        err(f"plan has {len(plan)} jobs, state has {len(before)}")
    for oid, b in before.items():
        o = plan.get(oid)
        if o is None:
            continue
        # completed and started work cannot move
        if b.state in (OperationState.COMPLETED, OperationState.IN_PROGRESS):
            if (o.start_min, o.end_min, o.bay_id, o.tech_id) != (b.start_min, b.end_min, b.bay_id, b.tech_id):
                err(f"{oid}: started or completed job was moved")
            continue
        if o.start_min is None:
            if o.end_min is not None:
                err(f"{oid}: end without start")
            continue
        assert o.end_min is not None
        if o.end_min - o.start_min != b.duration_min:
            err(f"{oid}: duration {o.end_min - o.start_min} != book time {b.duration_min}")
        if o.start_min < snap.now_min:
            err(f"{oid}: starts in the past ({o.start_min} < now {snap.now_min})")
        if o.start_min < cal.open_min or o.end_min > horizon:
            err(f"{oid}: outside opening hours")
        t = techs.get(o.tech_id or "")
        if t is None:
            err(f"{oid}: no such technician {o.tech_id}")
        else:
            if b.required_skill not in t.skills:
                err(f"{oid}: {t.tech_id} lacks skill {b.required_skill}")
            if b.required_cert and b.required_cert not in t.certifications:
                err(f"{oid}: {t.tech_id} lacks certification {b.required_cert}")
            if o.start_min < t.available_from or o.end_min > t.available_to:
                err(f"{oid}: outside {t.tech_id}'s shift")
            if b.required_cert and o.end_min > t.cert_valid_until_min:
                err(f"{oid}: {t.tech_id}'s certification expires before the job ends")
        bay = bays.get(o.bay_id or "")
        if bay is None or not bay.online:
            err(f"{oid}: bay {o.bay_id} missing or offline")
        else:
            if b.required_bay_capability not in bay.capabilities:
                err(f"{oid}: bay {bay.bay_id} cannot do {b.required_bay_capability}")
            if bay.max_lift_kg < b.vehicle_weight_kg:
                err(f"{oid}: vehicle too heavy for {bay.bay_id}")
        ro = ros.get(b.ro_id)
        if ro is not None and ro.vehicle_state == VehiclePhysicalState.IMMOBILISED and ro.immobilised_bay_id and o.bay_id != ro.immobilised_bay_id:
            err(f"{oid}: immobilised vehicle moved off {ro.immobilised_bay_id}")
        for r in b.required_parts:
            ready = override.get(r.part_id)
            if ready is None:
                ready = r.eta_p90_min if r.eta_p90_min is not None else (inv[r.part_id].ready_at_min if r.part_id in inv else None)
            if ready is None:
                err(f"{oid}: part {r.part_id} unknown")
            elif o.start_min < ready:
                err(f"{oid}: starts at {o.start_min} before part {r.part_id} is ready at {ready}")
        for d in b.depends_on:
            p = plan.get(d)
            if p is None:
                err(f"{oid}: depends on unknown job {d}")
            elif p.end_min is None:
                err(f"{oid}: scheduled although predecessor {d} is not")
            elif o.start_min < p.end_min:
                err(f"{oid}: starts before predecessor {d} ends")

    by_tech: dict[str, list[tuple[int, int, str]]] = {}
    by_bay: dict[str, list[tuple[int, int, str]]] = {}
    for o in plan.values():
        if o.start_min is None or o.end_min is None or o.state == OperationState.CANCELLED:
            continue
        if o.state == OperationState.COMPLETED and o.end_min <= snap.now_min:
            continue  # finished work no longer occupies anything
        if o.tech_id:
            by_tech.setdefault(o.tech_id, []).append((o.start_min, o.end_min, o.op_id))
        if o.bay_id:
            by_bay.setdefault(o.bay_id, []).append((o.start_min, o.end_min, o.op_id))
    for label, groups in (("technician", by_tech), ("bay", by_bay)):
        for key, iv in groups.items():
            iv.sort()
            reach, holder = -1, ""
            for s_, e_, op_id in iv:
                if s_ < reach:
                    err(f"{label} {key} double-booked: {holder} and {op_id}")
                if e_ > reach:
                    reach, holder = e_, op_id
    return rep


def broken_promises(snap: RooftopSnapshot, ops: list[Operation]) -> int:
    """Promises broken by a plan: an RO finishing after its promise, or with work left for tomorrow."""
    fin: dict[str, int] = {}
    carried: set[str] = set()
    for o in ops:
        if o.state == OperationState.CANCELLED:
            continue
        if o.end_min is None:
            carried.add(o.ro_id)
        else:
            fin[o.ro_id] = max(fin.get(o.ro_id, 0), o.end_min)
    n = 0
    for r in snap.repair_orders:
        if r.ro_id in carried:
            n += 1
        elif r.ro_id in fin and fin[r.ro_id] > r.promise_min:
            n += 1
    return n
