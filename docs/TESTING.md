# Testing Strategy and Current Evidence

## Backend tests

Run `cd backend && ..\.venv\Scripts\python.exe -m pytest` (or `pytest` inside the activated `.venv`).

Current suite covers:

- **Readiness precedence (`UNKNOWN > BLOCKED > AT_RISK > READY`)**: fail-closed checks on unknown physical state, unverified fitment, stale telemetry, missing certifications/skills, and low/negative slack.
- **ETA uncertainty & supplier search**: `P²` quantile estimation + Welford online mean/variance, conservative fallback for sparse samples (`< 5`), hard eligibility filtering, Pareto frontier, and typed rejection reasons on every rejected/pruned quote.
- **CP-SAT whole-shop scheduler & fallback**: Google OR-Tools CP-SAT execution (`CP_SAT_OPTIMAL`) in 5-minute integer ticks under the 4-tier lexicographic objective hierarchy, plus fail-closed `DETERMINISTIC_FALLBACK`.
- **Independent verifier (`C1–C7`)**: server-side snapshot context reconstruction, $O(N \log N)$ event sweep-line overlap checks, and intentional violation rejection tests for every constraint `C1` through `C7`.
- **Canonical ledger reconciliation**: single comparator verification for `S-MATH-01` (`Tick 222` → `Tick 189`, `195 → 30 min` heavy-bay blocked time, `+$300.50` net objective delta, pre-commit and post-commit parity).
- **Promise Kernel guarded execution**: `Admit → Verify → Authorise → Revalidate → Commit → Replay`, entity-level `OCC_VERSION_MISMATCH` (`409 STALE_READ_SET`) with zero state/outbox writes, atomic outbox fault rollback, approval & event idempotency, Agent Arena first-writer-wins, role/spending limits, and cross-tenant/cross-rooftop rejection.

## Frontend build & E2E

- Production typecheck & bundle (`cd frontend && npm run build`): verified passing (`tsc -b && vite build`).
- Playwright E2E spec (`frontend/e2e/golden-path.spec.ts`): included for browser golden-path testing (`npm run test:e2e`).

## Next quality gates

- Add property-based tests (e.g. Hypothesis) for arbitrary interval schedules and multi-part orders.
- Execute Playwright golden-path suite against live dev servers in CI.
- Add PostgreSQL migration/concurrency tests and durability drills for P3/P4.
