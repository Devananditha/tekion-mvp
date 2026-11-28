# Delivery Roadmap — P0 to P5 & Stage 3 Workstreams

> **Last updated:** 2026-11-28 (Gates A–C PASS; Gate D docs & kit complete; human videos & W9 field calls pending on branch `stage3-finalist`).

## Core Platform Phases (P0–P5)

| Phase | Goal | Current Status | Exit Gate |
|---|---|---|---|
| P0 — Hardening | Pinned deps, `C1–C7` sweep-line verifier, OCC invariants, hash-chained audit, truthful CP-SAT/fallback contract | **IMPLEMENTED (Verified 2026-11-28)** | `pytest -v` (`61 passed`), zero side-effect negative invariants proven |
| P1 — Integrated Demo | Modular Slide-4 Operations Hub + 10-bay Gantt, Blast Radius, read-only Customer Tracker, Mode 1 AI Intake, 90-seed Benchmark & Impact | **IMPLEMENTED (Verified 2026-11-28)** | `tsc -b && vite build` clean, 6 Playwright E2E specs passing, single-currency USD/INR isolation |
| P2 — Agent Arena | Deterministic barrier race (`OCC_VERSION_MISMATCH` / `409`) with unchanged business hash & outbox | **IMPLEMENTED (Local Proof)** | Proven on both `S-MATH-01` and `BLR-HERO-01` (`CONTENTION: B-08`) |
| P3 — Pilot Overlay | Partner-approved read scopes (`HostDmsOverlayAdapter`), PostgreSQL + RLS, OIDC/RBAC, W9 dealer calibration | **PROPOSED (Blocker: Partner + Human Calls)** | Legal/privacy sign-off, `n >= 5` W9 dealer calls replacing assumptions |
| P4 — Controlled Write-Back | Durable external ACID outbox workers, partner API write-back, rollback & reconciliation | **PROPOSED** | Partner contract, action allow-list, transaction/recovery drills |
| P5 — Gated Extensions | Optional Mode 2 LLM intake & advisory extensions under held-out abstention gates | **GATED / PARTIAL** | Mode 1 + Mode 2 span-grounding guard built & tested (`PRAVEX_INTAKE_LLM_ENABLED=0` default) |

## Stage 3 Execution Gates (W0–W9)

| Gate | Workstreams | Current Status | Blocking Note |
|---|---|---|---|
| Gate A — Baseline & Truth | W0 (CP-SAT contract truth, clean install/tests/E2E, doc sync) | **PASS** | Checkpoint `a6b9303` |
| Gate B — Hero Journey | W1 (Bengaluru twin), W2 (multi-op/3 disruptions), W3 (kernel & Arena v2), W4 (Slide-4 UI) | **PASS** | Checkpoints `6657396`, `9ada5f0`, `21591b5`, `9bde452` |
| Gate C — Visible Proof & CX | W5 (Customer Promise Tracker), W6 (AI Intake & Explainer), W7 (90-seed Benchmark & Impact) | **PASS** | Checkpoints `5689805`, `6863aaf`, `d1495cb` |
| Gate D — Packaging & Fieldwork | W8 (Claim Boundary UI, OpenAPI/Evidence/Demo docs + video runbooks), W9 (Bengaluru discovery kit) | **PARTIAL** | All code, docs, adapter contract, and W9 kit complete & verified; **human video recording & `n >= 5` dealer calls pending**. |

Passing synthetic demos or benchmarks is never evidence of production readiness or measured dealer ROI.
