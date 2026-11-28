from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from app.domain.scenario import snapshot_hash
from app.main import create_app
from app.services.intake import evaluate_intake_dataset, extract_supplier_event, load_intake_dataset
from app.services.recovery import create_recovery
from app.services.store import Store, load_scenario_state
from app.services.verifier import verify_actions


@pytest.fixture()
def client(tmp_path):
    store = Store(tmp_path / "coverage_suite.db")
    app = create_app(store)
    return TestClient(app), store


# ---------------------------------------------------------------------------
# Part 1 — 120-Message Adversarial AI Intake Evaluation (pravex-intake-eval-v2)
# ---------------------------------------------------------------------------


def test_pack2_intake_eval_v2_120_messages_accuracy_abstention_and_api(client):
    dataset = load_intake_dataset()
    assert dataset["dataset_id"] == "pravex-intake-eval-v2"
    msgs = dataset["messages"]
    assert len(msgs) == 120
    assert sum(1 for m in msgs if m["split"] == "dev") == 30
    assert sum(1 for m in msgs if m["split"] == "held_out") == 90
    assert sum(1 for m in msgs if m["expected_status"] == "EXTRACTED") == 60
    assert sum(1 for m in msgs if m["expected_status"] == "ABSTAINED") == 60

    report = evaluate_intake_dataset()
    assert report["dataset_id"] == "pravex-intake-eval-v2"
    assert report["dataset_total"] == 120
    assert report["held_out_total"] == 90
    assert report["positive_total"] == 45
    assert report["negative_total"] == 45
    assert report["extract_accuracy"] >= 0.95
    assert report["abstention_rate_on_negative"] == 1.0
    assert report["held_out_accuracy"] >= 0.95
    assert report["false_commits_on_poisoned"] == 0

    # Verify all 120 items (dev + held-out) check spans, expected fields, and abstention reasons
    states = {
        "BLR-HERO-01": load_scenario_state("BLR-HERO-01"),
        "S-MATH-01": load_scenario_state("S-MATH-01"),
    }
    for m in msgs:
        res = extract_supplier_event(m["raw_text"], states[m["scenario_id"]])
        assert res["commit_authority"] is False
        for sp in res.get("evidence_spans", []):
            assert m["raw_text"][sp["start"] : sp["end"]] == sp["text"]
        assert res["status"] == m["expected_status"], (m["id"], res.get("abstention_reason"))
        if m["expected_status"] == "ABSTAINED" and m.get("expected_abstention_reason"):
            assert res["abstention_reason"] == m["expected_abstention_reason"], m["id"]

    root = Path(__file__).resolve().parents[2]
    summary_path = root / "data" / "intake_eval_summary.json"
    assert summary_path.exists()
    persisted = json.loads(summary_path.read_text(encoding="utf-8"))
    assert persisted["dataset_total"] == 120
    assert persisted["held_out_total"] == 90
    assert persisted["false_commits_on_poisoned"] == 0

    c, _ = client
    api_samples = c.get("/api/v1/intake/samples").json()
    assert len(api_samples["samples"]) == 120
    assert api_samples["held_out_evaluation"]["held_out_total"] == 90


# ---------------------------------------------------------------------------
# Scenario #7 — Mid-Job Overrun & MPI Customer-Approval Hold
# ---------------------------------------------------------------------------


