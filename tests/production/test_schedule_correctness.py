"""Is the schedule right? Feasibility, optimality and the verifier's ability to catch a wrong plan.

1. Feasibility: every plan PRAVEX and every baseline produces passes an independent checker (oracle.py),
   across small, metro and high-volume days.
2. Optimality: on small days, PRAVEX's interactive plan is compared with a proven-optimal CP-SAT solve.
3. Cross-check of the exact model: on micro days, CP-SAT's optimum is compared with brute force over every
   dispatch order and supplier choice; CP-SAT must never be worse, and its plan must pass the oracle.
4. Mutation testing: ten kinds of deliberate mistakes are injected into valid plans; the independent
   verifier and the oracle must both reject every one.
5. Metamorphic: more capacity or later promises never make the proven optimum break more promises.
"""

from __future__ import annotations

import itertools

import pytest
from tests.production.oracle import broken_promises, check_plan

from pravex.agents.reference_agents import build_recovery_proposal
from pravex.domain.models import OperationState, Technician
from pravex.planning.baselines import baseline_plans
from pravex.planning.economics import EconomicWeights, plan_rank
from pravex.planning.hybrid import _evaluate, _sourcing_combos, decision_parts, plan_hybrid, solve_joint_cpsat
from pravex.sim.generator import generate_scenario
from pravex.verify.constraints import IndependentVerifier

W = EconomicWeights()
DAYS = [("small", s) for s in range(3000, 3008)] + [("metro", s) for s in range(3000, 3004)] + [("high_volume", s) for s in range(3000, 3002)]


def _override(cand) -> dict[str, int]:  # type: ignore[no-untyped-def]
    return {p: o.eta_p90_min for p, o in cand.sourcing.items() if o.offer_id is not None}


@pytest.mark.parametrize("arch,seed", DAYS)
def test_every_plan_is_feasible_for_an_independent_checker(arch: str, seed: int) -> None:
    snap = generate_scenario(seed, arch).snapshot
    res = plan_hybrid(snap, weights=W, budget_s=1.0)
    rep = check_plan(snap, res.best.ops, _override(res.best))
    assert rep.ok, rep.errors[:5]
    assert broken_promises(snap, res.best.ops) == res.best.cost.late_ro_count, "the planner counts broken promises the way the oracle does"
    for name, b in baseline_plans(snap, W).items():
        r = check_plan(snap, b.ops, _override(b))
        assert r.ok, (name, r.errors[:3])
    prop = build_recovery_proposal(snap, res.best.ops, res.best.sourcing, proposer_id="t", idempotency_key=f"c-{arch}-{seed}")
    if prop is not None:
        assert IndependentVerifier().verify(prop, snap).ok


def _proven(snap, seconds: float = 20.0):  # type: ignore[no-untyped-def]
    cand, lb, status = solve_joint_cpsat(snap, W, decision_parts(snap), hint=None, time_limit_s=seconds, seed=11, num_workers=2)
    return cand, status


def test_interactive_plan_matches_the_proven_optimum_on_small_days() -> None:
    exact = 0
    total = 0
    for seed in range(3100, 3110):
        snap = generate_scenario(seed, "small").snapshot
        ref, status = _proven(snap)
        if ref is None or status != "OPTIMAL":
            continue
        total += 1
        mine = plan_hybrid(snap, weights=W).best
        assert mine.cost.late_ro_count >= ref.cost.late_ro_count, "nothing can beat a proven optimum"
        if mine.cost.late_ro_count == ref.cost.late_ro_count and mine.total_usd <= ref.total_usd * 1.01 + 0.5:
            exact += 1
    assert total >= 8, "the exact model must prove optimality on small days"
    assert exact / total >= 0.9, f"interactive plan matched the proven optimum on {exact}/{total} small days"


def _brute_force(snap):  # type: ignore[no-untyped-def]
    pend = [o.op_id for o in snap.operations if o.state == OperationState.PENDING]
    best = None
    for combo in _sourcing_combos(decision_parts(snap)):
        for order in itertools.permutations(pend):
            c = _evaluate(snap, W, combo, order=list(order), method="brute")
            if c is not None and (best is None or plan_rank(c.cost, W) < plan_rank(best.cost, W)):
                best = c
    return best


@pytest.mark.parametrize("seed", list(range(3200, 3212)))
def test_exact_model_is_never_beaten_by_brute_force(seed: int) -> None:
    snap = generate_scenario(seed, "mini").snapshot
    if sum(o.state == OperationState.PENDING for o in snap.operations) > 6:
        pytest.skip("too many jobs for exhaustive search")
    brute = _brute_force(snap)
    exact, status = _proven(snap, 10.0)
    assert exact is not None and status == "OPTIMAL"
    assert check_plan(snap, exact.ops, _override(exact)).ok
    kb, ke = plan_rank(brute.cost, W), plan_rank(exact.cost, W)
    assert ke[0] <= kb[0] and (ke[0] < kb[0] or ke[1] <= kb[1] + 0.01), f"CP-SAT {ke} worse than brute force {kb}"
    mine = plan_hybrid(snap, weights=W, budget_s=1.0).best
    assert plan_rank(mine.cost, W)[0] == ke[0], "PRAVEX breaks as few promises as the proven optimum"


