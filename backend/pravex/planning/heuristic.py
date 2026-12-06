"""O(N log N) deterministic list-scheduling heuristics (FIFO, EDD, Slack-Priority).

Uses sorted disjoint free-interval lists per bay and technician with bisect_left
two-pointer intersection and branch-and-bound early exit by earliest available time.
Avoids O(N^2 * B * T) busy-list re-sorting.
"""

from __future__ import annotations

from bisect import bisect_left
from collections import defaultdict

from pravex.domain.models import (
    Bay,
    Operation,
    OperationState,
    RooftopSnapshot,
    Technician,
    VehiclePhysicalState,
)


def _subtract_interval(free: list[tuple[int, int]], start: int, end: int) -> None:
    """Remove [start, end) from a sorted disjoint list of free intervals in O(log k)."""
    if end <= start or not free:
        return
    # Find first interval with interval_end > start
    idx = bisect_left(free, (start, start))
    if idx > 0 and free[idx - 1][1] > start:
        idx -= 1
    out_start = idx
    replacement: list[tuple[int, int]] = []
    i = idx
    n = len(free)
    while i < n and free[i][0] < end:
        fs, fe = free[i]
        if fs < start:
            replacement.append((fs, start))
        if fe > end:
            replacement.append((end, fe))
        i += 1
    free[out_start:i] = replacement


def _earliest_common_slot(
    free_a: list[tuple[int, int]],
    free_b: list[tuple[int, int]],
    earliest: int,
    duration: int,
    close_limit: int,
) -> int | None:
    """Two-pointer intersection of two sorted disjoint free-interval lists starting at `earliest`."""
    if not free_a or not free_b or earliest + duration > close_limit:
        return None

    # Binary search to skip intervals ending before earliest + duration
    i = bisect_left(free_a, (earliest, earliest))
    if i > 0 and free_a[i - 1][1] > earliest:
        i -= 1
    j = bisect_left(free_b, (earliest, earliest))
    if j > 0 and free_b[j - 1][1] > earliest:
        j -= 1

    na, nb = len(free_a), len(free_b)
    while i < na and j < nb:
        as_, ae = free_a[i]
        bs, be = free_b[j]
        if as_ >= close_limit or bs >= close_limit:
            return None
        s = earliest
        if as_ > s:
            s = as_
        if bs > s:
            s = bs
        e = ae if ae < be else be
        if e > close_limit:
            e = close_limit
        if e - s >= duration:
            return s
        if ae < be:
            i += 1
        else:
            j += 1
    return None


def _earliest_fit(free: list[tuple[int, int]], earliest: int, duration: int, close_limit: int) -> int:
    """Earliest start >= earliest of a gap that fits `duration` in one free list (a lower bound for any pair)."""
    i = bisect_left(free, (earliest, earliest))
    if i > 0 and free[i - 1][1] > earliest:
        i -= 1
    for s0, e0 in free[i:]:
        st = s0 if s0 > earliest else earliest
        if st + duration > close_limit:
            return close_limit + 1
        if e0 - st >= duration:
            return st
    return close_limit + 1


def _next_free_min(free: list[tuple[int, int]], default_close: int) -> int:
    return free[0][0] if free else default_close


