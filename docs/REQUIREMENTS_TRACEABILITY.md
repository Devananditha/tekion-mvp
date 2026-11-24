# Requirements Traceability Matrix

Statuses describe this ZIP's implementation, not the broader PRAVEX concept.

| Requirement | Module / UI | Evidence | Status |
|---|---|---|---|
| Synthetic rooftop snapshot, six ROs/four bays/six techs | `domain/scenario.py`, Overview, Workshop | API + fixture tests | IMPLEMENTED |
| Versioned state + snapshot hash | `scenario.py`, `store.py` | commit/event API tests | IMPLEMENTED |
| Readiness precedence fail-closed | `services/readiness.py` | UNKNOWN test | PARTIALLY IMPLEMENTED (core gates only) |
| Event intake + idempotency | `/events`, `store.py` | idempotency test | IMPLEMENTED |
| Supplier fitment/quantity/stock/quote/freshness/geography | `services/recovery.py` | supplier eligibility test | IMPLEMENTED |
| P10/P50/P90 ETA representation | recovery response + Recovery UI | API response | PARTIALLY IMPLEMENTED (P50 used for demo plan; no streaming P2 quantile estimator) |
| Pareto filtering + supplier branch-and-bound | `services/recovery.py` | deterministic code path | IMPLEMENTED for single disrupted part |
| Whole-shop CP-SAT assignment/scheduling | `services/recovery.py` | OR-Tools adapter included | PARTIALLY IMPLEMENTED (not run in current environment; no complex multi-operation routing) |
| Deterministic fallback | `services/recovery.py` | canonical fallback exercised by tests | IMPLEMENTED for S-MATH-01 fixture |
| Independent C1–C7 verification | `services/verifier.py` | pass + overlap failure tests | IMPLEMENTED for modeled constraints |
| Human approval and role policy | `/approve`, Recovery UI | approval API tests | PARTIALLY IMPLEMENTED (demo header identity only) |
| Entity-level read-set + OCC stale abort | `store.py` | stale API test | IMPLEMENTED for local single-rooftop store |
| Atomic state + audit + local intent | SQLite `BEGIN IMMEDIATE` | commit API test | IMPLEMENTED for local SQLite transaction |
| External dispatch worker/reconciliation | outbox | explicitly simulated only | PROPOSED |
| Replayable audit evidence | `/replay`, History & audit | commit/arena replay tests | IMPLEMENTED (demo trace) |
| Agent Arena two proposals, one stale | `/agent-arena/run`, Verification | concurrency API test | IMPLEMENTED |
| Operations Hub screens and API actions | React app | source present | PARTIALLY IMPLEMENTED (npm install/build/browser not verified) |
| Canonical synthetic metrics and INR assumption label | `/metrics`, Analytics | API fixture | IMPLEMENTED (fixed source-scenario ledger) |
| PostgreSQL, multi-tenant production RBAC | pilot architecture | not included | PROPOSED |
| Live Tekion/ARC/APC/supplier integration | external adapters | not connected | NOT STARTED |
| AI intake and repair-history extension | optional extensions | not included | NOT STARTED |
| PostHog, Flowlines, OpenTelemetry | observability/analytics | not configured | NOT STARTED |
| Playwright E2E + frontend tests | frontend tests | not run | NOT STARTED |
