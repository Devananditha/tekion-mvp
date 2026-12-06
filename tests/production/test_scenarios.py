"""Scenario catalogue: the situations a service manager actually meets, each with the behaviour required.

Every scenario checks the same three things, then its own expectation:
  * the plan passes the independent checker (tests/production/oracle.py) and the C1-C7 verifier;
  * it never breaks more promises than today's advisor rule;
  * the scenario-specific rule (below).
"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from tests.production.oracle import check_plan

from pravex.agents.reference_agents import build_recovery_proposal
from pravex.domain.models import Bay, OperatingCalendar, Operation, OperationState, PartInventory, RepairOrder, RooftopSnapshot, SupplierOffer, Technician
from pravex.domain.models import PartRequirement as Req
from pravex.domain.models import VehiclePhysicalState as VS
from pravex.planning.baselines import baseline_plans
from pravex.planning.economics import EconomicWeights
from pravex.planning.hybrid import PlanCandidate, plan_hybrid
from pravex.sim.generator import generate_scenario
from pravex.verify.constraints import IndependentVerifier

W = EconomicWeights()


def _plan(snap: RooftopSnapshot, budget: float | None = 1.0) -> PlanCandidate:
    best = plan_hybrid(snap, weights=W, budget_s=budget).best  # None = the product's own budget
    override = {p: o.eta_p90_min for p, o in best.sourcing.items() if o.offer_id is not None}
    rep = check_plan(snap, best.ops, override)
    assert rep.ok, rep.errors[:5]
    prop = build_recovery_proposal(snap, best.ops, best.sourcing, proposer_id="scn", idempotency_key="scn")
    if prop is not None:
        assert IndependentVerifier().verify(prop, snap).ok
    adv = baseline_plans(snap, W, include_best_rule=False)["B2_advisor_rule"]
    assert best.cost.late_ro_count <= adv.cost.late_ro_count
    return best


def _base(seed: int = 3500, arch: str = "metro") -> RooftopSnapshot:
    return generate_scenario(seed, arch).snapshot


def _pending(snap: RooftopSnapshot) -> list[Operation]:
    return [o for o in snap.operations if o.state == OperationState.PENDING]


def _sched(best: PlanCandidate) -> list[Operation]:
    return [o for o in best.ops if o.state == OperationState.PENDING and o.start_min is not None]


# ------------------------------------------------------------------ disruptions
def s_tech_goes_home_at_ten() -> None:
    snap = _base()
    t = snap.technicians[0]
    snap = snap.model_copy(
        update={"technicians": tuple(x.model_copy(update={"available_to": max(snap.now_min, 600)}) if x.tech_id == t.tech_id else x for x in snap.technicians)}
    )
    for o in _sched(_plan(snap)):
        assert o.tech_id != t.tech_id or o.end_min <= max(snap.now_min, 600)


def s_lift_fails_under_a_car() -> None:
    """The failing lift may hold a started job: that job stays a fact, everything else is re-planned around it."""
    snap = _base()
    b = next((x for x in snap.bays for o in snap.operations if o.state == OperationState.IN_PROGRESS and o.bay_id == x.bay_id), snap.bays[0])
    snap = snap.model_copy(update={"bays": tuple(x.model_copy(update={"online": False}) if x.bay_id == b.bay_id else x for x in snap.bays)})
    assert all(o.bay_id != b.bay_id for o in _sched(_plan(snap)))
    from pravex.services.recovery import blast_radius

    started_here = [o for o in snap.operations if o.state == OperationState.IN_PROGRESS and o.bay_id == b.bay_id]
    assert len(blast_radius(snap)["interrupted_jobs"]) >= len(started_here), "a started job under a failed lift is flagged for a manager"


def s_part_slips_past_closing() -> None:
    snap = _base()
    op = next(o for o in _pending(snap) if o.required_parts)
    pid = op.required_parts[0].part_id
    late = snap.calendar.close_min + 120
    ops = tuple(
        o.model_copy(
            update={
                "required_parts": tuple(r.model_copy(update={"eta_p50_min": late, "eta_p90_min": late}) if r.part_id == pid else r for r in o.required_parts)
            }
        )
        for o in snap.operations
    )
    snap = snap.model_copy(update={"operations": ops, "supplier_offers": tuple(f for f in snap.supplier_offers if f.part_id != pid)})
    best = _plan(snap)
    assert all(o.start_min is None for o in best.ops if any(r.part_id == pid for r in o.required_parts)), "work needing the part waits for tomorrow"


def s_three_disruptions_at_once() -> None:
    snap = _base(3501)
    snap = snap.model_copy(
        update={
            "bays": tuple(x.model_copy(update={"online": i != 1}) for i, x in enumerate(snap.bays)),
            "technicians": tuple(x.model_copy(update={"available_to": snap.now_min + 30}) if i == 2 else x for i, x in enumerate(snap.technicians)),
        }
    )
    _plan(snap, 1.5)


def s_every_heavy_bay_down() -> None:
    snap = _base()
    snap = snap.model_copy(update={"bays": tuple(x.model_copy(update={"online": "heavy" not in x.capabilities}) for x in snap.bays)})
    best = _plan(snap)
    assert all(o.start_min is None for o in best.ops if o.state == OperationState.PENDING and o.required_bay_capability == "heavy")


def s_nobody_has_the_skill() -> None:
    snap = _base()
    snap = snap.model_copy(
        update={"technicians": tuple(t.model_copy(update={"skills": tuple(s for s in t.skills if s != "transmission")}) for t in snap.technicians)}
    )
    best = _plan(snap)
    assert all(o.start_min is None for o in best.ops if o.state == OperationState.PENDING and o.required_skill == "transmission")


def s_certificate_expires_at_two() -> None:
    snap = _base()
    snap = snap.model_copy(update={"technicians": tuple(t.model_copy(update={"cert_valid_until_min": 840}) for t in snap.technicians)})
    for o in _sched(_plan(snap)):
        if o.required_cert:
            assert o.end_min <= 840


def s_overtime_approved() -> None:
    snap = _base(3502)
    cal = snap.calendar.model_copy(update={"overtime_approved": True, "overtime_close_min": snap.calendar.close_min + 90})
    techs = tuple(t.model_copy(update={"available_to": snap.calendar.close_min + 90}) for t in snap.technicians)
    with_ot = snap.model_copy(update={"calendar": cal, "technicians": techs})
    a, b = _plan(snap, None), _plan(with_ot, None)
    assert b.cost.late_ro_count <= a.cost.late_ro_count + 1, "overtime can only help (allowing for search noise)"
    assert all(o.end_min <= cal.overtime_close_min for o in _sched(b))


def s_immobilised_vehicle_stays_put() -> None:
    snap = _base()
    ro = snap.repair_orders[0]
    bay = next(b for b in snap.bays if b.online and "general" in b.capabilities and b.max_lift_kg >= 3000)
    snap = snap.model_copy(
        update={
            "repair_orders": tuple(
                r.model_copy(update={"vehicle_state": VS.IMMOBILISED, "immobilised_bay_id": bay.bay_id}) if r.ro_id == ro.ro_id else r
                for r in snap.repair_orders
            )
        }
    )
    for o in _sched(_plan(snap)):
        if o.ro_id == ro.ro_id:
            assert o.bay_id == bay.bay_id


def s_promise_already_missed() -> None:
    snap = _base()
    ro = snap.repair_orders[0]
    snap = snap.model_copy(
        update={"repair_orders": tuple(r.model_copy(update={"promise_min": snap.now_min - 60}) if r.ro_id == ro.ro_id else r for r in snap.repair_orders)}
    )
    _plan(snap)


def s_part_arrives_early() -> None:
    snap = _base()
    op = next(o for o in _pending(snap) if o.required_parts and (o.required_parts[0].eta_p90_min or 0) > snap.now_min + 60)
    pid = op.required_parts[0].part_id
    early = snap.model_copy(
        update={
            "operations": tuple(
                o.model_copy(
                    update={
                        "required_parts": tuple(
                            r.model_copy(update={"eta_p50_min": snap.now_min, "eta_p90_min": snap.now_min}) if r.part_id == pid else r for r in o.required_parts
                        )
                    }
                )
                for o in snap.operations
            )
        }
    )
    # the exact "never worse" property is proven on optimal solutions in test_schedule_correctness. Here both plans come
    # from a time-limited search, which varies between runs (by up to two promises on a metro day, more on a loaded
    # machine, for example under coverage), so the check allows that noise and still catches a real regression
    base = _plan(snap, None).cost.late_ro_count
    assert _plan(early, None).cost.late_ro_count <= base + max(2, round(0.15 * base))


def s_nothing_happened() -> None:
    snap = generate_scenario(3503, "small", n_disruptions=0).snapshot
    best = _plan(snap)
    assert best.cost.late_ro_count <= _late(snap, list(snap.operations)), "no disruption: never worse than the plan in hand"


def _late(snap: RooftopSnapshot, ops: list[Operation]) -> int:
    from pravex.planning.economics import economic_cost

    return economic_cost(snap, ops, weights=W).late_ro_count


def s_end_of_day() -> None:
    snap = _base()
    snap = snap.model_copy(update={"now_min": snap.calendar.close_min - 45})
    ops = tuple(
        o.model_copy(update={"start_min": None, "end_min": None, "bay_id": None, "tech_id": None}) if o.state == OperationState.PENDING else o
        for o in snap.operations
    )
    best = _plan(snap.model_copy(update={"operations": ops}))
    assert all(o.start_min >= snap.now_min for o in _sched(best))


def s_untrustworthy_offers_never_used() -> None:
    snap = _base(3504)
    bad = tuple(
        f.model_copy(
            update={
                "fitment_verified": i % 3 != 0,
                "quote_fresh": i % 3 != 1,
                "qty_available": 0 if i % 3 == 2 else f.qty_available,
                "eta_p50_min": snap.now_min,
                "eta_p90_min": snap.now_min + 5,
            }
        )
        for i, f in enumerate(snap.supplier_offers)
    )
    snap = snap.model_copy(update={"supplier_offers": bad})
    best = _plan(snap)
    chosen = {o.offer_id for o in best.sourcing.values() if o.offer_id}
    assert not chosen, f"offers that fail fitment, freshness or stock were selected: {chosen}"


def s_dependencies_are_kept() -> None:
    snap = _base(3505)
    best = _plan(snap)
    ends = {o.op_id: o.end_min for o in best.ops}
    for o in _sched(best):
        for d in o.depends_on:
            assert ends[d] is not None and o.start_min >= ends[d]


def s_started_work_never_moves() -> None:
    snap = _base(3506)
    best = _plan(snap)
    before = {o.op_id: o for o in snap.operations}
    for o in best.ops:
        if before[o.op_id].state in (OperationState.IN_PROGRESS, OperationState.COMPLETED):
            assert (o.start_min, o.tech_id, o.bay_id) == (before[o.op_id].start_min, before[o.op_id].tech_id, before[o.op_id].bay_id)


def s_empty_workshop() -> None:
    snap = _base()
    snap = snap.model_copy(
        update={"operations": tuple(o.model_copy(update={"state": OperationState.COMPLETED}) for o in snap.operations if o.start_min is not None)}
    )
    plan_hybrid(snap, weights=W, budget_s=0.5)


def s_heavy_vehicle_needs_a_strong_lift() -> None:
    snap = _base()
    bays = {b.bay_id: b for b in snap.bays}
    for o in _sched(_plan(snap)):
        assert bays[o.bay_id].max_lift_kg >= o.vehicle_weight_kg


# ------------------------------------------------------------------ hand-built micro cases with a known right answer
def _micro(promises: tuple[int, int], priorities: tuple[int, int] = (1, 1), rates: tuple[float, float] = (1.0, 1.0)) -> RooftopSnapshot:
    """One technician, one bay, two 60-minute jobs from 9:00: only one can finish by 10:00."""
    ros = tuple(
        RepairOrder(ro_id=f"RO-{i}", vehicle_token=f"tok-{i}", promise_min=promises[i], priority=priorities[i], lateness_penalty_usd_per_min=rates[i])
        for i in (0, 1)
    )
    ops = tuple(Operation(op_id=f"OP-{i}", ro_id=f"RO-{i}", duration_min=60, required_skill="general", state=OperationState.PENDING) for i in (0, 1))
    return RooftopSnapshot(
        tenant_id="t",
        rooftop_id="r",
        state_version=1,
        now_min=540,
        calendar=OperatingCalendar(open_min=480, close_min=1080),
        bays=(Bay(bay_id="B1", bay_type="general", capabilities=("general",)),),
        technicians=(Technician(tech_id="T1", name="T1", skills=("general",), available_from=480, available_to=1080),),
        repair_orders=ros,
        operations=ops,
    )


def s_earliest_promise_first_when_both_can_be_kept() -> None:
    best = _plan(_micro((600, 660)), 0.5)
    fin = {o.ro_id: o.end_min for o in best.ops}
    assert fin["RO-0"] <= 600 and fin["RO-1"] <= 660, "both promises are keepable and both are kept"


def s_waiter_beats_a_drop_off_when_only_one_fits() -> None:
    best = _plan(_micro((600, 600), priorities=(1, 5), rates=(0.5, 4.0)), 0.5)
    fin = {o.ro_id: o.end_min for o in best.ops}
    assert fin["RO-1"] <= 600, "with one slot, the higher-stakes promise (waiting customer) is the one kept"


def s_expedite_only_when_it_saves_a_promise() -> None:
    base = _micro((900, 1060))
    ops = (base.operations[0].model_copy(update={"required_parts": (Req(part_id="P1", qty=1, eta_p50_min=990, eta_p90_min=1000),)}), base.operations[1])
    offer = SupplierOffer(offer_id="HOT", supplier_id="S", part_id="P1", qty_available=1, unit_price_usd=50, freight_usd=40, eta_p50_min=700, eta_p90_min=720)
    snap = base.model_copy(update={"operations": ops, "parts": (PartInventory(part_id="P1", qty_on_hand=1, ready_at_min=1000),), "supplier_offers": (offer,)})
    best = _plan(snap, 0.5)
    assert best.sourcing.get("P1") is not None and best.sourcing["P1"].offer_id == "HOT", "paying $40 keeps a promise that waiting breaks"
    relaxed = snap.model_copy(update={"repair_orders": tuple(r.model_copy(update={"promise_min": 1075}) for r in snap.repair_orders)})
    best2 = _plan(relaxed, 0.5)
    assert best2.sourcing.get("P1") is None or best2.sourcing["P1"].offer_id is None, "no freight when waiting breaks nothing"


SCENARIOS: dict[str, Callable[[], None]] = {k[2:]: v for k, v in globals().items() if k.startswith("s_") and callable(v)}


@pytest.mark.parametrize("name", sorted(SCENARIOS))
def test_scenario(name: str) -> None:
    SCENARIOS[name]()
