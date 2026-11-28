# Integration Architecture & Read-Only Overlay Contract

> **Core Invariant:** The host DMS (e.g., Tekion DMS / ARC / APC in a partner pilot) remains the **single system of record**. PRAVEX does not claim live Tekion connectivity, credentials, or production write-back in this prototype.

---

## 1. Documented Overlay Adapter Contract (`backend/app/adapters/readonly_overlay.py`)

Any host DMS adapter integrates strictly through the read-only + staged-intent boundary defined by `HostDmsOverlayAdapter`:

| Method / Property | Contract | Current Prototype Implementation (`SyntheticDmsOverlayAdapter`) |
|---|---|---|
| `adapter_id: str` | Stable identifier stamped onto ingested state snapshots & audit records | `"synthetic-readonly-overlay/1.0"` |
| `write_back_enabled: bool` | Explicit write guard (`False` in read-only overlay stage P3) | `False` |
| `fetch_rooftop_snapshot(tenant_id, rooftop_id, scenario_id) -> dict` | Fetches versioned repair orders, operations, bays, technicians, parts, and supplier quotes using tokenised vehicle IDs (`zero real PII`) | Reads reproducible synthetic `BLR-HERO-01` (`INR`) or `S-MATH-01` (`USD`) snapshots (`verified` via `tests/test_w8_adapter_contract.py`) |
| `stage_simulated_intents(tenant_id, intents) -> dict` | Stages verified intents locally (`HOLD_PART`, `RESCHEDULE_OPERATION`, `UPDATE_PROMISE_DRAFT`) after Promise Kernel commit | Returns `{"dispatch_mode": "SIMULATED_PENDING_LOCAL_ONLY", "external_write_executed": False}` |

Future production progression:
- **P3 (Partner-Approved Read-Only Shadow Pilot):** Swap `SyntheticDmsOverlayAdapter` for read-only ARC/DMS webhook/API feeds; all outputs stay advisory.
- **P4 (Controlled Write-Back):** Enable partner-authorised outbox workers per allow-listed action type with durable idempotency and reconciliation callbacks.

---

## 2. External Tooling & Connector Register

| Tool / Service | Status in Repository | Details |
|---|---|---|
| **OR-Tools CP-SAT (`9.15.6755`)** | **Active local solver** | Used inside `backend/app/services/recovery.py` and `baselines.py`. |
| **Tekion ARC / APC / DMS** | **NOT INTEGRATED** | No live credentials or network calls; synthetic adapters & simulated outbox only. |
| **External LLM / Messaging / Payments** | **OFF / NOT INTEGRATED** | AI Intake Mode 1 runs purely with deterministic regex/rules (`PRAVEX_INTAKE_LLM_ENABLED=0` default). Zero WhatsApp/SMS/Stripe dispatch. |
| **PostgreSQL / Telemetry SaaS** | **NOT INTEGRATED** | Local SQLite WAL DB (`data/pravex.db`) used for prototype demonstration. |