def test_scenario_7_mid_job_overrun_and_mpi_approval_hold_reoptimizes_without_moving_immobilised_bay():
    state = {
        "scenario_id": "SCEN-7-OVERRUN-MPI",
        "currency": "INR",
        "state_version": 1,
        "now_min": 630,
        "operating_calendar": {
            "open_min": 480,
            "close_min": 1080,
            "tick_minutes": 5,
            "overtime_approved": False,
        },
        "technicians": [
            {"id": "T-01", "name": "Tech 1", "skills": ["general", "running"], "certifications": ["basic"], "available_from": 480, "available_to": 1080},
            {"id": "T-02", "name": "Tech 2", "skills": ["general", "running"], "certifications": ["basic"], "available_from": 480, "available_to": 1080},
            {"id": "T-04", "name": "HV Lead", "skills": ["heavy", "electrical", "diagnostics", "awd"], "certifications": ["high-voltage-safe", "awd-specialist"], "available_from": 480, "available_to": 1080},
        ],
        "bays": [
            {"id": "B-01", "name": "General Bay 1", "online": True, "capabilities": ["standard", "general", "running"], "lift_capacity_kg": 3500, "equipment": ["diagnostic", "general-lift"]},
            {"id": "B-02", "name": "General Bay 2", "online": True, "capabilities": ["standard", "general", "running"], "lift_capacity_kg": 3500, "equipment": ["diagnostic", "general-lift"]},
            {"id": "B-08", "name": "Heavy Bay 8", "online": True, "capabilities": ["standard", "heavy", "electrical", "diagnostics", "awd"], "lift_capacity_kg": 5000, "equipment": ["diagnostic", "high-voltage-isolation", "awd-lift"]},
        ],
        "parts": {},
        "supplier_offers": [],
        "disruptions": [],
        "repair_orders": [
            # Active mid-job overrun (+60 min: 570..690) on B-01 / T-01
            {
                "id": "RO-OVERRUN",
                "priority": "HIGH",
                "promise_min": 750,
                "duration_min": 120,
                "earliest_start_min": 570,
                "start_min": 570,
                "end_min": 690,
                "technician_id": "T-01",
                "bay_id": "B-01",
                "required_skills": ["running"],
                "required_certifications": ["basic"],
                "required_parts": [],
                "status": "IN_PROGRESS",
                "physical_state": "STABLE",
                "gross_inr": 7200.0,
            },
            # Downstream RO originally slotted on B-01 / T-01 at 630..690 -> must shift around overrun
            {
                "id": "RO-NEXT",
                "priority": "HIGH",
                "promise_min": 840,
                "duration_min": 60,
                "earliest_start_min": 630,
                "start_min": 630,
                "end_min": 690,
                "technician_id": "T-01",
                "bay_id": "B-01",
                "required_skills": ["running"],
                "required_certifications": ["basic"],
                "required_parts": [],
                "status": "SCHEDULED",
                "physical_state": "STABLE",
                "gross_inr": 6000.0,
            },
            # Immobilised vehicle on B-08 lift during 90-min MPI customer-approval hold (630 -> earliest 720)
            {
                "id": "RO-MPI-HOLD",
                "priority": "CRITICAL",
                "promise_min": 960,
                "duration_min": 90,
                "earliest_start_min": 600,
                "start_min": 600,
                "end_min": 780,
                "technician_id": "T-04",
                "bay_id": "B-08",
                "bay_occupied_since_min": 600,
                "required_skills": ["heavy", "awd"],
                "required_certifications": ["awd-specialist"],
                "required_parts": [],
                "status": "SCHEDULED",
                "physical_state": "IMMOBILISED",
                "gross_inr": 9600.0,
            },
            # General work previously hoping to use B-08 mid-morning must yield until immobilised hold ends
            {
                "id": "RO-CONTEND-B08",
                "priority": "NORMAL",
                "promise_min": 900,
                "duration_min": 60,
                "earliest_start_min": 640,
                "start_min": 640,
                "end_min": 700,
                "technician_id": "T-02",
                "bay_id": "B-08",
                "required_skills": ["general"],
                "required_certifications": ["basic"],
                "required_parts": [],
                "status": "SCHEDULED",
                "physical_state": "STABLE",
                "gross_inr": 5000.0,
            },
        ],
        "operations": [
            {
                "operation_id": "OP-OVR-1",
                "repair_order_id": "RO-OVERRUN",
                "sequence": 1,
                "name": "Extended mechanical overhaul (+60 min overrun)",
                "start_min": 570,
                "end_min": 690,
                "duration_min": 120,
                "technician_id": "T-01",
                "bay_id": "B-01",
                "required_skills": ["running"],
                "required_certifications": ["basic"],
                "required_equipment": ["general-lift"],
                "required_lift_capacity_kg": 2500,
                "required_parts": [],
                "dependencies": [],
                "status": "IN_PROGRESS",
            },
            {
                "operation_id": "OP-NEXT-1",
                "repair_order_id": "RO-NEXT",
                "sequence": 1,
                "name": "Downstream running repair",
                "start_min": 630,
                "end_min": 690,
                "duration_min": 60,
                "technician_id": "T-01",
                "bay_id": "B-01",
                "required_skills": ["running"],
                "required_certifications": ["basic"],
                "required_equipment": ["general-lift"],
                "required_lift_capacity_kg": 2500,
                "required_parts": [],
                "dependencies": [],
                "status": "SCHEDULED",
            },
            {
                "operation_id": "OP-MPI-1",
                "repair_order_id": "RO-MPI-HOLD",
                "sequence": 1,
                "name": "Lift inspection completed before MPI quote",
                "start_min": 600,
                "end_min": 630,
                "duration_min": 30,
                "technician_id": "T-04",
                "bay_id": "B-08",
                "required_skills": ["heavy", "awd"],
                "required_certifications": ["awd-specialist"],
                "required_equipment": ["awd-lift"],
                "required_lift_capacity_kg": 4500,
                "required_parts": [],
                "dependencies": [],
                "status": "COMPLETED",
            },
            {
                "operation_id": "OP-MPI-2",
                "repair_order_id": "RO-MPI-HOLD",
                "sequence": 2,
                "name": "Post-approval AWD work (90 min customer hold -> ready 720)",
                "start_min": 720,
                "end_min": 780,
                "duration_min": 60,
                "earliest_start_min": 720,
                "technician_id": "T-04",
                "bay_id": "B-08",
                "required_skills": ["heavy", "awd"],
                "required_certifications": ["awd-specialist"],
                "required_equipment": ["awd-lift"],
                "required_lift_capacity_kg": 4500,
                "required_parts": [],
                "dependencies": ["OP-MPI-1"],
                "status": "SCHEDULED",
            },
            {
                "operation_id": "OP-CON-1",
                "repair_order_id": "RO-CONTEND-B08",
                "sequence": 1,
                "name": "General check",
                "start_min": 640,
                "end_min": 700,
                "duration_min": 60,
                "technician_id": "T-02",
                "bay_id": "B-08",
                "required_skills": ["general"],
                "required_certifications": ["basic"],
                "required_equipment": ["general-lift"],
                "required_lift_capacity_kg": 2400,
                "required_parts": [],
                "dependencies": [],
                "status": "SCHEDULED",
            },
        ],
    }

    rec = create_recovery(state)
    assert rec["status"] == "FEASIBLE"
    ver = verify_actions("scen-7", rec["actions"], state)
    assert ver.verdict == "PASS", ver.violations

    by_op = {a["operation_id"]: a for a in rec["actions"]}
    # IN_PROGRESS overrun stays intact [570, 690) on B-01 / T-01
    assert (by_op["OP-OVR-1"]["start_min"], by_op["OP-OVR-1"]["end_min"]) == (570, 690)
    assert (by_op["OP-OVR-1"]["bay_id"], by_op["OP-OVR-1"]["technician_id"]) == ("B-01", "T-01")
    # Immobilised vehicle remains locked on B-08 and respects >= 720 MPI approval hold
    assert by_op["OP-MPI-2"]["bay_id"] == "B-08"
    assert by_op["OP-MPI-2"]["start_min"] >= 720
    # Downstream B-01 job & contending B-08 job do not overlap overrun or immobilised lift lock
    assert by_op["OP-CON-1"]["bay_id"] != "B-08" or by_op["OP-CON-1"]["start_min"] >= by_op["OP-MPI-2"]["end_min"]

    # Trying to relocate immobilised RO-MPI-HOLD to another bay must fail C7
    tampered = deepcopy(rec["actions"])
    for a in tampered:
        if a["operation_id"] == "OP-MPI-2":
            a["bay_id"] = "B-02"
    ver_tampered = verify_actions("scen-7-bad-move", tampered, state)
    assert ver_tampered.verdict == "FAIL"
    assert any("C7" in v and "immobilised" in v.lower() for v in ver_tampered.violations)


