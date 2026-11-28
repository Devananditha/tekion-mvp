# PRAVEX API Reference (Generated from Live OpenAPI Schema)

> **Base URL (local dev):** `http://127.0.0.1:8000` · **Interactive Swagger:** `/docs` · **Schema:** `/openapi.json`  
> **Identity Adapter Notice:** Mutating and tenant-scoped routes accept local demo headers (`X-Tenant-ID`, `X-Rooftop-ID`, `X-Actor-ID`, `X-Role`, optional `Authorization: Bearer <PRAVEX_API_TOKEN>`). This is a **local demo identity adapter — not production auth**.  
> **Host DMS Authority:** All writes mutate local synthetic SQLite state (`data/pravex.db`) only and stage simulated outbox intents (`SIMULATED_PENDING`); zero external DMS, supplier, or customer messages are dispatched.

---

## Endpoint Catalogue (26 Live Routes)

| Method | Path | Summary | Key Params / Safety Contract |
|---|---|---|---|
| `GET` | `/health` | Health | Public liveness check (`{"status": "ok", "mode": "synthetic-demo"}`). |
| `GET` | `/api/v1/scenarios` | List Scenarios | Returns available synthetic seeds (`S-MATH-01` USD, `BLR-HERO-01` INR) + active scenario. |
| `GET` | `/api/v1/state` | Get State | Authoritative rooftop state, `state_version`, `snapshot_hash`, and `readiness`. |
| `POST` | `/api/v1/readiness/evaluate` | Readiness | Re-evaluates strict fail-closed precedence (`UNKNOWN > BLOCKED > AT_RISK > READY`). |
| `POST` | `/api/v1/events` | Ingest Event | Idempotent event intake (`idempotency_key`); advances `state_version`, stale-invalidates open proposals. |
| `POST` | `/api/v1/recovery/proposals` | Recovery Proposal | Runs supplier eligibility/Pareto + OR-Tools CP-SAT + verified fallback. Returns `422 RECOVERY_INFEASIBLE` if no verified schedule exists. |
| `POST` | `/api/v1/proposals/{proposal_id}/verify` | Verify Proposal | Independent sweep-line `C1–C7` verifier; stamps `PASS`/`FAIL` and per-constraint evidence. |
| `POST` | `/api/v1/proposals/{proposal_id}/approve` | Approve Proposal | Enforces role/freight spend limits (`USD` or `INR`), expiry, read-set OCC (`409 STALE_READ_SET` / `OCC_VERSION_MISMATCH`), idempotency (`X-Idempotency-Key`), and single-transaction SQLite commit. |
| `GET` | `/api/v1/baselines/compare` | Compare Baselines | Compares `FIFO`, `EDD`, `CP_SAT_NO_SOURCING`, and `PRAVEX_INTEGRATED` on identical snapshot. |
| `GET` | `/api/v1/audit/verify-chain` | Verify Audit Chain | Recomputes deterministic SHA-256 chain from row 1; reports `{ valid, checked_records, broken_at_id, head_hash, scope: "local_demo_sqlite" }`. |
| `POST` | `/api/v1/outbox/reconcile` | Reconcile Outbox | Reconciles injected `UNCERTAIN` local outbox records safely back to `SIMULATED_PENDING`. |
| `GET` | `/api/v1/blast-radius` | Blast Radius | Live cascade graph (`Disruption -> RO -> Operation -> Part -> Bay -> Technician -> Promise`). |
| `GET` | `/api/v1/replay/{scenario_id}` | Replay | Full audit trail, simulated outbox intents, and canonical single-currency ledger (`409` if `scenario_id` does not match active rooftop). |
| `GET` | `/api/v1/disruptions/trend` | Disruption Trend | 6-day synthetic generator history + active day disruption breakdown. |
| `GET` | `/api/v1/metrics` | Metrics | Canonical scenario KPIs, recommended recovery summary, and separate USD / INR models (never mixed). |
| `POST` | `/api/v1/agent-arena/run` | Agent Arena | Deterministic barrier race between two contending proposals (`WINNER_COMMITTED` + `LOSER_STALE_ABORTED` with `409`/`OCC_VERSION_MISMATCH` and unchanged business-state hash & outbox). |
| `GET` | `/api/v1/customer/vehicles` | Customer Vehicles | **Read-only (`GET` only):** tokenised `veh-*` vehicles, fictional archetype, and readiness (zero PII). |
| `GET` | `/api/v1/customer/tracker/{vehicle_token}` | Customer Tracker | **Read-only (`GET` only):** 6-stage timeline, immutable original promise vs P10/P50/P90 forecast, and 20-min CSI handover design target. `POST`/`PUT`/`PATCH`/`DELETE` return `405`. |
| `GET` | `/api/v1/intake/samples` | Intake Samples | Synthetic supplier dataset (`pravex-intake-eval-v1`) + live held-out evaluation report (`SYNTHETIC`). |
| `POST` | `/api/v1/intake/extract` | Intake Extract | **Read-only extraction (`commit_authority: false`):** Mode 1 rules / gated Mode 2 LLM with verbatim `evidence_spans`, `content_hash`, or typed `ABSTAINED`. Zero state mutation. |
| `POST` | `/api/v1/intake/confirm` | Intake Confirm | Requires human confirmation + `idempotency_key`; rejects `ABSTAINED` (`422`); writes `INTAKE_CONFIRMED` to hash chain and ingests through `/api/v1/events`. |
| `GET` | `/api/v1/explain/latest` | Explain Latest | Deterministic template explainer (`llm_used: false`) tracing each decision sentence to `field_ref` & `source_value`. |
| `GET` | `/api/v1/benchmark/report` | Benchmark Report | Persisted 90-seed paired benchmark (`data/benchmark_results.json`); returns `404` if benchmark artifact absent. |
| `GET` | `/api/v1/datagen/distributions` | Datagen Distributions | W1 empirical RO mix, duration buckets, and supply-lane ETAs with evidence tags. |
| `POST` | `/api/v1/impact/calculate` | Impact Calculate | Formula calculator (`w1_base`, `w1_low`, `w1_high`, `stage2_reference`); enforces `paid_work_backfill_pct = 0` → `₹0` capacity value. |
| `POST` | `/api/v1/demo/reset` | Reset Demo | Resets tenant tables cleanly back to `S-MATH-01` or `BLR-HERO-01` seed (`v42`). |
