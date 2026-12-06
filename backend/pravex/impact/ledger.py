"""Single-ledger economics with strict USD vs INR currency isolation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from pravex.domain.models import Operation, RooftopSnapshot
from pravex.planning.objective import ObjectiveTuple, compute_objective


@dataclass(frozen=True)
class LedgerComparison:
    currency: Literal["USD"]
    evidence_label: Literal["SYNTHETIC_FIXTURE"]
    baseline_objective: ObjectiveTuple
    recovered_objective: ObjectiveTuple
    blocked_bay_min_avoided: int
    weighted_lateness_min_avoided: int
    baseline_net_usd: float
    recovered_net_usd: float
    net_delta_usd: float


def compare_baseline_vs_recovered(
    snapshot: RooftopSnapshot, baseline_ops: list[Operation], recovered_ops: list[Operation], *, expedite_freight_usd: float = 0.0
) -> LedgerComparison:
    base_obj = compute_objective(snapshot, baseline_ops, sourcing_cost_usd=0.0)
    rec_obj = compute_objective(snapshot, recovered_ops, sourcing_cost_usd=expedite_freight_usd)
    base_gross = sum(r.gross_contribution_usd for r in snapshot.repair_orders)
    base_pen = sum(
        r.lateness_penalty_usd_per_min * max(0, max((o.end_min or 0 for o in baseline_ops if o.ro_id == r.ro_id), default=0) - r.promise_min)
        for r in snapshot.repair_orders
    )
    rec_pen = sum(
        r.lateness_penalty_usd_per_min * max(0, max((o.end_min or 0 for o in recovered_ops if o.ro_id == r.ro_id), default=0) - r.promise_min)
        for r in snapshot.repair_orders
    )
    base_net = round(base_gross - base_pen, 2)
    rec_net = round(base_gross - rec_pen - rec_obj.incremental_cost_usd, 2)
    return LedgerComparison(
        "USD",
        "SYNTHETIC_FIXTURE",
        base_obj,
        rec_obj,
        base_obj.blocked_bay_min - rec_obj.blocked_bay_min,
        base_obj.weighted_lateness_min - rec_obj.weighted_lateness_min,
        base_net,
        rec_net,
        round(rec_net - base_net, 2),
    )


@dataclass(frozen=True)
class IndiaRooftopPlanningModel:
    currency: Literal["INR"] = "INR"
    evidence_label: Literal["UNVALIDATED_PLANNING_MODEL"] = "UNVALIDATED_PLANNING_MODEL"
    ros_per_year: int = 15_000
    stall_rate: float = 0.05
    recovery_only_annual_lakh_inr: float = 2.96
    all_levers_annual_lakh_inr: float = 6.24

    def eligible_events_per_year(self) -> int:
        return int(round(self.ros_per_year * self.stall_rate))

    def scale_crore_inr(self, rooftops: int) -> dict[str, float]:
        return {
            "rooftops": float(rooftops),
            "recovery_only_crore_inr": round((self.recovery_only_annual_lakh_inr * rooftops) / 100.0, 2),
            "all_levers_crore_inr": round((self.all_levers_annual_lakh_inr * rooftops) / 100.0, 2),
        }