# ---------------------------------------------------------------------------
# Scenario #8 — Rolling Two-Wave Horizon + Mid-Day Emergency Tow-In
# ---------------------------------------------------------------------------


def test_scenario_8_rolling_two_wave_horizon_and_midday_emergency_tow_in(client):
    c, store = client
    assert c.post("/api/v1/demo/reset?scenario_id=BLR-HERO-01").status_code == 200

    # Configure Wave-1 clock at now_min=600 (10:00 AM) and persist into active state
    w1_state = store.get_state("tenant-demo")
    w1_state["now_min"] = 600
    w1_state["snapshot_hash"] = snapshot_hash(w1_state)
    with store.connection() as conn:
        conn.execute(
            "UPDATE rooftop_state SET state_json=? WHERE tenant_id='tenant-demo'",
            (json.dumps(w1_state, sort_keys=True),),
        )

    # Wave 1: ingest supplier update, propose, verify, commit
    evt1 = c.post(
        "/api/v1/events",
        json={
            "event_type": "SUPPLIER_ETA_UPDATE",
            "target": "PART-BLR-AWD-SOL",
            "idempotency_key": "scen-8-wave1-sup",
            "payload": {"part_id": "PART-BLR-AWD-SOL", "revised_eta_min": 810, "quantity": 1},
        },
    )
    assert evt1.status_code == 200
    p1 = c.post("/api/v1/recovery/proposals").json()
    v1 = c.post(f"/api/v1/proposals/{p1['proposal_id']}/verify").json()
    assert v1["verdict"] == "PASS"
    a1 = c.post(
        f"/api/v1/proposals/{p1['proposal_id']}/approve",
        json={"decision": "APPROVE", "reason": "Commit Wave 1 morning recovery plan."},
    )
    assert a1.status_code == 200
    assert a1.json()["committed"] is True

    # Advance to Wave 2 (12:30 PM -> now_min=750): freeze completed/undisrupted in-progress Wave-1 ops & inject emergency tow-in
    w2_state = store.get_state("tenant-demo")
    w2_state["now_min"] = 750
    immutable_expected: dict[str, tuple[int, int, str, str]] = {}
    for op in w2_state["operations"]:
        if int(op["end_min"]) <= 750:
            op["status"] = "COMPLETED"
            immutable_expected[op["operation_id"]] = (
                int(op["start_min"]),
                int(op["end_min"]),
                op["bay_id"],
                op["technician_id"],
            )
        elif int(op["start_min"]) < 750 < int(op["end_min"]):
            op["status"] = "IN_PROGRESS"
            # BLR-HERO-01 has T-12 absent 675..1080; only undisrupted IN_PROGRESS ops stay immutable
            if op["technician_id"] != "T-12":
                immutable_expected[op["operation_id"]] = (
                    int(op["start_min"]),
                    int(op["end_min"]),
                    op["bay_id"],
                    op["technician_id"],
                )
    for ro in w2_state["repair_orders"]:
        ro_ops = [op for op in w2_state["operations"] if op["repair_order_id"] == ro["id"]]
        if ro_ops and all(op["status"] == "COMPLETED" for op in ro_ops):
            ro["status"] = "COMPLETED"
        elif any(op["status"] == "IN_PROGRESS" for op in ro_ops):
            ro["status"] = "IN_PROGRESS"

    tow_in_ro = {
        "id": "RO-TOW-911",
        "vehicle_token": "veh-tow-911",
        "nameplate": "VoltGlide EV",
        "category": "electrical_diagnostic",
        "concern": "Mid-day emergency tow-in HV isolation fault",
        "priority": "CRITICAL",
        "scheduled_day": 2,
        "promise_min": 1020,
        "promise_window_type": "SAME_DAY_1700_UNDER_4H",
        "status": "SCHEDULED",
        "operation_id": "OP-TOW-911-1",
        "operation_ids": ["OP-TOW-911-1"],
        "required_skills": ["electrical", "diagnostics"],
        "required_certifications": ["high-voltage-safe"],
        "required_equipment": ["diagnostic"],
        "required_lift_capacity_kg": 2900,
        "required_parts": [],
        "duration_min": 60,
        "earliest_start_min": 750,
        "start_min": 750,
        "end_min": 810,
        "technician_id": "T-12",
        "bay_id": "B-07",
        "physical_state": "STABLE",
        "gross_inr": 8800.0,
        "lateness_inr_per_min": 12.0,
        "currency": "INR",
        "telemetry_fresh": True,
        "version": 1,
    }
    tow_in_op = {
        "operation_id": "OP-TOW-911-1",
        "repair_order_id": "RO-TOW-911",
        "sequence": 1,
        "name": "Emergency HV tow-in scan & repair",
        "start_min": 750,
        "end_min": 810,
        "duration_min": 60,
        "technician_id": "T-12",
        "bay_id": "B-07",
        "required_skills": ["electrical", "diagnostics"],
        "required_certifications": ["high-voltage-safe"],
        "required_equipment": ["diagnostic"],
        "required_lift_capacity_kg": 2900,
        "required_parts": [],
        "dependencies": [],
        "status": "SCHEDULED",
    }
    w2_state["repair_orders"].append(tow_in_ro)
    w2_state["operations"].append(tow_in_op)
    w2_state["snapshot_hash"] = snapshot_hash(w2_state)
    with store.connection() as conn:
        conn.execute(
            "UPDATE rooftop_state SET state_json=? WHERE tenant_id='tenant-demo'",
            (json.dumps(w2_state, sort_keys=True),),
        )

    # Second disruption at Wave 2: general technician T-16 afternoon absence
    evt2 = c.post(
        "/api/v1/events",
        json={
            "event_type": "TECH_ABSENCE",
            "target": "T-16",
            "idempotency_key": "scen-8-wave2-tech",
            "payload": {"technician_id": "T-16", "absent_from_min": 750, "absent_to_min": 1080, "observed_at_min": 750},
        },
    )
    assert evt2.status_code == 200

    p2 = c.post("/api/v1/recovery/proposals").json()
    assert p2["status"] == "PROPOSED"
    v2 = c.post(f"/api/v1/proposals/{p2['proposal_id']}/verify").json()
    assert v2["verdict"] == "PASS", v2.get("violations")
    a2 = c.post(
        f"/api/v1/proposals/{p2['proposal_id']}/approve",
        json={"decision": "APPROVE", "reason": "Commit Wave 2 plan with emergency tow-in."},
    )
    assert a2.status_code == 200
    assert a2.json()["committed"] is True

    by_op_w2 = {a["operation_id"]: a for a in p2["actions"]}
    # Assert all Wave-1 COMPLETED & undisrupted IN_PROGRESS ops stayed 100% immutable
    for op_id, expected_tuple in immutable_expected.items():
        act = by_op_w2[op_id]
        actual_tuple = (int(act["start_min"]), int(act["end_min"]), act["bay_id"], act["technician_id"])
        assert actual_tuple == expected_tuple, f"{op_id} mutated across waves: {actual_tuple} != {expected_tuple}"

    # Assert causal now_min >= 750 for tow-in and all pending ops
    op_meta = {op["operation_id"]: op for op in w2_state["operations"]}
    assert by_op_w2["OP-TOW-911-1"]["start_min"] >= 750
    for op_id, act in by_op_w2.items():
        if op_meta[op_id]["status"] not in {"COMPLETED", "IN_PROGRESS"}:
            assert int(act["start_min"]) >= 750

    chain = c.get("/api/v1/audit/verify-chain").json()
    assert chain["valid"] is True
    assert chain["checked_records"] >= 6


