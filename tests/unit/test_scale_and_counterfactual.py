"""Regression tests: O(N log N) planning scale, dense-overlap verifier cap, and wait-for-stock counterfactual gate."""

from __future__ import annotations

import time

from tests.conftest import make_canonical_snapshot

from pravex.agents.sdk import ProposalBuilder
from pravex.domain.models import (
    Bay,
    OperatingCalendar,
    Operation,
    RepairOrder,
    RooftopSnapshot,
    SupplierOffer,
    Technician,
    VehiclePhysicalState,
)
from pravex.domain.proposals import Action, ActionType
from pravex.planning.heuristic import plan_heuristic
from pravex.planning.sourcing import evaluate_supplier_offers
from pravex.verify.constraints import IndependentVerifier
from pravex.verify.sweepline import find_overlaps


def make_scale_snapshot(n_ops: int, n_bays: int = 40, n_techs: int = 64) -> RooftopSnapshot:
    bays = tuple(Bay(bay_id=f"B-{i:03d}", bay_type="general", capabilities=("general",), max_lift_kg=4000) for i in range(n_bays))
    techs = tuple(
        Technician(tech_id=f"T-{i:03d}", name=f"Tech {i}", skills=("general",), certifications=("basic",), available_from=480, available_to=1200)
        for i in range(n_techs)
    )
    ros = tuple(
        RepairOrder(ro_id=f"RO-{i:04d}", vehicle_token=f"tok_{i}", promise_min=1140, priority=(i % 5) + 1, vehicle_state=VehiclePhysicalState.MOBILE)
        for i in range(n_ops)
    )
    ops = tuple(
        Operation(
            op_id=f"OP-{i:04d}",
            ro_id=f"RO-{i:04d}",
            duration_min=1,
            required_skill="general",
            required_bay_capability="general",
            start_min=480 + (i // n_bays),
            end_min=481 + (i // n_bays),
            bay_id=f"B-{i % n_bays:03d}",
            tech_id=f"T-{i % n_techs:03d}",
        )
        for i in range(n_ops)
    )
    return RooftopSnapshot(
        tenant_id="tenant-scale",
        rooftop_id="roof-scale",
        state_version=1,
        now_min=480,
        calendar=OperatingCalendar(open_min=480, close_min=1200, tick_minutes=1, overtime_approved=False),
        bays=bays,
        technicians=techs,
        repair_orders=ros,
        operations=ops,
    )


def test_verifier_dense_overlap_dos_capped() -> None:
    """1,000 mutually overlapping intervals must complete in < 50ms and cap at max_overlaps."""
    intervals = [(500, 600, f"OP-{i:04d}") for i in range(1000)]
    t0 = time.perf_counter()
    overlaps = find_overlaps(intervals, max_overlaps=100)
    ms = (time.perf_counter() - t0) * 1000.0
    assert len(overlaps) == 100
    assert ms < 50.0


def test_wait_for_stock_counterfactual_gate_zero_losses() -> None:
    """Paid expedite offer with zero lateness or bay-blocked gain must be rejected by counterfactual gate."""
    snap = make_canonical_snapshot()
    # Give RO-104 generous promise and non-immobilised state so wait-for-stock already has 0 lateness and 0 blocked
    ros = tuple(
        r.model_copy(update={"promise_min": 1200, "vehicle_state": VehiclePhysicalState.MOBILE, "immobilised_bay_id": None})
        if r.ro_id in ("RO-104", "RO-105")
        else r
        for r in snap.repair_orders
    )
    offers = (
        SupplierOffer(
            offer_id="OFF-WASTE",
            supplier_id="SUP-EXP",
            part_id="SOL-221",
            qty_available=2,
            unit_price_usd=120.0,
            freight_usd=75.0,
            eta_p50_min=780,
            eta_p90_min=800,
        ),
        SupplierOffer(
            offer_id="OFF-STD",
            supplier_id="SUP-BASE",
            part_id="SOL-221",
            qty_available=5,
            unit_price_usd=120.0,
            freight_usd=0.0,
            eta_p50_min=960,
            eta_p90_min=990,
        ),
    )
    snap_slack = snap.model_copy(update={"repair_orders": ros, "supplier_offers": offers})
    eligible, rejected = evaluate_supplier_offers(snap_slack, "SOL-221", required_qty=1)
    assert any(r.offer_id == "OFF-WASTE" and r.rejection_reason == "COUNTERFACTUAL_NO_GAIN" for r in rejected)
    assert all(e.offer_id != "OFF-WASTE" for e in eligible)


def test_heuristic_2000_ops_under_half_second_and_verified() -> None:
    """2,000-op single-rooftop heuristic must run in < 500 ms (an earlier quadratic version took 17.7 s) and pass C1-C7."""
    snap = make_scale_snapshot(2000)
    t0 = time.perf_counter()
    ok, ops = plan_heuristic(snap, strategy="slack")
    ms = (time.perf_counter() - t0) * 1000.0
    assert ok and len(ops) == 2000
    assert ms < 500.0, f"Expected < 500ms, got {ms:.2f}ms"

    # Independently verify the generated 2,000-op schedule
    snap_planned = snap.model_copy(update={"operations": tuple(ops)})
    p = ProposalBuilder(snap_planned, "agent-scale").build(
        idempotency_key="scale-verify-2k",
        read_keys=["calendar:main"],
        actions=[Action(action_type=ActionType.UPDATE_PROMISE_DRAFT, ro_id="RO-0000", revised_promise_min=1140)],
    )
    rep = IndependentVerifier().verify(p, snap_planned)
    assert rep.ok, f"Verifier failed: {rep.violations[:3]}"
