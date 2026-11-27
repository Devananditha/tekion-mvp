# PRAVEX — Unified Stage 3 Finalist Build & Verification Instructions

> **Canonical instruction file for Codex / Claude Code.** Open the repository at `tekion-mvp/`, then provide this document as the governing task. This file merges `PRAVEX_STAGE3_WINNING_BUILD_PROMPT.md` (v2) and `PRAVEX_STAGE3_FINALIST_AUDIT_PROMPT.md`. It preserves the audit prompt's engineering and safety contracts while adopting the newer Stage 3 strategy wherever the two conflict. Do not run both source prompts separately.
>
> **Prepared:** 27 November 2026. **Mission:** deliver a judge-remembered, technically defensible Stage 3 prototype—not a production system and not a greenfield rewrite.

---

## 0. Authority, precedence, and how to use this document

This is the single merged instruction set. Apply this precedence:

1. Explicit, current Tekion host instructions or judging requirements supplied by the team, once read and recorded.
2. Stage 2 technical proposal (`reference/PRAVEX_Technical_Proposal.pdf`) for domain invariants, safety, scope, and claim boundaries.
3. This unified Stage 3 prompt for Stage 3 scope, product priorities, gates, data workstreams, and demo strategy.
4. Stage 2 presentation (`reference/PRAVEX_Presentation.pptx`) for narrative and visual intent (especially slide 4).
5. Existing repository docs and code as evidence of current implementation, never as authority to silently change the product contract.
6. Historical audit prompt as additional engineering detail only where not contradicted by this unified prompt.

**Conflict resolutions are final unless fresh evidence or host instructions justify a revision:**

- The earlier audit's ban on customer-side applications is superseded only by a thin, read-only, 3-screen Customer Promise Tracker, and only after Gate B passes. It is a projection of the same ledger, has no mutation or commit authority, and is not a second product.
- Realistic synthetic data is a first-class W1 workstream, but Gate A correctness fixes must proceed first and cannot be blocked by data generation.
- Agent Arena and Impact/Benchmark are allowed because each directly supports the golden journey and proof; do not add other disconnected navigation surfaces.
- The earlier audit's narrow feature posture is superseded only for W1–W9 explicitly listed below. The earlier audit's evidence-first, preserve-the-working-tree, TDD, no-fabrication, security and test-oracle rules remain binding.
- The winning build prompt's W0–W9 work order and Gate A–D sequence are authoritative. Do not implement later-gate features before preceding gates pass.

**Important input limitations to preserve:** this task package contains Stage 2 PDF/PPTX, two Markdown prompts and a repository ZIP. It does not contain Tekion live-session notes or transcripts of the two Nextune videos. If those files exist in the repository, inspect them. Otherwise record `NOT PROVIDED`; do not imply you watched the videos or attended the host session.

---

## 1. Product contract — non-negotiable; no pivot

## 0. What is missing from the inputs (read first)

The agent must not pretend to have read these. If a file exists at the path below, read it; if not, record "NOT PROVIDED" in the audit and continue.

| Input | Expected path | Status when this prompt was written |
|---|---|---|
| Tekion host live-session notes | `docs/inputs/tekion_session_notes.md` | **Not attached.** The team must paste them (see §15). |
| Last-year winner (Nextune) YouTube walkthrough transcripts | `docs/inputs/nextune_transcripts.md` | **Not attached; YouTube fetch was blocked.** The Nextune *GitHub README* was read (see §3). |
| Stage 2 PDF + PPTX | `reference/PRAVEX_Technical_Proposal.pdf`, `reference/PRAVEX_Presentation.pptx` | Read. Slide 4 is the UI reference. |
| Existing audit prompt | `PRAVEX_STAGE3_FINALIST_AUDIT_PROMPT.md` | Read. |

Once the session notes arrive, §15 tells the agent how to fold them in. Anything in them about judging criteria, expected deliverables, API/doc requirements or demo format **overrides** this prompt's assumptions.

---

## 1. Mission

Turn the PRAVEX skeleton into a prototype that a Tekion judge understands in 30 seconds, can poke for 5 minutes without it breaking, and still remembers after 40 other demos. Deliver the Stage 2 promise (Recover → Promise Kernel → Replay/Evidence) in a stronger form. **Do not pivot.**

The winning shape, in one sentence:

> A Bangalore service manager watches a realistic day go wrong, sees the whole shop recompute, sees an independent verifier stamp the plan, approves it, watches a competing stale proposal get rejected live with zero side effects, and the customer's promise tracker updates honestly — all on data that looks like a real Indian dealership, not toy numbers.

---

## 2. Strategic decisions (already made — do not relitigate without evidence)

I weighed the realistic options. Rationale is short on purpose.

| Option | What it is | Verdict |
|---|---|---|
| A. Harden only | Fix tests/docs, keep the 8-screen manager hub | **Necessary, not sufficient.** Correct but invisible; assurance logic does not show on a screen by itself. |
| B. Harden + make the proof visible + thin customer view | A plus a seeded realistic dataset, a live Agent Arena scene, a read-only Customer Promise Tracker, a visible (but non-authoritative) AI intake assistant, and a benchmark page | **Chosen.** Matches how last year's winner was seen (see §3) while keeping our real differentiator. |
| C. Add chatbot / predictive maintenance / dealership ranking | Copy Nextune's features | **Rejected.** That is Nextune's lane (inventory-aware booking *before* the car arrives). PRAVEX is the layer for stalls that still happen *after* the car is on the lift. Copying it dilutes the story and costs build time. |
| D. Full customer app + manager app | Two complete products | **Rejected.** Too much surface for the time; a thin read-only tracker captures most of the judging value. |

**Conflicts with the earlier audit prompt, resolved here:**
1. Earlier prompt §5 said "single persona, no customer-side application". **Changed:** the *primary* persona is still the service manager, but a **thin, read-only Customer Promise Tracker** (3 screens) is added, built only **after** Gate B passes (§13). It is a projection of the same ledger, never a second source of truth and never able to commit anything.
2. Earlier prompt §8 deferred generated data until P0/P1 were proven. **Changed:** realistic data is now a first-class workstream (W1) because it is the biggest realism gap; it still must not block Gate A fixes.
3. Earlier prompt §11 said "do not add menu items unless they serve the golden journey". **Kept**, with two exceptions that do serve it: Agent Arena (live scene) and Impact/Benchmark (evidence page).

**Non-negotiables (unchanged from Stage 2):** Agents propose, the Promise Kernel disposes. C1–C7 independent verification. Human/policy authority. Fresh read-set revalidation. Stale/invalid → zero business-state change and zero dispatchable outbox. Replayable chain. Host DMS remains authoritative. Recovery core runs with every model disabled. No claim of live Tekion integration, measured ROI or production readiness.

---

## 3. What the winner pattern teaches (and how we respond)

Source read: Nextune README (GitHub `kiruthikaa-codes/Nextune_by_SheNergy_and_API_docs`, last updated Nov 2025). Transcripts **not** read. This is an inference from one data point; judges' actual reasoning is unconfirmed.

| Observed in Nextune | What it likely signalled to judges | PRAVEX response |
|---|---|---|
| Two-sided product: customer app (~7 screens) + dealership admin (~5 screens) | Complete, easy to follow end to end | Manager Console (8 screens) + Customer Promise Tracker (3 screens) |
| AI that is visible: chatbot, predictive maintenance, dealership ranking | "This is clearly AI" on screen | CP-SAT with Pareto alternatives, P10/P50/P90 ETA risk, a source-grounded AI Intake assistant (W6). All visible, none authoritative |
| Bangalore context (real localities, Indian cars, ₹) | "They understand our market" | W1 Bangalore rooftop digital twin, ₹ everywhere (except the preserved USD golden fixture) |
| Polished dark UI with neon accents, a demo video per persona, an API-docs video | Looks finished; easy to review remotely | Slide-4 design language (§8), two persona videos, one API/kernel walkthrough (§11) |
| Thin engineering: auth/endpoints/tests listed as "to be implemented", JSON-file backend | Depth did not decide it | **Our edge:** real solver, real verifier, real OCC, real tests. Make it *visible*, not louder |

---

## 4. Finalist scorecard (self-audit against Tek-Qubit criteria)

Score each row 0–3 (0 missing, 1 claimed, 2 works, 3 works **and** is visible in the demo **and** has a test). Record evidence paths. Target: nothing below 2 before submission; rows marked ★ must be 3.

