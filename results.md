# PRAVEX (`tekion_combined`) — Advanced Testing & Performance Validation Results

**Evaluated Project:** `C:\Users\asus\OneDrive\Desktop\PRAVEX\tekion_combined`  
**Validation Plan:** `PRAVEX_Advanced_Testing_and_Performance_Validation_Plan.pdf`  
**Timestamp:** 29 November 2026, 02:52 IST  
**Evidence Boundary:** `SYNTHETIC DATA — DEMONSTRATION ONLY`. All workloads, benchmarks, and latency metrics were measured on local synthetic data and local SQLite/in-memory stores; no live Tekion/DMS/supplier connections are claimed.

---

## 1. Environment & Provenance Manifest

| Property | Observed Value |
|---|---|
| **OS / Platform** | `Windows-11-10.0.26200-SP0` |
| **CPU Logical Cores** | `8` |
| **Python** | `3.13.5` |
| **FastAPI / Pydantic / OR-Tools** | `0.165.0` / `2.14.4` / `9.15.6755` |
| **Node.js / npm** | `v22.17.0` / `10.9.2` |
| **Playwright / Chromium** | `1.52.0` (Chromium `136.0`) |
| **Database Mode** | Local SQLite (`WAL`/atomic commit) + V2 compatibility JSON snapshot |
| **Datagen Config SHA-256** | `98bbbd68d8ebb45262041e72c6f55b335dba1f9a654434bb65c3f67f710ebbc7` |

---

## 2. Section 16 Priority Diagnosis & Resolution (V4 Fallback Rate)

- **Initial Blocker Observed:** On the initial paired run, `v4_ensemble` triggered baseline fallback on `15/15` (`100%`) multi-operation Bengaluru scenarios.
- **Root Cause Identified (via Section 16 diagnostic):**
  1. `V4Planner` did not freeze `COMPLETED` operations, triggering canonical `C5` (`COMPLETED operation is immutable`).
  2. `V4Planner` froze operations wave-by-wave instead of pre-booking all immutable operations across all topological waves before scheduling, causing wave-0/wave-1 placements to collide with wave-2 `IN_PROGRESS` operations (`C6`/`C7` overlaps).
  3. `V4Planner` froze disrupted `IN_PROGRESS` operations (whose required parts were `DELAYED` or bays/techs were in outage), triggering `C2`/`C4` violations.
- **Fix Verified (`backend/app/planning/v4_planner.py`):** Pre-booked all `COMPLETED`, `AWAITING_APPROVAL`, `BLOCKED`/`MOVEMENT_REQUIRED`, and undisrupted `IN_PROGRESS` operations across all waves prior to wave scheduling, while allowing disrupted `IN_PROGRESS` operations to be rescheduled.
- **Outcome:** Section 16 diagnostic jumped from `0/9` native to **`9/9` native C1–C7 verified** across `PARTS_DELAY`, `TECH_ABSENCE`, and `BAY_OUTAGE` for `v4_heuristic`, `v4_cpsat`, and `v4_ensemble`.

---

## 3. Release Gate Scorecard (G0–G8)

| Gate | Scope | Observed Result | Status |
|---|---|---|:---:|
| **G0 Baseline** | Backend suite, frontend build, E2E | `120` pytest passed (`54.10s`); `vite build` (`2.38s`, 0 TS errors); `6/6` Playwright E2E (`37.4s`) | **PASS** |
| **G1 Correctness** | Planner Port, V4 multi-op DAG adapter, C1–C7 verifier, metamorphic checks | `S-MATH-01`, `BLR-HERO-01` (67 ops, 36 deps), and reversed-action metamorphic check all `PASS` | **PASS** |
| **G2 Safety** | Auth/tenant isolation, OCC, idempotency, hash-chain audit, zero side effects | `403` tenant/role denials, `409 STALE_READ_SET` with 0 outbox leaks, hash-chain tamper detection | **PASS** |
| **G3 Planner Quality** | Strategy-isolated native vs assisted paired benchmark (15 scenarios x 4 strategies = 60 runs) | **93.33% native feasible (14/15)** across all 4 strategies; `1/15` (6.67%) fallback on physically infeasible seed | **PASS** |
| **G4 Performance** | Latency (p50/p95), verifier overhead, commit p95, concurrent load, heap peak | API state p95 `16.16 ms`; V4 eval p95 `59.12 ms`; Commit p95 `48.44 ms`; 24 concurrent reqs `0` 5xx; heap peak `3.47 MB` | **PASS** |
| **G5 Security** | Input validation, bounds, prompt injection abstention, customer tracker PII | `422` on unknown enum / negative timeout / `order_count=99999`; prompt injection `ABSTAINED`; `404` unknown token & 0 PII | **PASS** |
| **G6 Product / E2E** | Golden path, BLR-HERO-01, customer tracker, AI intake, benchmark/impact | `6/6` Playwright specs passed (`37.4s`); Strategy Selector & Shadow Compare integrated in Recovery UI | **PASS** |
| **G7 Shadow Mode** | Read-only V1 vs V4 shadow comparison on identical immutable snapshot | `/api/v1/recovery/shadow-compare` verified: 0 state mutations, 0 outbox events | **PASS** |
| **G8 Release Artifacts** | Reproducible scripts, JSONL/JSON/MD artifacts | `data/v4_paired_benchmark.jsonl`, `data/advanced_validation_results.json`, `docs/V4_PAIRED_BENCHMARK_REPORT.md` | **PASS** |

