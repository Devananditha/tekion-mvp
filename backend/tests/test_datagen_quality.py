from __future__ import annotations

import json
from pathlib import Path

from app.datagen.generator import (
    build_day,
    build_hero_day,
    build_year,
    compute_config_hash,
    compute_dataset_hash,
    load_config,
)
from app.datagen.validate import (
    validate_config_evidence_tags,
    validate_fixture,
    validate_sources_registry,
)

ROOT = Path(__file__).resolve().parents[2]


def test_source_registry_and_config_evidence_tags_are_valid_and_honest():
    cfg = load_config()
    assert validate_config_evidence_tags(cfg) == []

    sources_path = ROOT / "data" / "sources.yaml"
    assert sources_path.exists()
    assert validate_sources_registry(sources_path) == []

    # J.D. Power US study must be explicitly marked US-derived prior, never Indian observation.
    sources_text = sources_path.read_text(encoding="utf-8")
    assert "url_verified: false" in sources_text
    assert 'licence_terms: "unknown"' in sources_text
    assert "US-derived prior" in sources_text
    assert cfg["disruption_model"]["parts_stall_prior"]["evidence_tag"] == "DERIVED"


def test_deterministic_day_and_year_reproducibility_and_three_disruption_families():
    for family in ("PARTS_DELAY", "TECH_ABSENCE", "BAY_OUTAGE"):
        day_a = build_day(20261101, disruption_family=family)
        day_b = build_day(20261101, disruption_family=family)
        assert json.dumps(day_a, sort_keys=True) == json.dumps(day_b, sort_keys=True)
        assert day_a["metadata"]["dataset_hash"] == day_b["metadata"]["dataset_hash"]
        assert day_a["metadata"]["config_hash"] == compute_config_hash(load_config())

        report = validate_fixture(day_a)
        assert report["valid"], report["errors"]
        assert report["counts"]["bays"] == 10
        assert report["counts"]["technicians"] == 16
        assert any(d["type"] == family for d in day_a["disruptions"])

    year_a = build_year(20260101)
    year_b = build_year(20260101)
    assert year_a["metadata"]["dataset_hash"] == year_b["metadata"]["dataset_hash"]
    assert year_a["working_days"] == 300
    assert 9000 <= year_a["summary"]["total_ros"] <= 12500
    assert len(year_a["holidays_skipped"]) > 0


def test_blr_hero_01_exported_fixture_and_data_quality_gate():
    hero_path = ROOT / "data" / "scenarios" / "blr_hero_01.json"
    report_path = ROOT / "data" / "DATA_QUALITY_REPORT.md"
    assert hero_path.exists()
    assert report_path.exists()

    hero = json.loads(hero_path.read_text(encoding="utf-8"))
    fresh_hero = build_hero_day()
    assert hero["metadata"]["dataset_hash"] == fresh_hero["metadata"]["dataset_hash"]
    assert hero["metadata"]["dataset_hash"] == compute_dataset_hash(hero)

    report = validate_fixture(hero)
    assert report["valid"], report["errors"]
    assert report["counts"]["repair_orders"] == 31
    assert report["counts"]["bays"] == 10
    assert report["counts"]["technicians"] == 16
    assert report["counts"]["staleness_tagged_offers"] >= 1
    assert hero["metadata"]["currency"] == "INR"
    assert hero["metadata"]["day_name"] == "Wednesday"

    # Hero invariants: heavy-bay +180 min part slip on 16:00 promise + cascading 11:15 tech absence.
    disruption_types = {d["type"]: d for d in hero["disruptions"]}
    assert disruption_types["PARTS_DELAY"]["delay_min"] == 180
    assert disruption_types["TECH_ABSENCE"]["observed_at_min"] == 675
    assert disruption_types["TECH_ABSENCE"]["target"] == "T-12"

    crit_ro = next(o for o in hero["repair_orders"] if o["priority"] == "CRITICAL")
    assert crit_ro["bay_id"] == "B-08"
    assert crit_ro["promise_min"] == 960
    assert len(crit_ro["operation_ids"]) == 3

    # Verify eligible hotshot + multiple typed supplier rejections (including tagged stale quote).
    offers = {o["supplier_id"]: o for o in hero["supplier_offers"]}
    assert offers["SUP-BLR-HOTSHOT"]["rejection_reasons"] == []
    assert 800 <= offers["SUP-BLR-HOTSHOT"]["freight_inr"] <= 2500
    assert "FITMENT_MISMATCH_OR_UNKNOWN" in offers["SUP-BLR-LOCAL-FITFAIL"]["rejection_reasons"]
    assert offers["SUP-BLR-LOCAL-STALE"]["staleness_tagged"] is True
    assert "QUOTE_EXPIRED" in offers["SUP-BLR-LOCAL-STALE"]["rejection_reasons"]
    assert "RECEIVING_WINDOW_INFEASIBLE" in offers["SUP-BLR-REGIONAL-DEPOT"]["rejection_reasons"]


def test_validator_catches_cycle_pii_and_mixed_currency():
    sample = build_day(20261102, disruption_family="PARTS_DELAY")
    # 1. Cycle detection
    cyclic = json.loads(json.dumps(sample))
    multi = [op for op in cyclic["operations"] if op["dependencies"]]
    first_ro_ops = [op for op in cyclic["operations"] if op["repair_order_id"] == multi[0]["repair_order_id"]]
    first_ro_ops[0]["dependencies"] = [first_ro_ops[-1]["operation_id"]]
    cyclic["metadata"]["dataset_hash"] = compute_dataset_hash(cyclic)
    res_cycle = validate_fixture(cyclic)
    assert not res_cycle["valid"]
    assert any("cycle" in e.lower() for e in res_cycle["errors"])

    # 2. Mixed USD currency marker inside INR fixture must fail.
    mixed = json.loads(json.dumps(sample))
    mixed["repair_orders"][0]["gross_usd"] = 100.0
    mixed["metadata"]["dataset_hash"] = compute_dataset_hash(mixed)
    res_mixed = validate_fixture(mixed)
    assert not res_mixed["valid"]
    assert any("Mixed USD" in e for e in res_mixed["errors"])

    # 3. PII rejection (real email / Indian plate / mobile)
    pii = json.loads(json.dumps(sample))
    pii["technicians"][0]["name"] = "person@example.com"
    pii["metadata"]["dataset_hash"] = compute_dataset_hash(pii)
    res_pii = validate_fixture(pii)
    assert not res_pii["valid"]
    assert any("PII" in e for e in res_pii["errors"])


def test_s_math_01_golden_fixture_remains_untouched_and_usd():
    s_math_path = ROOT / "data" / "scenario.json"
    s_math = json.loads(s_math_path.read_text(encoding="utf-8"))
    assert s_math["scenario_id"] == "S-MATH-01"
    assert s_math["state_version"] == 42
    assert len(s_math["repair_orders"]) == 6
    assert "gross_usd" in s_math["repair_orders"][0]
