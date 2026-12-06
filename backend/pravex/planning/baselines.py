"""What a dealership does today, priced with the same economic function as PRAVEX.

Every baseline gets the same supplier offers and the same carry-over rule, so comparisons are fair.
"""

from __future__ import annotations

from pravex.domain.models import RooftopSnapshot
from pravex.planning.economics import CostBreakdown, EconomicWeights, economic_cost, is_better
from pravex.planning.heuristic import plan_heuristic
from pravex.planning.hybrid import RULES, PlanCandidate, SourcingOption, _evaluate, _sourcing_combos, advisor_sourcing, combo_key, decision_parts


def _edd(
    snap: RooftopSnapshot,
    sourcing: dict[str, SourcingOption],
    w: EconomicWeights,
    name: str,
    cache: dict | None = None,  # type: ignore[type-arg]
    strategy: str = "edd",
) -> PlanCandidate:
    hit = (cache or {}).get((strategy, combo_key(sourcing)))
    if hit is not None:  # the planner already dispatched exactly this: reuse it
        return PlanCandidate(name, hit.ops, dict(sourcing), hit.cost)
    eta = {p: o.eta_p90_min for p, o in sourcing.items() if o.offer_id}
    _, ops = plan_heuristic(snap, strategy=strategy, part_eta_override=eta, allow_spill=True)
    cost: CostBreakdown = economic_cost(snap, ops, freight_usd=sum(o.freight_usd for o in sourcing.values()), weights=w)
    return PlanCandidate(name, ops, dict(sourcing), cost)


def baseline_plans(
    snap: RooftopSnapshot,
    weights: EconomicWeights | None = None,
    *,
    include_best_rule: bool = True,
    cache: dict | None = None,  # type: ignore[type-arg]
) -> dict[str, PlanCandidate]:
    """B0-B2 are three EDD runs (milliseconds). B3 enumerates every rule x sourcing choice and is
    benchmark evidence only, so the live recovery path skips it."""
    w = weights or EconomicWeights()
    opts = decision_parts(snap)
    wait = {p: o[0] for p, o in opts.items()}
    fast = {p: min(o[1:], key=lambda x: (x.eta_p90_min, x.freight_usd)) for p, o in opts.items()}
    b0 = _edd(snap, wait, w, "B0_wait", cache)
    b1 = _edd(snap, fast, w, "B1_always_expedite", cache)
    b2 = _edd(snap, advisor_sourcing(snap, opts, w), w, "B2_advisor_rule", cache)
    out = {"B0_wait": b0, "B1_always_expedite": b1, "B2_advisor_rule": b2}
    if not include_best_rule:
        return out
    # literature baseline: Apparent Tardiness Cost dispatching (Vepsalainen & Morton, 1987), the
    # standard weighted-tardiness rule, with the advisor's sourcing, so PRAVEX is not only compared with rules we wrote
    out["B4_ATC_literature"] = _edd(snap, advisor_sourcing(snap, opts, w), w, "B4_ATC_literature", cache, strategy="atc")
    b3: PlanCandidate | None = None
    for combo in _sourcing_combos(opts):
        for rule in RULES:
            c = _evaluate(snap, w, combo, strategy=rule, method=f"B3_{rule}")
            if c is not None and (b3 is None or is_better(c.cost, b3.cost, w)):
                b3 = c
    if b3 is not None:
        out["B3_best_rule"] = b3
    return out
