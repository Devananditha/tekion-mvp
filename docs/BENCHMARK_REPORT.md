# PRAVEX W7 — 120-Seed Paired Synthetic Benchmark Report

> **SYNTHETIC DATA — DEMONSTRATION ONLY** — Synthetic paired-seed simulation benchmark only. No confidence intervals are computed and no statistical inference to live dealership populations is claimed.

## Provenance & Reproducibility

- **Benchmark ID:** `PRAVEX-W7-120-SEED-PAIRED`
- **Currency:** `INR`
- **Total Paired Scenarios:** `120` (`30` seeds x `4` disruption families)
- **Generator Version:** `1.0.0`
- **Config SHA-256 (`backend/app/datagen/config.yaml`):** `98bbbd68d8ebb45262041e72c6f55b335dba1f9a654434bb65c3f67f710ebbc7`
- **Python / Platform:** `3.11.4` on `Windows-10-10.0.26300-SP0`
- **OR-Tools Version:** `9.15.6755`
- **CP-SAT Solver Time Limit:** `5.0 s`
- **Measured Total Wall Runtime:** `70.46 s`
- **Exact Rerun Command:** `python scripts/run_benchmark.py`

## Per-Family Results (Mean / Median / P90 across Feasible Denominators; Infeasible & Fallback Counts Included)

### Disruption Family: `PARTS_DELAY` (`n=30` seeds: `20261201..20261230`)

| Planner | Feasible / Denom | Infeasible | Fallback | Errors | Weighted Late Min (Mean / Med / P90) | On-Time % (Mean / Med / P90) | Blocked Bay Min (Mean / Med / P90) | Freight INR (Mean / Med / P90) |
|---|---:|---:|---:|---:|---|---|---|---|
| `FIFO` | `14/30` (46.7%) | 16 | 0 | 0 | 49.64 / 5.0 / 155.0 (n=14) | 97.84 / 98.5 / 100.0 (n=14) | 0.0 / 0.0 / 0.0 (n=14) | 0.0 / 0.0 / 0.0 (n=14) |
| `EDD` | `14/30` (46.7%) | 16 | 0 | 0 | 50.36 / 0.0 / 105.0 (n=14) | 98.27 / 100.0 / 100.0 (n=14) | 0.0 / 0.0 / 0.0 (n=14) | 0.0 / 0.0 / 0.0 (n=14) |
| `CP_SAT_NO_SOURCING` | `14/30` (46.7%) | 16 | 0 | 0 | 24.64 / 0.0 / 50.0 (n=14) | 99.36 / 100.0 / 100.0 (n=14) | 0.0 / 0.0 / 0.0 (n=14) | 0.0 / 0.0 / 0.0 (n=14) |
| `PRAVEX_INTEGRATED` | `25/30` (83.3%) | 5 | 0 | 0 | 60.8 / 0.0 / 300.0 (n=25) | 99.28 / 100.0 / 100.0 (n=25) | 0.0 / 0.0 / 0.0 (n=25) | 1524.0 / 1350.0 / 2300.0 (n=25) |

### Disruption Family: `TECH_ABSENCE` (`n=30` seeds: `20262201..20262230`)

| Planner | Feasible / Denom | Infeasible | Fallback | Errors | Weighted Late Min (Mean / Med / P90) | On-Time % (Mean / Med / P90) | Blocked Bay Min (Mean / Med / P90) | Freight INR (Mean / Med / P90) |
|---|---:|---:|---:|---:|---|---|---|---|
| `FIFO` | `25/30` (83.3%) | 5 | 0 | 0 | 27.8 / 0.0 / 105.0 (n=25) | 98.55 / 100.0 / 100.0 (n=25) | 0.0 / 0.0 / 0.0 (n=25) | 0.0 / 0.0 / 0.0 (n=25) |
| `EDD` | `25/30` (83.3%) | 5 | 0 | 0 | 27.8 / 0.0 / 90.0 (n=25) | 98.55 / 100.0 / 100.0 (n=25) | 0.0 / 0.0 / 0.0 (n=25) | 0.0 / 0.0 / 0.0 (n=25) |
| `CP_SAT_NO_SOURCING` | `30/30` (100.0%) | 0 | 0 | 0 | 1.33 / 0.0 / 0.0 (n=30) | 99.8 / 100.0 / 100.0 (n=30) | 0.0 / 0.0 / 0.0 (n=30) | 0.0 / 0.0 / 0.0 (n=30) |
| `PRAVEX_INTEGRATED` | `30/30` (100.0%) | 0 | 0 | 0 | 5.83 / 0.0 / 10.0 (n=30) | 99.39 / 100.0 / 100.0 (n=30) | 0.0 / 0.0 / 0.0 (n=30) | 0.0 / 0.0 / 0.0 (n=30) |

### Disruption Family: `BAY_OUTAGE` (`n=30` seeds: `20263201..20263230`)

