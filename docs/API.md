# API

Base path `/api/v1`. Every route needs `Authorization: Bearer <JWT>` with `sub`, `role`, `tenant_id`, `rooftop_id`, `iss`, `aud` and `exp`. Tenant and rooftop always come from the token, never from the request. FastAPI serves interactive documentation at `/docs`.

Roles: `viewer`, `agent`, `service_manager`, `group_ops`, `admin`, and `customer` (Cabin only). "Manager" below means `service_manager` or `admin`.

## Health

| Method | Path | Auth | Returns |
| --- | --- | --- | --- |
| GET | `/healthz` | none | Liveness and version |
| GET | `/readyz` | none | Database and solver readiness |
| GET | `/metrics` | none | Prometheus metrics |

## Workshop state and disruptions

| Method | Path | Role | Purpose |
| --- | --- | --- | --- |
| GET | `/state` | any | Current snapshot with entity versions |
| POST | `/events` | any | Ingest a disruption event (idempotent on its key) |
| GET | `/blast-radius` | any | Broken jobs with reasons, promises at risk |
| GET | `/disruptions` | any | Disruption cards, broken jobs, promises at risk, completion curves, modelled cost of doing nothing |
| POST | `/readiness/evaluate` | any | Readiness class of every repair order |
| POST | `/intake/extract` | any | Supplier free text to a draft ETA: `EXTRACTED` or `ABSTAINED`, with flags and evidence |
| POST | `/intake/confirm` | manager | Confirm a draft. The server re-extracts and answers 409 if the fields differ; the ETA is applied and audited |

## Importing repair orders

| Method | Path | Role | Purpose |
| --- | --- | --- | --- |
| POST | `/import/repair-orders` | manager | Body `{"filename", "content_base64", "mode": "check" or "load"}`. Reads a dealer's open-RO export and reports, row by row, what it would load and what it sets aside. `load` also writes the accepted orders through the kernel, audited as `RO_IMPORT` |

The file can be CSV with any common delimiter, tab-separated text in UTF-8, UTF-16 or Windows-1252, an Excel workbook, or JSON (a list of records, or records nested inside an envelope). Columns are recognised by name and by what their values look like, so headers such as `R.O. No.`, `Std Hrs` or `Customer ETA` work, as do files with title rows, a units row under the header, a totals row, or no header at all. Promise times can be `17:00`, `5pm`, `1700`, `17h00`, ISO timestamps, or a date and time split across two columns; durations can be minutes, hours, `1:30`, `1h30` or `90 min`.

A row is set aside, with the reason, when it has no repair order number, its repair order is already open here, its duration is missing or not plausible, or its promise is missing, unreadable, before the import day or more than 14 days after it. Closed lines and summary rows are skipped, and repeated lines are flagged as duplicates. One bad row never stops the rest of the file. VINs are replaced by a keyed token before anything is stored.

Limits: 2 MB and 5,000 rows a file. The response is 413 if loading would take the rooftop past 2,000 open repair orders or 5,000 jobs, and 409 if a job id in the file is already in use; nothing is written in either case.

## Recovery and approval

| Method | Path | Role | Purpose |
| --- | --- | --- | --- |
| POST | `/recovery/run` | manager | Plan in-process, submit the proposal, verify it, return evidence against the baselines |
| POST | `/recovery/jobs` | manager | Queue a recovery or protect run for the planner workers. Body `{"mode": "recover" or "protect", "budget_s": 0.2–30}`. Answers 202 with a job id |
| GET | `/recovery/jobs/{job_id}` | manager | `QUEUED`, `RUNNING`, `DONE` or `FAILED`, position in the queue, and when done the same result as `/recovery/run`. Unknown or foreign ids are 404 |
| GET | `/recovery/runs/latest` | any | Latest evidence: plan variants, impact, curves, finish-time changes, technician pay impact, proposal |
| POST | `/proposals` | agent, manager | Submit a typed proposal (contract check and verifier) |
| GET | `/proposals/{id}/assurance` | any | C1–C7 one by one, read-set freshness, hashes |
| POST | `/proposals/{id}/approve` | manager | Body `{"reason"}`. The approver is the token subject. Commits |
| POST | `/proposals/{id}/commit` | any | Low-level commit with an approval that must match the token |
| GET | `/replay/{id}` | any | Proposal, verification, approvals, evidence, audit rows, outbox |
| GET | `/outbox` | any | Outbox counts and recent rows |
| GET | `/audit/verify` | any | Recompute the audit hash chain |