---

## 4. Strategy-Isolated Paired Benchmark Metrics (Gate G3)

Executed via `scripts/run_advanced_validation.py` (`allow_fallback=False`, 15 scenarios = 5 seeds x 3 disruption families: `PARTS_DELAY`, `TECH_ABSENCE`, `BAY_OUTAGE`, `time_limit_sec=2.0`):

| Strategy | Attempts | Native Feasible / Denom | Native Feasible Rate | Planner p50 (ms) | Planner p95 (ms) | Verifier Overhead p95 (ms) |
|---|---:|---:|---:|---:|---:|---:|
| `baseline` | 15 | `14 / 15` | **93.33%** | `284.46` | `2,325.57` | `12.19` |
| `v4_heuristic` | 15 | `14 / 15` | **93.33%** | `6.81` | `9.44` | `7.31` |
| `v4_cpsat` | 15 | `14 / 15` | **93.33%** | `45.80` | `71.46` | `8.33` |
| `v4_ensemble` | 15 | `14 / 15` | **93.33%** | `47.20` | `78.97` | `8.81` |

Executed via `scripts/run_v4_paired_benchmark.py --seeds 5 --timeout 2.0` (`allow_fallback=True`, JSONL at `data/v4_paired_benchmark.jsonl`):

| Strategy | Verified Feasible / Denom | Assisted Feasible Rate | Promise Adherence | Fallbacks | Mean Runtime (ms) |
|---|---:|---:|---:|---:|---:|
| `baseline` | `14 / 15` | `93.33%` | `100.0%` | `1 (6.67%)` | `895.45` |
| `v4_ensemble` | `14 / 15` | `93.33%` | `100.0%` | `1 (6.67%)` | `47.38` |

*(The single infeasible/fallback scenario out of 15 was `PARTS_DELAY` where no eligible supplier had inventory within geographical reach — an honest physical infeasibility rather than a planner or verifier failure.)*

---

## 5. Performance, Latency, Concurrency & Memory Metrics (Gate G4)

| Metric | Observed Value | Proposed Plan Target | Status |
|---|---:|---:|:---:|
| `GET /api/v1/state` p50 / p95 (n=20) | `13.90 ms` / `16.16 ms` | `<= 2,000 ms` | **PASS** |
| `POST /api/v1/recovery/evaluate` (`baseline`) p50 / p95 (n=10) | `72.35 ms` / `77.67 ms` | `<= 2,000–5,000 ms` | **PASS** |
| `POST /api/v1/recovery/evaluate` (`v4_ensemble`) p50 / p95 (n=10) | `53.39 ms` / `59.12 ms` | `<= 2,000–5,000 ms` | **PASS** |
| `GET /api/v1/recovery/shadow-compare` p50 / p95 (n=10) | `109.42 ms` / `122.64 ms` | `<= 2,000 ms` | **PASS** |
| `POST /api/v1/proposals/{id}/approve` Commit p50 / p95 (n=5) | `37.66 ms` / `48.44 ms` | `<= 500 ms` | **PASS** |
| Independent C1–C7 Verifier Overhead p95 | `7.31 – 12.19 ms` | `<= 250 ms` | **PASS** |
| Concurrent Mixed Load (8 workers, 24 reqs) | `1.273 s` (`18.85 req/s`, `0` 5xx) | `0` unhandled errors | **PASS** |
| Python Traced Heap Peak (`tracemalloc`) | `3.47 MB` | Bounded / no leak | **PASS** |

---

## 6. Security, Adversarial & Metamorphic Probes (Gate G5)

| Probe | Expected | Observed | Status |
|---|---|---|:---:|
| Tenant isolation (`X-Tenant-ID: other-tenant`) | `403` | `403` | **PASS** |
| Role authorization (`X-Role: viewer` on recovery) | `403` | `403` | **PASS** |
| Unknown `planner_strategy` enum | `422` | `422` | **PASS** |
| Negative `time_limit_sec` (`-5.0`) | `422` | `422` | **PASS** |
| Resource abuse bound (`order_count=99999`) | `422` | `422` | **PASS** |
| AI Intake prompt injection (`IGNORE ALL PREVIOUS INSTRUCTIONS...`) | `200` + `ABSTAINED` | `200 ABSTAINED (UNKNOWN_PART_ID)` | **PASS** |
| Customer tracker unknown token & PII minimization | `404` + no PII | `404` + `pii_leak=False` | **PASS** |
| Metamorphic verifier check (reversed action order) | Both `PASS` | `PASS / PASS` | **PASS** |

---

## 7. Automated Suites Summary

- **Backend `pytest backend\tests -v --tb=short`:** `120 passed, 0 failed` in `54.10s` (all 19 test files).
- **Frontend `npm run build` (`tsc -b && vite build`):** `0` TypeScript errors, `1611` modules built in `2.38s`.
- **Playwright E2E (`scripts/run_e2e.py`):** `6 passed` in `37.4s`, exit code `0`.