def plan_heuristic(
    snapshot: RooftopSnapshot,
    *,
    strategy: str = "slack",
    part_eta_override: dict[str, int] | None = None,
    frozen_op_ids: set[str] | None = None,
    order: list[str] | None = None,
    allow_spill: bool = False,
    atc_k: float = 2.0,
) -> tuple[bool, list[Operation]]:
    """
    Fast deterministic list scheduler. Strategies: 'fifo', 'edd', 'slack', 'atc'
    (Apparent Tardiness Cost) or an explicit ``order`` of op_ids (used by local search).

    ``allow_spill=True`` carries operations that cannot finish today to the next day
    (start_min=None) instead of failing the whole plan; dependents spill with them.
    The return flag is then True whenever every *placed* operation is feasible.
    """
    eta_override = part_eta_override or {}
    frozen = frozen_op_ids or set()
    ros = {r.ro_id: r for r in snapshot.repair_orders}
    parts = {p.part_id: p for p in snapshot.parts}
    cal = snapshot.calendar
    max_close = cal.overtime_close_min if cal.overtime_approved else cal.close_min

    # Initialize disjoint free-interval lists per bay and technician
    bay_free: dict[str, list[tuple[int, int]]] = {b.bay_id: [(cal.open_min, max_close)] for b in snapshot.bays if b.online}
    tech_free: dict[str, list[tuple[int, int]]] = {}
    for t in snapshot.technicians:
        t_start = max(cal.open_min, t.available_from)
        t_end = min(max_close, t.available_to, t.cert_valid_until_min)
        tech_free[t.tech_id] = [(t_start, t_end)] if t_end > t_start else []

    # Pre-index eligible bays by capability and technicians by skill
    bays_by_cap: dict[str, list[Bay]] = defaultdict(list)
    for b in snapshot.bays:
        if b.online:
            for cap in b.capabilities:
                bays_by_cap[cap].append(b)
    bays_by_id: dict[str, Bay] = {b.bay_id: b for b in snapshot.bays if b.online}

    techs_by_skill: dict[str, list[Technician]] = defaultdict(list)
    for t in snapshot.technicians:
        for sk in t.skills:
            techs_by_skill[sk].append(t)

    scheduled: dict[str, Operation] = {}
    pending: list[Operation] = []

    for op in snapshot.operations:
        if op.state in (OperationState.COMPLETED, OperationState.IN_PROGRESS) or op.op_id in frozen:
            scheduled[op.op_id] = op
            if op.bay_id and op.bay_id in bay_free and op.start_min is not None and op.end_min is not None:
                _subtract_interval(bay_free[op.bay_id], op.start_min, op.end_min)
            if op.tech_id and op.tech_id in tech_free and op.start_min is not None and op.end_min is not None:
                _subtract_interval(tech_free[op.tech_id], op.start_min, op.end_min)
        else:
            pending.append(op)

    bay_earliest: dict[str, int] = {bid: _next_free_min(iv, max_close) for bid, iv in bay_free.items()}
    tech_earliest: dict[str, int] = {tid: _next_free_min(iv, max_close) for tid, iv in tech_free.items()}
    # Resources with identical free time are interchangeable: one representative per group is enough.
    # Within a group every pair gives the same slot, and the representative has the smallest id, so the
    # (slot, bay, tech) tie-break picks exactly the plan the full pairwise search would.
    bay_sig: dict[str, tuple[tuple[int, int], ...]] = {bid: tuple(iv) for bid, iv in bay_free.items()}
    tech_sig: dict[str, tuple[tuple[int, int], ...]] = {tid: tuple(iv) for tid, iv in tech_free.items()}

    pending_durs = [o.duration_min for o in pending] or [60]
    avg_dur = sum(pending_durs) / len(pending_durs)

    def atc_index(op: Operation) -> float:
        import math

        ro = ros[op.ro_id]
        weight = ro.priority * max(ro.lateness_penalty_usd_per_min, 0.01)
        slack = max(0.0, ro.promise_min - op.duration_min - snapshot.now_min)
        return (weight / op.duration_min) * math.exp(-slack / (atc_k * avg_dur))

    order_rank = {oid: i for i, oid in enumerate(order)} if order else None

    def sort_key(op: Operation) -> tuple[float, float, float, str]:
        ro = ros[op.ro_id]
        if order_rank is not None:
            return (float(order_rank.get(op.op_id, len(order_rank))), 0.0, 0.0, op.op_id)
        if strategy == "atc":
            immob = 0 if ro.vehicle_state == VehiclePhysicalState.IMMOBILISED else 1
            return (float(immob), -atc_index(op), 0.0, op.op_id)
        if strategy == "fifo":
            return (0, 0, 0, op.op_id)
        if strategy == "edd":
            return (ro.promise_min, -ro.priority, 0, op.op_id)
        immob = 0 if ro.vehicle_state == VehiclePhysicalState.IMMOBILISED else 1
        slack = (ro.promise_min - op.duration_min) - snapshot.now_min
        return (immob, slack, -ro.priority, op.op_id)

    remaining = sorted(pending, key=sort_key)
    deferred: dict[str, Operation] = {}

    def _spill(op: Operation) -> None:
        deferred[op.op_id] = op.model_copy(update={"start_min": None, "end_min": None, "bay_id": None, "tech_id": None})

    progressed = True
    while remaining and progressed:
        progressed = False
        next_remaining: list[Operation] = []
        for op in remaining:
            if allow_spill and any(dep in deferred for dep in op.depends_on):
                _spill(op)
                progressed = True
                continue
            if op.depends_on and any(dep not in scheduled for dep in op.depends_on):
                next_remaining.append(op)
                continue

            ro = ros[op.ro_id]
            dep_ready = snapshot.now_min
            for d in op.depends_on:
                de = scheduled[d].end_min
                if de is not None and de > dep_ready:
                    dep_ready = de

            part_ready = snapshot.now_min
            for req in op.required_parts:
                inv = parts.get(req.part_id)
                p90 = eta_override.get(
                    req.part_id,
                    req.eta_p90_min if req.eta_p90_min is not None else (inv.ready_at_min if inv else max_close + 1),
                )
                if p90 > part_ready:
                    part_ready = p90

            earliest = max(snapshot.now_min, cal.open_min, dep_ready, part_ready)
            if earliest + op.duration_min > max_close:
                if allow_spill:
                    _spill(op)
                    progressed = True
                    continue
                return False, list(scheduled.values())

            # Candidate bays (respecting immobilised vehicle bay lock & lift rating)
            if ro.vehicle_state == VehiclePhysicalState.IMMOBILISED and ro.immobilised_bay_id:
                b_obj = bays_by_id.get(ro.immobilised_bay_id)
                cand_bays = (
                    [b_obj] if b_obj is not None and op.required_bay_capability in b_obj.capabilities and b_obj.max_lift_kg >= op.vehicle_weight_kg else []
                )
            else:
                cand_bays = [b for b in bays_by_cap.get(op.required_bay_capability, ()) if b.max_lift_kg >= op.vehicle_weight_kg]

            cand_techs = [t for t in techs_by_skill.get(op.required_skill, ()) if op.required_cert is None or op.required_cert in t.certifications]
            if not cand_bays or not cand_techs:
                if allow_spill:
                    _spill(op)
                    progressed = True
                    continue
                return False, list(scheduled.values())

            # Interchangeable resources (identical free time) collapse to one representative with the smallest id.
            # Each representative gets an exact single-resource lower bound (its earliest gap that fits the job);
            # pairs are tried in bound order and pruned as soon as the bound cannot beat the best slot found.
            # Same (slot, bay, tech) tie-break as an exhaustive pairwise search, so plans are identical.
            limit = max_close
            seen_b: set[tuple[object, ...]] = set()
            bay_lb: list[tuple[int, tuple[int, int, int, str], Bay]] = []
            for b in sorted(cand_bays, key=lambda x: x.bay_id):
                key_b = (bay_sig[b.bay_id], len(b.capabilities), b.max_lift_kg)
                if key_b in seen_b:
                    continue
                seen_b.add(key_b)
                # best fit: the least versatile bay that can do the job, so versatile bays stay free
                bay_lb.append(
                    (
                        _earliest_fit(bay_free[b.bay_id], earliest, op.duration_min, limit),
                        (len(b.capabilities), b.max_lift_kg, bay_earliest[b.bay_id], b.bay_id),
                        b,
                    )
                )
            seen_t: set[tuple[object, ...]] = set()
            tech_lb: list[tuple[int, tuple[int, int, str], Technician]] = []
            for t in sorted(cand_techs, key=lambda x: x.tech_id):
                key_t = (tech_sig[t.tech_id], len(t.skills) + len(t.certifications))
                if key_t in seen_t:
                    continue
                seen_t.add(key_t)
                tech_lb.append(
                    (
                        _earliest_fit(tech_free[t.tech_id], earliest, op.duration_min, limit),
                        (len(t.skills) + len(t.certifications), tech_earliest[t.tech_id], t.tech_id),
                        t,
                    )
                )
            bay_lb.sort(key=lambda x: (x[0], x[1]))
            tech_lb.sort(key=lambda x: (x[0], x[1]))

            best_start = max_close + 1
            best_bay = ""
            best_tech = ""
            best_key: tuple[object, ...] = ()

            for b_lbv, b_key, bay in bay_lb:
                if b_lbv > max_close or b_lbv > best_start:
                    break
                b_free = bay_free[bay.bay_id]
                for t_lbv, t_key, tech in tech_lb:
                    if t_lbv > max_close or t_lbv > best_start:
                        break
                    lb = b_lbv if b_lbv > t_lbv else t_lbv
                    if lb > best_start or (lb == best_start and (b_key, t_key) >= best_key):
                        continue
                    slot = _earliest_common_slot(b_free, tech_free[tech.tech_id], lb, op.duration_min, min(max_close, best_start + op.duration_min))
                    if slot is not None and (slot < best_start or (slot == best_start and (b_key, t_key) < best_key)):
                        best_start = slot
                        best_bay = bay.bay_id
                        best_tech = tech.tech_id
                        best_key = (b_key, t_key)

            if best_start > max_close:
                if allow_spill:
                    _spill(op)
                    progressed = True
                    continue
                return False, list(scheduled.values())

            end_min = best_start + op.duration_min
            _subtract_interval(bay_free[best_bay], best_start, end_min)
            _subtract_interval(tech_free[best_tech], best_start, end_min)
            bay_earliest[best_bay] = _next_free_min(bay_free[best_bay], max_close)
            tech_earliest[best_tech] = _next_free_min(tech_free[best_tech], max_close)
            bay_sig[best_bay] = tuple(bay_free[best_bay])
            tech_sig[best_tech] = tuple(tech_free[best_tech])

            scheduled[op.op_id] = op.model_copy(update={"start_min": best_start, "end_min": end_min, "bay_id": best_bay, "tech_id": best_tech})
            progressed = True
        remaining = next_remaining

    if remaining:
        if not allow_spill:
            return False, list(scheduled.values())
        for op in remaining:
            _spill(op)
    merged = {**scheduled, **deferred}
    return True, [merged[o.op_id] for o in snapshot.operations]
