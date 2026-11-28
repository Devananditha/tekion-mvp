from __future__ import annotations

import pytest
from app.services.disruptions import (
    normalize_disruption,
    normalize_disruptions,
    extract_resource_outage_windows,
    SUPPORTED_DISRUPTION_TYPES,
)
from app.services.ledger import resource_disruption_windows, future_parts_delay_overrides


def test_def03_disruption_normalization_regression():
    # Advanced synthetic scenario disruption payload (from ADV-SC-009)
    state = {
        "state_version": 1,
        "operating_calendar": {"open_min": 480, "close_min": 1080},
        "disruptions": [
            {
                "event_id": "EVT-ADV-SC-009-TECH",
                "event_type": "TECH_ABSENCE",
                "technician_id": "DLR-FLT-01-T02",
                "start_min": 600,
                "end_min": 960,
                "active": True,
            },
            {
                "event_id": "EVT-ADV-SC-009-BAY",
                "event_type": "BAY_OUTAGE",
                "bay_id": "DLR-FLT-01-B02",
                "start_min": 620,
                "end_min": 900,
                "active": True,
            },
            {
                "event_id": "EVT-ADV-SC-009-PART",
                "event_type": "PARTS_DELAY",
                "part_id": "PART-ADV-SOL",
                "new_ready_at": 680,
                "active": True,
            },
        ],
    }
    tech_outages, bay_outages = resource_disruption_windows(state)
    assert "DLR-FLT-01-T02" in tech_outages, "Tech outage must be extracted from advanced synthetic schema"
    assert tech_outages["DLR-FLT-01-T02"] == [(600, 960)]
    assert "DLR-FLT-01-B02" in bay_outages, "Bay outage must be extracted from advanced synthetic schema"
    assert bay_outages["DLR-FLT-01-B02"] == [(620, 900)]


def test_def03_all_supported_disruption_types():
    disruptions = [
        {"type": "TECH_ABSENCE", "target": "T1", "absent_from_min": 500, "absent_to_min": 600},
        {"type": "BAY_OUTAGE", "target": "B1", "offline_from_min": 520, "offline_to_min": 620},
        {"type": "PARTS_DELAY", "part_id": "P1", "ready_at": 700},
        {"event_type": "WORKLOAD_SURGE", "resource_id": "ALL", "start_min": 540, "end_min": 660},
        {"event_type": "RO_CANCELLED", "repair_order_id": "RO-101"},
        {"event_type": "CUSTOMER_DELAY", "repair_order_id": "RO-102", "start_min": 600, "end_min": 720},
    ]
    norm = normalize_disruptions(disruptions, fail_on_malformed=True)
    types_found = {n.disruption_type for n in norm}
    assert types_found == SUPPORTED_DISRUPTION_TYPES


def test_def03_malformed_and_ambiguous_disruption_rejection():
    # Missing type
    with pytest.raises(ValueError, match="MALFORMED_DISRUPTION: missing or invalid disruption type"):
        normalize_disruption({"target": "T1", "start_min": 500, "end_min": 600}, fail_on_malformed=True)

    # Unsupported type
    with pytest.raises(ValueError, match="MALFORMED_DISRUPTION: unsupported disruption type"):
        normalize_disruption({"type": "ALIEN_INVASION", "target": "T1"}, fail_on_malformed=True)

    # Missing target for resource-targeted disruption
    with pytest.raises(ValueError, match="MALFORMED_DISRUPTION: missing target"):
        normalize_disruption({"type": "TECH_ABSENCE", "start_min": 500, "end_min": 600}, fail_on_malformed=True)

    # Negative interval
    with pytest.raises(ValueError, match="MALFORMED_DISRUPTION: negative interval"):
        normalize_disruption({"type": "TECH_ABSENCE", "target": "T1", "start_min": 600, "end_min": 500}, fail_on_malformed=True)


