"""Economic objective (USD) shared by every planner, baseline, benchmark and the value ledger.

One function prices a schedule, so the optimiser, the baselines and the business case can never
disagree about what "better" means. All weights are explicit tenant configuration.

Plans are ranked promise-first (deck section 3.5): the plan that breaks the fewest customer promises
wins; among plans that break equally few, the cheapest wins. A cost saving can therefore never buy a
broken promise. ``promise_first=False`` restores the pure-dollar ranking for comparison only.

Cost of a recovered day =
    customer lateness   sum over ROs of rate x min(late, cap)  (+ an overnight cost if carried over)
  + lost bay capacity   labour minutes pushed to tomorrow x gross per bay-minute
  + expedite freight    for every supplier offer selected
  + overtime            minutes past normal close x overtime rate
  + schedule churn      minutes moved vs the previous plan x a small stability price
  + fairness            the worst-served customer's lateness (uncapped) x a small price
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

from pravex.domain.models import Operation, OperationState, RooftopSnapshot


@dataclass(frozen=True)
class EconomicWeights:
    gross_per_bay_hour_usd: float = 110.0
    lateness_cap_min: int = 120
    overnight_cost_usd: float = 90.0
    churn_usd_per_min: float = 0.02
    reassign_usd: float = 0.5
    promise_first: bool = True
    # CP-SAT weight per broken promise: larger than any day's total cost, so the model is lexicographic.
    broken_promise_usd: float = 50000.0
    # fairness: lateness is capped per RO, so without this the optimiser is indifferent between one
    # customer 2 h late and 4 h late. A price on the worst-served customer's (uncapped) lateness fixes that.
    fairness_usd_per_min: float = 0.5

    @property
    def gross_per_bay_min_usd(self) -> float:
        return self.gross_per_bay_hour_usd / 60.0


@dataclass(frozen=True)
class CostBreakdown:
    lateness_usd: float
    spill_usd: float
    freight_usd: float
    overtime_usd: float
    churn_usd: float
    late_ro_count: int
    carried_ro_count: int
    spilled_labour_min: int
    late_min_total: int
    worst_late_min: int = 0
    fairness_usd: float = 0.0

    @property
    def total_usd(self) -> float:
        return round(self.lateness_usd + self.spill_usd + self.freight_usd + self.overtime_usd + self.churn_usd + self.fairness_usd, 2)

    @property
    def cash_usd(self) -> float:
        """Cash-relevant part (capacity, freight, overtime) separated from customer-experience cost."""
        return round(self.spill_usd + self.freight_usd + self.overtime_usd, 2)

    def as_dict(self) -> dict[str, float | int]:
        d: dict[str, float | int] = dict(asdict(self))
        d["total_usd"] = self.total_usd
        d["cash_usd"] = self.cash_usd
        return d


def _cents(x: float) -> int:
    return int(round(x * 100))


def economic_cost(
    snapshot: RooftopSnapshot,
    ops: list[Operation],
    *,
    freight_usd: float = 0.0,
    weights: EconomicWeights | None = None,
) -> CostBreakdown:
    w = weights or EconomicWeights()
    cal = snapshot.calendar
    orig = {o.op_id: o for o in snapshot.operations}
    by_ro: dict[str, list[Operation]] = {}
    for op in ops:
        by_ro.setdefault(op.ro_id, []).append(op)

    lateness = 0.0
    late_count = carried = 0
    late_total = 0
    worst = 0
    spilled_min = 0
    for ro in snapshot.repair_orders:
        ro_ops = [o for o in by_ro.get(ro.ro_id, []) if o.state != OperationState.CANCELLED]
        if not ro_ops:
            continue
        unscheduled = [o for o in ro_ops if o.start_min is None or o.end_min is None]
        if unscheduled:
            carried += 1
            spilled_min += sum(o.duration_min for o in unscheduled)
            lateness += w.overnight_cost_usd + ro.lateness_penalty_usd_per_min * w.lateness_cap_min
            late_count += 1
            continue
        comp = max(o.end_min for o in ro_ops if o.end_min is not None)
        late = max(0, comp - ro.promise_min)
        worst = max(worst, late)
        if late > 0:
            late_count += 1
            late_total += late
            lateness += ro.lateness_penalty_usd_per_min * min(late, w.lateness_cap_min)

    overtime_min = 0
    churn = 0.0
    for op in ops:
        if op.start_min is None or op.end_min is None:
            continue
        if op.end_min > cal.close_min:
            overtime_min += op.end_min - max(cal.close_min, op.start_min)
        prev = orig.get(op.op_id)
        if prev is not None and prev.state == OperationState.PENDING and prev.start_min is not None:
            churn += abs(op.start_min - prev.start_min) * w.churn_usd_per_min
            if prev.tech_id is not None and op.tech_id != prev.tech_id:
                churn += w.reassign_usd

    return CostBreakdown(
        lateness_usd=round(lateness, 2),
        spill_usd=round(spilled_min * w.gross_per_bay_min_usd, 2),
        freight_usd=round(freight_usd, 2),
        overtime_usd=round(overtime_min * cal.overtime_usd_per_min, 2),
        churn_usd=round(churn, 2),
        late_ro_count=late_count,
        carried_ro_count=carried,
        spilled_labour_min=spilled_min,
        late_min_total=late_total,
        worst_late_min=worst,
        fairness_usd=round(worst * w.fairness_usd_per_min, 2),
    )


def plan_rank(cost: CostBreakdown, weights: EconomicWeights | None = None) -> tuple[int, float]:
    """Sort key: (broken promises, dollars). Lower is better."""
    w = weights or EconomicWeights()
    return (cost.late_ro_count if w.promise_first else 0, cost.total_usd)


def is_better(a: CostBreakdown, b: CostBreakdown, weights: EconomicWeights | None = None, eps: float = 0.005) -> bool:
    """True when plan ``a`` beats plan ``b`` under the promise-first ranking."""
    ka, kb = plan_rank(a, weights), plan_rank(b, weights)
    if ka[0] != kb[0]:
        return ka[0] < kb[0]
    return ka[1] < kb[1] - eps