Recovery evidence includes `billing_basis` (hashed into the audit chain), `confidence` (expected promises kept before and after) and `technician_pay` (each technician's hours finishing today before and after; anyone losing more than an hour is flagged, because flat-rate pay follows completed hours).

### Commit results

| Result | HTTP | Meaning | Writes |
| --- | --- | --- | --- |
| `COMMITTED` | 200 | Applied atomically | State, reservations, audit, outbox |
| `ALREADY_COMMITTED` | 200 | Idempotent replay | None |
| `POLICY_DENIED` | 403 | Role, identity mismatch, spend, self-approval or autonomy | Audit |
| `STALE_READ_SET` | 409 | Something the proposal read has changed | Audit only |
| `EXPIRED` | 410 | Past `expires_at` (at most 60 minutes) | Audit |
| `VERIFIER_REJECTED` | 422 | A C1–C7 violation on live state | Audit |
| `PROPOSAL_CONTRACT` | 422 | Write set not inside read set, missing ids, lifetime too long | None |

## Promises

| Method | Path | Role | Purpose |
| --- | --- | --- | --- |
| GET | `/confidence` | any | Chance each open promise is kept, P50 and P90 finish, band and reason |
| POST | `/confidence/protect` | manager | A verified proposal that keeps more promises in expectation and breaks none the plan keeps. 409 if the plan is already broken or nothing safer exists |
| POST | `/promise/quote` | manager | Body `{"jobs": [{"duration_min", "required_skill", "required_bay_capability", "required_cert", "vehicle_weight_kg"}]}`, 1–6 jobs in order. Times the store can promise at 80, 90 and 95% confidence, without moving promised work. Nothing is saved |
| GET | `/promise/calibration` | manager | The store's calibration: target confidence to model quantile, history size, fitted time |
| PUT | `/promise/calibration` | admin | Body `{"levels": {"0.9": 0.725}, "history_quotes": 600}`. Targets 0.8, 0.9 or 0.95; quantiles 0.5–0.995; at least 200 past quotes. Audited |
| GET | `/network` | manager, group_ops | The dealer group: each store's name, drive time, bays online and load. No customer data. 404 if the store is in no group |
| POST | `/network/quote` | manager | Same body as `/promise/quote`. Home quote plus the nearest sister-store options ranked by when the car is back at the home store, and the stores not offered with the reason |
| PUT | `/network/membership` | admin | `{"group_id", "display_name", "lat", "lon", "shares_capacity"}` |

Quotes apply the store's calibration when one exists and return `calibrated: true`.

## Value and ledger

| Method | Path | Role | Purpose |
| --- | --- | --- | --- |
| GET | `/ledger` | any | Verified Promise Ledger: entries, totals, verification on read, invoice preview |
| GET | `/value/summary` | any | Modelled saving from committed recoveries, by component |
| GET | `/value/business-model` | any | Per-rooftop economics, scale, price book |
| GET | `/value/business-case` | any | `?rooftops=&ros_per_year=`: scenario table from tenant rates |
| POST | `/impact/pnl` | manager | Single-event P&L; rates come from tenant configuration, never from the caller |
| GET | `/impact/parts-anomalies` | any | Parts with unusual lateness |
| GET | `/impact/cross-store` | any | Cross-store comparison of recorded P&L statements |

## Operations Hub read models

| Method | Path | Returns |
| --- | --- | --- |
| GET | `/workshop/overview` | Open repair orders, status counts, on-track share, bay load, technicians, parts on hand, provenance flags |
| GET | `/repair-orders` | Open repair orders, most urgent first |
| GET | `/repair-orders/{ro_id}` | Concern, jobs with findings and bindings, parts with ETAs, supplier offers |
| GET | `/repair-orders/{ro_id}/component-bindings` | Resolution state and component ids for each open job |
| GET | `/vehicle/hotspots` | Markers per assembly with counts and worst status |
| GET | `/vehicle-models/{asset_id}/asset-manifest` | Components, assemblies, anchors, explode vectors, licence |
| GET | `/activity` | Activity feed from the audit log |
| POST | `/ai/explain` | Explanation grounded in the snapshot and the current run |
| POST | `/whatif` | Sandbox comparison (delay a part, remove a technician, take a bay offline). Never saved |
| POST | `/arena/run` | Agent Arena on a sandbox copy of the current state (manager) |

Values with no source are `null`, and the hub shows "Not supplied" or "Not connected".

## Cabin (customer token)

A customer token has `role: customer` and a `vehicle_token` claim. It works only on these routes, and every answer is limited to that vehicle with no costs, staff or other customers.

| Method | Path | Returns |
| --- | --- | --- |
| GET | `/cabin/vehicle` | The vehicle's repair orders in plain language |
| GET | `/cabin/asset-manifest` | The vehicle model manifest |
| POST | `/cabin/report/analyse` | `{text}` to a system and region, an optional follow-up question, and drop-off slots |
| POST | `/cabin/appointments` | `{text, slot_start_min}`. Books through the kernel; 409 for a stale slot, 422 if unclear, 429 above two open bookings |
| GET | `/cabin/ro/{ro_id}` | Journey, promise, expected finish (none while re-planning), parts, hologram focus |
| GET | `/cabin/ro/{ro_id}/handover` | After every job is closed: work done, parts replaced, finish against promise, audit record |

## Development-only routes

Refused outside `PRAVEX_ENV=dev`: `/demo/session`, `/demo/cabin-session`, `/demo/scenario`, `/demo/hub-fixture`, `/demo/engine-finding`, `/demo/network`, `/demo/complete-ro` and `/demo/outbox/drain`.

## Sign-in

Production sets `PRAVEX_JWT_ALGORITHM=RS256` and `PRAVEX_JWT_JWKS_URL` to the identity provider's key set. Keys are fetched and cached by `kid`. HS256 with a shared secret is for development only, and the configuration check refuses development secrets outside development.