| Planner | Feasible / Denom | Infeasible | Fallback | Errors | Weighted Late Min (Mean / Med / P90) | On-Time % (Mean / Med / P90) | Blocked Bay Min (Mean / Med / P90) | Freight INR (Mean / Med / P90) |
|---|---:|---:|---:|---:|---|---|---|---|
| `FIFO` | `7/30` (23.3%) | 23 | 0 | 0 | 92.14 / 55.0 / 295.0 (n=7) | 95.67 / 97.0 / 100.0 (n=7) | 0.0 / 0.0 / 0.0 (n=7) | 0.0 / 0.0 / 0.0 (n=7) |
| `EDD` | `8/30` (26.7%) | 22 | 0 | 0 | 76.88 / 30.0 / 270.0 (n=8) | 97.74 / 97.0 / 100.0 (n=8) | 0.0 / 0.0 / 0.0 (n=8) | 0.0 / 0.0 / 0.0 (n=8) |
| `CP_SAT_NO_SOURCING` | `23/30` (76.7%) | 7 | 0 | 0 | 0.0 / 0.0 / 0.0 (n=23) | 100.0 / 100.0 / 100.0 (n=23) | 0.0 / 0.0 / 0.0 (n=23) | 0.0 / 0.0 / 0.0 (n=23) |
| `PRAVEX_INTEGRATED` | `26/30` (86.7%) | 4 | 7 | 0 | 3.08 / 0.0 / 0.0 (n=26) | 99.65 / 100.0 / 100.0 (n=26) | 0.0 / 0.0 / 0.0 (n=26) | 0.0 / 0.0 / 0.0 (n=26) |

### Disruption Family: `COMPOUND_MULTI_FAULT` (`n=30` seeds: `20264201..20264230`)

| Planner | Feasible / Denom | Infeasible | Fallback | Errors | Weighted Late Min (Mean / Med / P90) | On-Time % (Mean / Med / P90) | Blocked Bay Min (Mean / Med / P90) | Freight INR (Mean / Med / P90) |
|---|---:|---:|---:|---:|---|---|---|---|
| `FIFO` | `7/30` (23.3%) | 23 | 0 | 0 | 232.86 / 210.0 / 500.0 (n=7) | 96.54 / 97.0 / 100.0 (n=7) | 0.0 / 0.0 / 0.0 (n=7) | 0.0 / 0.0 / 0.0 (n=7) |
| `EDD` | `7/30` (23.3%) | 23 | 0 | 0 | 205.0 / 150.0 / 500.0 (n=7) | 97.86 / 97.0 / 100.0 (n=7) | 0.0 / 0.0 / 0.0 (n=7) | 0.0 / 0.0 / 0.0 (n=7) |
| `CP_SAT_NO_SOURCING` | `10/30` (33.3%) | 20 | 0 | 0 | 148.0 / 90.0 / 350.0 (n=10) | 98.2 / 97.0 / 100.0 (n=10) | 0.0 / 0.0 / 0.0 (n=10) | 0.0 / 0.0 / 0.0 (n=10) |
| `PRAVEX_INTEGRATED` | `24/30` (80.0%) | 6 | 0 | 0 | 22.5 / 0.0 / 150.0 (n=24) | 99.12 / 100.0 / 100.0 (n=24) | 0.0 / 0.0 / 0.0 (n=24) | 2381.25 / 2225.0 / 4000.0 (n=24) |

## Measured Solver Load Knee (10-Bay / 16-Tech Bengaluru Shop)

- **Hero Reference (`BLR-HERO-01`, `n=31` ROs, `67` operations, default `stage_time_limit_sec=3.0s` / `total_time_limit_sec=6.0s`):** solves `CP_SAT` `OPTIMAL` (`PROVEN_OPTIMAL`) and passes independent `C1–C7` verification in ~`270–634 ms`.
- **Stressed Tight-Budget Scaling (`stage_time_limit_sec=1.25s`, single-seed load sweep on 10 bays / 16 techs):**
  - `n=31..32` ROs (~`56–57%` bay util): `CP_SAT` `PASS` (`2.26s` at `n=31`; up to `13.26s` unconstrained multi-offer Pareto tail at `n=32`, now bounded cleanly by `total_time_limit_sec`).
  - `n=36..42` ROs (~`61–73%` bay util): `CP_SAT` reaches `FEASIBLE` (`TIME_LIMIT`) in `1.31–2.26s` and passes `C1–C7` verification.
  - `n=45` ROs (~`78%` bay util): saturates within `1.25s` stage budget into `DETERMINISTIC_FALLBACK` (`UNKNOWN / TIME_LIMIT`, `NO_REC(FALLBACK_VERIFICATION_FAILED)` in `1.40s` when single Express Bay `B-10` is overloaded).

## 30-Day Sequential Carryover Simulation (`FIFO` vs `PRAVEX_INTEGRATED`)

> **SYNTHETIC DATA — DEMONSTRATION ONLY** — `30` consecutive working days (`990` fresh ROs processed, base seed `20260501`).

| Policy | Total Carryover ROs | Peak Daily Carryover WIP | Multi-Day Late Promises | Cumulative Blocked Bay Hours |
|---|---:|---:|---:|---:|
| `FIFO` | 33 | 8 | 32 | 199.25 h |
| `PRAVEX_INTEGRATED` | 21 | 8 | 20 | 102.25 h |

- **Exact Rerun Command:** `python scripts/run_carryover_sim.py`
