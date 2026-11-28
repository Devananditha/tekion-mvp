# Testing Strategy and Current Evidence

> **Last verified:** 2026-11-28 (branch `stage3-finalist`, Gate A–D / W0–W9 complete)  
> **Environment (Windows):** Python `3.11.4` (`.venv`), `ortools==9.15.6755`, `fastapi==0.165.0`, `pydantic==2.14.4`, `pytest==9.2.0`, `httpx==0.28.1`, Node.js `v22.14.0`, npm `10.9.2`.

## Backend Tests (`61 passed`)

Run from `backend/`:

```powershell
..\.venv\Scripts\python.exe -m pytest -v
```

Latest verified result (after final backend edit): **`61 passed, 1 warning in 99.22s`** (single warning is Starlette's upstream `httpx` deprecation warning in `fastapi/testclient.py`):

| Test Suite | Tests | Scope Verified |
|---|---:|---|
| `tests/test_datagen_quality.py` | 5 | Deterministic `BLR-HERO-01` (`67` ops / `31` ROs / `10` bays / `16` techs) + `build_year(20260101)` (`9,946` ROs / `300` days), zero PII, config/dataset hashes, PK/FK/DAG integrity. |
| `tests/test_promise_kernel.py` | 18 | Core Promise Kernel lifecycle, supplier filtering, `P²`+Welford ETA, readiness precedence, OCC `409`, atomic rollback, idempotency, spending/role limits, cross-tenant rejection. |
| `tests/test_recovery_and_verifier.py` | 16 | OR-Tools `CP_SAT` (`OPTIMAL` / `PROVEN_OPTIMAL`), `DETERMINISTIC_FALLBACK` status contracts, independent `C1–C7` sweep-line violations. |
| `tests/test_w2_engine_and_baselines.py` | 5 | Multi-op `C3` chains (`BLR-HERO-01` `3:15 PM`), `PARTS_DELAY` / `TECH_ABSENCE` / `BAY_OUTAGE`, `FIFO`/`EDD`/`CP_SAT_NO_SOURCING`/`PRAVEX_INTEGRATED` parity, `S-MATH-01` USD preservation. |
| `tests/test_w3_kernel_invariants.py` | 5 | All 9 negative invariants (unchanged hash/versions/outbox digest + single rejection audit), hash-chain tamper detection, Agent Arena v2 barrier race + fault injection. |
| `tests/test_w5_customer_tracker.py` | 3 | Read-only `/api/v1/customer/*` (`405` on mutating methods), zero PII, immutable original promise across draft/commit transitions. |
| `tests/test_w6_intake.py` | 5 | Held-out eval (`18/18` accuracy, `7/7` negative abstention, `0` false commits), Mode 2 numeric-span grounding, `/intake/confirm` audit hash + idempotency, field-traceable `/explain/latest`. |
| `tests/test_w7_benchmark_and_impact.py` | 3 | Non-collapsed paired stats, persisted `90`-seed `data/benchmark_results.json`, distributions API, `backfill=0` → `₹0` capacity value, recurring vs setup separation, Stage 2 reference parity. |
| `tests/test_w8_adapter_contract.py` | 1 | `SyntheticDmsOverlayAdapter` read-only snapshot fetch (`write_back_enabled=False`, zero PII, `SIMULATED_PENDING_LOCAL_ONLY`). |

## 90-Seed Paired Benchmark (`W7`)

Run from repo root:

```powershell
.\.venv\Scripts\python.exe scripts\run_benchmark.py
```

Measured output: **`90` paired scenarios (`30` seeds × `3` disruption families × `4` planners) completed in `69.18 s`** → `data/benchmark_results.json` & `docs/BENCHMARK_REPORT.md` (with explicit infeasible & fallback counts retained).

## Frontend Build & Live Playwright E2E (`6 passed`)

Run from `frontend/`:

```powershell
npm ci
npm run build
npx playwright test --reporter=list
```

Latest verified results:
- `npm run build` (`tsc -b && vite build`): exited `0` (`built in 4.41s`).
- `npx playwright test` against live Uvicorn `:8000` and Vite preview `:5173`: **`6 passed (27.9s)`** with zero `console.error` / `pageerror` exceptions covering `blr-hero.spec.ts`, `customer-tracker.spec.ts` (`390x844` mobile), both `golden-path.spec.ts` tests (`S-MATH-01` USD & Agent Arena), `w6-intake-explain.spec.ts`, and `w7-benchmark-impact.spec.ts` (including W8 Claim Boundary modal).

## Environment Checks Not Executed
- `docker compose up --build`: **NOT RUN** (Docker daemon not running on current Windows host: `//./pipe/docker_engine` unavailable).
- Secret/PII regex scan across `data/*.json`, `data/*.yaml`, `backend/app/**/*.py`: **CLEAN (0 matches)**.
