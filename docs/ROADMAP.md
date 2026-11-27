# Delivery Roadmap — P0 to P5 & Stage 3 Workstreams

> **Last updated:** 2026-11-28 (Gate A / W0 baseline verified on branch `stage3-finalist`).

## Core platform phases (P0–P5)

| Phase | Goal | Current status | Exit gate |
|---|---|---|---|
| P0 — Hardening | Reproducible install, pinned deps (`requirements.txt`, `package-lock.json`), C1–C7/OCC tests, truthful solver contract | **IMPLEMENTED (Gate A verified 2026-11-28)** | Clean `pytest` (`34 passed`), OR-Tools `CP_SAT` `OPTIMAL` verified, verified fail-closed fallback |
| P1 — Integrated demo | Operations Hub, recovery, verifier stamp, guarded commit, replay, immutable baseline parity, reset | **IMPLEMENTED (Gate A verified 2026-11-28)** | `npm ci && npm run build` (`3.04s`), Playwright E2E (`2 passed`), single-currency USD/INR isolation |
| P2 — Agent Arena | Two agents contend for a shared read-set (`409 STALE_READ_SET` / `OCC_VERSION_MISMATCH`) | **IMPLEMENTED as local API & UI demonstration** | Concurrent HTTP & Agent Arena E2E verified (`0` outbox writes on stale loser, fresh replan) |
| P3 — Pilot overlay | Partner-approved read scopes, PostgreSQL, RBAC/OIDC, 4–6 week shadow pilot | **PROPOSED** | Legal/privacy approval, tenant isolation, validated baseline KPIs |
| P4 — Controlled write-back | Approved actions, durable outbox, idempotency, rollback/reconciliation | **PROPOSED** | Partner contract, action allow-list, transaction and recovery drills |
| P5 — Gated extensions | AI intake and advisory repair history | **NOT STARTED** | Held-out evaluation, abstention, review-load and privacy gates |

## Stage 3 execution gates (W0–W9)

| Gate | Workstreams | Current status | Blocking note |
|---|---|---|---|
| Gate A — Baseline & Truth | W0 (reconnaissance, solver contract truth, clean install/tests/E2E, doc sync) | **PASSING (2026-11-28)** | Pending user review before starting W1 |
| Gate B — Hero Journey | W1 (Bengaluru data), W2 (multi-op / 3 disruptions), W3 (kernel invariants & Arena v2), W4 (modular Slide-4 UI) | **NOT STARTED** | Gated behind Gate A confirmation |
| Gate C — Visible Proof & CX | W5 (read-only Customer Promise Tracker), W6 (rules/AI intake), W7 (≥30-seed benchmark & impact model) | **NOT STARTED** | Gated behind Gate B pass |
| Gate D — Packaging | W8 (demo script, 3 videos, reviewer docs), W9 (dealer discovery kit & call log) | **NOT STARTED** | Gated behind Gate C pass |

A phase does not progress automatically. Passing a local synthetic demo is not evidence of production readiness.
