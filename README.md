# PRAVEX

**Promise Recovery and Assurance through Verified EXecution**  
Verified Service Recovery and Repair Assurance Platform · Theme 1: AI & Automation

PRAVEX is a service-operations decision and assurance layer for dealership workshops. It evaluates disruptions across repair orders, parts, technicians and bays; proposes a whole-shop recovery; independently verifies C1–C7; requires human authority; revalidates the proposal read-set; and records a replayable local commit trace.

> **SYNTHETIC DATA — DEMONSTRATION ONLY.** The included six-RO scenario is simulated. This repository does not connect to Tekion, ARC, APC, a dealer DMS, live suppliers, customers, or payment systems. The host DMS remains authoritative.

## What is implemented

- FastAPI + Pydantic v2 API with versioned `/api/v1` routes and OpenAPI docs.
- Synthetic state for six repair orders, four bays, six technicians and three supplier offers.
- Rule-based readiness classification with precedence `UNKNOWN → BLOCKED → AT_RISK → READY`.
- Supplier eligibility gates for fitment, quantity, stock, quote validity, freshness and geography; rejected offers retain typed reasons.
- CP-SAT scheduling adapter using OR-Tools when installed; deterministic fail-closed fallback when unavailable or unable to return a feasible result.
- Independent verifier for C1 skill/certification, C2 parts readiness, C3 precedence, C4 bay capability, C5 calendar, C6 technician exclusivity and C7 bay/physical state.
- Promise Kernel proposal lifecycle, human approval, expiry check, read-set revalidation, SQLite transaction, audit and simulated outbox intent.
- Idempotent event ingestion and stale-state HTTP 409 behavior.
- Agent Arena concurrency demonstration: first writer commits; second proposal from the old state is rejected.
- React + TypeScript + Vite + Tailwind v4 Operations Hub with Overview, Workshop, Disruptions, Recovery, Promise Tracker, Verification, History/Audit and Analytics screens.
- Pytest unit and API integration coverage for the safety-critical golden path.

## Quick start (Windows PowerShell)

Prerequisites: Python 3.11+, Node.js 20+, npm.

```powershell
.\start.ps1
```

Or start the services separately:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r backend\requirements.txt
uvicorn app.main:app --app-dir backend --reload --port 8000
```

In a second terminal:

```powershell
cd frontend
npm install
npm run dev
```

Open **http://localhost:5173**. API docs: **http://localhost:8000/docs**. Health: **http://localhost:8000/health**.

## Quick start (macOS / Linux)

```bash
chmod +x start.sh
./start.sh
```

Or run backend and frontend separately:

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r backend/requirements.txt
uvicorn app.main:app --app-dir backend --reload --port 8000
```

```bash
cd frontend && npm install && npm run dev
```

## Docker Compose

```bash
docker compose up --build
```

Frontend: http://localhost:5173 · API: http://localhost:8000/docs.

## Core demo flow

1. Open the Operations Hub; confirm the persistent synthetic-data banner.
2. Select **Run recovery plan**. The service filters suppliers, produces a candidate schedule and independently checks C1–C7.
3. Inspect the eligible hotshot offer, rejected unverified offer, ETA range, schedule and objective ledger.
4. Approve with a reason. The Promise Kernel revalidates the read-set and commits local schedule state, audit and a simulated outbox intent in one SQLite transaction.
5. Open **History & audit** to inspect the trace.
6. Use **Run Agent Arena** under Verification to see two proposals read the same version; one commits and the other is rejected as stale.
7. Optional: **Simulate event** advances the state version; any proposal generated before that event becomes stale.

## Important API routes

| Method | Route | Purpose |
|---|---|---|
| GET | `/health` | Service health |
| GET | `/api/v1/state` | Versioned synthetic rooftop snapshot + readiness |
| POST | `/api/v1/readiness/evaluate` | Re-evaluate readiness |
| POST | `/api/v1/events` | Idempotent event intake |
| POST | `/api/v1/recovery/proposals` | Generate whole-shop proposal |
| POST | `/api/v1/proposals/{id}/verify` | Independent C1–C7 verification |
| POST | `/api/v1/proposals/{id}/approve` | Human approve/reject + guarded commit |
| GET | `/api/v1/replay/{scenario_id}` | Replay ledger |
| GET | `/api/v1/metrics` | Canonical synthetic metrics |
| POST | `/api/v1/agent-arena/run` | Concurrency proof |
| POST | `/api/v1/demo/reset` | Reset local synthetic demo back to `v42` |

The demo adapter uses `X-Tenant-ID`, `X-Rooftop-ID`, `X-Actor-ID` and `X-Role` headers to make role behavior inspectable. It is **not production authentication**. Set `PRAVEX_API_TOKEN` to require a bearer token for local shared demos; production requires a real identity provider, signed claims, tenant membership and server-enforced policy.

## Test

```bash
cd backend
pytest
```

The current backend suite (`34 passed`, verified 2026-11-28 on Python `3.11.4` / `ortools 9.15.6755`) covers supplier filters, `P²` + Welford ETA statistics, strict `UNKNOWN → BLOCKED → AT_RISK → READY` readiness, separate solver status contracts (`engine=CP_SAT`, `solver_status=OPTIMAL`, `termination_reason=PROVEN_OPTIMAL`) & fail-closed verified fallback (`DETERMINISTIC_FALLBACK`), intentional `C1–C7` violation rejections, canonical ledger reconciliation (`+$300.50` delta), guarded commit with 3 typed simulated outbox intents, stale abort (`OCC_VERSION_MISMATCH` / HTTP 409) with zero outbox effects, idempotent event & approval intake, atomic rollback fault-injection, Agent Arena concurrency, role/spending/tenant/rooftop denials, and entity-version mismatches. Frontend `npm ci`, `npm run build` (`tsc -b && vite build`), and Playwright E2E (`frontend/e2e/golden-path.spec.ts`, `2 passed`) are verified against the live local servers.

## Project structure

```text
pravex/
├── backend/
│   ├── app/domain/       # Pydantic contracts and canonical synthetic scenario
│   ├── app/services/     # Readiness, recovery, independent verifier, SQLite store
│   ├── app/main.py       # FastAPI routes and Promise Kernel orchestration
│   └── tests/            # Unit + API integration tests
├── frontend/src/         # React + TypeScript Operations Hub
├── data/                 # Local SQLite database created on first run
├── docs/                 # Architecture, security, API, traceability, roadmap
├── docker-compose.yml
└── start.sh / start.ps1
```

## Evidence and scope boundary

The supplied technical proposal reports the synthetic S-MATH-01 reference values: RO-104 completion 3:45 PM against a 4:00 PM promise; 165 minutes of heavy-bay blocked time avoided; $37 hotshot freight; and +$300.50 synthetic objective delta. The delta is **not dealer profit, revenue or ROI**. The INR per-rooftop figures are separate unvalidated planning assumptions. This implementation preserves those distinctions in the UI and API.

Implemented scope is a local synthetic P0/P1 demonstration plus an Agent Arena P2 proof. Durable PostgreSQL multi-user deployment, partner-approved DMS/supplier read scopes, production identity, ACID outbox dispatch workers, external delivery reconciliation, live telemetry, AI intake, and repair-history extension remain future gated work. See `docs/ROADMAP.md` and `docs/REQUIREMENTS_TRACEABILITY.md`.
