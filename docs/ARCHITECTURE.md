# Architecture

PRAVEX is a modular monolith: one FastAPI service over PostgreSQL, with planner workers that can run as separate processes. Every write to the workshop goes through one component, the Promise Kernel. Everything else reads state, proposes, or explains.

```
 DMS read adapter, supplier messages ──► state (PostgreSQL, row-level security)
                                               │
                                               ▼
                     recovery service ── hybrid planner (no state access) ── baselines priced with the same cost
                                               │
                                               ▼
           proposal ──► Promise Kernel: contract check ─► verifier C1–C7 ─► stored
 manager approves ──► Promise Kernel: policy (signed identity, separation of duties, spend) ─► read-set check
                       ─► re-verify on live state ─► apply ─► hash-chained audit ─► outbox (same transaction)
 outbox worker ──► shadow DMS sink today; partner write adapter behind PRAVEX_ENABLE_DMS_WRITEBACK
```

## Module boundaries

`lint-imports` enforces these rules on every build (contracts in `pyproject.toml`):

- `domain` depends on nothing.
- `verify` imports only `domain`, so the checker cannot be influenced by the planner.
- Only `kernel` imports `state.write`. No other code can change workshop state.
- `planning` and `sim` never import state, kernel or API code. Planning is a pure function of a snapshot.

| Package | Responsibility |
| --- | --- |
| `domain` | Typed models: repair orders, operations, parts, bays, technicians, events, proposals, principals |
| `state` | Repositories, SQL, migrations (Alembic), row-level security policies |
| `kernel` | The only writer: submit, verify, commit, audit, outbox, group membership, calibration |
| `planning` | Hybrid planner, baselines, cost model |
| `verify` | Constraint checks C1–C7 on a candidate plan |
| `services` | Recovery, Promise Confidence, Promise Quote, Promise Network, ledger, dashboard read models, Cabin |
| `adapters` | Reading dealer data: the repair-order importer for DMS exports, the public datasets, the simulated DMS |
| `agents` | Supplier-message intake and the reference agents used by the Agent Arena |
| `api` | Routes, request schemas, authentication |
| `worker` | Planner worker for queued recovery jobs |
| `outbox` | Outbox drain to the DMS sink |

## Promise Kernel

A proposal names what it read (entity ids and versions) and what it will write. The kernel refuses a proposal whose write set is not inside its read set. At commit time it:

1. checks policy: the approver is the token's subject, the approver did not propose it, the spend is inside the role's limit, and the autonomy level allows it;
2. checks the read set against current versions (optimistic concurrency); any change means `STALE_READ_SET` and zero business writes;
3. re-runs the verifier on live state;
4. applies the changes, appends a hash-chained audit row and writes the outbox intent, all in one transaction under a per-rooftop advisory lock.

The application role in PostgreSQL has no `UPDATE` or `DELETE` on the audit table, so the chain cannot be rewritten from the app.

## Verifier (C1–C7)

| Check | Rule |
| --- | --- |
| C1 | Technician skill, certification (valid until the job ends) and shift |
| C2 | Parts: in stock or covered by a real supplier offer, fitment and freshness, no job before the P90 arrival, shared stock not over-allocated |
| C3 | Job dependencies kept; started or completed work is never moved |
| C4 | Bay online, with the capability and lift rating the vehicle needs |
| C5 | Inside the operating calendar, with the job's real duration |
| C6 | No technician double-booked |
| C7 | No bay double-booked, and an immobilised vehicle stays where it is |

The verifier fails closed: an unknown vehicle state or an unverified part requirement is a violation, not a pass. It shares no code with the planner. A second, independent oracle (`tests/production/oracle.py`) is written from the domain rules alone and checks every benchmark plan again.

## Hybrid planner

All members are priced by one function, `planning/economics.economic_cost`. The CP-SAT objective is the same function in integer units, and a test checks that both agree.

| Member | What it contributes |
| --- | --- |
| List rules (EDD, slack, ATC, FIFO) for every sourcing choice | A plan in milliseconds, a warm start and a fallback |
| Iterated local search and promise repair | Fixes the specific late jobs a rule ordered badly |
| Joint CP-SAT (small days) | Chooses suppliers and the schedule together, with a proven lower bound |
| CP-SAT against large-neighbourhood search (larger days) | Exact repair of small groups of repair orders on big shops |
| Sequencing model | For pure job-shop problems (benchmarks), one CP-SAT worker per core |

Plans are ranked **promise-first**: fewest broken promises, then modelled cost. A cheaper plan can never buy a broken promise. The cost includes lateness, carry-over to tomorrow, freight, overtime, churn risk and a small price on the worst-served customer's lateness, so the plan cannot keep the average low by leaving one customer very late. That fairness term is left out of the search objective for pure sequencing models, where it slowed proofs, and the plan is still priced with it.

The product budget is 1.8 s for days with up to 30 pending jobs and 4.4 s beyond. Under load the synchronous route shortens the budget when other recoveries are waiting (2.0 s, or 1.0 s for longer queues), and planner threads run at a lower OS priority so screen reads stay fast.

## Planner workers

```
hub ── POST /recovery/jobs ──► API ── insert planner_job (QUEUED) ──► PostgreSQL
                                                                         │ claim: FOR UPDATE SKIP LOCKED
hub ◄── GET /recovery/jobs/{id} ── API ◄── result (DONE) ◄── planner worker × N: plan, verify, propose
```

Planning moves out of the web process: screens stay fast however many recoveries are queued, and capacity grows by adding workers (`docker compose up --scale planner=N`, one per spare core). Workers are crash-only. An expected failure is recorded on the job; anything else stops the worker, the job is claimed again after 90 s, and after three crashed attempts it reads as failed. `POST /recovery/run` runs in-process and stays for single-store installs and the demo.

