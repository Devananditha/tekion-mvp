# Engineering Decision Record

## ADR-001 — Modular monolith

**Decision:** FastAPI modular monolith with React client.  
**Reason:** Aligns with the proposal; avoids premature microservices, Kafka and distributed locks.

## ADR-002 — Local SQLite for reproducible synthetic demo

**Decision:** SQLite is the local demo persistence layer; PostgreSQL is the pilot target.  
**Reason:** Zero-service local setup and real ACID transactions for one local process.  
**Boundary:** Does not claim production multi-user scale, managed backups or a PostgreSQL migration.

## ADR-003 — Independent verifier

**Decision:** Verifier is a separate service module and does not call the optimiser's feasibility result.  
**Reason:** The safety contract requires an independent C1–C7 check.

## ADR-004 — P50 planning ETA, uncertainty remains visible

**Decision:** The synthetic plan uses the supplier P50 ETA as its planning input and exposes P10/P50/P90.  
**Reason:** The source proposal's canonical recovery scenario says the hotshot part is usable at 1:45 PM. P90 is not represented as a guarantee. A production policy may select P90 or another risk quantile.

## ADR-005 — Deterministic fallback

**Decision:** If OR-Tools is unavailable or cannot produce a feasible schedule, use a deterministic fixture fallback and still run C1–C7.  
**Reason:** Optional solver availability must not disable safe demo recovery. The fallback is not an optimiser substitute for arbitrary shop schedules.

## ADR-006 — Synthetic data only

**Decision:** Seed a deterministic six-RO, four-bay, six-technician rooftop.  
**Reason:** Reproducibility and no exposure of customer/vehicle personal data.

## ADR-007 — No payment integration

**Decision:** No Stripe, Razorpay, Cashfree or PayU.  
**Reason:** Core workshop recovery does not require billing. Indian merchant eligibility and commercial terms would need separate verification before a future billing module.

## ADR-008 — No production deployment in this delivery

**Decision:** Package local run and Docker Compose paths; do not deploy to Render/Vercel.  
**Reason:** No Render workspace was selected; Vercel team scope returned a permission error. Deployment without explicit target confirmation could affect the wrong account.
