# Delivery Roadmap — P0 to P5

| Phase | Goal | Current status | Exit gate |
|---|---|---|---|
| P0 — Hardening | Reproducible install, dependency pinning, traceability, tests | PARTIALLY IMPLEMENTED | Clean install on Windows/Linux; solver and UI build verified |
| P1 — Integrated demo | Operations Hub, recovery, verifier stamp, guarded commit, replay | PARTIALLY IMPLEMENTED | Browser golden path + full integration test; no critical defects |
| P2 — Agent Arena | Two agents contend for a shared read-set | IMPLEMENTED as local API demonstration | Concurrency/fault-injection tests and trace evidence |
| P3 — Pilot overlay | Partner-approved read scopes, PostgreSQL, RBAC, 4–6 week shadow pilot | PROPOSED | Legal/privacy approval, tenant isolation, validated baseline KPIs |
| P4 — Controlled write-back | Approved actions, durable outbox, idempotency, rollback/reconciliation | PROPOSED | Partner contract, action allow-list, transaction and recovery drills |
| P5 — Gated extensions | AI intake and advisory repair history | NOT STARTED | Held-out evaluation, abstention, review-load and privacy gates |

A phase does not progress automatically. Passing a local demo is not evidence of production readiness.
