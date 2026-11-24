# Data Model (Synthetic Implementation)

| Entity | Implemented representation | Important fields |
|---|---|---|
| RooftopState | JSON snapshot in `rooftop_state` | tenant, rooftop, state version, snapshot hash, timezone, calendar |
| RepairOrder | `repair_orders[]` in snapshot | RO ID, vehicle token, concern, priority, promise, operation, schedule, physical state |
| Operation | one operation per synthetic RO | duration, required skills, parts, start/end, technician, bay |
| Resource | `technicians[]` and `bays[]` | skills/certifications/shift; capabilities/lift/equipment/online/version |
| PartRequirement | `parts{}` | fitment, quantity, readiness, source status, version |
| SupplierOffer | `supplier_offers[]` | fitment, stock, quantity, P10/P50/P90, freight, quote validity, freshness, geography |
| DisruptionEvent | `events` table + seeded event | type, target, source, observed time, idempotency key |
| Proposal | `proposals` table | proposer, tenant/rooftop, actions, supplier, read-set, expiry, policy version, status |
| VerificationResult | embedded proposal evidence | verifier version, verdict, snapshot, C1–C7, violations, timestamp |
| Approval | embedded proposal evidence | actor, role, decision, reason, timestamp, proposal hash |
| OutboxEvent | `outbox` table | action type, idempotency key, status, payload, timestamp |
| AuditEvent | append-only `audit` table | event type, actor, proposal, payload, timestamp |

The current demo uses one tenant and one rooftop fixture. The API rejects other tenant/rooftop headers rather than pretending to support a multi-tenant deployment. Production schema normalisation, foreign keys between operational entities, PostgreSQL migrations, row-level security and retention controls remain pilot hardening work.