| Criterion | Row | Target evidence |
|---|---|---|
| Business impact | ★ Realistic rooftop data with declared provenance | W1 source registry + dataset hash |
| | ★ Reconciled impact model with sensitivity | W7 calculator, no double count |
| | Pilot/validation plan with real dealer inputs | W9 five-dealer call log (human task) |
| Technology stack | ★ CP-SAT actually executes (not silent fallback) | Solver status contract (§6) + test |
| | Independent verifier + OCC proven by negative tests | §7 tests |
| | One-command setup, pinned deps, green CI-style run | W0 |
| Implementability | ★ Read-only overlay story with synthetic adapters and a documented adapter contract | `docs/INTEGRATIONS.md` + sample adapter |
| | Honest claim boundary shipped inside the app | Boundary page + SYNTHETIC banner |
| Innovation with feasibility | ★ Live Agent Arena stale-rejection scene | W3 |
| | Whole-shop recovery vs FIFO/EDD baselines, ≥30 paired seeds | W2/W7 (promised in Stage 2 Table 8.3) |
| Theme fit | AI & Automation primary; Data Analytics + CX supporting | W5 tracker + W7 analytics |
| Demo quality | ★ 4-minute story, recorded fallback, 2 persona videos + 1 API video | W8 |

---

## 5. Work order (gated). Do not start a later gate until the earlier one passes.

```
Gate A  Correctness baseline (W0)            -> everything runs, CP-SAT proven, docs consistent
Gate B  Hero journey on realistic data       -> W1 data + W2 engine + W3 kernel/arena + W4 console
Gate C  Visible proof + second persona       -> W5 tracker + W6 AI intake + W7 benchmark/impact
Gate D  Packaging                            -> W8 demo assets + W9 validation + final checklist
```

**Cut order if time runs short (cut from the bottom first):** W6 LLM mode (keep rules mode) → W5 screens 2–3 → W7 calculator sliders (keep static reconciled table) → W2 stretch scenarios. **Never cut:** W0, W1 core, W3 Arena scene, W4 hero screens, W8 recorded fallback.

---

## 6. W0 — Gate A: baseline and truth (do first)

Follow earlier prompt §3 (non-destructive reconnaissance; preserve the dirty tree; record exact commands, versions and pass/fail counts). Then:

1. **Resolve the CP-SAT contradiction with a fresh run.** `docs/TESTING.md` implies CP-SAT runs; `docs/REQUIREMENTS_TRACEABILITY.md` and `ROADMAP.md` say it is partial/not run; a prior local run saw 28 pass / 2 fail because OR-Tools was absent. Install from the pinned `requirements.txt`, run the suite, and show `engine=CP_SAT`, `solver_status=OPTIMAL` for the golden scenario. Fix whichever document is stale.
2. **Solver status contract** (never conflate): `engine` (`CP_SAT` | `DETERMINISTIC_FALLBACK`), `solver_status` (`OPTIMAL` | `FEASIBLE` | `INFEASIBLE` | `MODEL_INVALID` | `UNKNOWN` | `NOT_RUN`), `termination_reason`, nullable typed `fallback_reason`. A fallback plan must pass the same independent verifier or the result is a typed no-recovery.
3. **Frontend:** `npm ci && npm run build` clean; Playwright golden path green in a real browser. Record failures, do not hide them.
4. **One-command start** works on Windows and Linux/macOS (`start.ps1` / `start.sh`) from a clean checkout, including seeding the DB.
5. **Reconcile docs** (`TESTING`, `TRACEABILITY`, `ROADMAP`, `README`) to the fresh evidence with timestamps.
6. **Audit ledger** (finding ID, severity, evidence, repro, minimal fix, blocks-golden-path?) before editing code.

**Observed baseline facts to verify, not trust:** `backend/app/main.py` has 11 routes; `frontend/src/App.tsx` is a single ~1,600-line file; `data/scenario.json` has 6 technicians, 4 bays, 6 single-operation repair orders, 3 supplier offers, 1 disruption, amounts in **USD** (`gross_usd`, `lateness_usd_per_min`); allowed action types are `REASSIGN_SCHEDULE`, `HOLD_PART`, `RESCHEDULE_OPERATION`, `UPDATE_PROMISE_DRAFT`.

---

## 7. W1 — Realistic data: the Bangalore rooftop digital twin

**Constraint:** Tekion provides no data. Public data cannot reproduce DMS repair orders, supplier quotes or workshop calendars, and the agent must never imply it can. The honest target is **evidence-informed synthetic data**: parameters anchored to cited public facts, everything else declared as scenario assumption, generated reproducibly, validated by explicit checks, and labelled everywhere.

### 7.1 Evidence categories (tag every parameter)
`OBSERVED` (cited value) · `DERIVED` (computed from observed, formula shown) · `ASSUMPTION` (chosen, rationale stated) · `SYNTHETIC` (generated from seed+config) · `MEASURED` (PRAVEX run on a named build).

### 7.2 Source registry (researched 27 Nov 2026 — re-verify each URL before relying on it)

Create `data/sources.yaml` with one row per source: `source_id, title, publisher, url, accessed, period, geography, grain, unit, variables_used, transformation, licence/terms (unknown if unverified), limitations`. Quality tier: **A** official/regulator/industry body, **B** reputable trade press citing a named body, **C** blog or aggregator (indicative only, never the sole basis for a number).

| source_id | What it gives | Tier | Use in PRAVEX | Cannot support |
|---|---|---|---|---|
| `fada_pv_cy2025` — FADA CY2025 retail release via Deccan Herald (`deccanherald.com/business/automobile-retail-sales-up-771-at-28161228-units-on-2025-fada-3853027`) | PV retail 4,475,309 units in 2025 vs 4,079,532 in 2024 (+9.7%) | B | Market-size context slide only | Rooftop service demand |
| `fada_network` — Autocar Pro on FADA 7th Conclave | FADA represents ~26,500 dealerships across all vehicle categories | B | Context; **not** a Tekion install-base estimate | PV-only rooftop count |
| `bs_fada_workshop_rev` — Business Standard, Sept 2026, "FADA to seek OEM meetings…" | Car workshops generate nearly ₹5,000 revenue per vehicle (quoted in a two-wheeler article) | B | Sanity band for average RO value (low edge) | Per-RO distribution; it is a per-vehicle average, not an RO value |
| `acpro_oem_workshops` — Autocar Pro "How India's top 2 OEMs service 2m cars every month" (`autocarpro.in/features/india-oems-service-cars-26600`) | Maruti facilities average 8–10 bays incl. 1–2 express bays, ~1,000 cars/month; Hyundai ~10 bays incl. 2 quick bays; load ≈2.5 cars/bay/day | B (article is older; date unverified) | Rooftop size: bays, daily throughput, express-bay share | Current-year throughput |
| `motorindia_pl` — Motor India "Advanced P&L strategies for modern auto dealerships" | Benchmark of 1.5–2.0 technicians per active bay; service-absorption framing | C | Technician headcount range | Measured staffing |
| `jdp_us_csi_2025` — J.D. Power 2025 **U.S.** CSI release (`jdpower.com/business/press-releases/2025-us-customer-service-index-csi-study`) | 12% of repairs not fixed right first visit; of those, 28% cite necessary parts not available | A (but **US**) | **Derived** stall prior ≈ 12% × 28% ≈ **3.4% of visits** (see 7.4) | India stall rate. Label "US-derived prior" everywhere |
| `jdp_india_csi_2023` — J.D. Power 2023 India CSI release | Satisfaction inflection at 20 min handover; −21 points beyond 30 min | A | Customer-tracker UX targets and "handover SLA" copy | Repair duration |
| `fada_dss_2026` — Autocar India on FADA Dealer Satisfaction Study 2026 | 4W mass-market dealers flag parts availability and turnaround times as concerns | B | Problem-validation citation (qualitative) | A rate |
| `spinny_dzire_labour` / `icici_lombard_dzire` — consumer blogs | Paid-service labour ≈ ₹2,000–3,000; paid service total ≈ ₹5,000–6,500 for a mass-market hatchback/sedan | C | Indicative labour/ticket bands; **never** a single-source number | Dealer rate card |
| `ken_multi_brand_ticket` — Ken Research India multi-brand service market | Average ticket ≈ USD 209.8 (2025), multi-brand, not authorised-dealer | C | Upper sanity check for RO value | Dealer RO value |
| `vahan_dashboard` — Parivahan VAHAN public dashboard | Registrations by category/fuel/state | A | Optional: Karnataka registration share for vehicle-mix context | Anything about service ops |
| `monash_car_parts` — Zenodo 4656022 / Turkmen et al. 2021 PLOS ONE | Historical monthly automotive item demand showing intermittent/lumpy patterns | A | **Optional** — shape of intermittent parts demand. Only if the file is downloaded and inspected | Indian demand, price, fitment, lead time |