def test_def04_historical_completed_work_c1_validation():
    from app.services.verifier import verify_actions

    state = {
        "state_version": 1,
        "operating_calendar": {"open_min": 480, "close_min": 1080},
        "technicians": [
            {"id": "T1", "skills": ["service"], "certifications": ["basic"], "available_from": 480, "available_to": 1080},
            {"id": "T2", "skills": ["electrical", "service"], "certifications": ["high-voltage-safe"], "available_from": 480, "available_to": 1080},
        ],
        "bays": [
            {"id": "B1", "capabilities": ["service", "electrical"], "equipment": [], "lift_capacity_kg": 3000, "online": True}
        ],
        "repair_orders": [
            {"id": "RO-HIST", "status": "IN_PROGRESS", "priority": "NORMAL", "earliest_start_min": 480, "promise_min": 700}
        ],
        "operations": [
            {
                "operation_id": "OP-COMPLETED",
                "repair_order_id": "RO-HIST",
                "sequence": 1,
                "status": "COMPLETED",
                "start_min": 480,
                "end_min": 540,
                "duration_min": 60,
                "technician_id": "T1", # T1 lacks electrical skill in current catalog, but historically performed it
                "bay_id": "B1",
                "required_skills": ["electrical"],
                "required_certifications": ["high-voltage-safe"],
                "dependencies": [],
            },
            {
                "operation_id": "OP-ACTIVE",
                "repair_order_id": "RO-HIST",
                "sequence": 2,
                "status": "IN_PROGRESS",
                "start_min": 540,
                "end_min": 600,
                "duration_min": 60,
                "technician_id": "T1", # Active operation assigned to T1 who lacks required electrical skill
                "bay_id": "B1",
                "required_skills": ["electrical"],
                "required_certifications": [],
                "dependencies": ["OP-COMPLETED"],
            },
        ],
        "parts": {},
        "supplier_offers": [],
        "disruptions": [],
    }

    # Case A: Completed operation retained at historical assignment should NOT fail C1
    actions_valid_hist = [
        {"repair_order_id": "RO-HIST", "operation_id": "OP-COMPLETED", "technician_id": "T1", "bay_id": "B1", "start_min": 480, "end_min": 540},
        {"repair_order_id": "RO-HIST", "operation_id": "OP-ACTIVE", "technician_id": "T2", "bay_id": "B1", "start_min": 540, "end_min": 600},
    ]
    res_a = verify_actions("prop-hist-a", actions_valid_hist, state)
    c1_violations_a = [v for v in res_a.violations if "technician lacks" in v or "Unknown technician" in v]
    assert len(c1_violations_a) == 0, f"Completed operation should not be flagged for C1 skill mismatch: {c1_violations_a}"

    # Case B: Active operation assigned to unqualified technician T1 MUST fail C1
    actions_invalid_active = [
        {"repair_order_id": "RO-HIST", "operation_id": "OP-COMPLETED", "technician_id": "T1", "bay_id": "B1", "start_min": 480, "end_min": 540},
        {"repair_order_id": "RO-HIST", "operation_id": "OP-ACTIVE", "technician_id": "T1", "bay_id": "B1", "start_min": 540, "end_min": 600},
    ]
    res_b = verify_actions("prop-hist-b", actions_invalid_active, state)
    c1_violations_b = [v for v in res_b.violations if "technician lacks" in v or "Unknown technician" in v]
    assert len(c1_violations_b) > 0, "Active operation assigned to unqualified tech must fail C1"


