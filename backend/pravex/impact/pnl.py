"""Auditable Dealership Profit/Loss (P&L) Calculation Engine, Cross-Store Benchmarking & Parts Anomaly Detector.

Uses Decimal arithmetic with explicit ROUND_HALF_UP quantization and strict finite/non-negative
input validation (rejecting NaN, +/-inf, booleans, and negative amounts) to eliminate floating-point
drift and invalid financial statements.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from pravex.domain.models import Operation, OperationState, RooftopSnapshot
from pravex.planning.objective import compute_objective

_CENT = Decimal("0.01")


def _to_non_negative_decimal(value: float | int, name: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"Financial input '{name}' must be a finite numeric value, got {type(value).__name__}.")
    if not math.isfinite(float(value)):
        raise ValueError(f"Financial input '{name}' must be finite (NaN/inf rejected), got {value}.")
    if float(value) < 0.0:
        raise ValueError(f"Financial input '{name}' must be non-negative, got {value}.")
    return Decimal(str(value))


def _to_positive_fx_decimal(value: float | int, name: str) -> Decimal:
    dec = _to_non_negative_decimal(value, name)
    if dec <= Decimal("0"):
        raise ValueError(f"FX rate '{name}' must be strictly positive, got {value}.")
    return dec


def _q2(value: Decimal) -> float:
    return float(value.quantize(_CENT, rounding=ROUND_HALF_UP))


@dataclass(frozen=True)
class EventPnLStatement:
    tenant_id: str
    rooftop_id: str
    currency: Literal["USD", "INR"]
    fx_rate_from_usd: float
    evidence_label: Literal["SYNTHETIC_FIXTURE", "PARTNER_ANONYMIZED_DATA"]
    blocked_bay_min_avoided: int
    weighted_lateness_min_avoided: int
    overtime_min_incurred: int
    recovered_bay_revenue: float
    promise_penalty_avoided: float
    expedite_freight_cost: float
    overtime_labor_cost: float
    handling_friction_cost: float
    net_profit_vs_unmitigated: float
    net_profit_vs_wait_for_stock: float
    is_profitable: bool


@dataclass(frozen=True)
class CrossStoreBenchmark:
    currency: Literal["USD", "INR"]
    store_count: int
    total_net_profit: float
    mean_net_profit_per_store: float
    total_blocked_bay_hours_saved: float
    profitable_store_pct: float
    ranked_rooftops: tuple[tuple[str, str, float], ...]  # (tenant_id, rooftop_id, net_profit)


@dataclass(frozen=True)
class PartsProcurementAnomaly:
    part_id: str
    qty_on_hand: int
    qty_reserved: int
    active_demand: int
    available_after_demand: int
    severity: Literal["MISSING_INVENTORY_RECORD", "CRITICAL_STOCKOUT", "LOW_BUFFER"]
    recommended_reorder_qty: int


def compute_event_pnl(
    snapshot: RooftopSnapshot,
    unmitigated_ops: list[Operation],
    wait_for_stock_ops: list[Operation],
    recovered_ops: list[Operation],
    *,
    currency: Literal["USD", "INR"] = "USD",
    fx_rate_from_usd: float | None = None,
    evidence_label: Literal["SYNTHETIC_FIXTURE", "PARTNER_ANONYMIZED_DATA"] = "SYNTHETIC_FIXTURE",
    contribution_per_bay_hour_usd: float = 120.0,
    expedite_freight_usd: float = 0.0,
    handling_friction_usd: float = 0.0,
) -> EventPnLStatement:
    """
    Compute auditable modelled P&L for one recovery event with zero double-counting.
    Validates all monetary and FX inputs as finite and non-negative, and computes totals
    with exact Decimal arithmetic (ROUND_HALF_UP to 0.01).
    """
    contrib_hr = _to_non_negative_decimal(contribution_per_bay_hour_usd, "contribution_per_bay_hour_usd")
    freight_usd = _to_non_negative_decimal(expedite_freight_usd, "expedite_freight_usd")
    friction_usd = _to_non_negative_decimal(handling_friction_usd, "handling_friction_usd")
    ot_rate_usd = _to_non_negative_decimal(snapshot.calendar.overtime_usd_per_min, "overtime_usd_per_min")

    if currency == "USD":
        fx = Decimal("1.0") if fx_rate_from_usd is None else _to_positive_fx_decimal(fx_rate_from_usd, "fx_rate_from_usd")
        if fx != Decimal("1.0"):
            raise ValueError("fx_rate_from_usd must be 1.0 (or None) when currency='USD'.")
    elif currency == "INR":
        if fx_rate_from_usd is None:
            raise ValueError(
                "Currency safety violation: currency='INR' requires an explicit positive finite fx_rate_from_usd to convert USD-denominated snapshot rates."
            )
        fx = _to_positive_fx_decimal(fx_rate_from_usd, "fx_rate_from_usd")
    else:
        raise ValueError(f"Unsupported currency: {currency}")

    unmit_obj = compute_objective(snapshot, unmitigated_ops, sourcing_cost_usd=0.0)
    wait_obj = compute_objective(snapshot, wait_for_stock_ops, sourcing_cost_usd=0.0)
    rec_obj = compute_objective(snapshot, recovered_ops, sourcing_cost_usd=float(freight_usd))

    blocked_avoided = max(0, unmit_obj.blocked_bay_min - rec_obj.blocked_bay_min)
    lateness_avoided = max(0, unmit_obj.weighted_lateness_min - rec_obj.weighted_lateness_min)

    overtime_min = 0
    for op in recovered_ops:
        if op.start_min is not None and op.end_min is not None and op.end_min > snapshot.calendar.close_min:
            overtime_min += op.end_min - max(snapshot.calendar.close_min, op.start_min)
    overtime_cost_usd = Decimal(overtime_min) * ot_rate_usd

    def _lateness_penalty_usd(ops_list: list[Operation]) -> Decimal:
        comp: dict[str, int] = {}
        for o in ops_list:
            if o.end_min is not None:
                comp[o.ro_id] = max(comp.get(o.ro_id, 0), o.end_min)
        total = Decimal("0")
        for r in snapshot.repair_orders:
            rate = _to_non_negative_decimal(r.lateness_penalty_usd_per_min, f"lateness_penalty:{r.ro_id}")
            late = max(0, comp.get(r.ro_id, 0) - r.promise_min)
            total += rate * Decimal(late)
        return total

    pen_unmit_usd = _lateness_penalty_usd(unmitigated_ops)
    pen_wait_usd = _lateness_penalty_usd(wait_for_stock_ops)
    pen_rec_usd = _lateness_penalty_usd(recovered_ops)

    recovered_bay_rev_usd = (Decimal(blocked_avoided) / Decimal("60")) * contrib_hr
    penalty_avoided_unmit_usd = max(Decimal("0"), pen_unmit_usd - pen_rec_usd)
    total_direct_cost_usd = freight_usd + overtime_cost_usd + friction_usd
    net_vs_unmit_usd = recovered_bay_rev_usd + penalty_avoided_unmit_usd - total_direct_cost_usd

    wait_blocked_avoided = max(0, wait_obj.blocked_bay_min - rec_obj.blocked_bay_min)
    wait_bay_rev_usd = (Decimal(wait_blocked_avoided) / Decimal("60")) * contrib_hr
    penalty_avoided_wait_usd = max(Decimal("0"), pen_wait_usd - pen_rec_usd)
    net_vs_wait_usd = wait_bay_rev_usd + penalty_avoided_wait_usd - total_direct_cost_usd

    return EventPnLStatement(
        tenant_id=snapshot.tenant_id,
        rooftop_id=snapshot.rooftop_id,
        currency=currency,
        fx_rate_from_usd=float(fx),
        evidence_label=evidence_label,
        blocked_bay_min_avoided=blocked_avoided,
        weighted_lateness_min_avoided=lateness_avoided,
        overtime_min_incurred=overtime_min,
        recovered_bay_revenue=_q2(recovered_bay_rev_usd * fx),
        promise_penalty_avoided=_q2(penalty_avoided_unmit_usd * fx),
        expedite_freight_cost=_q2(freight_usd * fx),
        overtime_labor_cost=_q2(overtime_cost_usd * fx),
        handling_friction_cost=_q2(friction_usd * fx),
        net_profit_vs_unmitigated=_q2(net_vs_unmit_usd * fx),
        net_profit_vs_wait_for_stock=_q2(net_vs_wait_usd * fx),
        is_profitable=net_vs_unmit_usd > Decimal("0") and net_vs_wait_usd >= Decimal("0"),
    )


def benchmark_cross_store(statements: list[EventPnLStatement]) -> CrossStoreBenchmark:
    """Aggregate P&L across stores keyed strictly by (tenant_id, rooftop_id) with single-currency enforcement."""
    if not statements:
        return CrossStoreBenchmark("USD", 0, 0.0, 0.0, 0.0, 0.0, ())
    currencies = {s.currency for s in statements}
    if len(currencies) > 1:
        raise ValueError(f"Currency isolation violation: cannot aggregate mixed currencies {currencies}")
    currency = statements[0].currency

    by_store: dict[tuple[str, str], Decimal] = defaultdict(lambda: Decimal("0"))
    total_blocked_min = 0
    for s in statements:
        by_store[(s.tenant_id, s.rooftop_id)] += Decimal(str(s.net_profit_vs_unmitigated))
        total_blocked_min += s.blocked_bay_min_avoided

    ranked = tuple(
        sorted(
            ((tid, rid, _q2(val)) for (tid, rid), val in by_store.items()),
            key=lambda x: (-x[2], x[0], x[1]),
        )
    )
    total_net = sum(by_store.values(), Decimal("0"))
    profitable_stores = sum(1 for _, _, v in ranked if v > 0.0)
    return CrossStoreBenchmark(
        currency=currency,
        store_count=len(ranked),
        total_net_profit=_q2(total_net),
        mean_net_profit_per_store=_q2(total_net / Decimal(len(ranked))),
        total_blocked_bay_hours_saved=round(total_blocked_min / 60.0, 2),
        profitable_store_pct=round(100.0 * profitable_stores / len(ranked), 1),
        ranked_rooftops=ranked,
    )


def detect_parts_anomalies(snapshot: RooftopSnapshot, *, min_safety_buffer: int = 2) -> list[PartsProcurementAnomaly]:
    """Identify parts procurement anomalies, including demanded parts completely absent from inventory."""
    demand: dict[str, int] = defaultdict(int)
    for op in snapshot.operations:
        if op.state not in (OperationState.COMPLETED, OperationState.CANCELLED):
            for req in op.required_parts:
                demand[req.part_id] += req.qty

    inv_by_id = {p.part_id: p for p in snapshot.parts}
    all_part_ids = sorted(set(inv_by_id.keys()) | set(demand.keys()))
    severity_rank = {"MISSING_INVENTORY_RECORD": 0, "CRITICAL_STOCKOUT": 1, "LOW_BUFFER": 2}

    anomalies: list[PartsProcurementAnomaly] = []
    for pid in all_part_ids:
        active_d = demand.get(pid, 0)
        part = inv_by_id.get(pid)
        if part is None:
            anomalies.append(
                PartsProcurementAnomaly(
                    part_id=pid,
                    qty_on_hand=0,
                    qty_reserved=0,
                    active_demand=active_d,
                    available_after_demand=-active_d,
                    severity="MISSING_INVENTORY_RECORD",
                    recommended_reorder_qty=active_d + min_safety_buffer,
                )
            )
            continue
        avail_after = (part.qty_on_hand - part.qty_reserved) - active_d
        if avail_after <= 0:
            anomalies.append(
                PartsProcurementAnomaly(
                    part_id=pid,
                    qty_on_hand=part.qty_on_hand,
                    qty_reserved=part.qty_reserved,
                    active_demand=active_d,
                    available_after_demand=avail_after,
                    severity="CRITICAL_STOCKOUT",
                    recommended_reorder_qty=max(min_safety_buffer, abs(avail_after) + min_safety_buffer),
                )
            )
        elif avail_after < min_safety_buffer:
            anomalies.append(
                PartsProcurementAnomaly(
                    part_id=pid,
                    qty_on_hand=part.qty_on_hand,
                    qty_reserved=part.qty_reserved,
                    active_demand=active_d,
                    available_after_demand=avail_after,
                    severity="LOW_BUFFER",
                    recommended_reorder_qty=min_safety_buffer - avail_after,
                )
            )

    anomalies.sort(key=lambda a: (severity_rank[a.severity], a.part_id))
    return anomalies
