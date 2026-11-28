# Security, Privacy, and Integrity Notes

## Implemented Local-Demo Controls

- Strict Pydantic v2 validation across all API inputs (`models.py`, `main.py`).
- Explicit tenant & rooftop scoping via `actor_context` (`tenant-demo` / `roof-demo`).
- Server-enforced approval policy (`ROLE_FREIGHT_LIMITS` USD + `ROLE_FREIGHT_LIMITS_INR` INR) — denies unauthorised roles (`403 AUTHORITY_DENIED`) and spend-cap overruns (`403 SPENDING_LIMIT_EXCEEDED`).
- Proposal expiry check (`409 PROPOSAL_EXPIRED`), forged-state integrity digest verification (`422 SNAPSHOT_HASH_MISMATCH`), and allow-listed action types (`REASSIGN_SCHEDULE`, `HOLD_PART`, `RESCHEDULE_OPERATION`, `UPDATE_PROMISE_DRAFT`).
- Independent `C1–C7` sweep-line verifier before commit.
- Entity-level optimistic concurrency control (`OCC_VERSION_MISMATCH` / `409 STALE_READ_SET`) with single `BEGIN IMMEDIATE` SQLite transactions grouping state, audit, idempotency, and outbox intents.
- SHA-256 hash-chained `audit` ledger (`seq`, `prev_hash`, `record_hash`) verifiable end-to-end via `GET /api/v1/audit/verify-chain`.
- Read-only Customer Promise Tracker (`GET` only; `405` on mutating HTTP methods) exposing tokenised vehicle IDs (`veh-*`) only.
- AI Intake abstention gate blocking prompt injections (`PROMPT_INJECTION_DETECTED`) and requiring explicit human confirmation via `/api/v1/events` (`commit_authority: false`).
- Zero customer names, phone numbers, emails, addresses, VINs, or licence plates in any fixture, script, or API response.

## Explicit Limitations

- **Demo Identity Adapter:** Caller-supplied headers (`X-Tenant-ID`, `X-Rooftop-ID`, `X-Actor-ID`, `X-Role`) and optional single shared `PRAVEX_API_TOKEN` are for local demo demonstration only — **not production OIDC/JWT or server-verified RBAC**.
- **Local Single-Node SQLite Store:** No managed encryption-at-rest, automated backup/restore drills, row-level security, or horizontal concurrency beyond SQLite WAL mode.
- **Simulated Outbox (`SIMULATED_PENDING`):** No external supplier PO dispatch, WhatsApp/SMS delivery, payment integration, or host DMS write-back exists.

## Production Release Blockers

1. OIDC/JWT identity provider with cryptographically verified claims and server-side tenant membership.
2. PostgreSQL schema migrations, least-privilege roles, row-level security, and PITR backup/restore drills.
3. Durable external ACID outbox workers, retry/dead-letter queues, and real partner reconciliation callbacks.
4. Partner-approved read/write OAuth scopes with Tekion ARC/APC/DMS and formal security/privacy review.
5. Rate limiting, secrets management, dependency vulnerability scanning, and Indian data-residency compliance review.