def test_def02_causal_c5_handling():
    from app.services.verifier import verify_actions

    # State with 3-stage chain (OP1 -> OP2 -> OP3) and 1 independent operation (OP_UNRELATED)
    # All are IN_PROGRESS. OP1 experiences a parts delay.
    state = {
        "state_version": 1,
        "operating_calendar": {"open_min": 480, "close_min": 1080},
        "technicians": [
            {"id": "T1", "skills": ["service"], "certifications": ["basic"], "available_from": 480, "available_to": 1080},
            {"id": "T2", "skills": ["service"], "certifications": ["basic"], "available_from": 480, "available_to": 1080},
        ],
        "bays": [
            {"id": "B1", "capabilities": ["service"], "equipment": [], "lift_capacity_kg": 3000, "online": True},
            {"id": "B2", "capabilities": ["service"], "equipment": [], "lift_capacity_kg": 3000, "online": True},
        ],
        "repair_orders": [
            {"id": "RO-CHAIN", "status": "IN_PROGRESS", "priority": "NORMAL", "earliest_start_min": 480, "promise_min": 900},
            {"id": "RO-SOLO", "status": "IN_PROGRESS", "priority": "NORMAL", "earliest_start_min": 480, "promise_min": 900},
        ],
        "operations": [
            {
                "operation_id": "OP1",
                "repair_order_id": "RO-CHAIN",
                "sequence": 1,
                "status": "IN_PROGRESS",
                "start_min": 480,
                "end_min": 540,
                "duration_min": 60,
                "technician_id": "T1",
                "bay_id": "B1",
                "required_skills": ["service"],
                "required_parts": ["PART-DELAYED"],
                "dependencies": [],
            },
            {
                "operation_id": "OP2",
                "repair_order_id": "RO-CHAIN",
                "sequence": 2,
                "status": "IN_PROGRESS",
                "start_min": 540,
                "end_min": 600,
                "duration_min": 60,
                "technician_id": "T1",
                "bay_id": "B1",
                "required_skills": ["service"],
                "required_parts": [],
                "dependencies": ["OP1"],
            },
            {
                "operation_id": "OP3",
                "repair_order_id": "RO-CHAIN",
                "sequence": 3,
                "status": "IN_PROGRESS",
                "start_min": 600,
                "end_min": 660,
                "duration_min": 60,
                "technician_id": "T1",
                "bay_id": "B1",
                "required_skills": ["service"],
                "required_parts": [],
                "dependencies": ["OP2"],
            },
            {
                "operation_id": "OP-SOLO",
                "repair_order_id": "RO-SOLO",
                "sequence": 1,
                "status": "IN_PROGRESS",
                "start_min": 480,
                "end_min": 540,
                "duration_min": 60,
                "technician_id": "T2",
                "bay_id": "B2",
                "required_skills": ["service"],
                "required_parts": [],
                "dependencies": [],
            },
        ],
        "parts": {
            "PART-DELAYED": {
                "part_id": "PART-DELAYED",
                "status": "DELAYED",
                "ready_at": 560, # Delayed from 480 to 560
                "fitment": "FIT-1",
                "fitment_verified": True,
                "quantity": 1,
            }
        },
        "supplier_offers": [],
        "disruptions": [
            {"event_type": "PARTS_DELAY", "part_id": "PART-DELAYED", "new_ready_at": 560, "active": True}
        ],
    }

    # Valid recovery: OP1 shifted to [560, 620). OP2 causally shifted to [620, 680). OP3 causally shifted to [680, 740).
    # OP-SOLO remains at [480, 540).
    actions_valid_causal = [
        {"repair_order_id": "RO-CHAIN", "operation_id": "OP1", "technician_id": "T1", "bay_id": "B1", "start_min": 560, "end_min": 620},
        {"repair_order_id": "RO-CHAIN", "operation_id": "OP2", "technician_id": "T1", "bay_id": "B1", "start_min": 620, "end_min": 680},
        {"repair_order_id": "RO-CHAIN", "operation_id": "OP3", "technician_id": "T1", "bay_id": "B1", "start_min": 680, "end_min": 740},
        {"repair_order_id": "RO-SOLO", "operation_id": "OP-SOLO", "technician_id": "T2", "bay_id": "B2", "start_min": 480, "end_min": 540},
    ]
    res_a = verify_actions("prop-causal-valid", actions_valid_causal, state)
    c5_violations_a = [v for v in res_a.violations if "undisrupted IN_PROGRESS operation is immutable" in v]
    assert len(c5_violations_a) == 0, f"Downstream causal shifts must be accepted under C5: {c5_violations_a}"

    # Invalid: Unaffected OP-SOLO moved from [480, 540) to [500, 560) -> MUST FAIL C5!
    actions_invalid_solo = [
        {"repair_order_id": "RO-CHAIN", "operation_id": "OP1", "technician_id": "T1", "bay_id": "B1", "start_min": 560, "end_min": 620},
        {"repair_order_id": "RO-CHAIN", "operation_id": "OP2", "technician_id": "T1", "bay_id": "B1", "start_min": 620, "end_min": 680},
        {"repair_order_id": "RO-CHAIN", "operation_id": "OP3", "technician_id": "T1", "bay_id": "B1", "start_min": 680, "end_min": 740},
        {"repair_order_id": "RO-SOLO", "operation_id": "OP-SOLO", "technician_id": "T2", "bay_id": "B2", "start_min": 500, "end_min": 560},
    ]
    res_b = verify_actions("prop-causal-invalid", actions_invalid_solo, state)
    c5_violations_b = [v for v in res_b.violations if "OP-SOLO: undisrupted IN_PROGRESS operation is immutable" in v]
    assert len(c5_violations_b) > 0, "Unaffected IN_PROGRESS operation shift must be rejected under C5"


def test_def02_sc009_passes_verifier():
    import json
    from pathlib import Path
    from app.planning.service import RecoveryApplicationService
    from app.planning.contracts import PlannerOptions, PlannerStrategy

    sc_path = Path(__file__).resolve().parents[3] / "data" / "advanced_synthetic" / "scenarios" / "ADV-SC-009.json"
    sc = json.loads(sc_path.read_text(encoding="utf-8"))
    svc = RecoveryApplicationService()
    snap = svc.build_snapshot(tenant_id="t", rooftop_id="r", state=sc, baseline_state=sc)
    ev = svc.evaluate(snap, PlannerOptions(strategy=PlannerStrategy.V4_ENSEMBLE, allow_fallback=False))
    assert ev.candidate.feasible is True
    assert ev.validation.valid is True, f"ADV-SC-009 should now be verified valid: {ev.validation.violations}"


