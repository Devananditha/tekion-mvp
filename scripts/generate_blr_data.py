from __future__ import annotations

import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.datagen.generator import build_hero_day, build_year, compute_config_hash, load_config  # noqa: E402
from app.datagen.validate import (  # noqa: E402
    validate_config_evidence_tags,
    validate_fixture,
    validate_sources_registry,
)


def main() -> None:
    cfg = load_config()
    cfg_errors = validate_config_evidence_tags(cfg)
    src_errors = validate_sources_registry(ROOT / "data" / "sources.yaml")
    if cfg_errors or src_errors:
        raise SystemExit(f"Validation failed: cfg={cfg_errors}, src={src_errors}")

    hero = build_hero_day(cfg)
    hero_report = validate_fixture(hero)
    if not hero_report["valid"]:
        raise SystemExit(f"BLR-HERO-01 failed quality gate: {hero_report['errors']}")

    year_data = build_year(20260101, config=cfg)

    hero_out = ROOT / "data" / "scenarios" / "blr_hero_01.json"
    hero_out.parent.mkdir(parents=True, exist_ok=True)
    hero_out.write_text(json.dumps(hero, indent=2), encoding="utf-8")

    counts = hero_report["counts"]
    dist = hero_report["distributions"]
    dur = dist["ro_duration_min"]
    yr_sum = year_data["summary"]

    mix_rows = "\n".join(
        f"| `{cat}` | {cnt} | {cnt / counts['repair_orders'] * 100:.1f}% |"
        for cat, cnt in sorted(dist["ro_mix_counts"].items())
    )
    lane_rows = "\n".join(
        f"| `{row['supplier_id']}` | `{row['lane']}` | INR {row['freight_inr']:.0f} | "
        f"{row['lead_p10_min']} / {row['lead_p50_min']} / {row['lead_p90_min']} min | "
        f"{'YES' if row['staleness_tagged'] else 'no'} | "
        f"{', '.join(row['rejection_reasons']) if row['rejection_reasons'] else 'ELIGIBLE'} |"
        for row in dist["lane_etas"]
    )

    md = f"""# PRAVEX W1 Data-Quality & Calibration Report

> **Evidence boundary:** `SYNTHETIC DATA — DEMONSTRATION ONLY`. Generated from `backend/app/datagen/config.yaml` and `data/sources.yaml`.
> Real dealer DMS rate cards, Indian stall rates, and supplier lead-time distributions are not publicly available; parameters tagged `ASSUMPTION` or `DERIVED` (US J.D. Power prior) await W9 dealer discovery.

## Provenance & Determinism Checksums

| Artifact | Value |
|---|---|
| Rooftop | `{hero['metadata']['rooftop_name']}` |
| Hero scenario | `BLR-HERO-01` (`data/scenarios/blr_hero_01.json`, `currency: INR`) |
| S-MATH-01 golden fixture | Preserved untouched (`data/scenario.json`, `currency: USD`) |
| `generator_version` | `{cfg['generator_version']}` |
| Hero `seed` | `{hero['metadata']['seed']}` |
| `config_hash` | `{compute_config_hash(cfg)}` |
| Hero `dataset_hash` | `{hero['metadata']['dataset_hash']}` |
| Year `seed` (`300` working days) | `{year_data['metadata']['seed']}` |
| Year `dataset_hash` | `{year_data['metadata']['dataset_hash']}` |
| Quality gate verdict | **PASS (0 errors)** |

## BLR-HERO-01 Entity & Gate Counts

| Check / Entity | Count | Notes |
|---|---:|---|
| Repair orders | {counts['repair_orders']} | Exact Wednesday morning hero fleet |
| Multi-operation chained ROs | {counts['chained_multi_op_ros']} | Non-express ROs carry 2–3 acyclic ops (`DAG` verified) |
| Operations | {counts['operations']} | Zero bay or technician baseline overlaps |
| Bays | {counts['bays']} | 7 general, 1 heavy/HV (`B-08`), 1 tyre/align (`B-09`), 1 express (`B-10`) |
| Technicians | {counts['technicians']} | Synthetic initials + IDs only (zero PII) |
| Tokenised vehicles | {counts['vehicles']} | Fictional nameplates (`veh-blr-*`), zero VINs/plates |
| Parts / Stock rows | {counts['parts']} / {counts['stock_rows']} | Non-negative stock & INR unit costs |
| Supplier offers | {counts['supplier_offers']} | 1 eligible hotshot courier + 4 typed rejections |
| Tagged stale quotes | {counts['staleness_tagged_offers']} | Explicitly tagged (`staleness_tagged: true`, `fresh: false`) |
| Disruptions | {counts['disruptions']} | `+180 min` heavy-bay solenoid slip (`RO-BLR-014`) + `11:15` tech `T-12` absence |

## Distributions

### Repair-Order Mix (`BLR-HERO-01`, `n = {counts['repair_orders']}`)

| Category | Count | Share |
|---|---:|---:|
{mix_rows}

### Repair-Order Duration Distribution (`BLR-HERO-01`)

- **Min:** `{dur['min']} min`
- **Median:** `{dur['median']} min`
- **P90:** `{dur['p90']} min`
- **Max:** `{dur['max']} min`

### Supply-Lane ETA & Rejection Matrix (`BLR-HERO-01`)

| Supplier ID | Lane | Freight | Lead P10 / P50 / P90 | Stale Tagged | Gate Status / Reasons |
|---|---|---:|---:|:---:|---|
{lane_rows}

## Full Working-Year Twin Summary (`build_year(seed=20260101)`)

- **Working days simulated:** `{year_data['working_days']}` (Mon–Sat minus `{len(year_data['holidays_skipped'])}` configured Karnataka holidays)
- **Total ROs:** `{yr_sum['total_ros']}` (`avg {yr_sum['avg_ros_per_working_day']} ROs/working day`, vs `10,000–12,000` target base band; Stage 2 `15,000` retained as high sensitivity case)
- **Simulated parts stalls:** `{yr_sum['total_parts_stalls']}` (`realized_stall_rate = {yr_sum['realized_stall_rate']}`, driven by `0.035` US-derived prior; Stage 2 `0.05` kept as sensitivity point)
- **Technician absences:** `{yr_sum['total_tech_absences']}` (~1 per 15 working days assumption)
- **Bay outages:** `{yr_sum['total_bay_outages']}` (~1 per 40 working days assumption)
"""
    report_out = ROOT / "data" / "DATA_QUALITY_REPORT.md"
    report_out.write_text(md, encoding="utf-8")
    print(f"Wrote {hero_out} (dataset_hash={hero['metadata']['dataset_hash']})")
    print(f"Wrote {report_out}")


if __name__ == "__main__":
    main()
