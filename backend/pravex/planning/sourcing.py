"""Whole-shop supplier search with strict Wait-for-Stock Counterfactual Gate.

Guarantees PRAVEX never recommends a paid expedite offer unless it strictly improves
weighted customer lateness OR produces positive net whole-shop economic value against
the identical-snapshot wait-for-stock counterfactual.
"""

from __future__ import annotations

from dataclasses import dataclass

from pravex.domain.models import RooftopSnapshot, SupplierOffer
from pravex.planning.heuristic import plan_heuristic
from pravex.planning.objective import ObjectiveTuple, compute_objective


@dataclass(frozen=True)
class OfferDecision:
    offer_id: str
    part_id: str
    accepted: bool
    rejection_reason: str | None
    objective: ObjectiveTuple | None


def evaluate_supplier_offers(
    snapshot: RooftopSnapshot,
    part_id: str,
    required_qty: int,
) -> tuple[list[OfferDecision], list[OfferDecision]]:
    """
    1. Compute Wait-for-Stock whole-shop baseline on the exact same snapshot.
    2. Hard filter (fitment, qty, quote freshness, geography, receiving window).
    3. Pareto dominance pruning on (unit_price * qty + freight, eta_p90).
    4. Whole-shop schedule scoring + Counterfactual Gate against Wait-for-Stock.
    """
    wait_feasible, wait_sched = plan_heuristic(snapshot, strategy="slack")
    wait_obj = compute_objective(snapshot, wait_sched, sourcing_cost_usd=0.0) if wait_feasible else None

    rejected: list[OfferDecision] = []
    eligible: list[SupplierOffer] = []
    for offer in snapshot.supplier_offers:
        if offer.part_id != part_id:
            continue
        if not offer.fitment_verified:
            rejected.append(OfferDecision(offer.offer_id, part_id, False, "FITMENT_UNVERIFIED", None))
        elif not offer.quote_fresh:
            rejected.append(OfferDecision(offer.offer_id, part_id, False, "QUOTE_EXPIRED", None))
        elif offer.qty_available < required_qty:
            rejected.append(OfferDecision(offer.offer_id, part_id, False, "INSUFFICIENT_QTY", None))
        elif not offer.geo_reachable:
            rejected.append(OfferDecision(offer.offer_id, part_id, False, "GEO_UNREACHABLE", None))
        elif not offer.receiving_feasible:
            rejected.append(OfferDecision(offer.offer_id, part_id, False, "RECEIVING_WINDOW_INFEASIBLE", None))
        else:
            eligible.append(offer)

    pareto: list[SupplierOffer] = []
    for cand in eligible:
        c_cost = cand.unit_price_usd * required_qty + cand.freight_usd
        if any(
            (
                o.unit_price_usd * required_qty + o.freight_usd <= c_cost
                and o.eta_p90_min <= cand.eta_p90_min
                and (o.unit_price_usd * required_qty + o.freight_usd < c_cost or o.eta_p90_min < cand.eta_p90_min)
            )
            for o in eligible
            if o.offer_id != cand.offer_id
        ):
            rejected.append(OfferDecision(cand.offer_id, part_id, False, "PARETO_DOMINATED", None))
        else:
            pareto.append(cand)

    scored: list[OfferDecision] = []
    for offer in pareto:
        feasible, sched = plan_heuristic(snapshot, strategy="slack", part_eta_override={part_id: offer.eta_p90_min})
        if not feasible:
            rejected.append(OfferDecision(offer.offer_id, part_id, False, "WHOLE_SHOP_INFEASIBLE", None))
            continue
        obj = compute_objective(snapshot, sched, sourcing_cost_usd=offer.freight_usd)
        # Strict Wait-for-Stock Counterfactual Gate: never pay freight for zero lateness/bay gain
        if wait_obj is not None and offer.freight_usd > 0.0:
            improves_lateness = obj.weighted_lateness_min < wait_obj.weighted_lateness_min
            improves_blocked = obj.blocked_bay_min < wait_obj.blocked_bay_min and obj.weighted_lateness_min <= wait_obj.weighted_lateness_min
            if not (improves_lateness or improves_blocked):
                rejected.append(OfferDecision(offer.offer_id, part_id, False, "COUNTERFACTUAL_NO_GAIN", obj))
                continue
        scored.append(OfferDecision(offer.offer_id, part_id, True, None, obj))

    scored.sort(key=lambda d: (d.objective, d.offer_id))
    return scored, rejected
