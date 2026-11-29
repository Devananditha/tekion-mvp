from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path

from app.planner.timeline import Timeline
from app.planning.contracts import PlannerOptions, PlannerStrategy
from app.planning.service import RecoveryApplicationService


def _base_state() -> dict:
    return {
        "scenario_id": "ADV-TEST-RESILIENCE",
        "state_version": 1,
        "currency": "INR",
        "now_min": 540,
        "operating_calendar": {"open_min": 480, "close_min": 1080, "tick_minutes": 5, "working_days": [0, 1, 2, 3, 4, 5]},
        "technicians": [
            {"id": "T1", "skills": ["general", "electrical"], "certifications": ["basic", "high-voltage-safe"], "available_from": 480, "available_to": 1080}
        ],
        "bays": [
            {"id": "B1", "online": True, "capabilities": ["general", "electrical"], "equipment": ["diagnostic", "high-voltage-isolation"], "lift_capacity_kg": 4000}
        ],
        "parts": {
            "P1": {"part_id": "P1", "fitment": "FIT-1", "fitment_verified": True, "quantity": 1, "ready_at": 480, "status": "IN_STOCK"}
        },
        "supplier_offers": [],
        "repair_orders": [
            {
                "id": "RO1",
                "priority": "HIGH",
                "earliest_start_min": 480,
                "start_min": 540,
                "end_min": 600,
                "duration_min": 60,
                "promise_min": 660,
                "status": "SCHEDULED",
                "physical_state": "STABLE",
                "technician_id": "T1",
                "bay_id": "B1",
                "required_skills": ["general"],
                "required_certifications": ["basic"],
                "required_parts": ["P1"],
            }
        ],
        "operations": [
            {
                "operation_id": "RO1-OP1",
                "repair_order_id": "RO1",
                "sequence": 1,
                "start_min": 540,
                "end_min": 600,
                "duration_min": 60,
                "technician_id": "T1",
                "bay_id": "B1",
                "required_skills": ["general"],
                "required_certifications": ["basic"],
                "required_equipment": [],
                "required_lift_capacity_kg": 2000,
                "required_parts": ["P1"],
                "dependencies": [],
                "status": "SCHEDULED",
            }
        ],
        "disruptions": [],
    }


def test_timeline_no_interval_shadowing() -> None:
    """An inner frozen interval [650, 680) must never shadow an enclosing [600, 960) absence."""
    tl = Timeline(480, 1080, blocks=[(600, 960)])
    tl.book(650, 680, 1)
    assert tl.overlapping(680, 725) == [(600, 960, -1)]
    assert tl.next_fit(680, 45, 1080) == 960


def test_resilience_zero_technicians() -> None:
    svc = RecoveryApplicationService()
    st = _base_state()
    st["technicians"] = []
    snap = svc.build_snapshot(tenant_id="t", rooftop_id="r", state=st)
    for strat in (PlannerStrategy.V4_HEURISTIC, PlannerStrategy.V4_CPSAT, PlannerStrategy.V4_ENSEMBLE):
        res = svc.evaluate(snap, PlannerOptions(strategy=strat, allow_fallback=False))
        assert not res.candidate.feasible
        assert not res.validation.valid


def test_resilience_all_bays_offline() -> None:
    svc = RecoveryApplicationService()
    st = _base_state()
    st["bays"][0]["online"] = False
    snap = svc.build_snapshot(tenant_id="t", rooftop_id="r", state=st)
    for strat in (PlannerStrategy.V4_HEURISTIC, PlannerStrategy.V4_CPSAT, PlannerStrategy.V4_ENSEMBLE):
        res = svc.evaluate(snap, PlannerOptions(strategy=strat, allow_fallback=False))
        assert not res.candidate.feasible


def test_resilience_immobilised_hold_respected() -> None:
    svc = RecoveryApplicationService()
    st = _base_state()
    st["bays"].append({"id": "B2", "online": True, "capabilities": ["general"], "equipment": [], "lift_capacity_kg": 4000})
    st["technicians"].append({"id": "T2", "skills": ["general"], "certifications": ["basic"], "available_from": 480, "available_to": 1080})
    st["repair_orders"][0]["physical_state"] = "IMMOBILISED"
    st["repair_orders"][0]["bay_occupied_since_min"] = 500
    st["repair_orders"].append({
        "id": "RO2",
        "priority": "NORMAL",
        "earliest_start_min": 480,
        "start_min": 500,
        "end_min": 540,
        "duration_min": 40,
        "promise_min": 600,
        "status": "SCHEDULED",
        "physical_state": "STABLE",
        "technician_id": "T2",
        "bay_id": "B1",
        "required_skills": ["general"],
        "required_certifications": ["basic"],
        "required_parts": [],
    })
    st["operations"].append({
        "operation_id": "RO2-OP1",
        "repair_order_id": "RO2",
        "sequence": 1,
        "start_min": 500,
        "end_min": 540,
        "duration_min": 40,
        "technician_id": "T2",
        "bay_id": "B1",
        "required_skills": ["general"],
        "required_certifications": ["basic"],
        "required_equipment": [],
        "required_lift_capacity_kg": 2000,
        "required_parts": [],
        "dependencies": [],
        "status": "SCHEDULED",
    })
    snap = svc.build_snapshot(tenant_id="t", rooftop_id="r", state=st)
    for strat in (PlannerStrategy.V4_HEURISTIC, PlannerStrategy.V4_CPSAT, PlannerStrategy.V4_ENSEMBLE):
        res = svc.evaluate(snap, PlannerOptions(strategy=strat, allow_fallback=False))
        assert res.candidate.feasible and res.validation.valid
        by_op = {a["operation_id"]: a for a in res.candidate.assignments}
        assert by_op["RO1-OP1"]["bay_id"] == "B1"
        assert by_op["RO2-OP1"]["bay_id"] == "B2"


def test_resilience_all_parts_delayed_no_supplier() -> None:
    svc = RecoveryApplicationService()
    st = _base_state()
    st["parts"]["P1"]["status"] = "DELAYED"
    st["parts"]["P1"]["ready_at"] = None
    st["disruptions"] = [{"event_type": "PARTS_DELAY", "part_id": "P1", "new_ready_at": 1200, "active": True}]
    snap = svc.build_snapshot(tenant_id="t", rooftop_id="r", state=st)
    for strat in (PlannerStrategy.V4_HEURISTIC, PlannerStrategy.V4_CPSAT, PlannerStrategy.V4_ENSEMBLE):
        res = svc.evaluate(snap, PlannerOptions(strategy=strat, allow_fallback=False))
        assert not res.candidate.feasible
        assert res.candidate.no_recovery_reason == "NO_ELIGIBLE_SUPPLIER"
