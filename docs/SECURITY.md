# Security and Privacy Notes

## Implemented local-demo controls

- Pydantic validation for API request bodies.
- Explicit tenant and rooftop scope guard; only `tenant-demo` / `roof-demo` is exposed.
- Role allow-list on schedule approval.
- Proposal expiry validation.
- Action type is fixed to the allow-listed `REASSIGN_SCHEDULE` demo action.
- Supplier and resource data is treated as untrusted input and rechecked.
- Independent C1–C7 verifier.
- Fresh-state entity/version checks before commit.
- SQLite transaction groups state, audit and simulated outbox intent.
- Idempotency key uniqueness for event intake and outbox commit intent.
- No customer name, phone, address, VIN or real vehicle identifier is seeded.
- CORS origins are configurable and limited to local Vite defaults.

## Explicit limitations

The local demo identity adapter trusts caller-supplied role headers. The optional shared bearer token is one shared secret and is not a replacement for OIDC/JWT, role claims, tenant membership or per-user identity. Do not expose this configuration to the public internet or use it with real dealer/customer data.

The SQLite database is a local single-node demo store. Backups, restore drills, key rotation, managed secrets, database encryption, row-level security, per-tenant database policy, audit tamper-evidence, retention and disaster recovery are not production-hardened here.

The outbox is a local simulated intent with `SIMULATED_PENDING`; there is no external dispatch worker. No supplier purchase order, customer notification, DMS write-back or external state mutation occurs.

## Production release blockers

1. OIDC identity provider and signed, server-validated claims.
2. Tenant membership and rooftop-level authorisation enforced server-side.
3. PostgreSQL schema, migrations, least-privilege roles and tenant isolation.
4. Durable ACID outbox worker, idempotent delivery and UNCERTAIN reconciliation.
5. Threat model, dependency scanning, rate limiting, secrets manager and security review.
6. Audit integrity, retention, backup and restore validation.
7. Partner-approved read-only integration scopes and privacy review.
8. Data residency and Indian regulatory review before selecting hosting region.
