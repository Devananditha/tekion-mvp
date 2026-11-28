from __future__ import annotations

import json
from pathlib import Path
import time

from fastapi.testclient import TestClient
import pytest

from app.datagen.generator import build_day
from app.datagen.validate import validate_fixture
from app.main import create_app
from app.services.baselines import run_baseline_comparison
from app.services.store import Store


@pytest.fixture()
def client(tmp_path):
    store = Store(tmp_path / "pack1_test.db")
    app = create_app(store)
    return TestClient(app), store


# ---------------------------------------------------------------------------
# 1. COMPOUND_MULTI_FAULT Generator & Multi-Part Benchmark
# ---------------------------------------------------------------------------


def test_compound_multi_fault_generator_regimes_validate_cleanly():
    # seed % 30 < 15 -> simultaneous PARTS_DELAY + TECH_ABSENCE (non-stockout seed 20264220 -> 20264220 % 30 = 0!)
    # Check both regimes explicitly across seeds 20264201..20264230 boundaries:
    seed_tech_combo = 20264220  # 20264220 % 30 == 0 (< 15)
    day_combo = build_day(seed_tech_combo, disruption_family="COMPOUND_MULTI_FAULT")
    rep_combo = validate_fixture(day_combo)
    assert rep_combo["valid"], rep_combo["errors"]
    types_combo = {d["type"] for d in day_combo["disruptions"]}
    assert types_combo == {"PARTS_DELAY", "TECH_ABSENCE"}

    # seed % 30 >= 15 -> 2 distinct PARTS_DELAY events across 2 distinct repair orders
    seed_two_parts = 20264206  # 20264206 % 30 == 16 (>= 15, non-stockout)
    day_two = build_day(seed_two_parts, disruption_family="COMPOUND_MULTI_FAULT")
    rep_two = validate_fixture(day_two)
    assert rep_two["valid"], rep_two["errors"]
    part_delays = [d for d in day_two["disruptions"] if d["type"] == "PARTS_DELAY"]
    assert len(part_delays) == 2
    assert len({d["target"] for d in part_delays}) == 2
    assert len({d["part_id"] for d in part_delays}) == 2

    # Ensure PRAVEX_INTEGRATED solves and passes C1-C7 via multi-part sourcing on two-part seed
    comp = run_baseline_comparison(day_two, stage_time_limit_sec=1.5, total_time_limit_sec=5.0)
    assert comp["planners"]["PRAVEX_INTEGRATED"]["status"] == "FEASIBLE"
    assert comp["planners"]["PRAVEX_INTEGRATED"]["verification_verdict"] == "PASS"


def test_paired_benchmark_supports_120_seeds_and_4_families(client):
    from app.services.benchmark import DISRUPTION_FAMILIES, run_paired_benchmark

    assert DISRUPTION_FAMILIES == ("PARTS_DELAY", "TECH_ABSENCE", "BAY_OUTAGE", "COMPOUND_MULTI_FAULT")
    mini = run_paired_benchmark(seeds_per_family=2, base_seed=20261201, time_limit_sec=5.0)
    assert mini["seeds_per_family"] == 2
    assert mini["total_scenarios"] == 8
    assert set(mini["families"].keys()) == set(DISRUPTION_FAMILIES)

    root = Path(__file__).resolve().parents[2]
    report_path = root / "data" / "benchmark_results.json"
    assert report_path.exists()
    persisted = json.loads(report_path.read_text(encoding="utf-8"))
    assert persisted["seeds_per_family"] == 30
    assert persisted["total_scenarios"] == 120
    assert set(persisted["families"].keys()) == set(DISRUPTION_FAMILIES)
    cmf = persisted["families"]["COMPOUND_MULTI_FAULT"]
    assert cmf["denominator_scenarios"] == 30
    assert cmf["seeds"][0] == 20264201
    assert cmf["seeds"][-1] == 20264230
    # Honest stockouts mean PRAVEX_INTEGRATED is strictly < 30/30 while outperforming baselines
    pravex_feas = cmf["planners"]["PRAVEX_INTEGRATED"]["feasible_count"]
    fifo_feas = cmf["planners"]["FIFO"]["feasible_count"]
    assert 18 <= pravex_feas < 30
    assert pravex_feas > fifo_feas

    c, _ = client
    resp = c.get("/api/v1/benchmark/report")
    assert resp.status_code == 200
    assert resp.json()["total_scenarios"] == 120


# ---------------------------------------------------------------------------
# 2. 30-Day Sequential Carryover Simulation (FIFO vs PRAVEX_INTEGRATED)
# ---------------------------------------------------------------------------


def test_30_day_carryover_simulation_and_api_contract(client):
    from app.services.carryover import run_carryover_simulation

    mini_sim = run_carryover_simulation(days=5, base_seed=20260501, stage_time_limit_sec=1.5)
    assert mini_sim["days_simulated"] == 5
    assert len(mini_sim["timeline"]) == 5

    c, _ = client
    resp = c.get("/api/v1/benchmark/carryover")
    assert resp.status_code == 200
    data = resp.json()
    assert data["days_simulated"] == 30
    assert 950 <= data["total_ros_processed"] <= 1050
    assert len(data["timeline"]) == 30
    for key in ("total_carryover_ros", "peak_daily_carryover_wip", "multi_day_late_promises", "cumulative_blocked_bay_hours"):
        assert key in data["fifo"]
        assert key in data["pravex_integrated"]
    assert data["pravex_integrated"]["total_carryover_ros"] < data["fifo"]["total_carryover_ros"]
    assert data["pravex_integrated"]["cumulative_blocked_bay_hours"] < data["fifo"]["cumulative_blocked_bay_hours"]


# ---------------------------------------------------------------------------
# 3. 300 Working-Day (~9,900 ROs) Distributions Calibration & Fast Latency
# ---------------------------------------------------------------------------


def test_300_day_distributions_calibration_and_latency(client):
    c, _ = client
    for endpoint in ("/api/v1/distributions", "/api/v1/datagen/distributions"):
        t0 = time.perf_counter()
        resp = c.get(endpoint)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        assert resp.status_code == 200
        body = resp.json()
        assert body["days_sampled"] == 300
        assert body["sample_days"] == 300
        assert 9000 <= body["total_ros"] <= 12500
        assert body["total_sample_ros"] == body["total_ros"]
        assert body["total_stalls"] > 100
        sq = body["delay_shock_quantiles"]
        assert set(sq.keys()) >= {"min", "p10", "p50", "p90", "max", "n"}
        assert sq["min"] <= sq["p10"] <= sq["p50"] <= sq["p90"] <= sq["max"]
        assert elapsed_ms < 250.0  # fast cached/persisted read
