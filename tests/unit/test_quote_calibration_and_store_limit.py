"""Promise Quote calibration and the nearest-stores cap."""

from __future__ import annotations

import numpy as np

from pravex.services.promise_network import Store, network_quote
from pravex.services.promise_quote import JobSpec, fit_calibration, quote_promise
from pravex.sim.generator import generate_scenario


def test_fit_calibration_finds_the_quantile_history_supports() -> None:
    rng = np.random.default_rng(1)
    # the model is pessimistic: its samples run 30 min later than what actually happens
    hist = []
    for _ in range(400):
        actual = float(rng.normal(900, 20))
        hist.append((rng.normal(930, 20, 600), actual))
    cal = fit_calibration(hist, (0.9,))
    assert cal[0.9] < 0.9  # history says a lower model quantile is already kept 90% of the time
    kept = np.mean([a <= np.quantile(f, cal[0.9]) + 15 for f, a in hist])
    assert kept >= 0.9


def test_fit_calibration_never_goes_below_what_history_supports() -> None:
    rng = np.random.default_rng(2)
    hist = [(rng.normal(900, 20, 600), float(rng.normal(960, 20))) for _ in range(300)]  # model optimistic
    assert fit_calibration(hist, (0.9,))[0.9] > 0.9


def test_calibrated_quote_is_never_later_when_history_says_the_model_is_pessimistic() -> None:
    snap = generate_scenario(7200, "small").snapshot
    a = quote_promise(snap, [JobSpec(30, "general")])
    b = quote_promise(snap, [JobSpec(30, "general")], calibration={0.8: 0.6, 0.9: 0.7, 0.95: 0.8})
    for x, y in zip(a["options"], b["options"], strict=True):
        if x["promise_min"] is not None and y["promise_min"] is not None:
            assert y["promise_min"] <= x["promise_min"]
    assert b["calibrated"] and not a["calibrated"]


def test_only_the_nearest_sister_stores_are_quoted() -> None:
    home = Store("h", "Home", 12.97, 77.59)
    base = generate_scenario(6902, "small", rooftop_id="x").snapshot.model_copy(update={"repair_orders": (), "operations": ()})
    sisters = [(Store(f"s{k}", f"S{k}", 12.97 + 0.01 * k, 77.59), base) for k in range(1, 10)]
    q = network_quote(home, base, sisters, [JobSpec(30, "general")], max_sisters=3)
    assert len(q["sisters"]) <= 3
    assert sum(1 for x in q["not_offered"] if x["why"] == "not among the nearest stores") == 6


def test_technician_pay_impact_flags_large_losses() -> None:
    from pravex.services.recovery import technician_pay_impact

    snap = generate_scenario(1002, "metro").snapshot
    moved = []
    victim = next(o.tech_id for o in snap.operations if o.tech_id and o.state.value == "PENDING")
    for o in snap.operations:
        if o.tech_id == victim and o.state.value == "PENDING":
            moved.append(o.model_copy(update={"tech_id": "T-OTHER"}))
        else:
            moved.append(o)
    imp = technician_pay_impact(snap, moved)
    lost = next(r for r in imp["changed"] if r["tech_id"] == victim)
    assert lost["delta_h"] < 0
    assert imp["max_loss_h"] == -lost["delta_h"]
    assert (lost in imp["flagged"]) == (lost["delta_h"] <= -1.0)
    assert technician_pay_impact(snap, list(snap.operations))["changed"] == []
