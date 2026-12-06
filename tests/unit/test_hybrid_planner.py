"""Hybrid planner: one price for every method, never worse than its parts, verified output at every size."""

from __future__ import annotations

import pytest

from pravex.agents.reference_agents import build_recovery_proposal
from pravex.planning.baselines import baseline_plans
from pravex.planning.economics import EconomicWeights
from pravex.planning.hybrid import RULES, _evaluate, _sourcing_combos, decision_parts, default_budget_s, plan_hybrid, solve_joint_cpsat
from pravex.services.recovery import blast_radius, business_case, value_summary
from pravex.sim.generator import generate_scenario
from pravex.verify.constraints import IndependentVerifier

W = EconomicWeights()


@pytest.mark.parametrize("seed", [1001, 1003, 1005])
def test_cpsat_objective_equals_shared_cost_function(seed: int) -> None:
    snap = generate_scenario(seed, "small").snapshot
    cand, lb, status = solve_joint_cpsat(snap, W, decision_parts(snap), hint=None, time_limit_s=1.0)
    assert cand is not None and status in ("OPTIMAL", "FEASIBLE")
    assert cand.model_objective_usd == pytest.approx(cand.total_usd, abs=0.02)
    assert lb is not None and lb <= cand.total_usd + 0.02


@pytest.mark.parametrize(("seed", "arch", "budget"), [(1001, "small", 1.0), (1004, "metro", 1.5), (1000, "high_volume", 2.0)])
def test_hybrid_never_worse_than_best_rule_and_always_verified(seed: int, arch: str, budget: float) -> None:
    snap = generate_scenario(seed, arch).snapshot
    opts = decision_parts(snap)
    from pravex.planning.economics import plan_rank

    # promise-first ranking (fewest broken promises, then dollars): PRAVEX never ranks below the best rule plan
    best_rule = min(plan_rank(c.cost, W) for combo in _sourcing_combos(opts) for r in RULES if (c := _evaluate(snap, W, combo, strategy=r)) is not None)
    res = plan_hybrid(snap, weights=W, budget_s=budget)
    rank = plan_rank(res.best.cost, W)
    assert rank[0] < best_rule[0] or (rank[0] == best_rule[0] and rank[1] <= best_rule[1] + 0.01)
    prop = build_recovery_proposal(snap, res.best.ops, res.best.sourcing, proposer_id="t", idempotency_key="k")
    assert prop is not None and IndependentVerifier().verify(prop, snap).ok
    assert res.timings_ms["total_ms"] <= budget * 1000 + 400


def test_baselines_and_services() -> None:
    snap = generate_scenario(1002, "metro").snapshot
    b = baseline_plans(snap, W)
    assert set(b) == {"B0_wait", "B1_always_expedite", "B2_advisor_rule", "B3_best_rule", "B4_ATC_literature"}
    # promise-first: the strongest rule plan ranks at least as well as waiting or the advisor rule
    from pravex.planning.economics import plan_rank

    assert plan_rank(b["B3_best_rule"].cost, W) <= min(plan_rank(b["B0_wait"].cost, W), plan_rank(b["B2_advisor_rule"].cost, W))
    br = blast_radius(snap)
    assert br["summary"]["broken_jobs"] >= 1 and br["promises_at_risk"]
    assert default_budget_s(snap) in (1.8, 4.4)
    bc = business_case(rooftops=10, ros_per_year=16000)
    assert bc["scenarios"][1]["value_per_rooftop_usd"] == 88000
    runs = [
        {
            "proposal_id": "p1",
            "payload": {
                "saving_vs_advisor_usd": 10.0,
                "saving_vs_wait_usd": 12.0,
                "baseline_costs": {"B2_advisor_rule": {k: 5.0 for k in ("lateness_usd", "spill_usd", "freight_usd", "overtime_usd", "churn_usd", "cash_usd")}},
                "pravex_cost": {k: 1.0 for k in ("lateness_usd", "spill_usd", "freight_usd", "overtime_usd", "churn_usd", "cash_usd")},
            },
        },
        {"proposal_id": "p2", "payload": {"saving_vs_advisor_usd": 99.0}},
    ]
    v = value_summary(runs, {"p1": "COMMITTED", "p2": "STALE"})
    assert v["committed_runs"] == 1 and v["saving_vs_advisor_usd"] == 10.0 and v["saving_by_component_vs_advisor_usd"]["spill_usd"] == 4.0


def test_generator_is_deterministic() -> None:
    a = generate_scenario(77, "metro").snapshot
    b = generate_scenario(77, "metro").snapshot
    assert a.snapshot_hash() == b.snapshot_hash()


def test_fairness_term_prices_the_worst_served_customer() -> None:
    """Lateness is capped per RO, so the worst-served customer is priced separately (uncapped)."""
    from pravex.planning.economics import EconomicWeights, economic_cost

    snap = generate_scenario(1002, "metro").snapshot
    ops = list(baseline_plans(snap, W, include_best_rule=False)["B2_advisor_rule"].ops)
    c = economic_cost(snap, ops, weights=W)
    assert c.fairness_usd == round(c.worst_late_min * W.fairness_usd_per_min, 2)
    off = economic_cost(snap, ops, weights=EconomicWeights(fairness_usd_per_min=0.0))
    assert round(off.total_usd + c.fairness_usd, 2) == c.total_usd
