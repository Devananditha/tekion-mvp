# PRAVEX Claim Boundary & Stage 3 Scorecard (§4 & §11 W8)

> Every capability, metric, and UI screen in this repository falls into one of five explicit buckets below. Nothing demonstrated locally on synthetic SQLite state may be presented as live dealer ROI or production readiness.

## 1. Explicit Boundary Matrix

| Bucket | Exact Items in This Repository | Constraints / Honesty Rule |
|---|---|---|
| **IMPLEMENTED (Verified Code + Tests)** | FastAPI `/api/v1/*` (26 routes), OR-Tools `9.15.6755` CP-SAT lexicographic scheduler + fail-closed verified fallback, independent `C1–C7` sweep-line verifier, OCC entity read-set revalidation (`409 STALE_READ_SET`), atomic rollback, SHA-256 hash-chained SQLite audit + tamper test, Agent Arena v2 (`CONTENTION: B-08`), read-only 3-screen Customer Tracker, Mode 1 deterministic AI Intake (`OFF`-switch safe), template Decision Explainer, 90-seed paired benchmark, reconciled impact calculator, and 6 Playwright E2E specs. | Verified only inside local `.venv` Python / Vite preview / SQLite environment (`pytest -v` + Playwright). |
| **SYNTHETIC** | `BLR-HERO-01` (Whitefield, Bengaluru, INR, 31 multi-op ROs, 67 ops), `S-MATH-01` (USD golden fixture), 28 intake evaluation snippets (`pravex-intake-eval-v1`), and 90 benchmark seed days (`20261201..20263230`). | Zero real customer names, phone numbers, emails, VINs, licence plates, or OEM part numbers. |
| **SIMULATED** | Local SQLite `outbox` table (`HOLD_PART`, `RESCHEDULE_OPERATION`, `UPDATE_PROMISE_DRAFT` recorded as `SIMULATED_PENDING`), simulated customer promise updates (`APPROVED_SIMULATED`), and [`SyntheticDmsOverlayAdapter`](../backend/app/adapters/readonly_overlay.py). | Zero external supplier POs, WhatsApp/SMS notifications, payment charges, or host DMS write-back occur. |
| **ASSUMED / US PRIOR** | `3.5%` parts stall prior (`jdp_us_csi_2025`: US `12% × 28%` prior, NOT India observed), `20-min` handover CSI inflection (`jdp_india_csi_2023`: design target only), Bengaluru lane ETAs/freight (`₹800–2,500`), ₹800/hr bay contribution, ₹1,500 handling cost, RO mix shares, and 16-tech/10-bay counts. | All financial calculator totals carry **"Modelled opportunity value (unvalidated)"** until W9 five-dealer validation. |
| **NOT INTEGRATED (Production Blockers)** | Live Tekion ARC/APC/DMS connection or partner API credentials; OIDC/JWT per-user authentication (current `X-Role` header adapter trusts local demo caller); PostgreSQL multi-tenant schema/RLS; durable external outbox dispatch workers & monitoring; real dealer interviews (`n = 0` calls completed). | Host DMS remains authoritative; external deployment/write-back belongs to P3/P4 partner pilots. |

---

## 2. Stage 3 Finalist Scorecard (§4 Self-Audit)

*Scale: `0` missing · `1` claimed · `2` works · `3` works + visible in demo + automated test. ★ indicates must-have `3` rows for code/demo.*

| Scorecard Row | Score | Evidence Path | Status / Gap |
|---|---:|---|---|
| ★ Realistic rooftop data with declared provenance | **3** | `data/sources.yaml`, `backend/app/datagen/`, `data/DATA_QUALITY_REPORT.md`, `tests/test_datagen_quality.py` | Complete (synthetic INR + USD preserved) |
| ★ Reconciled impact model with sensitivity | **3** | `backend/app/services/impact.py`, `docs/FINANCIAL_MODEL.md`, `AnalyticsPage`, `tests/test_w7_benchmark_and_impact.py`, `w7-benchmark-impact.spec.ts` | Complete (`backfill=0` → `₹0`, Stage 2 match) |
| Pilot / validation plan with real dealer inputs | **1** (Human kit ready) | `docs/dealer_discovery/` (`n = 0` dealer calls completed) | **Pending human fieldwork (W9)** |
| ★ CP-SAT executes (not silent fallback) | **3** | `backend/app/services/recovery.py`, `tests/test_recovery_and_verifier.py`, `blr-hero.spec.ts` | Complete (`OPTIMAL` + typed fallback separate) |
| Independent verifier + OCC proven by negative tests | **3** | `tests/test_w3_kernel_invariants.py`, `tests/test_promise_kernel.py` | Complete (all 9 negative invariants verified) |
| One-command setup, pinned deps, green CI-style run | **3** | `start.ps1`, `start.sh`, `backend/requirements.txt`, `frontend/package-lock.json` | Complete (`pytest`, `build`, E2E green) |
| ★ Read-only overlay adapter + documented contract | **3** | `docs/INTEGRATIONS.md`, `backend/app/adapters/readonly_overlay.py`, `tests/test_w8_adapter_contract.py` | Complete (no live Tekion write-back) |
| Honest claim boundary shipped inside the app | **3** | `ClaimBoundaryModal.tsx`, `SyntheticBanner.tsx`, `w7-benchmark-impact.spec.ts` | Complete (Sidebar modal + persistent banners) |
| ★ Live Agent Arena stale-rejection scene | **3** | `AgentArenaPage.tsx`, `backend/app/services/arena.py`, `golden-path.spec.ts`, `blr-hero.spec.ts` | Complete (`CONTENTION: B-08`, `OCC_VERSION_MISMATCH`) |
| Whole-shop recovery vs FIFO/EDD baselines, ≥30 paired seeds | **3** | `backend/app/services/benchmark.py`, `data/benchmark_results.json`, `docs/BENCHMARK_REPORT.md`, `tests/test_w7_benchmark_and_impact.py` | Complete (`90` paired scenarios, `69.18 s`) |
| AI & Automation + Analytics + CX theme fit | **3** | `CustomerTrackerApp.tsx` (W5), `AiIntakePanel.tsx` (W6), `AnalyticsPage.tsx` (W7) | Complete |
| ★ 4-min demo script, fallback, 2 persona videos + 1 API video | **1** (Scripts/runbooks ready) | `docs/DEMO_SCRIPT.md` | **Pending human screen recording (W8)** |