## Promise Confidence and Protect

`GET /api/v1/confidence` replays the current plan on 600 simulated days. Part arrivals are log-normal through the supplier's P50 and P90 quotes; durations are log-normal around book time. Jobs keep their dispatch order and wait for parts, predecessors, technicians and bays. For each open promise the service returns the chance it is kept, the P50 and P90 finish, a band (likely, at risk below 80%, late on plan) and the main reason. Random draws are tied to entity ids, so two plans are compared on the same simulated days.

`POST /api/v1/confidence/protect` looks for a plan with more promises kept in expectation. It gives each weak promise an earlier safety target, re-solves small groups with CP-SAT, and accepts a candidate only if it breaks no promise the current plan keeps and its gain beats any extra cost. The result is an ordinary proposal: verified, approved by a manager, committed by the kernel.

`calibrate()` fits the model to a store's own history: actual versus book time for completed jobs and actual versus quoted arrival for parts.

## Promise Quote and calibration

`POST /api/v1/promise/quote` answers the advisor's question at write-up: "when can I promise this car?". The new job is placed around today's plan without moving any promised work, the result is replayed on simulated days, and the quote gives the times the store can promise at 80, 90 and 95% confidence. Nothing is saved.

A model can be honest but cautious. Calibration fixes that per store. From the store's scored quotes, `fit_calibration` finds for each target the lowest model quantile whose promises were actually kept at least that often. The mapping is stored per rooftop (admin-only, audited), and quotes then say `calibrated: true`. If the model is too optimistic for a store, calibration can only make it more cautious, up to the 0.99 quantile.

## Promise Network

For a dealer group, `POST /api/v1/network/quote` quotes the home store first, then the nearest sharing stores (at most six, by drive time), with the drive time added. A sister store is offered only if the job weakens none of its existing promises. Stores share a promise time and a drive time, never customers or repair orders. Membership is opt-in per store, and row-level security makes a group visible inside its tenant only.

## Supplier-message intake

Free text from a supplier becomes a draft ETA in stages: a screen for control language ("reserve them all for RO-207"), grounding against literal catalogue ids, a deterministic time parser, and consistency checks. An optional LLM is consulted only when no ETA was found, and its answer is accepted only with a verbatim span and the same part. The output schema is part, ETA and quantity, nothing else, and a manager confirms before anything changes.

## Repair-order import

`adapters/dealer_import.py` turns a DMS export into repair orders and jobs without assuming a layout. It decodes the bytes (UTF-8, UTF-16 with or without a byte-order mark, Windows-1252), picks the format (delimited text, Excel, JSON with nested records), finds the header row or decides there is none, then assigns columns. Each column is scored twice, by its name against a vocabulary of DMS headers and by a profile of its values (clock times, durations, VIN-shaped strings, waiter words), and the three columns an import cannot do without (repair order, promise, duration) are chosen together so that one strong guess cannot take another's column. Date order (day-first or month-first) is decided once per file, and the duration unit once per column.

Every row ends in one of four outcomes: loaded, set aside with a reason, skipped (closed lines, totals, units rows), or flagged as a duplicate. Nothing raises: a value the domain model rejects sets aside its row or its repair order, never the file. The API route parses against the rooftop's current snapshot (its skills, close time and open repair orders) and, in `load` mode, hands the result to the kernel, which writes it in one transaction under the rooftop lock and audits it as `RO_IMPORT`. Like the other DMS syncs, an import records what the dealer already has; it is not a PRAVEX decision and does not go through the proposal path.

## Verified Promise Ledger

Each recovery freezes a billing basis (counterfactual, broken promises on both sides, promises protected, bay-hours recovered). The kernel writes its SHA-256 into the audit chain in the same transaction. A ledger entry exists only for an approved, committed proposal, and `GET /api/v1/ledger` re-verifies the chain and every basis on each read. An entry that fails a check bills zero.

## Operations Hub and Cabin

`frontend/` is a React 19 and three.js app with two pages from one build: the manager hub (`/`) and the customer Cabin (`/cabin.html`). A typed client (`src/api.ts`) calls the read models in `services/dashboard.py` and the action routes.

The 3D scene loads one compressed vehicle model keyed by a manifest of components, assemblies, anchors and explode vectors. Markers appear only where a job is bound to a component. A binding has a resolution state (exact part, exact assembly, subsystem only, unresolved); only an exact part can be taken apart and shown in red. A DMS sync is the only way a binding changes, and it is audited.

The Cabin shows the customer the same workshop facts, limited to their own vehicle: report a problem (classified into a system, never a part), the visit with the promise, and a handover replay once every job is closed. While a visit is being re-planned, the Cabin shows the promise and no time from the broken plan.

## Data and migrations

Seven Alembic migrations build the schema: baseline with row-level security, P&L statements, recovery runs and role grants, repair semantics, dealer groups, quote calibration and the planner job queue. Every table carries `tenant_id` and `rooftop_id`. The app connects as `pravex_app`, a role without `BYPASSRLS`, and every transaction sets the tenant and rooftop from the token.

## Scale

Kernel submit and commit take about 40 ms per proposal on PostgreSQL. One advisory lock per rooftop means rooftops scale out across API and worker replicas. Planning is CPU-bound and stateless. On two cores, one recovery takes up to 4.5 s and a worker completes about 790 recoveries per core-hour. A 3,000-rooftop peak hour (about 2,700 recoveries) therefore needs about 3.4 cores. Results are in `docs/TEST_REPORT.md`.
