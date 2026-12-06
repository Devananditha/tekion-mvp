"""Property-based & randomized invariant tests for readiness monotonicity, sweep-line, and lexicographic objectives."""

from __future__ import annotations

import random

from tests.conftest import make_canonical_snapshot

from pravex.domain.models import ReadinessState, VehiclePhysicalState
from pravex.planning.objective import ObjectiveTuple
from pravex.planning.readiness import classify_readiness
from pravex.verify.sweepline import find_overlaps


def test_property_readiness_monotonicity_50_random_drops() -> None:
    snap = make_canonical_snapshot()
    rng = random.Random(42)
    for _ in range(50):
        ro = rng.choice(snap.repair_orders)
        degraded = ro.model_copy(update={"telemetry_fresh": False, "vehicle_state": VehiclePhysicalState.UNKNOWN})
        assert classify_readiness(degraded, snap).state == ReadinessState.UNKNOWN


def test_property_sweepline_permutation_invariant() -> None:
    rng = random.Random(7)
    for _ in range(40):
        ivs = []
        for i in range(12):
            s = rng.randint(480, 900)
            ivs.append((s, s + rng.randint(10, 60), f"OP-{i}"))
        base_has = len(find_overlaps(ivs)) > 0
        shuffled = list(ivs)
        rng.shuffle(shuffled)
        assert (len(find_overlaps(shuffled)) > 0) == base_has


def test_property_lexicographic_lateness_dominates_cost() -> None:
    rng = random.Random(99)
    for _ in range(100):
        cost_a = rng.randint(0, 50_000)
        cost_b = rng.randint(0, 50_000)
        better_promise = ObjectiveTuple(weighted_lateness_min=0, blocked_bay_min=50, incremental_cost_cents=cost_a, schedule_churn_min=200)
        worse_promise = ObjectiveTuple(weighted_lateness_min=1, blocked_bay_min=0, incremental_cost_cents=cost_b, schedule_churn_min=0)
        assert better_promise < worse_promise
