# PRAVEX W7 — 90-Seed Paired Synthetic Benchmark Report

> **SYNTHETIC DATA — DEMONSTRATION ONLY** — Synthetic paired-seed simulation benchmark only. No confidence intervals are computed and no statistical inference to live dealership populations is claimed.

## Provenance & Reproducibility

- **Benchmark ID:** `PRAVEX-W7-90-SEED-PAIRED`
- **Currency:** `INR`
- **Total Paired Scenarios:** `90` (`30` seeds x `3` disruption families)
- **Generator Version:** `1.0.0`
- **Config SHA-256 (`backend/app/datagen/config.yaml`):** `98bbbd68d8ebb45262041e72c6f55b335dba1f9a654434bb65c3f67f710ebbc7`
- **Python / Platform:** `3.11.4` on `Windows-10-10.0.26300-SP0`
- **OR-Tools Version:** `9.15.6755`
- **CP-SAT Solver Time Limit:** `5.0 s`
- **Measured Total Wall Runtime:** `69.18 s`
- **Exact Rerun Command:** `python scripts/run_benchmark.py`

## Per-Family Results (Mean / Median / P90 across Feasible Denominators; Infeasible & Fallback Counts Included)

### Disruption Family: `PARTS_DELAY` (`n=30` seeds: `20261201..20261230`)

| Planner | Feasible / Denom | Infeasible | Fallback | Errors | Weighted Late Min (Mean / Med / P90) | On-Time % (Mean / Med / P90) | Blocked Bay Min (Mean / Med / P90) | Freight INR (Mean / Med / P90) |
|---|---:|---:|---:|---:|---|---|---|---|
| `FIFO` | `20/30` (66.7%) | 10 | 0 | 0 | 135.0 / 7.5 / 450.0 (n=20) | 98.03 / 98.5 / 100.0 (n=20) | 0.0 / 0.0 / 0.0 (n=20) | 0.0 / 0.0 / 0.0 (n=20) |
| `EDD` | `20/30` (66.7%) | 10 | 0 | 0 | 128.25 / 7.5 / 450.0 (n=20) | 98.34 / 98.5 / 100.0 (n=20) | 0.0 / 0.0 / 0.0 (n=20) | 0.0 / 0.0 / 0.0 (n=20) |
| `CP_SAT_NO_SOURCING` | `20/30` (66.7%) | 10 | 0 | 0 | 112.5 / 0.0 / 450.0 (n=20) | 98.95 / 100.0 / 100.0 (n=20) | 0.0 / 0.0 / 0.0 (n=20) | 0.0 / 0.0 / 0.0 (n=20) |
| `PRAVEX_INTEGRATED` | `30/30` (100.0%) | 0 | 0 | 0 | 0.0 / 0.0 / 0.0 (n=30) | 100.0 / 100.0 / 100.0 (n=30) | 0.0 / 0.0 / 0.0 (n=30) | 1665.0 / 1800.0 / 2250.0 (n=30) |

### Disruption Family: `TECH_ABSENCE` (`n=30` seeds: `20262201..20262230`)

| Planner | Feasible / Denom | Infeasible | Fallback | Errors | Weighted Late Min (Mean / Med / P90) | On-Time % (Mean / Med / P90) | Blocked Bay Min (Mean / Med / P90) | Freight INR (Mean / Med / P90) |
|---|---:|---:|---:|---:|---|---|---|---|
| `FIFO` | `24/30` (80.0%) | 6 | 0 | 0 | 34.17 / 0.0 / 150.0 (n=24) | 98.74 / 100.0 / 100.0 (n=24) | 0.0 / 0.0 / 0.0 (n=24) | 0.0 / 0.0 / 0.0 (n=24) |
| `EDD` | `24/30` (80.0%) | 6 | 0 | 0 | 34.17 / 0.0 / 150.0 (n=24) | 98.74 / 100.0 / 100.0 (n=24) | 0.0 / 0.0 / 0.0 (n=24) | 0.0 / 0.0 / 0.0 (n=24) |
| `CP_SAT_NO_SOURCING` | `28/30` (93.3%) | 2 | 0 | 0 | 0.0 / 0.0 / 0.0 (n=28) | 100.0 / 100.0 / 100.0 (n=28) | 0.0 / 0.0 / 0.0 (n=28) | 0.0 / 0.0 / 0.0 (n=28) |
| `PRAVEX_INTEGRATED` | `28/30` (93.3%) | 2 | 2 | 0 | 0.0 / 0.0 / 0.0 (n=28) | 100.0 / 100.0 / 100.0 (n=28) | 0.0 / 0.0 / 0.0 (n=28) | 0.0 / 0.0 / 0.0 (n=28) |

### Disruption Family: `BAY_OUTAGE` (`n=30` seeds: `20263201..20263230`)

| Planner | Feasible / Denom | Infeasible | Fallback | Errors | Weighted Late Min (Mean / Med / P90) | On-Time % (Mean / Med / P90) | Blocked Bay Min (Mean / Med / P90) | Freight INR (Mean / Med / P90) |
|---|---:|---:|---:|---:|---|---|---|---|
| `FIFO` | `7/30` (23.3%) | 23 | 0 | 0 | 53.57 / 60.0 / 105.0 (n=7) | 98.29 / 97.0 / 100.0 (n=7) | 0.0 / 0.0 / 0.0 (n=7) | 0.0 / 0.0 / 0.0 (n=7) |
| `EDD` | `7/30` (23.3%) | 23 | 0 | 0 | 42.86 / 30.0 / 105.0 (n=7) | 98.29 / 97.0 / 100.0 (n=7) | 0.0 / 0.0 / 0.0 (n=7) | 0.0 / 0.0 / 0.0 (n=7) |
| `CP_SAT_NO_SOURCING` | `23/30` (76.7%) | 7 | 0 | 0 | 3.26 / 0.0 / 0.0 (n=23) | 99.73 / 100.0 / 100.0 (n=23) | 0.0 / 0.0 / 0.0 (n=23) | 0.0 / 0.0 / 0.0 (n=23) |
| `PRAVEX_INTEGRATED` | `23/30` (76.7%) | 7 | 7 | 0 | 6.52 / 0.0 / 0.0 (n=23) | 99.6 / 100.0 / 100.0 (n=23) | 0.0 / 0.0 / 0.0 (n=23) | 0.0 / 0.0 / 0.0 (n=23) |

