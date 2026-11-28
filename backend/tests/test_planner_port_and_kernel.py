from __future__ import annotations

import json
from pathlib import Path
import tempfile

from fastapi.testclient import TestClient

from app.main import create_app
from app.planning import PlannerOptions, PlannerStrategy, RecoveryApplicationService
from app.planning.benchmark_v4_paired import run_v4_paired_benchmark
from app.services.store import Store


def _make_client():
    td = tempfile.TemporaryDirectory()
    db_path = Path(td.name) / "test.db"
    store = Store(db_path)
    app = create_app(store)
    return TestClient(app), store, td


def test_baseline_and_v4_planners_produce_verified_candidates_on_s_math_01():
    client, store, td = _make_client()
    try:
        state = store.get_state("tenant-demo")
        base_state = store.get_baseline_state("tenant-demo")
        svc = RecoveryApplicationService()
        snap = svc.build_snapshot(
            tenant_id="tenant-demo",
            rooftop_id="roof-demo",
            state=state,
            baseline_state=base_state,
        )

        ev_base = svc.evaluate(snap, PlannerOptions(strategy=PlannerStrategy.BASELINE))
        assert ev_base.candidate.feasible is True
        assert ev_base.validation.valid is True
        assert ev_base.candidate.input_snapshot_hash == snap.snapshot_hash

        for strat in (PlannerStrategy.V4_HEURISTIC, PlannerStrategy.V4_ENSEMBLE):
            ev_v4 = svc.evaluate(snap, PlannerOptions(strategy=strat, allow_fallback=False))
            assert ev_v4.candidate.feasible is True, f"{strat} infeasible: {ev_v4.candidate.reason}"
            assert ev_v4.validation.valid is True, f"{strat} violations: {ev_v4.validation.violations}"
            assert ev_v4.candidate.input_snapshot_hash == snap.snapshot_hash
            assert ev_v4.validation.validation_hash
    finally:
        td.cleanup()


def test_v4_planner_works_on_blr_hero_01_multi_op_dag():
    client, store, td = _make_client()
    try:
        state = store.reset_demo("tenant-demo", "BLR-HERO-01")
        base_state = store.get_baseline_state("tenant-demo")
        svc = RecoveryApplicationService()
        snap = svc.build_snapshot(
            tenant_id="tenant-demo",
            rooftop_id="roof-demo",
            state=state,
            baseline_state=base_state,
        )
        ev = svc.evaluate(snap, PlannerOptions(strategy=PlannerStrategy.V4_ENSEMBLE, allow_fallback=True))
        assert ev.candidate.feasible is True
        assert ev.validation.valid is True
        assert len(ev.candidate.assignments) == len(state["operations"])
    finally:
        td.cleanup()


def test_evaluate_and_shadow_compare_have_zero_side_effects():
    client, store, td = _make_client()
    try:
        before_state = client.get("/api/v1/state").json()
        before_outbox = store.replay("tenant-demo", "S-MATH-01")["outbox"]

        ev_resp = client.post(
            "/api/v1/recovery/evaluate",
            json={"planner_strategy": "v4_ensemble", "time_limit_sec": 2.0},
        )
        assert ev_resp.status_code == 200, ev_resp.text
        ev_data = ev_resp.json()
        assert ev_data["candidate"]["feasible"] is True
        assert ev_data["validation"]["valid"] is True

        cmp_resp = client.get("/api/v1/recovery/shadow-compare?planner_strategy=v4_ensemble")
        assert cmp_resp.status_code == 200, cmp_resp.text
        cmp_data = cmp_resp.json()
        assert cmp_data["comparison"]["baseline_feasible"] is True
        assert cmp_data["comparison"]["v4_feasible"] is True

        after_state = client.get("/api/v1/state").json()
        after_outbox = store.replay("tenant-demo", "S-MATH-01")["outbox"]
        assert after_state["state_version"] == before_state["state_version"]
        assert after_state["snapshot_hash"] == before_state["snapshot_hash"]
        assert after_outbox == before_outbox
    finally:
        td.cleanup()


def test_v4_proposal_commits_through_v1_kernel_and_rejects_stale_contender():
    client, store, td = _make_client()
    try:
        p1 = client.post("/api/v1/recovery/proposals?planner_strategy=v4_ensemble")
        assert p1.status_code == 200, p1.text
        prop1 = p1.json()
        assert prop1["recovery"]["planner_strategy"] in {"v4_ensemble", "baseline"}
        assert prop1["recovery"]["validation_hash"]
        assert prop1["recovery"]["input_snapshot_hash"] == prop1["read_set"]["snapshot_hash"]

        # Contending proposal from same snapshot
        p2 = client.post("/api/v1/recovery/proposals?planner_strategy=baseline")
        assert p2.status_code == 200, p2.text
        prop2 = p2.json()

        # Verify and commit p1 via V1 Promise Kernel
        v1 = client.post(f"/api/v1/proposals/{prop1['proposal_id']}/verify")
        assert v1.status_code == 200
        assert v1.json()["verdict"] == "PASS"

        a1 = client.post(
            f"/api/v1/proposals/{prop1['proposal_id']}/approve",
            json={"decision": "APPROVE", "reason": "V4 candidate verified through V1 kernel", "idempotency_key": "v4-commit-001"},
        )
        assert a1.status_code == 200, a1.text
        assert a1.json()["committed"] is True
        outbox_after_first = store.replay("tenant-demo", "S-MATH-01")["outbox"]

        # Stale contender p2 must fail with 409 and emit zero outbox events
        a2 = client.post(
            f"/api/v1/proposals/{prop2['proposal_id']}/approve",
            json={"decision": "APPROVE", "reason": "Stale contender", "idempotency_key": "v4-commit-002"},
        )
        assert a2.status_code == 409
        assert a2.json()["detail"]["code"] == "STALE_READ_SET"
        assert store.replay("tenant-demo", "S-MATH-01")["outbox"] == outbox_after_first
    finally:
        td.cleanup()


def test_v4_paired_benchmark_runs_through_planner_port():
    with tempfile.TemporaryDirectory() as td:
        jsonl = Path(td) / "paired.jsonl"
        report = run_v4_paired_benchmark(seeds_per_family=1, time_limit_sec=1.5, jsonl_path=jsonl)
        assert report["total_scenarios"] == 3
        lines = [json.loads(line) for line in jsonl.read_text(encoding="utf-8").splitlines() if line.strip()]
        assert len(lines) == 6
        assert {r["planner"] for r in lines} == {"baseline", "v4_ensemble"}
        for strat in ("baseline", "v4_ensemble"):
            assert report["summary"][strat]["denominator"] == 3
