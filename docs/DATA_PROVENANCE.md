# PRAVEX Data Provenance & Missing Inputs Register

> **Last updated:** 2026-11-28 | Branch `stage3-finalist`  
> **Global rule:** Synthetic ≠ real. Offline build environment did not crawl external URLs (`url_verified: false`, `licence_terms: unknown` recorded explicitly in [`data/sources.yaml`](../data/sources.yaml)).

---

## 1. Deterministic Dataset & Generator Digests

| Artifact | Path | Identifier / Seed | SHA-256 Digest / Count |
|---|---|---|---|
| **Generator Config** | `backend/app/datagen/config.yaml` | `generator_version: 1.0.0` | `config_hash: 98bbbd68d8ebb45262041e72c6f55b335dba1f9a654434bb65c3f67f710ebbc7` |
| **W1 Hero Scenario (`INR`)** | `data/scenarios/blr_hero_01.json` | `BLR-HERO-01` (seed `20261125`) | `dataset_hash: 67329a1ba1d5e3bc80c7b6b9dd4249c997d8054ed3c357a0e6f8be0a313c69c3` (`31` ROs, `67` ops, `10` bays, `16` techs) |
| **W1 Working-Year Twin** | Generated via `build_year(20260101)` | Seed `20260101` (`300` days) | `dataset_hash: ad18aec95ba281219a26844b02162d078f8724f3bc6982624264d0746c7b2b3b` (`9,946` ROs, `341` stalls, `22` absences, `9` outages) |
| **Stage 2 Golden Replay (`USD`)** | `data/scenario.json` | `S-MATH-01` (`v42`) | Immutable Stage 2 USD fixture (`6` single-op ROs, `4` bays, `6` techs) |
| **W6 Intake Evaluation Set** | `data/intake_eval_messages.json` | `pravex-intake-eval-v1` (seed `20261125`) | `28` synthetic snippets (`10` dev, `18` held-out; `100%` accuracy / `100%` poison abstention) |
| **W7 Paired Benchmark** | `data/benchmark_results.json` | `PRAVEX-W7-90-SEED-PAIRED` | `90` scenarios (`30` seeds/family × `3` families, `4` planners each = `360` solves) |

---

## 2. External Source Anchors (`data/sources.yaml`)

| Source ID | Tier | Claim Supported | Explicit Limitation / Handling |
|---|---|---|---|
| `fada_pv_cy2025` | B | Macro PV retail registrations context only | Does not measure service demand (`used_in_calibration: false`). `url_verified: false`. |
| `fada_network` | B | Industry dealership network context (~26,500 multi-category) | Not PV-rooftop-only; not Tekion install base (`used_in_calibration: false`). |
| `bs_fada_workshop_rev` | B | Sanity lower bound (~₹5,000/vehicle) for synthetic RO band | Two-wheeler article quote; blended per-vehicle average only. `url_verified: false`. |
| `acpro_oem_workshops` | B | 10-bay size (incl. express) & ~1,000 cars/mo throughput assumption | Older trade article; Indian brand-specific assumptions remain tagged `ASSUMPTION`. |
| `motorindia_pl` | C | `1.5–2.0` technicians per active bay (`16` techs on `10` bays) | Trade benchmark range only; Stage 2's 10 techs flagged low for 10 bays. |
| `jdp_us_csi_2025` | A (US) | **Derived US prior:** `12% × 28% ≈ 3.4%` → `3.5%` stall prior | **US study — NEVER claimed as Indian dealer measurement.** |
| `jdp_india_csi_2023` | A | `20-min` customer handover satisfaction inflection design target | Anchor for W5 handover design target only; **not** a measured PRAVEX result. |
| `spinny_icici_dzire_service` | C | Periodic service price sanity anchor (consumer blogs) | Indicative aggregator context only (`used_in_calibration: true` band). |

---

## 3. Missing External Inputs Record (§0 / §15 / §20)

| Expected Artifact | Status in This Workspace | Impact / Handling |
|---|---|---|
| `docs/inputs/tekion_session_notes.md` | **NOT PROVIDED** | No unverified judging weights or host guidance assumed; followed `PRAVEX_UNIFIED_STAGE3_BUILD_INSTRUCTIONS.md`. |
| `docs/inputs/nextune_transcripts.md` | **NOT PROVIDED** | YouTube videos (`https://www.youtube.com/watch?v=np33DArV5F0`, `https://www.youtube.com/watch?v=BceKsQPMPns`) were not fetched/watched (`TRANSCRIPT NOT AVAILABLE`). |
| Nextune GitHub README summary | Read per §3 of build prompt only | Extracted high-level product/UX lessons without copying code or claiming judge preference. |
| Bengaluru 5-dealer interviews (W9) | **n = 0 calls completed (Pending human)** | Ready-to-use discovery kit created in [`docs/dealer_discovery/`](dealer_discovery/results_log.md). |