# ---------------------------------------------------------------------------
# Scenario #10 — EV High-Voltage Certification Shortage & Specialty Contention
# ---------------------------------------------------------------------------


def test_scenario_10_ev_hv_cert_shortage_and_specialty_bay_contention():
    base_state = {
        "scenario_id": "SCEN-10-EV-CERT",
        "currency": "INR",
        "state_version": 1,
        "now_min": 600,
        "operating_calendar": {"open_min": 480, "close_min": 1080, "tick_minutes": 5, "overtime_approved": False},
        "technicians": [
            {"id": "T-01", "name": "Uncert Tech", "skills": ["electrical", "diagnostics", "tyres", "alignment"], "certifications": ["basic", "alignment-certified"], "available_from": 480, "available_to": 1080},
            {"id": "T-04", "name": "HV Lead 1", "skills": ["heavy", "electrical", "diagnostics"], "certifications": ["high-voltage-safe"], "available_from": 480, "available_to": 1080},
            {"id": "T-12", "name": "HV Tech 2", "skills": ["electrical", "diagnostics"], "certifications": ["high-voltage-safe"], "available_from": 480, "available_to": 1080},
        ],
        "bays": [
            {"id": "B-01", "name": "General Bay", "online": True, "capabilities": ["standard", "electrical", "diagnostics"], "lift_capacity_kg": 3500, "equipment": ["diagnostic"]},
            {"id": "B-08", "name": "HV Isolation Bay", "online": True, "capabilities": ["standard", "heavy", "electrical", "diagnostics"], "lift_capacity_kg": 5000, "equipment": ["diagnostic", "high-voltage-isolation"]},
            {"id": "B-09", "name": "Alignment Bay", "online": True, "capabilities": ["standard", "tyres", "alignment"], "lift_capacity_kg": 3000, "equipment": ["tyre-machine", "wheel-aligner"]},
        ],
        "parts": {},
        "supplier_offers": [],
        "disruptions": [
            {
                "event_id": "EVT-HV-ABSENT-T04",
                "type": "TECH_ABSENCE",
                "target": "T-04",
                "absent_from_min": 600,
                "absent_to_min": 1080,
                "observed_at_min": 600,
            }
        ],
        "repair_orders": [
            {
                "id": "RO-EV-1",
                "operation_id": "OP-EV-1",
                "priority": "CRITICAL",
                "promise_min": 840,
                "duration_min": 90,
                "earliest_start_min": 600,
                "start_min": 600,
                "end_min": 690,
                "technician_id": "T-04",
                "bay_id": "B-08",
                "required_skills": ["electrical", "diagnostics"],
                "required_certifications": ["high-voltage-safe"],
                "required_equipment": ["high-voltage-isolation"],
                "required_parts": [],
                "dependencies": [],
                "status": "SCHEDULED",
                "physical_state": "STABLE",
                "gross_inr": 9200.0,
            },
            {
                "id": "RO-EV-2",
                "operation_id": "OP-EV-2",
                "priority": "HIGH",
                "promise_min": 900,
                "duration_min": 60,
                "earliest_start_min": 600,
                "start_min": 690,
                "end_min": 750,
                "technician_id": "T-12",
                "bay_id": "B-08",
                "required_skills": ["electrical"],
                "required_certifications": ["high-voltage-safe"],
                "required_equipment": ["high-voltage-isolation"],
                "required_parts": [],
                "dependencies": [],
                "status": "SCHEDULED",
                "physical_state": "STABLE",
                "gross_inr": 8000.0,
            },
            {
                "id": "RO-ALIGN-1",
                "operation_id": "OP-ALIGN-1",
                "priority": "NORMAL",
                "promise_min": 840,
                "duration_min": 60,
                "earliest_start_min": 600,
                "start_min": 600,
                "end_min": 660,
                "technician_id": "T-01",
                "bay_id": "B-09",
                "required_skills": ["tyres", "alignment"],
                "required_certifications": ["alignment-certified"],
                "required_equipment": ["wheel-aligner"],
                "required_parts": [],
                "dependencies": [],
                "status": "SCHEDULED",
                "physical_state": "STABLE",
                "gross_inr": 5200.0,
            },
        ],
    }

    # Case A: Reroutes EV orders cleanly to alternate HV tech T-12 + B-08, alignment to T-01 + B-09
    rec = create_recovery(base_state)
    assert rec["status"] == "FEASIBLE"
    ver = verify_actions("scen-10-a", rec["actions"], base_state)
    assert ver.verdict == "PASS", ver.violations

    acts = {a["repair_order_id"]: a for a in rec["actions"]}
    assert acts["RO-EV-1"]["technician_id"] == "T-12"
    assert acts["RO-EV-2"]["technician_id"] == "T-12"
    assert acts["RO-EV-1"]["bay_id"] == "B-08"
    assert acts["RO-EV-2"]["bay_id"] == "B-08"
    assert acts["RO-ALIGN-1"]["bay_id"] == "B-09"

    # C1 rejects assigning uncertified T-01 to EV order; C4 rejects non-HV bay B-01
    bad_tech = deepcopy(rec["actions"])
    bad_tech[0]["technician_id"] = "T-01"
    ver_c1 = verify_actions("scen-10-bad-tech", bad_tech, base_state)
    assert ver_c1.verdict == "FAIL"
    assert not next(x for x in ver_c1.constraints if x.constraint_id == "C1").passed

    bad_bay = deepcopy(rec["actions"])
    bad_bay[0]["bay_id"] = "B-01"
    ver_c4 = verify_actions("scen-10-bad-bay", bad_bay, base_state)
    assert ver_c4.verdict == "FAIL"
    assert not next(x for x in ver_c4.constraints if x.constraint_id == "C4").passed

    # Case B: Zero HV-certified technicians available -> fails closed INFEASIBLE
    no_hv_state = deepcopy(base_state)
    no_hv_state["disruptions"].append(
        {
            "event_id": "EVT-HV-ABSENT-T12",
            "type": "TECH_ABSENCE",
            "target": "T-12",
            "absent_from_min": 600,
            "absent_to_min": 1080,
            "observed_at_min": 600,
        }
    )
    infeasible_rec = create_recovery(no_hv_state)
    assert infeasible_rec["status"] == "INFEASIBLE"