# ------------------------------------------------------------------ mutation testing
def _mutations(snap, ops):  # type: ignore[no-untyped-def]
    """Yield (name, mutated_ops) for ten classes of scheduling mistake applied to a valid plan."""
    techs = {t.tech_id: t for t in snap.technicians}
    bays = {b.bay_id: b for b in snap.bays}
    sched = [o for o in ops if o.state == OperationState.PENDING and o.start_min is not None]
    if len(sched) < 2:
        return
    a, b = sched[0], sched[1]

    def put(op, **kw):  # type: ignore[no-untyped-def]
        return [x.model_copy(update=kw) if x.op_id == op.op_id else x for x in ops]

    yield "technician double-booked", put(b, tech_id=a.tech_id, start_min=a.start_min, end_min=a.start_min + b.duration_min)
    yield "bay double-booked", put(b, bay_id=a.bay_id, start_min=a.start_min, end_min=a.start_min + b.duration_min)
    yield "duration shortened", put(a, end_min=a.start_min + max(1, a.duration_min // 2))
    unskilled = next((t for t in techs.values() if a.required_skill not in t.skills), None)
    if unskilled:
        yield "technician without the skill", put(a, tech_id=unskilled.tech_id)
    incapable = next((x for x in bays.values() if a.required_bay_capability not in x.capabilities and x.online), None)
    if incapable:
        yield "bay without the capability", put(a, bay_id=incapable.bay_id)
    t = techs[a.tech_id]
    yield "after the technician's shift", put(a, start_min=t.available_to, end_min=t.available_to + a.duration_min)
    yield "starts in the past", put(a, start_min=snap.now_min - 30, end_min=snap.now_min - 30 + a.duration_min)
    close = snap.calendar.overtime_close_min if snap.calendar.overtime_approved else snap.calendar.close_min
    yield "runs past closing", put(a, start_min=close - 5, end_min=close - 5 + a.duration_min)
    with_part = next((o for o in sched if o.required_parts), None)
    if with_part:
        r = with_part.required_parts[0]
        ready = r.eta_p90_min or next(p.ready_at_min for p in snap.parts if p.part_id == r.part_id)
        if ready > snap.now_min + 5:
            yield "before the part arrives", put(with_part, start_min=ready - 5, end_min=ready - 5 + with_part.duration_min)
    child = next((o for o in sched if o.depends_on), None)
    if child:
        parent = next(x for x in ops if x.op_id == child.depends_on[0])
        if parent.start_min is not None:
            yield "before its predecessor", put(child, start_min=parent.start_min, end_min=parent.start_min + child.duration_min)
    offline = next((x for x in bays.values() if not x.online), None)
    if offline:
        yield "in an offline bay", put(a, bay_id=offline.bay_id)


def test_verifier_and_oracle_catch_every_injected_mistake() -> None:
    caught_v = caught_o = total = 0
    kinds: set[str] = set()
    missed: list[str] = []
    for arch, seed in [("small", 3300), ("small", 3301), ("metro", 3300), ("metro", 3301), ("high_volume", 3300)]:
        snap = generate_scenario(seed, arch).snapshot
        best = plan_hybrid(snap, weights=W, budget_s=0.6).best
        for name, bad in _mutations(snap, best.ops):
            prop = build_recovery_proposal(snap, bad, best.sourcing, proposer_id="mut", idempotency_key=f"m-{seed}-{name}")
            if prop is None:
                continue
            total += 1
            kinds.add(name)
            v_ok = IndependentVerifier().verify(prop, snap).ok
            o_ok = check_plan(snap, bad, _override(best)).ok
            caught_v += not v_ok
            caught_o += not o_ok
            if v_ok:
                missed.append(f"{arch}/{seed}: {name}")
    assert total >= 40 and len(kinds) >= 9
    assert caught_o == total, "the oracle itself must reject every mutation"
    assert caught_v == total, f"verifier missed: {missed}"


# ------------------------------------------------------------------ metamorphic
@pytest.mark.parametrize("seed", [3400, 3401, 3402, 3403])
def test_more_capacity_or_later_promises_never_break_more(seed: int) -> None:
    snap = generate_scenario(seed, "small").snapshot
    base, st = _proven(snap, 15.0)
    if st != "OPTIMAL":
        pytest.skip("not proven")
    extra = snap.technicians[0].model_copy(update={"tech_id": "T-EXTRA", "name": "Extra"})
    assert isinstance(extra, Technician)
    more = snap.model_copy(update={"technicians": (*snap.technicians, extra)})
    later = snap.model_copy(update={"repair_orders": tuple(r.model_copy(update={"promise_min": r.promise_min + 60}) for r in snap.repair_orders)})
    for variant in (more, later):
        v, s2 = _proven(variant, 15.0)
        if s2 == "OPTIMAL":
            assert v.cost.late_ro_count <= base.cost.late_ro_count


# ------------------------------------------------------------------ regression found by the 200,000-job fleet run
@pytest.mark.parametrize("seed", [5069, 5218])
def test_decomposed_search_never_double_books_a_resource_it_cannot_see(seed: int) -> None:
    """Found in a fleet run: 8 of 400 large rooftops came back with a technician double-booked. A decomposed LNS
    sub-model dropped the jobs of technicians outside its pool, then let a freed job fall back to one of them
    when no pooled technician was available long enough. Sub-models are now scoped to fully-seen resources."""
    snap = generate_scenario(seed, "scale_500").snapshot
    res = plan_hybrid(snap, weights=W)
    assert check_plan(snap, res.best.ops, _override(res.best)).ok
