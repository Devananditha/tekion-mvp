"""Promise Quote: placement never moves promised work, and quotes are monotone and calibrated."""

from __future__ import annotations

import numpy as np
from tests.production.oracle import check_plan

from pravex.services.confidence import ConfidenceModel, simulate_plan
from pravex.services.promise_quote import QUOTE_RO, JobSpec, _earliest, insert_jobs, quote_promise, working_plan
from pravex.sim.generator import generate_scenario


def test_earliest_window() -> None:
    assert _earliest([(10, 20), (25, 40)], 0, 100, 10) == 0
    assert _earliest([(5, 20), (25, 40)], 0, 100, 10) == 40
    assert _earliest([(5, 20), (30, 40)], 0, 100, 10) == 20
    assert _earliest([(0, 95)], 0, 100, 10) is None


def test_insertion_keeps_every_existing_job_and_stays_feasible() -> None:
    for seed in range(4):
        snap, _ = working_plan(generate_scenario(7100 + seed, "metro").snapshot)
        placed = insert_jobs(snap, [JobSpec(40, "general"), JobSpec(60, "general")])
        if placed is None:
            continue
        from pravex.domain.models import RepairOrder

        ro = RepairOrder(ro_id=QUOTE_RO, vehicle_token="t", promise_min=snap.calendar.close_min)
        snap2 = snap.model_copy(update={"repair_orders": (*snap.repair_orders, ro), "operations": (*snap.operations, *placed)})
        assert check_plan(snap2, list(snap2.operations)).ok
        assert placed[1].start_min >= placed[0].end_min  # in order


def test_quotes_are_monotone_and_meet_their_own_confidence() -> None:
    for seed in range(4):
        snap = generate_scenario(7200 + seed, "small").snapshot
        q = quote_promise(snap, [JobSpec(30, "general")])
        opts = [o for o in q["options"] if o["promise_min"] is not None]
        assert [o["promise_min"] for o in opts] == sorted(o["promise_min"] for o in opts)
        for o in opts:
            assert o["p_on_time"] >= o["confidence"]


def test_quote_does_not_change_the_snapshot() -> None:
    snap = generate_scenario(7300, "metro").snapshot
    before = snap.model_dump()
    quote_promise(snap, [JobSpec(45, "general")])
    assert snap.model_dump() == before


def test_existing_promises_report_uses_common_random_numbers() -> None:
    snap, _ = working_plan(generate_scenario(7400, "small").snapshot)
    a = simulate_plan(snap, list(snap.operations), ConfidenceModel())
    b = simulate_plan(snap, list(snap.operations), ConfidenceModel())
    for k in a["finish"]:
        assert np.array_equal(a["finish"][k], b["finish"][k])
