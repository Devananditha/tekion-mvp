# Testing Strategy and Current Evidence

> **Last verified:** 2026-11-28 (branch `stage3-finalist`, Gate A / W0 baseline)  
> **Environment (Windows):** Python `3.11.4` (`.venv`), `ortools==9.15.6755`, `fastapi==0.165.0`, `pydantic==2.14.4`, `pytest==9.2.0`, `httpx==0.28.1`, Node.js `v22.14.0`, npm `10.9.2`.

## Backend tests

Run from `backend/`:

```powershell
..\.venv\Scripts\python.exe -m pytest -v
```

Latest verified result: **`34 passed, 1 warning in 4.77s`** (`18` in `tests/test_promise_kernel.py`, `16` in `tests/test_recovery_and_verifier.py`; the single warning is Starlette's upstream `httpx` deprecation warning in `fastapi/testclient.py`).

Verified direct S-MATH-01 check:

```powershell
..\.venv\Scripts\python.exe -c "from app.domain.scenario import build_scenario; from app.services.recovery import create_recovery; r = create_recovery(build_scenario()); print('S-MATH-01:', {k: r[k] for k in ('status','engine','solver_status','termination_reason','fallback_reason')})"
```

Observed output:
`S-MATH-01: {'status': 'FEASIBLE', 'engine': 'CP_SAT', 'solver_status': 'OPTIMAL', 'termination_reason': 'PROVEN_OPTIMAL', 'fallback_reason': None}`

Covered behaviors:

- **Readiness precedence (`UNKNOWN > BLOCKED > AT_RISK > READY`)**: fail-closed checks on unknown physical state, unverified fitment, stale telemetry, missing certifications/skills, and low/negative slack.
- **ETA uncertainty & supplier search**: `P²` quantile estimation + Welford online mean/variance, conservative fallback for sparse samples (`< 5`), hard eligibility filtering, Pareto frontier, and typed rejection reasons on every rejected/pruned quote.
- **Truthful solver status contract (`CP_SAT` vs `DETERMINISTIC_FALLBACK`)**: verifies `S-MATH-01` runs with `engine="CP_SAT"`, `solver_status="OPTIMAL"`, `termination_reason="PROVEN_OPTIMAL"`, `fallback_reason=None`; verifies partial stage timeout preserves `solver_status="FEASIBLE"`, `termination_reason="TIME_LIMIT"`; verifies missing OR-Tools (`NOT_RUN` / `DEPENDENCY_UNAVAILABLE` / `ORTOOLS_NOT_INSTALLED`) and CP-SAT `UNKNOWN` (`TIME_LIMIT` / `CP_SAT_TIME_LIMIT`) separately; and verifies fallback schedules fail closed (`INFEASIBLE` / `NO_RECOVERY` / `FALLBACK_VERIFICATION_FAILED`) if rejected by independent `verify_actions()`.
- **Independent verifier (`C1–C7`)**: server-side snapshot context reconstruction, $O(N \log N)$ event sweep-line overlap checks, and intentional violation rejection tests for every constraint `C1` through `C7`.
- **Canonical ledger reconciliation**: single comparator verification for `S-MATH-01` (`Tick 222` → `Tick 189`, `195 → 30 min` heavy-bay blocked time, `+$300.50` USD net objective delta, pre-commit and post-commit/post-arena parity using immutable `scenario_baselines`).
- **Promise Kernel guarded execution**: `Admit → Verify → Authorise → Revalidate → Commit → Replay`, entity-level `OCC_VERSION_MISMATCH` (`409 STALE_READ_SET`) with zero state/outbox writes, atomic outbox fault rollback, approval & event idempotency, Agent Arena first-writer-wins (including concurrent HTTP execution), role/spending limits, cross-tenant/cross-rooftop rejection, CORS preflight checks, and `/api/v1/demo/reset`.

## Frontend build & Playwright E2E

Run from `frontend/`:

```powershell
npm ci
npm run build
npx playwright test
```

Latest verified results against the live local backend (`0.0.0.0:8000`) and Vite dev server (`0.0.0.0:5173`):

- `npm ci`: exited `0` (`added 84 packages in 16s`)
- `npm run build` (`tsc -b && vite build`): exited `0` (`built in 3.04s`)
- `npx playwright test` (`frontend/e2e/golden-path.spec.ts`): **`2 passed (13.4s)`** with zero `console.error` or `pageerror` exceptions across the full S-MATH-01 golden path, post-commit recompute parity, `CP_SAT · OPTIMAL` display, viewport-visible `SYNTHETIC DATA` banner across tabs, Agent Arena stale rejection (`OCC_VERSION_MISMATCH`), and `Reset demo` back to `v42`.

## Remaining Stage 3 quality gates (W1–W9)

- Synthetic Bengaluru rooftop generator + automated data-quality gate (W1).
- Multi-operation `C3` chains, 3 disruption families, and ≥30 paired seeds per family benchmark harness (W2 / W7).
- Hash-chained audit ledger verification & Customer Promise Tracker verification (W3 / W5).
- PostgreSQL multi-tenant migration/concurrency drills for pilot readiness (P3 / P4).