def test_def01_strategy_isolation():
    from app.planning.service import RecoveryApplicationService
    from app.planning.contracts import PlannerOptions, PlannerStrategy

    # Deterministic test scenario
    state = {
        "state_version": 1,
        "operating_calendar": {"open_min": 480, "close_min": 1080},
        "technicians": [
            {"id": "T1", "skills": ["service"], "certifications": ["basic"], "available_from": 480, "available_to": 1080},
            {"id": "T2", "skills": ["service"], "certifications": ["basic"], "available_from": 480, "available_to": 1080},
        ],
        "bays": [
            {"id": "B1", "capabilities": ["service"], "equipment": [], "lift_capacity_kg": 3000, "online": True},
            {"id": "B2", "capabilities": ["service"], "equipment": [], "lift_capacity_kg": 3000, "online": True},
        ],
        "repair_orders": [
            {"id": "RO-1", "status": "SCHEDULED", "priority": "HIGH", "earliest_start_min": 480, "promise_min": 600, "technician_id": "T1", "bay_id": "B1", "start_min": 480, "end_min": 540, "physical_state": "STABLE"},
            {"id": "RO-2", "status": "SCHEDULED", "priority": "NORMAL", "earliest_start_min": 480, "promise_min": 660, "technician_id": "T2", "bay_id": "B2", "start_min": 480, "end_min": 540, "physical_state": "STABLE"},
        ],
        "operations": [
            {
                "operation_id": "RO-1-OP1",
                "repair_order_id": "RO-1",
                "sequence": 1,
                "status": "SCHEDULED",
                "start_min": 480,
                "end_min": 540,
                "duration_min": 60,
                "technician_id": "T1",
                "bay_id": "B1",
                "required_skills": ["service"],
                "required_parts": [],
                "dependencies": [],
            },
            {
                "operation_id": "RO-2-OP1",
                "repair_order_id": "RO-2",
                "sequence": 1,
                "status": "SCHEDULED",
                "start_min": 480,
                "end_min": 540,
                "duration_min": 60,
                "technician_id": "T2",
                "bay_id": "B2",
                "required_skills": ["service"],
                "required_parts": [],
                "dependencies": [],
            },
        ],
        "parts": {},
        "supplier_offers": [],
        "disruptions": [],
    }

    svc = RecoveryApplicationService()
    snap = svc.build_snapshot(tenant_id="t", rooftop_id="r", state=state, baseline_state=state)

    res_heur = svc.evaluate(snap, PlannerOptions(strategy=PlannerStrategy.V4_HEURISTIC, allow_fallback=False))
    res_cpsat = svc.evaluate(snap, PlannerOptions(strategy=PlannerStrategy.V4_CPSAT, allow_fallback=False))
    res_ens = svc.evaluate(snap, PlannerOptions(strategy=PlannerStrategy.V4_ENSEMBLE, allow_fallback=False))

    # 1. Distinct engine diagnostics
    print("res_heur:", res_heur.candidate.status, res_heur.candidate.diagnostics)
    assert res_heur.candidate.diagnostics["engine"] == "V4_HEURISTIC"
    assert res_cpsat.candidate.diagnostics["engine"] == "V4_CPSAT_STANDALONE"
    assert res_ens.candidate.diagnostics["engine"] == "V4_ENSEMBLE"

    # 2. Ensemble must record selection reason and candidates comparison
    assert "selection_reason" in res_ens.candidate.diagnostics
    assert "candidate_comparison" in res_ens.candidate.diagnostics

    # 3. All strategies produce valid compatible proposal contracts passing verifier
    print("Assignments:", res_heur.candidate.assignments)
    print("Violations:", res_heur.validation.violations)
    assert res_heur.validation.valid is True
    assert res_cpsat.validation.valid is True
    assert res_ens.validation.valid is True


def test_def05_scaling_benchmark_feasible_window():
    from pathlib import Path
    import sys
    PRAVEX_ROOT = Path(__file__).resolve().parents[3]
    scripts_dir = PRAVEX_ROOT / "scripts" / "dataset_generation"
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))
    from run_20k_validation_suite import run_scaling_benchmarks
    from app.services.dataset_provider import DatasetProvider

    prov = DatasetProvider(profile="advanced_synthetic", data_root=PRAVEX_ROOT / "data" / "advanced_synthetic")
    results = run_scaling_benchmarks(prov)
    assert len(results) == 6
    for tier in results:
        assert tier["window_feasible"] is True, f"Tier {tier['ro_tier']} must be verified feasible"
        assert tier["window_ro_count"] > 0
        assert tier["window_op_count"] > 0
        assert "slice_query_ms" in tier
        assert "rolling_window_eval_ms" in tier





