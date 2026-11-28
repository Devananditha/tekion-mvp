# PRAVEX W1 Data-Quality & Calibration Report

> **Evidence boundary:** `SYNTHETIC DATA — DEMONSTRATION ONLY`. Generated from `backend/app/datagen/config.yaml` and `data/sources.yaml`.
> Real dealer DMS rate cards, Indian stall rates, and supplier lead-time distributions are not publicly available; parameters tagged `ASSUMPTION` or `DERIVED` (US J.D. Power prior) await W9 dealer discovery.

## Provenance & Determinism Checksums

| Artifact | Value |
|---|---|
| Rooftop | `Metro Auto Group — Rooftop #01, Whitefield, Bengaluru` |
| Hero scenario | `BLR-HERO-01` (`data/scenarios/blr_hero_01.json`, `currency: INR`) |
| S-MATH-01 golden fixture | Preserved untouched (`data/scenario.json`, `currency: USD`) |
| `generator_version` | `1.0.0` |
| Hero `seed` | `20261125` |
| `config_hash` | `98bbbd68d8ebb45262041e72c6f55b335dba1f9a654434bb65c3f67f710ebbc7` |
| Hero `dataset_hash` | `67329a1ba1d5e3bc80c7b6b9dd4249c997d8054ed3c357a0e6f8be0a313c69c3` |
| Year `seed` (`300` working days) | `20260101` |
| Year `dataset_hash` | `ad18aec95ba281219a26844b02162d078f8724f3bc6982624264d0746c7b2b3b` |
| Quality gate verdict | **PASS (0 errors)** |

## BLR-HERO-01 Entity & Gate Counts

| Check / Entity | Count | Notes |
|---|---:|---|
| Repair orders | 31 | Exact Wednesday morning hero fleet |
| Multi-operation chained ROs | 23 | Non-express ROs carry 2–3 acyclic ops (`DAG` verified) |
| Operations | 67 | Zero bay or technician baseline overlaps |
| Bays | 10 | 7 general, 1 heavy/HV (`B-08`), 1 tyre/align (`B-09`), 1 express (`B-10`) |
| Technicians | 16 | Synthetic initials + IDs only (zero PII) |
| Tokenised vehicles | 31 | Fictional nameplates (`veh-blr-*`), zero VINs/plates |
| Parts / Stock rows | 6 / 6 | Non-negative stock & INR unit costs |
| Supplier offers | 5 | 1 eligible hotshot courier + 4 typed rejections |
| Tagged stale quotes | 1 | Explicitly tagged (`staleness_tagged: true`, `fresh: false`) |
| Disruptions | 2 | `+180 min` heavy-bay solenoid slip (`RO-BLR-014`) + `11:15` tech `T-12` absence |

## Distributions

### Repair-Order Mix (`BLR-HERO-01`, `n = 31`)

| Category | Count | Share |
|---|---:|---:|
| `brake_suspension` | 3 | 9.7% |
| `electrical_diagnostic` | 3 | 9.7% |
| `heavy_awd` | 1 | 3.2% |
| `periodic_service` | 17 | 54.8% |
| `running_repair` | 6 | 19.4% |
| `tyre_alignment` | 1 | 3.2% |

### Repair-Order Duration Distribution (`BLR-HERO-01`)

- **Min:** `50 min`
- **Median:** `105 min`
- **P90:** `150 min`
- **Max:** `180 min`

### Supply-Lane ETA & Rejection Matrix (`BLR-HERO-01`)

| Supplier ID | Lane | Freight | Lead P10 / P50 / P90 | Stale Tagged | Gate Status / Reasons |
|---|---|---:|---:|:---:|---|
| `SUP-BLR-HOTSHOT` | `HOTSHOT_COURIER` | INR 1850 | 105 / 120 / 150 min | no | ELIGIBLE |
| `SUP-BLR-LOCAL-FITFAIL` | `LOCAL_MARKET` | INR 650 | 150 / 180 / 360 min | no | FITMENT_MISMATCH_OR_UNKNOWN |
| `SUP-BLR-LOCAL-STALE` | `LOCAL_MARKET` | INR 920 | 150 / 180 / 360 min | YES | QUOTE_EXPIRED, STALE_SUPPLIER_DATA |
| `SUP-BLR-REGIONAL-DEPOT` | `OEM_REGIONAL_DEPOT` | INR 450 | 1200 / 1440 / 2880 min | no | RECEIVING_WINDOW_INFEASIBLE, EXCEEDS_OPERATING_HOURS_OR_HARD_CONSTRAINTS |
| `SUP-BLR-CENTRAL-DEPOT` | `CENTRAL_DEPOT` | INR 250 | 3600 / 4320 / 8640 min | no | GEOGRAPHICALLY_INFEASIBLE, RECEIVING_WINDOW_INFEASIBLE |

## Full Working-Year Twin Summary (`build_year(seed=20260101)`)

- **Working days simulated:** `300` (Mon–Sat minus `4` configured Karnataka holidays)
- **Total ROs:** `9946` (`avg 33.15 ROs/working day`, vs `10,000–12,000` target base band; Stage 2 `15,000` retained as high sensitivity case)
- **Simulated parts stalls:** `341` (`realized_stall_rate = 0.0343`, driven by `0.035` US-derived prior; Stage 2 `0.05` kept as sensitivity point)
- **Technician absences:** `22` (~1 per 15 working days assumption)
- **Bay outages:** `9` (~1 per 40 working days assumption)
