# PRAVEX — 60-Second Orientation

> When a part slips, a technician is absent, or a bay goes down, every other promise in the shop quietly breaks. PRAVEX recomputes the whole shop, proves the new plan with an independent verifier, requires a human to approve it, and refuses to commit if anything changed in the meantime. In the live demonstration, a competing stale proposal is rejected with zero business-state or outbox side effects. PRAVEX begins as a partner-approved, read-only overlay on the dealer's own system; the prototype runs on reproducible synthetic Bengaluru rooftop data with every external fact, assumption, and generated record clearly labelled.

---

## What Runs Out of the Box (Two Currency-Isolated Scenarios)

| Scenario ID | Scope | Currency | Baseline Highlight |
|---|---|---|---|
| **`BLR-HERO-01`** | Metro Auto Group — Rooftop #01, Whitefield, Bengaluru (`10` bays, `16` techs, `31` multi-op ROs, `67` operations, `C3` chains) | **INR (`₹`)** | Solenoid slip `+180 min` on heavy bay `B-08` + `11:15` tech `T-12` absence → `RO-BLR-014` finishes at `3:15 PM` (`45 min` early, `165 min` heavy-bay blockage avoided) |
| **`S-MATH-01`** | Stage 2 Canonical Golden Replay (`4` bays, `6` techs, `6` single-op ROs) | **USD (`$`)** | Preserved untouched: `+$300.50 USD` net objective delta, `165 min` blocked time avoided, `$37.00` freight, `CP_SAT · OPTIMAL` |

**Never mix currencies:** INR scenarios never show `$`; `S-MATH-01` never mixes USD arithmetic into INR views.

---

## One-Command Local Start

Prerequisites: Python `3.11+`, Node.js `20+` (`npm`).

```powershell
# Windows PowerShell
.\start.ps1
```

```bash
# macOS / Linux
chmod +x start.sh && ./start.sh
```

- **Manager Operations Hub:** `http://localhost:5173/`
- **Read-Only Customer Promise Tracker:** `http://localhost:5173/?persona=customer` (or `Customer View` button in Topbar)
- **FastAPI OpenAPI / Swagger UI:** `http://localhost:8000/docs`

*(If running via Docker Compose, see `docker-compose.yml` -> `docker compose up --build`; not tested on hosts without a running Docker daemon.)*

---

## Reproducing Tests, Build, E2E & 90-Seed Benchmark

```powershell
# 1. Backend unit, kernel-invariant, multi-op engine, W5/W6/W7/W8 suite
cd backend
..\.venv\Scripts\python.exe -m pytest -v

# 2. Frontend TypeScript + Vite build + Playwright E2E (start backend :8000 & frontend preview :5173)
cd ..\frontend
npm ci
npm run build
npx playwright test --reporter=list

# 3. Regenerate 90-seed paired benchmark (30 seeds x 3 families x 4 planners)
cd ..
.\.venv\Scripts\python.exe scripts\run_benchmark.py
```

---

## Explicit Boundaries (Synthetic / Simulated vs. Not Implemented)

- **Synthetic data:** All repair orders, suppliers, technician initials, tokenised vehicles (`veh-*`), 28 supplier intake samples, and 90 paired benchmark days are generated or hardcoded synthetic data (`SYNTHETIC DATA — DEMONSTRATION ONLY`). Zero customer names, phone numbers, VINs, or licence plates exist.
- **Simulated execution:** Commits write to a local SQLite transaction and stage `SIMULATED_PENDING` intents (`HOLD_PART`, `RESCHEDULE_OPERATION`, `UPDATE_PROMISE_DRAFT`). No external DMS write-back, supplier PO, or live SMS/WhatsApp message is dispatched.
- **Not implemented / Production blockers:** No live Tekion ARC/APC/DMS credentials; header-based identity (`X-Role`) is a local demo adapter rather than OIDC/RBAC; PostgreSQL multi-tenant RLS and durable outbox workers belong to future P3/P4 pilot milestones; Bengaluru five-dealer discovery (`docs/dealer_discovery/`) awaits human field calls (`n = 0`).

See [`docs/EVIDENCE.md`](docs/EVIDENCE.md), [`docs/CLAIM_BOUNDARY.md`](docs/CLAIM_BOUNDARY.md), [`docs/DEMO_SCRIPT.md`](docs/DEMO_SCRIPT.md), [`docs/API.md`](docs/API.md), and [`docs/DATA_PROVENANCE.md`](docs/DATA_PROVENANCE.md).