Earlier audit notes still apply: the Kaggle service datasets are vocabulary only unless the files are actually inspected; the previously checked Hyundai service-cost URL returned 404 — do not cite it; US NHTSA/dealer data is not an Indian proxy.

**Gap to close with a human, not a model:** supplier lead-time distributions, parts price lists, technician flat-rate hours and real stall rates have **no usable public source found**. These stay `ASSUMPTION` until the five-dealer calls (W9). Say so in the app and the deck.

### 7.3 Rooftop configuration (all `ASSUMPTION`, anchored as noted)

Fictional dealer to avoid brand/trademark claims: **"Metro Auto Group — Rooftop #01, Whitefield, Bengaluru"** (matches the slide). Use fictional nameplates mapped to segment archetypes (e.g. "CrossTour AWD" exists already). Do **not** use real OEM part numbers or real dealer names. Real Bengaluru locality names for flavour are fine.

| Parameter | Base | Low–High | Anchor |
|---|---|---|---|
| Bays | 10 (7 general, 1 heavy/diagnostic, 1 alignment/tyre, 1 express; or 8+2 express) | 8–12 | `acpro_oem_workshops` |
| Technicians | 16 | 12–20 | `motorindia_pl` 1.5–2.0/bay; **the Stage 2 model's 10 technicians is low for 8–10 bays — flag and justify any change** |
| Shift | 08:00–18:00 Mon–Sat, Sunday reduced/closed; calendar with Karnataka holidays | — | assumption; make it data, not code |
| ROs / working day | 33 weekday avg (1,000/month) | 25–45 | `acpro_oem_workshops` ~1,000 cars/month, 2.5 cars/bay/day |
| ROs / year | 10,000–12,000 base | 8,000–15,000 | Stage 2 used 15,000: **treat as the high case**, not base |
| RO mix | periodic service 55%, running repair 20%, brake/suspension 10%, electrical/diagnostic 8%, tyre/alignment 4%, heavy/AWD 3% | — | `ASSUMPTION`; Ken Research says periodic maintenance dominates (qualitative) |
| Avg RO value | ₹5,000–8,000 blended | ₹4,000–10,000 | `bs_fada_workshop_rev` low edge; blogs; Stage 2 used ₹8,000 |
| Customer promise | same-day by 17:00 for ≤4h jobs; 24h for ≥ half-day jobs | — | `jdp_india_csi_2023` (20-min handover) for check-in/out only |
| Express share | 25–30% of ROs ≤60–75 min | — | assumption |

### 7.4 Disruption model

| Parameter | Base | Low–High | Basis |
|---|---|---|---|
| Parts-related stall prior | **3.5% of ROs** | 2%–6% | `DERIVED` from `jdp_us_csi_2025` (12% × 28% ≈ 3.4%), **US prior**. Stage 2's 5% is retained as a **sensitivity point, not the base** |
| Technician absence | 1 absent tech per ~15 working days | 1 per 8–30 | `ASSUMPTION` |
| Bay outage | ~1 per 40 working days, 2–6 h | — | `ASSUMPTION` |
| Parts lane ETA (P50 / P90) | OEM regional depot next day (24 h / 48 h); central depot 3 d / 6 d; local market same day (3 h / 6 h); hotshot courier 90–150 min at freight ₹800–2,500 | — | `ASSUMPTION`. Note: one trade source reports one-day regional-depot delivery for a VW group depot; this is OEM-specific, so keep lanes as assumptions |
| Delay shock when a stall occurs | lognormal, median +3 h, heavy tail to +2 d | — | `ASSUMPTION`; existing scenario uses +180 min |
| Arrival process | Poisson over working days, seeded | — | — |

Implied events per rooftop-year at base: 12,000 × 3.5% ≈ **420** (≈1.4/day). That is smaller than Stage 2's 750. **This is a feature of honesty, not a bug:** the pitch leads with "1–3 broken promises per day per rooftop", not with rupees (see W7).

### 7.5 Generator spec (`backend/app/datagen/`)

- Inputs: `config.yaml` (rooftop, mix, disruption model, lane table, seed), `sources.yaml`.
- Outputs: relational JSON/SQLite fixtures that load into the **existing** domain models (extend models only as needed): `technicians`, `bays`, `calendar`, `vehicles` (tokenised IDs only), `repair_orders`, `operations` (multi-operation routes with real dependencies, e.g. inspection → part replacement → road test), `parts` (synthetic IDs, fitment groups), `stock` (on-hand, min), `supplier_offers` (lane, price, freight, ETA P10/P50/P90, expiry, stock_version), `disruptions`.
- Deterministic: same `seed + config_version` → byte-identical dataset; store `dataset_hash`, `config_hash`, `generator_version` in the fixture header.
- **Never** generate personal data. No names of real people; technician display names are synthetic initials + id.
- **Day-slice builder:** `build_day(seed, disruption_family)` returns one operable day (~30 ROs, 10 bays, 16 techs) for the demo; `build_year(seed)` for the benchmark and calculator.
- Preserve `S-MATH-01` untouched as the **Stage 2 Golden Replay** (USD). New scenarios are `BLR-DAY-xxx` in **INR**. Never mix currencies in one view; each screen shows its currency chip.
- Hand-curate **one hero scenario `BLR-HERO-01`** from a chosen seed: a Wednesday morning, 31 ROs in flight, a **critical part slips +3 h** on a high-priority RO sitting on the heavy bay with a 16:00 promise, while a **second technician calls in absent at 11:15** (cascading). It must be easy to narrate, produce a visibly better recovered plan, and include at least one supplier rejected for a typed reason (fitment, expiry, ETA, freight) so judges see eligibility reasoning.

### 7.6 Data-quality gate (automated test, must pass before any scenario is used)

PK uniqueness · FK integrity · units/currency per scenario · non-negative stock/duration/cost · valid time ordering · acyclic operation precedence · technician/bay calendar validity · offer fitment/quantity/expiry · controlled missingness and staleness (a few stale quotes **on purpose**, tagged) · seed/hash reproducibility · no future-outcome leakage · every parameter carries an evidence tag. Emit `data/DATA_QUALITY_REPORT.md` with counts. A distribution plot (RO mix, durations, lane ETAs) goes in the Impact screen so judges can see the data is not off.

### 7.7 What must not happen
No "calibrated to industry data" claim unless §7.6 and the specific source use are in the registry. No ML model trained on a target the generator itself encodes. No scraped data. No claim that J.D. Power US numbers describe Indian dealerships.

---

## 8. W4 — Manager Console (UI) — build to the slide-4 reference

Reference image: `reference/PRAVEX_Presentation.pptx`, slide 4 (extract with `python-pptx`; sample real colours from it rather than guessing). Keep the existing React 19 + TypeScript + Vite + Tailwind 4 + lucide stack. Keep the current screen list (Overview, Workshop, Disruptions, Recovery, Promise tracker, Verification, History & audit, Analytics) and upgrade it.

**Design language (from the reference):** deep-navy left sidebar with the PRAVEX mark, light blue-grey page, white rounded cards with soft shadow; status colours green (on schedule) / amber (at risk) / red (blocked or disrupted) / violet (re-planned) / hatched (delay window); header with rooftop breadcrumb, sim clock and "Simulation Active" chip; KPI tiles (Active ROs, On-time promise, Bay utilisation, Net objective Δ with `DEMO`/`SYNTHETIC` chip).

**Required upgrades (all data from API, no hard-coded counts):**
1. Split `App.tsx` into `pages/`, `components/`, `hooks/`, `lib/api.ts`, `types.ts`. Keep behaviour identical; add tests before moving code.
2. **Operations Hub:** KPI row; Gantt (bay × time, "Now" marker, delay-window hatch, baseline ghost vs proposed overlay toggle); active-disruption card with **Recommended recovery plan**, **Apply Plan & Verify**, **View Alternatives**; promise donut; 7-day disruption trend (from generated history); recent events. With 10 bays and ~30 ROs the Gantt must stay legible: virtualise, zoom 2h/4h/8h, group by bay, click for RO drawer.
3. **Blast-radius view:** a small dependency graph (RO ↔ operation ↔ part ↔ bay ↔ technician ↔ promise) highlighting what the disruption touches. This is the "see the cascade" moment.
4. **Recovery options:** side-by-side plans (completion time, lateness minutes, bay-blocked minutes, freight ₹, overtime, churn) with Pareto highlight; rejected suppliers with typed reasons; objective components with units.
5. **Verify & Approve:** the **verifier stamp** — C1–C7 each pass/fail with evidence; read-set table (entity, version used, version now); approver identity/role/reason; spend-limit check; **Approve** triggers revalidation then commit; show committed state-version bump and outbox intents (`SIMULATED_PENDING`).
6. **Agent Arena** (own screen, plus a "Run live conflict" button on Verify): two proposals A and B from v42, A commits → v43, B returns 409 `STALE_READ_SET`/existing equivalent; show business-state hash and outbox count **before/after** for B (unchanged) and the single rejection audit event.
7. **Replay/Audit:** timeline derived from persisted records (proposed → verified → authorised → committed/stale-rejected/policy-rejected) with a hash-chain indicator.
8. **Impact & Benchmark** (W7).
9. Global: persistent `SYNTHETIC DATA — DEMONSTRATION ONLY` banner; explicit loading/empty/error/infeasible/fallback/stale/rejected/verified/approved/committed states; keyboard navigation, focus rings, AA contrast, responsive down to tablet. No fake notifications, fake maps, animated meaningless metrics or invented AI confidence. No dev notes or TODOs in the UI.

