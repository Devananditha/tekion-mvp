# Requirements Traceability Matrix

> **Last reconciled:** 2026-11-28 (Gates A–D / W0–W9 on branch `stage3-finalist`).  
> Statuses reflect verified implementation on synthetic data (`BLR-HERO-01` INR & `S-MATH-01` USD) vs explicit production/human boundaries.  
> **Missing Stage 3 source inputs:** `docs/inputs/tekion_session_notes.md` (`NOT PROVIDED`), `docs/inputs/nextune_transcripts.md` (`NOT PROVIDED`).

| Requirement | Module / UI | Evidence | Status |
|---|---|---|---|
| Immutable USD golden fixture (`S-MATH-01`) | `domain/scenario.py`, `data/scenario.json` | `pytest`, `golden-path.spec.ts` (`+$300.50 USD`) | IMPLEMENTED & PRESERVED |
| Bangalore 10-bay digital twin (`BLR-HERO-01`, INR, `C3` chains) | `backend/app/datagen/`, `data/sources.yaml` | `test_datagen_quality.py` (`5 passed`), `DATA_QUALITY_REPORT.md` | IMPLEMENTED (SYNTHETIC) |
| Whole-shop CP-SAT + verified fallback + status contract | `services/recovery.py`, `domain/models.py` | `test_recovery_and_verifier.py` (`16 passed`, OR-Tools `9.15.6755`) | IMPLEMENTED |
| Multi-op `C3` precedence, 3 disruption families, 4-planner comparison | `recovery.py`, `verifier.py`, `baselines.py`, `ledger.py` | `test_w2_engine_and_baselines.py` (`5 passed`), `blr-hero.spec.ts` | IMPLEMENTED |
| Independent verifier (`C1–C7`) + 9 negative kernel invariants | `services/verifier.py`, `services/store.py` | `test_w3_kernel_invariants.py`, `test_promise_kernel.py` | IMPLEMENTED (LOCAL SQLITE) |
| SHA-256 hash-chained SQLite audit & tamper detection | `services/store.py`, `/api/v1/audit/verify-chain` | `test_w3_kernel_invariants.py`, `blr-hero.spec.ts` | IMPLEMENTED (`local_demo_sqlite`) |
| Agent Arena v2 (`CONTENTION: B-08`, zero side effects) | `services/arena.py`, `AgentArenaPage.tsx` | `test_w3_kernel_invariants.py`, `blr-hero.spec.ts`, `golden-path.spec.ts` | IMPLEMENTED |
| Modular Slide-4 Operations Hub + Blast-Radius + Claim Boundary | `frontend/src/` (`pages/`, `components/`, `hooks/`) | `npm run build`, all 6 Playwright specs | IMPLEMENTED |
| Thin read-only 3-screen Customer Promise Tracker | `services/customer_tracker.py`, `CustomerTrackerApp.tsx` | `test_w5_customer_tracker.py` (`3 passed`), `customer-tracker.spec.ts` | IMPLEMENTED (`0` mutation authority) |
| Mode 1 AI Intake + 28-msg eval + `OFF` toggle + template explainer | `services/intake.py`, `services/explainer.py`, `AiIntakePanel.tsx` | `test_w6_intake.py` (`5 passed`, `100%` held-out), `w6-intake-explain.spec.ts` | IMPLEMENTED (Mode 1 active; Mode 2 gated OFF) |
| 90-seed paired benchmark (`30/family`) + reconciled INR calculator | `services/benchmark.py`, `services/impact.py`, `AnalyticsPage.tsx` | `scripts/run_benchmark.py` (`69.18s`), `test_w7_benchmark_and_impact.py`, `w7-benchmark-impact.spec.ts` | IMPLEMENTED (`Modelled opportunity value`) |
| Read-only host DMS overlay adapter contract + sample adapter | `adapters/readonly_overlay.py`, `docs/INTEGRATIONS.md` | `test_w8_adapter_contract.py` | IMPLEMENTED (`write_back_enabled=False`) |
| Reviewer docs, OpenAPI ref, claim boundary, 4-min script & video runbooks | `README.md`, `docs/API.md`, `EVIDENCE.md`, `DEMO_SCRIPT.md`, `CLAIM_BOUNDARY.md` | Inspected docs & OpenAPI dump | COMPLETE (videos pending human capture) |
| W9 Bengaluru dealer discovery kit & call log | `docs/dealer_discovery/` | 4 kit files created | READY FOR HUMAN CALLS (`n = 0`) |
| Live Tekion ARC/APC/DMS write-back, OIDC RBAC, PostgreSQL RLS, external dispatch | Production pilot architecture | Not connected (`host DMS remains authoritative`) | NOT STARTED (P3/P4 Blockers) |
