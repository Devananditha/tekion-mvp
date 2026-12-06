# Security

PRAVEX changes a dealership's schedule and bills on the result, so the security model starts from one rule: only the Promise Kernel writes, and it writes only what a signed-in manager approved and an independent checker passed.

## Threat model (STRIDE)

| Threat | Control | Tested by |
| --- | --- | --- |
| Spoofing | Signed JWTs with `iss`, `aud` and `exp`; one algorithm per deployment; RS256 through the identity provider's JWKS endpoint in production, keys cached by `kid`; header overrides refused; the approver is the token subject | `test_policy_contract_worker.py`, `test_jwks_auth.py` (wrong key, algorithm confusion, expiry, audience), security matrix |
| Tampering | Hash-chained audit log; the app role has no `UPDATE` or `DELETE` on it; the outbox is written in the commit transaction | Audit tamper test, database grant probe |
| Repudiation | Approval bound to the proposal hash and the authenticated principal; recovery evidence stored per run | Replay tests |
| Information disclosure | `FORCE ROW LEVEL SECURITY` with a `NOBYPASSRLS` app role; VINs tokenised with a per-tenant HMAC, also in imported files, which are never stored; log redaction | Whole suite run as `pravex_app` on PostgreSQL |
| Denial of service | File imports capped at 2 MB and 5,000 rows, parsed without evaluating formulas or macros; per-rooftop advisory lock, bounded solver budgets and outbox batches, pooled connections; planning in separate workers so recoveries cannot starve screen reads | `test_planner_queue.py`, load tests |
| Elevation of privilege | Role-gated routes, separation of duties, spend limits, highest autonomy level off by default, write set inside read set | Policy tests, security matrix |
| Prompt injection | Intake output is part, ETA and quantity only; control-language screen; unanchored content flagged; human confirmation; the kernel verifies any plan | Adversarial intake sets, `tests/adversarial` |
| Unsafe configuration | Startup refuses development secrets, demo routes and wildcard CORS outside development | Configuration tests |

## Route-by-role matrix

`tests/production/test_security_matrix.py` checks every registered route, not a hand-picked list:

- no route answers 5xx, whoever calls it and whatever the body;
- without a token, every route except the development session bootstrap is refused;
- a customer token works only on `/api/v1/cabin/*`;
- a viewer or an agent never reaches a manager action;
- forged, expired, wrong-audience, wrong-issuer, unsigned and role-tampered tokens are refused;
- hostile strings in paths and bodies (SQL, path traversal, script, oversized input) never cause a 5xx.

## Customers (Cabin)

The `customer` role exists only for the Cabin. Its tokens must carry a `vehicle_token` claim and are refused everywhere else. Their spend limit is zero. A customer reads only their own vehicle's repair orders; another vehicle's order returns the same 404 as one that does not exist. Customer responses carry no costs, suppliers, staff or other customers, and a test scans the JSON for leaks. Development mints customer tokens through a demo route; production needs real owner sign-in, for example a link sent to the owner.

## Planner jobs

`planner_job` rows are rooftop-scoped by row-level security like every other table. Workers claim jobs through a `SECURITY DEFINER` function that returns only the oldest queued job, or one abandoned for 90 s, with `FOR UPDATE SKIP LOCKED`, so two workers never run the same job (tested with four concurrent workers). The worker plans as the principal stored on the job. Job ids are a random `PJ-` plus 16 hex characters; any other shape is refused before the database is queried.

## Data handling

- VINs are replaced on ingest by a keyed HMAC token per tenant, so the database never holds them in the clear.
- An imported DMS export is parsed in memory and discarded. Only the repair order number, promise, job description, duration, skill and the VIN token are kept; customer names, phone numbers and any other columns in the file are ignored.
- The public VW dataset contains personal data. PRAVEX reads only service date, model and invoice amount, keeps the data outside the repository, and never ships it (see `docs/THIRD_PARTY.md`).
- Log lines are redacted before they are written: VINs, email addresses and phone numbers are masked.