**Definition of "visible assurance":** a viewer who watches only the screen recording with no audio can still tell which plan was verified, who approved it, and that the stale one was blocked.

---

## 9. W2 — Engine upgrades (only what the demo and benchmark need)

1. **Multi-operation ROs with dependencies** on the generated data (the current model is one operation per RO). C3 must exercise real chains. If the solver or verifier cannot support it safely in time, restrict the benchmark to the supported domain and say so — never claim unsupported cases.
2. **Three disruption families**, all named in Stage 2: parts delay, technician absence, bay outage. Parts-delay is the hero; the other two need working recovery and tests.
3. **Baselines on the same snapshot:** FIFO, earliest-due-date, CP-SAT without recovery sourcing, integrated planner (Stage 2 Table 8.3). Same hard constraints, same objective calculation.
4. **Objective:** audit the code. Stage 2 says strict priority (lateness → bay-blocked time → sourcing/overtime cost → churn). If the code is a weighted sum, either implement staged (lexicographic) solves or **document the exact coefficients and prove** lower-priority terms cannot outweigh higher ones. Do not silently change weights.
5. **ETA risk:** keep P² quantiles + Welford; show P10/P50/P90 bars in supplier cards. Calibrate the generator's lane distributions to the same families so the display is coherent (not magic numbers).
6. **Infeasible and no-supplier cases** must return typed, explained no-recovery results (visible in the UI), not a green screen.
7. Performance: a 10-bay, 30-RO day must solve within a stated time limit (set and record it, e.g. 10 s) with status counts reported.

---

## 10. W3 — Promise Kernel and Agent Arena (the signature moment)

Treat earlier prompt §6 and §12 as binding. Additions:

- **Kernel invariants as executable tests** (assert state hash, entity versions, outbox digest unchanged; exactly one rejection audit event): hard-constraint failure, expired proposal, unauthorised role/spend, stale read-set, duplicate approval (idempotent), crash mid-commit (rollback), tenant/rooftop mismatch, forged `verified=true`, allow-list smuggling.
- **Agent Arena v2:** deterministic barrier (no sleeps). Two independently generated proposals on `BLR-HERO-01` contend for the same heavy-bay interval. Expose a step-through API and a **"replay the race"** UI with old/current version, reason, and zero-side-effect proof. Run it also under injected faults (duplicate event, expired quote, outbox UNCERTAIN) and report counts.
- **Hash-chained audit** (Stage 2 diagram promised it): each audit row stores the hash of the previous row; a "verify chain" button recomputes it. Local demo, honestly labelled.
- **Identity:** header-based demo identity stays, labelled "local demo identity adapter — not production auth". Record real auth as a production blocker; do not add OIDC.

---

## 11. W5, W6, W7, W8 — Visible proof, AI, impact, demo assets

### W5 — Customer Promise Tracker (thin, read-only; after Gate B)
Three screens, mobile-first, tokenised vehicle only, **no commit authority**:
1. **My vehicle status:** stage timeline (checked-in → in bay → parts awaited → in progress → quality check → ready) driven by the same ledger.
2. **Promise card:** original promise preserved; current forecast with P10/P50/P90 window; reason in plain language when it moves; a *draft* revised promise shown as "pending advisor approval" until a manager approves it (simulated send, never real).
3. **Handover:** pickup window; copy anchored to the 20-minute handover finding (`jdp_india_csi_2023`) — as a design target, not a claimed result.
This is the Customer Experience supporting theme made tangible and must read from API projections, not duplicate logic.

