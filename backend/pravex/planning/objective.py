"""Canonical lexicographic recovery objectives shared by planner, ledger, and benchmarks."""

from __future__ import annotations

from dataclasses import dataclass

from pravex.domain.models import Operation, OperationState, RooftopSnapshot, VehiclePhysicalState


@dataclass(frozen=True, order=True)
class ObjectiveTuple:
    weighted_lateness_min: int
    blocked_bay_min: int
    incremental_cost_cents: int
    schedule_churn_min: int

    @property
    def incremental_cost_usd(self) -> float:
        return round(self.incremental_cost_cents / 100.0, 2)


def compute_objective(snapshot: RooftopSnapshot, scheduled_ops: list[Operation], *, sourcing_cost_usd: float = 0.0) -> ObjectiveTuple:
    orig_ops = {o.op_id: o for o in snapshot.operations}
    ro_completion: dict[str, int] = {}
    ro_first_start: dict[str, int] = {}
    overtime_min = 0
    churn_min = 0

    for op in scheduled_ops:
        if op.start_min is None or op.end_min is None:
            continue
        ro_completion[op.ro_id] = max(ro_completion.get(op.ro_id, 0), op.end_min)
        ro_first_start[op.ro_id] = min(ro_first_start.get(op.ro_id, op.start_min), op.start_min)
        if op.end_min > snapshot.calendar.close_min:
            overtime_min += op.end_min - max(snapshot.calendar.close_min, op.start_min)
        inc = orig_ops.get(op.op_id)
        if inc and inc.state != OperationState.COMPLETED and inc.start_min is not None:
            churn_min += abs(op.start_min - inc.start_min)

    weighted_lateness = 0
    blocked_bay = 0
    for ro in snapshot.repair_orders:
        comp = ro_completion.get(ro.ro_id)
        if comp is not None and comp > ro.promise_min:
            weighted_lateness += ro.priority * (comp - ro.promise_min)
        if ro.vehicle_state == VehiclePhysicalState.IMMOBILISED:
            first_start = ro_first_start.get(ro.ro_id, snapshot.calendar.close_min)
            blocked_bay += max(0, first_start - snapshot.now_min)

    total_cost_usd = sourcing_cost_usd + overtime_min * snapshot.calendar.overtime_usd_per_min
    return ObjectiveTuple(int(weighted_lateness), int(blocked_bay), int(round(total_cost_usd * 100)), int(churn_min))
