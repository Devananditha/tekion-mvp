from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from app.main import create_app
from app.services.store import Store


@pytest.fixture()
def client(tmp_path):
    store = Store(tmp_path / "w7_test.db")
    app = create_app(store)
    return TestClient(app), store


def test_w7_benchmark_runner_produces_non_collapsed_paired_stats():
    """Paired benchmark across seeds per family shows genuine variance and retains infeasible/fallback counts."""
    from app.services.benchmark import run_paired_benchmark

    mini = run_paired_benchmark(seeds_per_family=3, base_seed=20261201, time_limit_sec=5.0)
    assert mini["seeds_per_family"] == 3
    assert mini["total_scenarios"] == 12
    assert set(mini["families"].keys()) == {"PARTS_DELAY", "TECH_ABSENCE", "BAY_OUTAGE", "COMPOUND_MULTI_FAULT"}
    assert mini["config_hash"]
    assert mini["generator_version"]
    assert mini["ortools_version"]
    assert "scripts/run_benchmark.py" in mini["rerun_command"]
    assert "no confidence interval" in mini["statistical_disclaimer"].lower()

    # Check genuine non-collapsed variance across scenarios/seeds
    all_late_mins = []
    for fam, fam_data in mini["families"].items():
        assert fam_data["denominator_scenarios"] == 3
        assert len(fam_data["seeds"]) == 3
        planners = fam_data["planners"]
        assert set(planners.keys()) == {"FIFO", "EDD", "CP_SAT_NO_SOURCING", "PRAVEX_INTEGRATED"}
        for p_name, stats in planners.items():
            assert stats["feasible_count"] + stats["infeasible_count"] + stats["error_count"] == 3
            assert "fallback_count" in stats
            assert "weighted_lateness_min" in stats
            assert set(stats["weighted_lateness_min"].keys()) >= {"mean", "median", "p90", "min", "max", "n"}
        all_late_mins.extend(r["planners"]["FIFO"]["weighted_lateness_min"] for r in fam_data["per_seed_rows"] if r["planners"]["FIFO"]["status"] == "FEASIBLE")

    assert len(all_late_mins) >= 3
    assert len(set(all_late_mins)) >= 2, "Benchmark collapsed to one identical numeric outcome"


def test_w7_persisted_120_seed_benchmark_artifact_and_api(client):
    """Persisted data/benchmark_results.json contains 30 seeds/family (120 total) and matches /api/v1/benchmark/report."""
    c, _ = client
    root = Path(__file__).resolve().parents[2]
    report_path = root / "data" / "benchmark_results.json"
    assert report_path.exists(), "Run scripts/run_benchmark.py to generate persisted 120-seed benchmark results"

    persisted = json.loads(report_path.read_text(encoding="utf-8"))
    assert persisted["seeds_per_family"] == 30
    assert persisted["total_scenarios"] == 120
    for fam in ("PARTS_DELAY", "TECH_ABSENCE", "BAY_OUTAGE", "COMPOUND_MULTI_FAULT"):
        fam_block = persisted["families"][fam]
        assert fam_block["denominator_scenarios"] == 30
        assert len(fam_block["seeds"]) == 30
        for p in ("FIFO", "EDD", "CP_SAT_NO_SOURCING", "PRAVEX_INTEGRATED"):
            st = fam_block["planners"][p]
            assert st["feasible_count"] + st["infeasible_count"] + st["error_count"] == 30

    resp = c.get("/api/v1/benchmark/report")
    assert resp.status_code == 200
    assert resp.json()["total_scenarios"] == 120

    dist = c.get("/api/v1/datagen/distributions")
    assert dist.status_code == 200
    djson = dist.json()
    assert djson["synthetic"] is True
    assert djson["days_sampled"] == 300
    assert len(djson["ro_mix"]) >= 5
    assert len(djson["duration_buckets"]) >= 3
    assert len(djson["supply_lanes"]) >= 4


def test_w7_impact_calculator_accounting_rules_and_stage2_reconciliation(client):
    """Enforces zero backfill => INR 0 capacity value, recurring vs setup separation, zero double-count, and Stage 2 match."""
    from app.services.impact import calculate_impact

    c, _ = client

    # 1. Stage 2 reference (15,000 ROs, 5% stall = 750, 100% backfill, 0 recurring placeholder) matches 2.96L / 3.91L / 6.24L
    s2 = calculate_impact(preset="stage2_reference")
    assert s2["currency"] == "INR"
    assert s2["label"] == "Modelled opportunity value (unvalidated)"
    assert s2["assumptions"]["stall_events_per_year"] == 750
    assert s2["financial_model"]["recovery_only_net_inr"] == 296000
    assert s2["financial_model"]["plus_tech_absence_net_inr"] == 391000
    assert s2["financial_model"]["all_levers_gross_inr"] == 624000

    # 2. Zero backfill => recovered capacity value MUST be exactly 0
    zero_bf = calculate_impact(preset="w1_base", paid_work_backfill_pct=0.0)
    assert zero_bf["financial_model"]["capacity_opportunity_value_inr"] == 0
    assert zero_bf["financial_model"]["tech_absence_capacity_value_inr"] == 0

    # 3. Recurring cost subtracts from net; setup cost stays strictly separate
    with_costs = calculate_impact(
        preset="w1_base",
        paid_work_backfill_pct=100.0,
        recurring_software_cost_inr=120000.0,
        one_time_setup_cost_inr=85000.0,
    )
    fm = with_costs["financial_model"]
    assert fm["recurring_software_cost_inr"] == 120000
    assert fm["one_time_setup_cost_inr"] == 85000
    assert fm["net_modelled_opportunity_value_inr"] == fm["all_levers_gross_inr"] - 120000
    assert fm["double_counting_check"] == "ONE_LEVER_PER_RECOVERED_HOUR"

    # 4. Operational metrics appear explicitly before financial proxies
    assert with_costs["operational_outcomes"]["broken_promises_prevented_per_day"] > 0
    assert with_costs["operational_outcomes"]["broken_promises_prevented_per_year"] > 0
    assert "reusable_guard_upside" in with_costs

    # 5. API endpoint POST /api/v1/impact/calculate works identically
    api_resp = c.post(
        "/api/v1/impact/calculate",
        json={
            "preset": "w1_base",
            "paid_work_backfill_pct": 0.0,
            "recurring_software_cost_inr": 100000.0,
            "one_time_setup_cost_inr": 50000.0,
        },
    )
    assert api_resp.status_code == 200
    assert api_resp.json()["financial_model"]["capacity_opportunity_value_inr"] == 0