### W6 — Visible AI that cannot break the kernel (build rules mode first)
**AI Intake assistant** (Stage 2 §6.2, mirrors the host's "smart document extraction" example): paste a supplier WhatsApp/email/PDF text → structured **event proposal** (part id, revised ETA, quantity, source ref) with the evidence snippet highlighted, confidence or typed abstention reason, and a "Confirm as event" button that goes through the normal event + kernel path.
- **Mode 1 (required):** deterministic rules/regex extractor with validation against rooftop state (part exists, ETA parseable, timezone IST, freshness). Abstains on conflict.
- **Mode 2 (optional):** LLM extraction behind an env flag, same schema, **numeric spans validated against the source text**, model/version stored in the replay record. Core runs with it off; show a visible "AI: on/off" switch proving the recovery loop works with models disabled.
- Seed 20–30 synthetic supplier messages (English + Indian-English phrasing, mixed date formats like `28/11`, "by tomorrow EOD", "+2 days", a few ambiguous and a few poisoned/misleading) with ground-truth labels; report extraction accuracy **and** abstention rate on a held-out set. Label them synthetic.
- **"Explain this decision"** panel: template-based explanation from verifier and objective output (every sentence traceable to a field). No free-form LLM prose as authority.
Do **not** build the repair-history/L0–L4 module, a chatbot, dealership ranking or predictive maintenance in this phase.

### W7 — Benchmark and Impact page (honest, inspectable)
- **Benchmark:** ≥30 paired seeds per disruption family with real variation in RO mix, resources, timing, quotes and delay (the Stage 2 harness collapsed to one outcome — fix that). Report per family: weighted late minutes, on-time rate, blocked bay minutes, overtime, sourcing cost, churn, feasibility; mean/median/P90 and exact denominators; infeasible/fallback/error cases **included**. Seed list, config hash, solver settings, versions and the one command to rerun are shown. No confidence-interval language implying inference to real dealers.
- **Impact:** an inspectable calculator driven by the generator parameters. Show the 15,000 ROs / 5% stall / ₹800 per bay-hour / ₹1,500 handling Stage 2 case beside the new base (§7), with low/base/high. Rules: one lever per recovered hour (no double count); capacity value = 0 unless recovered hours can be filled with paid work; subtract recurring costs before "net"; setup cost separate; label "modelled opportunity value". The Stage 2 per-event value implied by its own figures is only about ₹395 (₹2.96 lakh ÷ 750), so rupees alone are modest: **lead with promises protected per rooftop per day and weighted late minutes avoided**, show rupees second, and show the reusable-guard value as unquantified upside. Do not invent Tekion pricing, install base or adoption.
- **Reconcile Stage 2:** the PDF/PPTX figures (₹2.96 / 3.91 / 6.24 lakh) are tied to a 5% stall rate and 15,000 ROs. Add a one-page "what changed since Stage 2 and why" so the numbers don't read as a contradiction.

### W8 — Demo and submission assets
- **Demo script, 4 minutes** (`docs/DEMO_SCRIPT.md`): ① 30-second shop at 10:00 (all green, 31 ROs) → ② disruption hits, blast radius lights up → ③ recovery options + rejected suppliers → ④ verifier stamp, approve with reason → ⑤ **Agent Arena: stale proposal rejected, zero side effects** → ⑥ customer tracker updates → ⑦ replay + benchmark headline. Each step names the screen and the one sentence to say.
- **Videos:** (1) service-manager walkthrough, (2) customer tracker, (3) API/Swagger kernel walkthrough (curl stale-commit showing 409 and unchanged hash). Record a fallback of the full demo. Keep each under 3 minutes.
- **Docs for reviewers:** rewrite `README.md` top section as a 60-second orientation; `docs/API.md` regenerated from OpenAPI; one **architecture page** and one **claim boundary page** (what is demonstrated vs proposed). Add a `/docs/EVIDENCE.md` listing every claim → command → output file.
- **Security/Privacy honesty page:** tokenised IDs, tenant scoping, local demo identity, what is not done.
- Optional: Docker Compose that boots backend + frontend + seeded data with one command.

---

## 12. W9 — Validation with real people (human tasks; the agent only prepares kits)

The most valuable non-code task. Prepare `docs/dealer_discovery/`: a 10-question script, a one-page problem card, a consent note, and a blank results table.
- Call ≥5 service managers / parts coordinators (Bengaluru first). Ask: how often does a part delay break a promise (per week)? how many bays/technicians? typical lanes and lead times? what is a promise worth (rebate, goodwill)? how do you re-plan today?
- Replace `ASSUMPTION` parameters with measured ones **only with a logged source** (name/role redacted as needed). Even one real quote and one measured stall rate outweigh any modelling tweak.
- Do **not** present anecdotes as statistics; present them as "n = X dealer conversations".

---

## 13. Gates and definition of done

**Gate A (W0):** clean install; CP-SAT proven; fallback separately tested; build and E2E green; docs consistent; audit ledger written.
**Gate B (hero journey):** `BLR-HERO-01` runs end to end in the browser: disruption → blast radius → options → verify → approve → commit → replay, with every number from the API; Agent Arena live; data-quality report passes; no Sev-1/2 open.
**Gate C:** customer tracker, AI intake (rules mode), benchmark ≥30 seeds/family, impact page reconciled.
**Gate D:** videos, script, README, evidence index, five-dealer call log (or an explicit "not done" note), final checklist below.

**Final checklist (all must be true or explicitly listed as a known gap):**
- [ ] `git status` understood; no unexplained mass diffs; no secrets
- [ ] Fresh clone → one command → app running with seeded realistic data
- [ ] CP-SAT executes; status contract correct; fallback never labelled optimal
- [ ] Every displayed KPI traces to one ledger/metric implementation
- [ ] Negative tests prove zero state/outbox change on every rejection path
- [ ] Agent Arena demo works from the UI and the API
- [ ] Data: source registry, dataset hash, quality report, evidence tags on every parameter
- [ ] SYNTHETIC banner and currency chip on every metric screen; no unsupported claims
- [ ] 4-minute script rehearsed; recorded fallback saved; 3 videos exported
- [ ] Claims in README/slides ⊆ claims in `docs/EVIDENCE.md`

---



## 17. Additional Stage 2 invariants retained from the finalist audit

The following expands the concise non-negotiables above. These details remain binding.

## 1. AUTHORITATIVE PRODUCT CONTRACT — DO NOT PIVOT

**Product category:** verified automotive service-operations recovery and assurance overlay.

**Primary theme:** Theme 1 — AI & Automation.

**Supporting themes:** Data Analytics and Customer Experience.

**Primary buyer:** fixed-operations director / dealer-group operations leader.

**Daily users:** service manager, parts coordinator, workshop controller and service advisor.

**Core promise:** when parts, technicians, bays or other workshop resources are disrupted, PRAVEX helps recover the *whole-shop schedule* while preventing any proposed operational action from committing unless it is feasible, independently verified, authorised and based on current state.

**Differentiator:** the Promise Kernel is a real assurance boundary between a solver/agent proposal and changes to operational state. Agents may propose; the Promise Kernel decides whether a proposal may commit.

Preserve these Stage 2 commitments:
1. Detect a workshop disruption and calculate its blast radius across repair orders, operations, required parts, suppliers, technicians, bays, calendars and customer promises.
2. Evaluate supplier alternatives using explicit eligibility evidence and recover the whole-shop plan, rather than merely moving one RO.
3. Verify the proposed schedule using independent C1–C7 checks.
4. Require human/policy authority and a fresh versioned read-set before commit.
5. Reject invalid, unauthorised, expired or stale proposals without changing operational/business state or creating a dispatchable outbox intent.
6. Produce a replayable chain: baseline → event → proposal → verification → approval/rejection → revalidation → commit/rejection → outcome.
7. Keep the host DMS authoritative. No real Tekion ARC/APC/DMS write, supplier PO/dispatch, customer communication or production integration is present unless separately implemented and explicitly authorised.

Do not pivot to a generic chatbot, predictive-maintenance consumer app, CRM, ERP or unrelated multi-agent showcase. Do not add optional AI intake or repair-history prediction merely to make the project sound more “AI”. The deterministic recovery and assurance loop is the AI & Automation story; any model/agent remains advisory and cannot bypass the Kernel.

## 2. SOURCE OF TRUTH AND CONFLICT RULES

Read these before changing code:
1. `reference/PRAVEX_Technical_Proposal.pdf` — primary Stage 2 technical contract.
2. `reference/PRAVEX_Presentation.pptx` — product framing, demonstration scenario and pitch assumptions.
3. `reference/Master_Build_Directive.md` and `reference/Integration_Orchestration_Directive.md` — engineering constraints and extended design intentions.
4. `docs/ARCHITECTURE.md`, `docs/DATA_MODEL.md`, `docs/API.md`, `docs/REQUIREMENTS_TRACEABILITY.md`, `docs/ROADMAP.md`, `docs/TESTING.md`, `docs/SECURITY.md`, `docs/ENGINEERING_DECISIONS.md`, `docs/INTEGRATIONS.md`, `docs/DEPLOYMENT.md`.
5. Actual code, fixtures, SQLite schema/data, tests, frontend behavior, package manifests, lockfiles, Docker and scripts.

When sources conflict:
- Follow the technical proposal for domain invariants, safety, scope and claim boundaries.
- Use the presentation for story and intended experience.
- Use the current implementation as evidence of what exists, not as authority to silently rewrite the contract.
- Use tests as evidence only after checking that assertions represent the Stage 2 contract and are not coupled to implementation accidents.
- Record unresolved ambiguity in the audit. Do not silently reconcile conflicting claims.

The repository's own docs currently state that a local demo is not production readiness. Preserve that distinction.


## 6. THE PROMISE KERNEL — REQUIRED INVARIANTS

Audit and enforce these as executable contracts:

### Proposal boundary
- Optimiser/agent can produce a typed proposal but has no database write or commit authority.
- Proposal is schema-validated, allow-listed, scoped to tenant/rooftop, tied to a source event, has an expiry, and carries the exact entity/version read-set required to justify it.
- Validate that the proposal cannot smuggle an arbitrary operation, resource, supplier, price, or external side effect outside the allow-list.

### Independent verification
- Verifier reconstructs trusted context from authoritative repository state; it does not trust client-supplied state, solver claims, or a `verified=true` field.
- It must independently check C1–C7. It cannot call the optimiser's same feasibility function as the sole proof.
- Each failed check returns a typed code, evidence fields, affected RO/operation/resource, and a human-readable reason.
- Unknown state, missing certification, unverified fitment, stale stock/quote, unavailable resource or invalid physical state must fail closed.

### Authorisation
- Approval captures actor ID, demo role, reason, decision, timestamp, scope and relevant policy/spend limit.
- Explicitly label caller-supplied headers as a local demo identity adapter. Do not imply they are secure production identity. Do not add real authentication/OIDC unless required by the existing local scope; record it as a production blocker.

### Revalidation and commit
- Revalidate the full versioned read-set immediately before write under the actual transaction/locking boundary.
- On valid commit, operational state, success audit record and local simulated outbox intent are written atomically.
- On invalid, expired, unauthorised or stale commit: do not change operational/business state and do not create a dispatchable outbox intent. A separate append-only rejection audit record is expected and allowed; it must clearly describe the rejection and must not be confused with a committed operational change. Tests must assert: business-state hash unchanged, entity versions unchanged (except explicitly defined event version changes that predate the attempt), outbox count/digest unchanged, and exactly one rejection audit event where that is the documented contract.
- Duplicate event, approval or commit requests must be idempotent. Test retries after both success and ambiguous failure.
- No external supplier dispatch, customer notification or DMS write is performed. The outbox is local `SIMULATED_PENDING` intent only.

### Replay
- Replay derives from persisted event/proposal/verification/approval/commit/rejection records, not a hardcoded UI storyboard.
- It must distinguish proposed, verified, authorised, committed, stale-rejected and policy-rejected states.

## 7. RECOVERY ENGINE — TRUTHFUL SOLVER SEMANTICS

Use the current OR-Tools dependency and CP-SAT adapter. Preserve deterministic fallback. Do not introduce another solver unless a reproducible, material limitation requires it and the existing architecture is demonstrably insufficient.

### Hard constraints
- **C1:** technician qualifications/skills/certifications satisfy operation requirements.
- **C2:** correct-fitment parts, sufficient quantity and valid stock/quote evidence are available by operation start.
- **C3:** operation precedence/dependencies are respected.
- **C4:** bay/lift capability and required equipment match the work.
- **C5:** operating hours, shifts, breaks, holidays and calendars are respected.
- **C6:** one technician cannot be double-booked.
- **C7:** bay/lift exclusivity and known physical state are respected; unknown/offline state fails closed.
- Reject negative/impossible durations, invalid temporal ordering, broken dependencies and stale/expired supplier evidence.

### Solver status contract
Do not mix a solver status with the engine path or stop reason. Preserve the native result separately, for example:
- `engine`: `CP_SAT` or `DETERMINISTIC_FALLBACK`;
- `solver_status`: `OPTIMAL`, `FEASIBLE`, `INFEASIBLE`, `MODEL_INVALID`, `UNKNOWN`, or `NOT_RUN` as applicable;
- `termination_reason`: `PROVEN_OPTIMAL`, `TIME_LIMIT`, `CANCELLED`, `DEPENDENCY_UNAVAILABLE`, `MODEL_INVALID`, `NO_SOLUTION`, or another explicit documented value;
- `fallback_reason`: nullable, typed and observable.

`OPTIMAL` means optimality was proved. `FEASIBLE` means a feasible solution was found but optimality was not proved. `INFEASIBLE` means the model was proved infeasible. `MODEL_INVALID` is a model validation failure. `UNKNOWN` means the solver did not reach a conclusive status before termination; if the time limit caused this, represent `solver_status=UNKNOWN` and `termination_reason=TIME_LIMIT`, not a fictional native status called `TIME_LIMIT`. Never call a fallback plan `CP_SAT_OPTIMAL`.

A fallback plan must pass the same independent verifier. If fallback cannot find a verified feasible plan, fail closed with a typed no-recovery result; never invent a schedule to make the UI green.

### Objective
Use the existing objective hierarchy if it is part of the Stage 2 proposal and implemented. Audit its exact ordering, coefficients, units, tie-breakers and solver model. Keep hard feasibility separate from preferences. Do not silently change priority weights or claim a mathematically lexicographic objective when the code implements a weighted sum. Report objective components and their units in API and UI. Prefer staged/lexicographic optimization where the current formulation can support it without unsafe scope expansion.

Measure at minimum: promise adherence, total late minutes, blocked bay/lift minutes, incremental supplier/expedite spend, schedule churn and feasibility. Make all baseline/recovered comparisons use the same input snapshot and clearly defined time horizon.


## 7. RECOVERY ENGINE — TRUTHFUL SOLVER SEMANTICS

Use the current OR-Tools dependency and CP-SAT adapter. Preserve deterministic fallback. Do not introduce another solver unless a reproducible, material limitation requires it and the existing architecture is demonstrably insufficient.

### Hard constraints
- **C1:** technician qualifications/skills/certifications satisfy operation requirements.
- **C2:** correct-fitment parts, sufficient quantity and valid stock/quote evidence are available by operation start.
- **C3:** operation precedence/dependencies are respected.
- **C4:** bay/lift capability and required equipment match the work.
- **C5:** operating hours, shifts, breaks, holidays and calendars are respected.
- **C6:** one technician cannot be double-booked.
- **C7:** bay/lift exclusivity and known physical state are respected; unknown/offline state fails closed.
- Reject negative/impossible durations, invalid temporal ordering, broken dependencies and stale/expired supplier evidence.

### Solver status contract
Do not mix a solver status with the engine path or stop reason. Preserve the native result separately, for example:
- `engine`: `CP_SAT` or `DETERMINISTIC_FALLBACK`;
- `solver_status`: `OPTIMAL`, `FEASIBLE`, `INFEASIBLE`, `MODEL_INVALID`, `UNKNOWN`, or `NOT_RUN` as applicable;
- `termination_reason`: `PROVEN_OPTIMAL`, `TIME_LIMIT`, `CANCELLED`, `DEPENDENCY_UNAVAILABLE`, `MODEL_INVALID`, `NO_SOLUTION`, or another explicit documented value;
- `fallback_reason`: nullable, typed and observable.

`OPTIMAL` means optimality was proved. `FEASIBLE` means a feasible solution was found but optimality was not proved. `INFEASIBLE` means the model was proved infeasible. `MODEL_INVALID` is a model validation failure. `UNKNOWN` means the solver did not reach a conclusive status before termination; if the time limit caused this, represent `solver_status=UNKNOWN` and `termination_reason=TIME_LIMIT`, not a fictional native status called `TIME_LIMIT`. Never call a fallback plan `CP_SAT_OPTIMAL`.

A fallback plan must pass the same independent verifier. If fallback cannot find a verified feasible plan, fail closed with a typed no-recovery result; never invent a schedule to make the UI green.

### Objective
Use the existing objective hierarchy if it is part of the Stage 2 proposal and implemented. Audit its exact ordering, coefficients, units, tie-breakers and solver model. Keep hard feasibility separate from preferences. Do not silently change priority weights or claim a mathematically lexicographic objective when the code implements a weighted sum. Report objective components and their units in API and UI. Prefer staged/lexicographic optimization where the current formulation can support it without unsafe scope expansion.

Measure at minimum: promise adherence, total late minutes, blocked bay/lift minutes, incremental supplier/expedite spend, schedule churn and feasibility. Make all baseline/recovered comparisons use the same input snapshot and clearly defined time horizon.



## 18. Expanded verification protocol (retained from the audit prompt)

The following checks supplement W0–W9. If a specific requirement below is not supported by the current implementation, record it as a gap and implement only when it is within the active gate and safely testable.

## 14. TESTING AND RELEASE GATES

### Installation and reproducibility
- Use a fresh isolated Python environment and the repo's pinned backend dependencies. Record Python/platform and `ortools.__version__`.
- Use `npm ci` from `frontend/` (do not use `npm install` to silently rewrite the lockfile unless the lockfile itself is demonstrably broken and the change is justified).
- Verify one documented local start path and Docker Compose only if the environment supports it.
- Verify no secret/private data is present in source, fixtures, DB seed or logs.

### Backend verification
- Run full Pytest suite and targeted tests for CP-SAT, fallback, C1–C7, no eligible offers, stale/expired proposals, approval policy, idempotency, transaction rollback and replay.
- CP-SAT golden run: report engine, native solver status, termination reason, objective components, runtime and verifier result.
- Fallback run: report engine/fallback reason and verifier result.
- Each constraint violation must fail for the correct independent reason.
- Unknown physical/fitment/stock state must fail closed.
- Duplicate ingestion/approval/commit calls must not create duplicate business effects.
- Transaction fault injection must prove successful writes are atomic and rollback restores the expected persisted state.
- Stale rejection must prove unchanged business-state hash, unchanged read-set versions, unchanged outbox count/digest and exactly the intended rejection audit record.
- Cross-tenant/rooftop and unsupported role/spend-limit requests must be rejected by the server, not just the UI.

### Frontend and integration verification
- `npm ci`, `npm run build`, and `npm run test:e2e`.
- Start API/frontend from clean state and run the browser path against the actual backend.
- Verify stale, infeasible, fallback, rejected, error, and committed states.
- Verify schedule times, promise status, costs, supplier reason and C1–C7 evidence agree with API state.
- Reset-to-golden must restore deterministic visible output and backend state.
- Capture real browser screenshots only from the running app and keep them out of UI as unverified proof.

### Do not falsify quality gates
- Never delete, skip, xfail, downgrade, mock away, loosen or rewrite a failing test just to achieve green CI.
- A test may change only when the original expectation is demonstrably inconsistent with the authoritative Stage 2 contract or demonstrably flawed. Explain old vs new contract and add independent evidence.
- Do not claim the E2E test passed just because a spec exists.
- Do not claim a benchmark exists because data generation code exists.
- Do not claim production security from demo headers or a single shared token.
- When a check cannot run, say NOT RUN / NOT VERIFIED and identify the blocker.

## 15. REQUIRED OUTPUTS — KEEP THEM SMALL AND TRACEABLE

Update existing documents if they are materially wrong. Produce or update only these deliverables where the evidence supports them:

1. `docs/REQUIREMENTS_TRACEABILITY.md` — each Stage 2 promise mapped to concrete implementation, API, UI, test and current evidence; statuses must distinguish implemented, partial, proposed and not started.
2. `docs/TESTING.md` — exact commands, environment versions, dated/current verification, test counts and blockers.
3. `docs/CLAIM_BOUNDARY.md` — what is implemented, what is synthetic, what is simulated, what is assumed and what is not integrated.
4. `docs/DEMO_SCRIPT.md` — a 3–4 minute sequence with exact actions, expected visible output and API/test proof for the Promise Kernel.
5. `docs/DATA_PROVENANCE.md` only if data sources are actually used beyond the supplied fixture; no source-list padding.
6. `docs/BENCHMARK_REPORT.md` only if a reproducible benchmark was actually executed; include seed/config/hash/commit/runtime and limitations.
7. `docs/FINANCIAL_MODEL.md` only if the Stage 2 calculation was reconciled; include every formula, source parameter and sensitivity.

README should tell a new reviewer how to run the demo, how to test it, what is synthetic, and what is explicitly not implemented. Avoid large speculative docs or a second architecture guide.

## 16. DEMO NARRATIVE — 3 TO 4 MINUTES

1. Open the Operations Hub and say: “A delayed critical part has put an existing customer promise at risk.”
2. Inject the known S-MATH-01 solenoid delay and show precisely which work and resources are affected.
3. Run recovery and compare the baseline with the whole-shop proposal. Explain the selected courier option and at least one rejected alternative with its typed reason.
4. Open verifier evidence and show at least two C1–C7 checks tied to real fixture fields.
5. Approve with a visible demo role and reason, then commit. Show the state version and replay event.
6. Run Agent Arena. Show first-writer commit, second proposal's stale version and HTTP 409 rejection. Prove business state and outbox did not change for the rejected attempt while the rejection audit record exists.
7. Close with the actual synthetic scenario metrics. Explicitly call +$300.50 a USD objective delta, not profit. If discussing annual India value, call it an unvalidated illustrative planning model.

The demo must work without external network services after dependencies have been installed. No fake animations may substitute for backend/API execution.

## 17. FINAL REPORT CONTRACT

Return a concise engineering report in this order:

1. **Outcome:** PASS / PARTIAL / BLOCKED for finalist-demo readiness, with reasons.
2. **What was preserved:** Stage 2 invariants and user work retained.
3. **Findings:** severity, exact file/line, evidence, impact, correction and status.
4. **Changes made:** files and rationale; distinguish implementation changes from documentation-only corrections.
5. **Verification:** exact commands, runtime/dependency versions, pass/fail counts and real browser result. Mark NOT RUN where appropriate.
6. **Data and financial claims:** provenance, what was really used, formulas, assumptions and limits.
7. **Demo readiness:** exact start/reset/demo commands and expected result.
8. **Remaining blockers/deferred work:** especially any production boundary.

Never use the words “all tests pass”, “production-ready”, “real data”, “industry-accurate”, “ROI proven” or “fully integrated” without direct current evidence. Be precise when a capability is partial. The goal is a small, coherent and provably correct finalist demo—not maximum feature count.

---



## 19. Repository-specific starting context from the supplied ZIP (re-verify before acting)

The supplied archive `PRAVEX_github_updated.zip` expands to `tekion-mvp/` and contains the following observed source layout. The archive has **no `.git/` directory**, so Git branch, HEAD SHA, remotes, index state, working tree status, ignored files, and diff history are **NOT VERIFIABLE from this ZIP**. In the user's actual local checkout, run the full non-destructive Git reconnaissance before any edits.

### 19.1 Current project shape observed in source

- Backend: FastAPI/Pydantic; `backend/app/main.py`; domain modules `domain/models.py`, `domain/scenario.py`; services `readiness.py`, `recovery.py`, `verifier.py`, `store.py`, `ledger.py`, `arena.py`, `eta_stats.py`; Pytest suites `test_promise_kernel.py` and `test_recovery_and_verifier.py`.
- Frontend: React 19 + TypeScript + Vite + Tailwind 4 + lucide; `frontend/src/App.tsx` is approximately 1,591 lines in the supplied ZIP; `BayTimeline.tsx`, `api.ts`, and `types.ts` exist; Playwright spec `frontend/e2e/golden-path.spec.ts` is present.
- Data: `data/scenario.json` is S-MATH-01, with six repair orders, four bays, six technicians, three supplier offers, one disruption and USD ledger fields. This golden fixture must remain intact and must not be silently converted to INR.
- Dependencies are pinned in `backend/requirements.txt` and `frontend/package-lock.json`; preserve the lockfiles and use `npm ci`, not an unreviewed `npm install` lockfile rewrite.
- Existing docs include architecture, API, data model, integrations, security, deployment, engineering decisions, roadmap, requirements traceability, testing and changelog.
- Existing backend modules already implement a Promise Kernel path, a separate C1–C7 verifier and an Agent Arena demo. Presence of source does not establish execution correctness; independently test them.
- The Playwright golden-path spec expects S-MATH-01 outputs including +$300.50 **USD objective delta**, 165 minutes avoided, $37 freight, and stale proposal rejection with zero outbox effects. Treat these as fixture expectations to re-execute, not as independently verified present results.

### 19.2 Known doc contradictions to resolve with fresh evidence

- `docs/TESTING.md` currently asserts CP-SAT execution and a passing frontend build, while `docs/REQUIREMENTS_TRACEABILITY.md` says CP-SAT was not run in its recorded environment and frontend/browser verification is incomplete. `docs/ROADMAP.md` still labels P0/P1 partial. Re-run pinned installs and tests, then reconcile docs to the actual command outputs.
- `README.md` currently describes the six-RO USD scenario as the included demo. Keep that Stage 2 golden scenario available; if W1 is completed, explain the distinct INR Bangalore synthetic dataset and clearly separate the two.
- `docs/INTEGRATIONS.md` records that GitHub access was unavailable during the previous build and no remote PR was created. Re-check only if remote operations become explicitly in scope; no remote write is authorised by this prompt.

### 19.3 Existing fixture compatibility rules

- Preserve scenario `S-MATH-01` as immutable Stage 2 Golden Replay. Its objective delta is +$300.50 USD and is not realised revenue, profit, savings or ROI.
- New Bangalore generated scenarios use INR and their own currency-tagged metrics. Never mix USD and INR in one view, calculation or table. Add a visible currency indicator wherever money is shown.
- Existing API and UI consumers must retain compatibility unless a test-first contract migration is justified and all callers are updated together.

---

## 20. Explicit source and reference handling

### 20.1 Nextune repository and videos

Use the GitHub repository `https://github.com/kiruthikaa-codes/Nextune_by_SheNergy_and_API_docs` only as a product/workflow reference. The Stage 3 prompt says its README was inspected; the two video transcripts were not. The two provided video URLs are:

- `https://www.youtube.com/watch?v=np33DArV5F0`
- `https://www.youtube.com/watch?v=BceKsQPMPns`

Attempt to access public metadata and transcripts using available permitted methods. If you cannot retrieve the transcript, record the URL, access attempt and `TRANSCRIPT NOT AVAILABLE`; do not invent a synopsis. Do not copy Nextune source code, brand assets, text, UI assets, or protected implementation. Extract only high-level product lessons that are directly observable (two-sided flow, visible AI, locality, polished demo, accessible API walkthrough) and label interpretations about judging preference as inference, not fact. The winning build prompt's comparison table is a hypothesis from a single example, not proof of what judges rewarded.

### 20.2 Stage 2 source assets

The supplied Stage 2 PDF and PPTX must be treated as primary user-supplied references. Preserve their terminology and distinctions. Slide 4 is the manager Operations Hub visual reference; the PDF proposal is authoritative for product and assurance contracts. The Stage 2 scenario figures must not be described as dealer outcomes.

### 20.3 Public datasets and benchmark references

The source registry listed in W1 is a research starting point only. Re-open every URL before using it; record source date, geography, unit, limitations, licence/terms and the exact parameter it supports. If unavailable, omit it from calibration and mark `candidate not used`. A public vehicle-retail count does not establish workshop service demand; a US customer satisfaction metric does not establish an Indian parts-stall rate; public data does not recreate a DMS schedule, supplier quote or workshop calendar.

---

## 21. Financial, impact and business-case discipline

PRAVEX's immediate value proposition is operational assurance: promises protected, weighted late minutes avoided, bay-hours recovered where they can be monetised, and reduced unsafe/stale execution. Model a business case only where the calculation is traceable.

- Show the formula, inputs, source/evidence tag, range and sensitivity for every impact figure.
- Separate operational outcome metrics (promises protected, late minutes, blocked bay minutes, schedule churn) from financial proxies (capacity opportunity value, handling cost, expedite freight) and realised cash outcomes (not yet measured).
- Value a recovered hour at zero unless there is evidence that the capacity is filled by paid work. Avoid double counting. Deduct recurring software/implementation/support costs before any net contribution claim. Keep setup costs separate.
- Reconcile the Stage 2 ₹2.96 lakh / ₹3.91 lakh / ₹6.24 lakh illustrative rooftop scenarios to their stated 15,000 ROs and 5% stall assumption. Explain the newer W1 base case beside them; do not silently overwrite one with another.
- Do not invent subscription pricing, customer acquisition cost, install base, market share, sales pipeline, dealer willingness to pay, or ROI. State them as unknown until discovery supports them.
- Any TAM/SAM/SOM must identify customer unit (rooftop/dealer group), geography, adoption path, annual price assumption and source. Prefer bottom-up named counts. If customer counts or price cannot be sourced, present a sensitivity framework rather than a headline market size.
- Revenue/profit forecasts are not required to win a prototype round unless the organiser requests them. For the hackathon deliverable, a defensible monetisation hypothesis and pilot conversion path are preferable to fictitious five-year forecasts.

---

## 22. Security, privacy and integration boundaries

- All demo data must be synthetic and tokenised. Do not put real customer names, phone numbers, VINs, registration numbers, addresses, payment data or personal technician data in the repo, fixtures, screenshots, videos or logs.
- The host DMS remains authoritative. Initial deployment story: partner-approved, read-only overlay using synthetic adapters in the prototype. No live Tekion ARC/APC/DMS integration or write-back is claimed.
- Header-supplied identity is a local demo identity adapter, not production authentication. No OIDC/RBAC production claims.
- Local SQLite transaction/outbox is a prototype mechanism. Durable production queue semantics, external dispatch, supplier purchase orders, customer messaging, reconciliation, PostgreSQL multi-tenant isolation and disaster recovery remain future pilot/production work unless independently implemented and approved.
- Never run tests or commands against real dealer environments. No secret scanning output may print secret values; report file and secret type with redaction.

---

## 23. Agent roles and cross-discipline collaboration

Use engineering, research, product and market disciplines as review lenses, not as permission to fabricate execution or broaden scope.

- **Engineering Project OS:** keep work resumable through explicit findings, evidence, current checkpoint/next action and unresolved gates. If repository-local Project OS files/helper are absent, do not claim a Project OS checkpoint was written or validated; report the missing capability and keep this task's handoff in the final report.
- **Engineering Suite / TDD:** behavior changes require a failing independent test first, smallest fix, and fresh green verification. Public interfaces and schema changes require an explicit contract and caller migration.
- **Software Engineering Toolkit / Code Review:** review changes against the product contract and originating proposal; review error paths, data flow, security boundary, performance and maintainability—not only style.
- **Anti-slop Engineering:** no stub presented as functioning, no TODO hidden behind UI polish, no fake data presented as observation, no dead architecture, no arbitrary framework rewrite, no tests coupled only to the implementation's own assumptions.
- **Codex Engineering Guardrails:** verification is fresh, traceable and independent; report scope and coverage gaps. Do not claim a source review or runtime check that was not performed.
- **Market research / marketing:** distinguish dealer pain hypotheses from validated demand; conduct dealer discovery before stating frequency, willingness to pay or market scale. Never imply the Nextune demo proves judge preference.
- **Business planning:** model buyer, user, value mechanism, implementation cost, recurring operating cost, pilot success criteria and sales path; keep every monetary value sourced or explicitly assumed.
- **App-builder references:** use app-building guidance only for interface organization and user flows; do not use external builders to replace the existing app or send proprietary source without the user's explicit direction.
- **Reverse engineering:** this is a source-repository task, so use ordinary repository analysis. Do not decompile or reverse-engineer a third-party app; inspect only public product behavior and user-authorized source. No REA runtime session is implied by having read the skill.

---

## 24. Final report and readiness verdict

At completion, return one concise but evidence-rich report in this order:

1. **Overall outcome:** `PASS`, `PARTIAL` or `BLOCKED` for Stage 3 finalist-demo readiness. Never give a high-level PASS while any mandatory Gate is open.
2. **Gate status:** A/B/C/D, each `PASS / PARTIAL / BLOCKED / NOT RUN`, with evidence path and reason.
3. **Audit ledger:** finding ID, severity, confidence, promise affected, file/line, reproduction, user/judge impact, minimal fix, status and golden-path blocker flag.
4. **What was preserved:** Stage 2 commitments, S-MATH-01 fixture, existing user work and API compatibility.
5. **Changes made:** exact files and rationale; classify code, data, tests, docs and demo assets separately.
6. **Verification evidence:** exact commands, platform/runtime/dependency versions, exit codes, test counts, solver status, build result, browser E2E result, benchmark run and data-quality result. Mark `NOT RUN`/`NOT VERIFIED` with blockers.
7. **Data and external evidence:** sources actually opened and used, evidence tags, licences/terms, generator/config/dataset hashes and data-quality findings. Include Nextune repository/video retrieval status.
8. **Business impact:** formulas, modelled values, sensitivity, double-counting controls, unvalidated assumptions and dealer-discovery results (if any).
9. **Demo readiness:** exact one-command start/reset/demo flow; expected results; video paths; recorded fallback.
10. **Open risks and human work:** session notes, dealer interviews, partner approvals, production blockers and any unfinished checklist items.
11. **Next action:** one bounded action that advances the next unmet gate.

Use precise language. Do not say “all tests pass”, “production-ready”, “real data”, “industry-accurate”, “ROI proven”, “fully integrated”, “CP-SAT optimal”, or “judge validated” unless fresh evidence directly proves the exact statement. A test file existing is not a test run; source code existing is not runtime evidence; a synthetic benchmark is not a dealer outcome.

---

## 25. The one-paragraph pitch the build must earn

> When a part slips, a technician is absent or a bay goes down, every other promise in the shop quietly breaks. PRAVEX recomputes the whole shop, proves the new plan with an independent verifier, requires a human to approve it, and refuses to commit if anything changed in the meantime. In the live demonstration, a competing stale proposal is rejected with zero business-state or outbox side effects. PRAVEX begins as a partner-approved, read-only overlay on the dealer's own system; the prototype runs on reproducible synthetic Bengaluru rooftop data with every external fact, assumption and generated record clearly labelled.

## 14. Operating rules for the agent (condensed from the earlier prompt)

1. **Preserve the working tree.** No `git reset --hard`, `clean`, force push, mass reformat or wholesale file overwrites. Investigate line-ending noise before judging diffs. No commits/branches/PRs unless asked.
2. **Evidence first.** Every material finding: path/symbol, observable evidence, impact, severity, repro. Record NOT RUN with the blocker when something cannot run.
3. **TDD for behaviour changes:** write the failing, independently specified test first; smallest fix; prove green. Do not weaken or silence tests.
4. **No fabrication:** no invented benchmark numbers, logs, screenshots, citations, dealer quotes or live-integration claims. If a source URL is inaccessible, omit it from calibration and list it as "candidate not used".
5. **Stay in scope.** Do not add features outside W0–W9. Do not swap the solver. Do not upgrade dependencies ad hoc; use pinned/locked files.
6. **Report honestly:** infeasible, fallback and error cases appear in every benchmark; synthetic ≠ real; modelled value ≠ realised savings.
7. **Ask before** destructive, external, deployment or production-integration actions. Routine reversible work needs no confirmation.
8. At the end, output: audit ledger, what changed (files), test/build evidence with commands and counts, open risks, and the list of human tasks still pending.

---

## 15. Folding in the missing inputs (when the team provides them)

1. Paste the Tekion host notes into `docs/inputs/tekion_session_notes.md` (raw is fine). The agent extracts: (a) stated judging criteria and weights, (b) required deliverables and formats (video length, repo access, API docs, deck), (c) any hints about data, integration or "what good looks like", (d) dates. It appends a table "Host guidance → where PRAVEX answers it → gap" to `docs/EVIDENCE.md` and re-prioritises W-items **only** where the notes demand it.
2. Paste the two Nextune walkthrough transcripts into `docs/inputs/nextune_transcripts.md`. The agent lists the screens and narration beats used, what was shown versus described, and total run time, then adjusts §11 W8 pacing. It must not copy their content or branding.
3. Record the real **Stage 3 deadline** in `docs/PLAN.md` and map Gates A–D to calendar blocks; apply the §5 cut order.

---

## 16. One-paragraph pitch the build must earn

> "When a part slips, a technician is absent or a bay goes down, every other promise in the shop quietly breaks. PRAVEX recomputes the whole shop, proves the new plan is valid with an independent verifier, needs a human to approve it, and refuses to commit if anything changed in the meantime — as you can see here when a second agent's stale plan is rejected with zero side effects. It starts as a read-only overlay on the dealer's own system, and everything you saw runs on a reproducible Bengaluru rooftop dataset we built from public benchmarks and clearly labelled assumptions."
