from __future__ import annotations

import json
from pathlib import Path
import tempfile

from fastapi.testclient import TestClient
import pytest

from app.main import create_app
from app.planning import PlannerOptions, PlannerStrategy, RecoveryApplicationService
from app.services.dataset_provider import DatasetProfileError, DatasetProvider
from app.services.store import Store


def test_default_profile_is_bangalore_and_untouched():
    prov = DatasetProvider()
    assert prov.profile == "bangalore"
    manifest = prov.get_manifest()
    assert manifest["protected_reference"] is True


def test_invalid_profile_and_missing_root_fail_closed():
    with pytest.raises(DatasetProfileError):
        DatasetProvider(profile="nonexistent_profile")
    with pytest.raises(DatasetProfileError):
        DatasetProvider(profile="advanced_synthetic", data_root=Path(r"C:\nonexistent_pravex_path_12345"))


def test_advanced_synthetic_20k_profile_loads_and_queries(monkeypatch):
    monkeypatch.setenv("PRAVEX_DATA_PROFILE", "advanced_synthetic")
    with tempfile.TemporaryDirectory() as td:
        c = TestClient(create_app(Store(Path(td) / "adv.db")))
        prof = c.get("/api/v1/dataset-profile")
        assert prof.status_code == 200
        assert prof.json()["profile"] == "advanced_synthetic"
        assert prof.json()["manifest"]["record_counts"]["repair_orders"] == 20000

        page = c.get("/api/v1/advanced-dataset/orders?offset=0&limit=100")
        assert page.status_code == 200
        data = page.json()
        assert data["total"] == 20000
        assert len(data["repair_orders"]) == 100


def test_completed_job_immutability_and_in_progress_recovery():
    prov = DatasetProvider(profile="advanced_synthetic")
    gt_list = json.loads((prov.data_root / "ground_truth" / "ground_truth_index.json").read_text(encoding="utf-8"))
    in_prog_gt = next(g for g in gt_list if g["scenario_category"] == "IN_PROGRESS_RECOVERY")
    sc = prov.load_advanced_scenario(in_prog_gt["scenario_id"])

    svc = RecoveryApplicationService()
    snap = svc.build_snapshot(tenant_id="tenant-demo", rooftop_id="roof-demo", state=sc, baseline_state=sc)
    ev = svc.evaluate(snap, PlannerOptions(strategy=PlannerStrategy.V4_ENSEMBLE, allow_fallback=True))
    if ev.candidate.feasible and ev.validation.valid:
        orig_by_op = {op["operation_id"]: op for op in sc["operations"]}
        act_by_op = {a["operation_id"]: a for a in ev.candidate.assignments}
        for imm_id in in_prog_gt["immutable_operation_ids"]:
            assert act_by_op[imm_id]["start_min"] == orig_by_op[imm_id]["start_min"]
            assert act_by_op[imm_id]["bay_id"] == orig_by_op[imm_id]["bay_id"]
            assert act_by_op[imm_id]["technician_id"] == orig_by_op[imm_id]["technician_id"]


def test_supplier_and_inventory_truth_rejects_out_of_stock():
    prov = DatasetProvider(profile="advanced_synthetic")
    gt_list = json.loads((prov.data_root / "ground_truth" / "ground_truth_index.json").read_text(encoding="utf-8"))
    oos_gt = next(g for g in gt_list if g["expected_infeasible"])
    sc = prov.load_advanced_scenario(oos_gt["scenario_id"])

    svc = RecoveryApplicationService()
    snap = svc.build_snapshot(tenant_id="tenant-demo", rooftop_id="roof-demo", state=sc, baseline_state=sc)
    for strat in (PlannerStrategy.BASELINE, PlannerStrategy.V4_ENSEMBLE):
        ev = svc.evaluate(snap, PlannerOptions(strategy=strat, allow_fallback=False))
        assert ev.candidate.feasible is False
        assert ev.validation.valid is False


def test_concurrent_recovery_commits_via_v1_kernel():
    with tempfile.TemporaryDirectory() as td:
        store = Store(Path(td) / "conc.db")
        c = TestClient(create_app(store))
        p1 = c.post("/api/v1/recovery/proposals?planner_strategy=v4_ensemble").json()
        p2 = c.post("/api/v1/recovery/proposals?planner_strategy=baseline").json()

        r1 = c.post(
            f"/api/v1/proposals/{p1['proposal_id']}/approve",
            json={"decision": "APPROVE", "reason": "Concurrent winner commit", "idempotency_key": "conc-win-1"},
        )
        assert r1.status_code == 200 and r1.json()["committed"] is True
        outbox_snapshot = store.replay("tenant-demo", "S-MATH-01")["outbox"]

        r2 = c.post(
            f"/api/v1/proposals/{p2['proposal_id']}/approve",
            json={"decision": "APPROVE", "reason": "Concurrent stale loser", "idempotency_key": "conc-lose-2"},
        )
        assert r2.status_code == 409
        assert r2.json()["detail"]["code"] == "STALE_READ_SET"
        assert store.replay("tenant-demo", "S-MATH-01")["outbox"] == outbox_snapshot
