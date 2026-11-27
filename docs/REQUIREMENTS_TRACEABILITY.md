# Requirements Traceability Matrix

> **Last reconciled:** 2026-11-28 (Gate A / W0 baseline on branch `stage3-finalist`).  
> Statuses reflect actual verified implementation on `S-MATH-01` synthetic data, not external production integration or pending Stage 3 W1–W9 workstreams.  
> **Missing Stage 3 source inputs:** `docs/inputs/tekion_session_notes.md` (`NOT PROVIDED`), `docs/inputs/nextune_transcripts.md` (`NOT PROVIDED`).

| Requirement | Module / UI | Evidence | Status |
|---|---|---|---|
| Synthetic rooftop snapshot, six ROs/four bays/six techs (`S-MATH-01`) | `domain/scenario.py`, `data/scenario.json`, Overview, Workshop | API + fixture + Playwright E2E tests | IMPLEMENTED (USD golden baseline) |
| Versioned state, entity read-sets, snapshot hash, & reset | `scenario.py`, `store.py`, `/api/v1/demo/reset` | Pytest OCC + `reset_demo` API tests + E2E | IMPLEMENTED |
| Readiness precedence fail-closed (`UNKNOWN > BLOCKED > AT_RISK > READY`) | `services/readiness.py` | Core precedence, unverified fitment, missing cert tests | IMPLEMENTED for single-op S-MATH-01 gates |
| Event intake + idempotency | `/api/v1/events`, `store.py` | Event idempotency & stale invalidation tests | IMPLEMENTED |
| Supplier fitment/quantity/stock/quote/freshness/geography | `services/recovery.py` | `eligible_supplier_offers` tests with typed reasons | IMPLEMENTED |
| P10/P50/P90 ETA representation & uncertainty | `services/eta_stats.py`, `recovery.py`, Recovery UI | `P2QuantileEstimator` + `WelfordStats` (`P2_WELFORD_STREAMING`) & sparse fallback tests | IMPLEMENTED (P50 planning basis; P10/P50/P90 exposed) |
| Pareto filtering + supplier branch-and-bound | `services/recovery.py` | Pareto domination + branch-and-bound tests | IMPLEMENTED for single disrupted part |
| Whole-shop CP-SAT assignment/scheduling + status contract | `services/recovery.py`, `domain/models.py`, `/api/v1/recovery/proposals` | Verified `ortools 9.15.6755`: `engine=CP_SAT`, `solver_status=OPTIMAL`, `termination_reason=PROVEN_OPTIMAL` | IMPLEMENTED (`S-MATH-01`; multi-op chains in W2) |
| Deterministic fail-closed fallback + verifier gate | `services/recovery.py` | OR-Tools missing/timeout/invalid-fallback Pytest suite | IMPLEMENTED (`NOT_RUN`/`UNKNOWN`/`FALLBACK_VERIFICATION_FAILED` tested) |
| Independent C1–C7 verification | `services/verifier.py`, Verification UI | C1–C7 individual negative tests + $O(N \log N)$ sweep-line overlap tests | IMPLEMENTED for modeled constraints |
| Human approval and role/spend policy | `/api/v1/proposals/{id}/approve`, Recovery UI | Authority, spend-limit, idempotency tests (demo header adapter) | IMPLEMENTED (local demo header identity only) |
| Entity-level read-set + OCC stale abort | `store.py`, `/api/v1/proposals/{id}/approve` | `OCC_VERSION_MISMATCH` (`409 STALE_READ_SET`) with 0 outbox/state mutation | IMPLEMENTED for local SQLite store |
| Atomic state + audit + local simulated outbox intent | SQLite `BEGIN IMMEDIATE`, `store.py` | Commit + mid-tx rollback fault injection tests (`SIMULATED_PENDING` only) | IMPLEMENTED for local SQLite transaction |
| External dispatch worker / reconciliation | outbox | Explicitly simulated local outbox only | PROPOSED (P4) |
| Replayable audit evidence & immutable baseline ledger | `/api/v1/replay/S-MATH-01`, `scenario_baselines`, History & audit | Multi-commit parity & replay API tests + Playwright | IMPLEMENTED (hash-chained audit in W3) |
| Agent Arena two contending proposals, one stale | `/api/v1/agent-arena/run`, Verification UI | Sequential + threaded HTTP concurrency Pytest + Playwright | IMPLEMENTED for `S-MATH-01` (live race v2 in W3) |
| Operations Hub screens and API actions | React 19 + TS + Vite UI (`frontend/src/`) | `npm ci`, `npm run build`, Playwright `2 passed` | IMPLEMENTED (8-screen console; split refactor in W4) |
| Canonical synthetic metrics & separate INR assumption model | `/api/v1/metrics`, Analytics UI | Single-currency ledger tests + USD/INR view isolation check | IMPLEMENTED (W1 Bangalore twin & W7 benchmark pending) |
| Playwright E2E browser golden-path suite | `frontend/e2e/golden-path.spec.ts` | `npx playwright test` (`2 passed in 13.4s` on 2026-11-28) | IMPLEMENTED |
| Bengaluru realistic dataset, benchmark, AI intake, customer tracker | Stage 3 W1, W2, W5, W6, W7 | Not started in Gate A baseline | NOT STARTED (pending Gate A sign-off) |
| PostgreSQL, multi-tenant production RBAC / OIDC | pilot architecture | Not included | PROPOSED (P3) |
| Live Tekion/ARC/APC/supplier integration | external adapters | Not connected (`host DMS remains authoritative`) | NOT STARTED |
| PostHog, Flowlines, OpenTelemetry | observability/analytics | Not configured | NOT STARTED |
