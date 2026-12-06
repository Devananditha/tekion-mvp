"""Promise Network: drive times, ranking, no-harm and opt-out rules."""

from __future__ import annotations

from pravex.services.promise_network import Store, drive_minutes, network_quote
from pravex.services.promise_quote import JobSpec
from pravex.sim.generator import generate_scenario

A, B, FAR = Store("a", "A", 12.97, 77.59), Store("b", "B", 12.93, 77.62), Store("f", "Far", 13.40, 78.10)


def test_drive_minutes_symmetric_and_grow_with_distance() -> None:
    assert drive_minutes(A, A) == 10  # handover only
    assert drive_minutes(A, B) == drive_minutes(B, A)
    assert drive_minutes(A, FAR) > drive_minutes(A, B)


def test_full_home_store_overflows_to_an_empty_sister() -> None:
    base = generate_scenario(6902, "small", rooftop_id="b").snapshot
    empty = base.model_copy(update={"repair_orders": (), "operations": ()})
    home = empty.model_copy(update={"rooftop_id": "a", "bays": tuple(b.model_copy(update={"online": False}) for b in empty.bays)})  # every bay down
    q = network_quote(A, home, [(A, home), (B, empty), (FAR, empty)], [JobSpec(120, "general")])
    assert q["home"]["recommended"] is None
    assert [o["store"] for o in q["sisters"]] == ["B"]
    assert any(x["store"] == "Far" for x in q["not_offered"])
    assert q["recommendation"]["where"] in ("sister", "tomorrow")


def test_sister_that_opts_out_is_never_offered() -> None:
    home = generate_scenario(6903, "metro", rooftop_id="a").snapshot
    sis = generate_scenario(6904, "small", rooftop_id="b").snapshot
    q = network_quote(A, home, [(Store("b", "B", 12.93, 77.62, shares_capacity=False), sis)], [JobSpec(30, "general")])
    assert q["sisters"] == [] and q["not_offered"][0]["why"] == "does not share capacity"


def test_offers_never_weaken_a_sister_promise() -> None:
    home = generate_scenario(6905, "high_volume", rooftop_id="a").snapshot
    for seed in range(3):
        sis = generate_scenario(6910 + seed, "metro", rooftop_id="b").snapshot
        q = network_quote(A, home, [(B, sis)], [JobSpec(120, "general")])
        for o in q["sisters"]:
            assert o["p_on_time"] >= 0.9