# ---------------------------------------------------------------------------
# Scenario #11 — Uncertain Outbox Dispatch & Idempotent Retry Reconciliation
# ---------------------------------------------------------------------------


def test_scenario_11_uncertain_outbox_dispatch_and_idempotent_retry_reconciliation(client):
    c, store = client
    assert c.post("/api/v1/demo/reset?scenario_id=BLR-HERO-01").status_code == 200

    prop = c.post("/api/v1/recovery/proposals").json()
    ver = c.post(f"/api/v1/proposals/{prop['proposal_id']}/verify").json()
    assert ver["verdict"] == "PASS"
    commit = c.post(
        f"/api/v1/proposals/{prop['proposal_id']}/approve",
        json={"decision": "APPROVE", "reason": "Stage outbox intents for Scenario 11 reconcile test."},
    )
    assert commit.status_code == 200
    assert commit.json()["outbox_count"] >= 2

    # Inject simulated UNCERTAIN status on first staged outbox intent
    with store.connection() as conn:
        row = conn.execute(
            "SELECT outbox_id FROM outbox WHERE tenant_id='tenant-demo' ORDER BY outbox_id ASC LIMIT 1"
        ).fetchone()
        assert row is not None
        uncertain_id = str(row[0])
        conn.execute("UPDATE outbox SET status='UNCERTAIN' WHERE outbox_id=?", (uncertain_id,))

    before_outbox_count = store.outbox_summary("tenant-demo")["total"]
    before_audit_count = c.get("/api/v1/audit/verify-chain").json()["checked_records"]

    # First reconcile resolves the UNCERTAIN row & appends 1 audit event
    rec1 = c.post("/api/v1/outbox/reconcile")
    assert rec1.status_code == 200
    r1 = rec1.json()
    assert r1["status"] == "RECONCILED"
    assert r1["reconciled_count"] == 1
    assert r1["reconciled_outbox_ids"] == [uncertain_id]
    assert r1["after_counts"]["UNCERTAIN"] == 0
    assert r1["after_counts"]["total"] == before_outbox_count

    mid_digest = store.outbox_digest("tenant-demo")
    mid_audit_count = c.get("/api/v1/audit/verify-chain").json()["checked_records"]
    assert mid_audit_count == before_audit_count + 1

    # Second reconcile retry is an idempotent CLEAN no-op with zero extra audit or outbox rows
    rec2 = c.post("/api/v1/outbox/reconcile")
    assert rec2.status_code == 200
    r2 = rec2.json()
    assert r2["status"] == "CLEAN"
    assert r2["reconciled_count"] == 0
    assert store.outbox_digest("tenant-demo") == mid_digest
    assert store.outbox_summary("tenant-demo")["total"] == before_outbox_count

    chain = c.get("/api/v1/audit/verify-chain").json()
    assert chain["valid"] is True
    assert chain["checked_records"] == mid_audit_count
