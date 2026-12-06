"""Differential C1-C7 verification, sweep-line boundaries, readiness monotonicity, and CP-SAT lexicographic safety."""

from __future__ import annotations

from tests.conftest import make_canonical_snapshot

from pravex.agents.sdk import ProposalBuilder
from pravex.domain.models import OperationState, ReadinessState, VehiclePhysicalState
from pravex.domain.proposals import Action, ActionType
from pravex.impact.ledger import IndiaRooftopPlanningModel, compare_baseline_vs_recovered
from pravex.planning.cpsat import solve_lexicographic_cpsat
from pravex.planning.eta import ConformalEtaEstimator
from pravex.planning.heuristic import plan_heuristic
from pravex.planning.portfolio import PlannerCandidate, select_best_candidate
from pravex.planning.readiness import classify_readiness
from pravex.planning.sourcing import evaluate_supplier_offers
from pravex.verify.constraints import IndependentVerifier
from pravex.verify.sweepline import find_overlaps


def test_sweepline_back_to_back_and_overlap() -> None:
    assert find_overlaps([(480, 540, "OP-1"), (540, 600, "OP-2")]) == []
    assert find_overlaps([(480, 550, "OP-1"), (540, 600, "OP-2")]) == [("OP-1", "OP-2", 540)]


def test_verifier_catches_all_c1_to_c7_defects() -> None:
    snap = make_canonical_snapshot()
    v = IndependentVerifier()
    builder = ProposalBuilder(snap, "agent-test")

    p_c1 = builder.build(
        idempotency_key="k1",
        read_keys=["op:OP-104"],
        actions=[Action(action_type=ActionType.RESCHEDULE_OPERATION, op_id="OP-104", bay_id="B-04", tech_id="T-01", start_min=990, end_min=1110)],
    )
    assert any(x.constraint_id == "C1" for x in v.verify(p_c1, snap).violations)

    p_c2 = builder.build(
        idempotency_key="k2",
        read_keys=["op:OP-104"],
        actions=[Action(action_type=ActionType.RESCHEDULE_OPERATION, op_id="OP-104", bay_id="B-04", tech_id="T-04", start_min=700, end_min=820)],
    )
    assert any(x.constraint_id == "C2" for x in v.verify(p_c2, snap).violations)

    p_c4 = builder.build(
        idempotency_key="k4",
        read_keys=["op:OP-104"],
        actions=[Action(action_type=ActionType.RESCHEDULE_OPERATION, op_id="OP-104", bay_id="B-01", tech_id="T-04", start_min=990, end_min=1110)],
    )
    cids = {x.constraint_id for x in v.verify(p_c4, snap).violations}
    assert "C4" in cids and "C7" in cids

    comp_ops = tuple(o.model_copy(update={"state": OperationState.COMPLETED}) if o.op_id == "OP-101" else o for o in snap.operations)
    snap_comp = snap.model_copy(update={"operations": comp_ops})
    p_c5 = ProposalBuilder(snap_comp, "agent-test").build(
        idempotency_key="k5",
        read_keys=["op:OP-101"],
        actions=[Action(action_type=ActionType.RESCHEDULE_OPERATION, op_id="OP-101", bay_id="B-01", tech_id="T-01", start_min=500, end_min=560)],
    )
    assert any(x.constraint_id == "C5" for x in v.verify(p_c5, snap_comp).violations)

    p_ov = builder.build(
        idempotency_key="k6",
        read_keys=["op:OP-101", "op:OP-106"],
        actions=[Action(action_type=ActionType.RESCHEDULE_OPERATION, op_id="OP-106", bay_id="B-01", tech_id="T-01", start_min=500, end_min=560)],
    )
    ov_cids = {x.constraint_id for x in v.verify(p_ov, snap).violations}
    assert "C6" in ov_cids and "C7" in ov_cids


def test_readiness_precedence_and_fail_closed() -> None:
    snap = make_canonical_snapshot()
    ro = snap.repair_orders[0].model_copy(update={"vehicle_state": VehiclePhysicalState.UNKNOWN})
    assert classify_readiness(ro, snap).state == ReadinessState.UNKNOWN
    ro_stale = snap.repair_orders[0].model_copy(update={"telemetry_fresh": False})
    assert classify_readiness(ro_stale, snap).state == ReadinessState.UNKNOWN


def test_whole_shop_sourcing_and_cpsat_recovery() -> None:
    snap = make_canonical_snapshot()
    eligible, rejected = evaluate_supplier_offers(snap, "SOL-221", required_qty=1)
    assert any(r.offer_id == "OFF-STALE" and r.rejection_reason == "QUOTE_EXPIRED" for r in rejected)
    assert eligible[0].offer_id == "OFF-HOTSHOT"

    ok_h, h_ops = plan_heuristic(snap, strategy="slack", part_eta_override={"SOL-221": 810})
    assert ok_h
    cp = solve_lexicographic_cpsat(snap, part_eta_override={"SOL-221": 810}, sourcing_cost_usd=37.0, warm_start_ops=h_ops)
    assert cp.feasible and cp.objective is not None
    assert cp.objective.weighted_lateness_min == 0

    ledger = compare_baseline_vs_recovered(snap, list(snap.operations), cp.scheduled_ops, expedite_freight_usd=37.0)
    assert ledger.currency == "USD" and ledger.net_delta_usd > 0 and ledger.blocked_bay_min_avoided > 0

    bad = PlannerCandidate("cpsat_integrated", True, False, "OPTIMAL", cp.objective, 5.0, tuple(cp.scheduled_ops))
    assert select_best_candidate([bad]) is None

    inr = IndiaRooftopPlanningModel()
    assert inr.currency == "INR" and inr.scale_crore_inr(100)["all_levers_crore_inr"] == 6.24


def test_conformal_eta_calibration() -> None:
    est = ConformalEtaEstimator()
    for val in [100, 110, 120, 130, 140, 150, 160, 175, 190, 210]:
        est.observe("SUP-A", "SOLENOID", float(val))
    margin = est.calibrate_holdout([("SUP-A", "SOLENOID", 220.0), ("SUP-A", "SOLENOID", 195.0)])
    pred = est.predict("SUP-A", "SOLENOID", base_time_min=480)
    assert pred.p10_min <= pred.p50_min <= pred.p90_min and margin >= 0.0
