# PRAVEX reengineering guide (research, findings, what was built, what is next)

Status: **planner core retained; unified v2 operational UI and local persistence implemented in the 28 Nov connected build. Full Stage 3 W0–W9 completion is still partial** (see section 9).
Date: 28 Nov 2026. Evidence label for every number below: **SYNTHETIC - assumptions, not dealer observations.**

## 1. Answer in five lines

1. **90% on-time for ALL orders was never reachable on the old workload.** The v1 generator makes ~41% of promises impossible even if the job starts the moment the car arrives, ~10% have zero slack, and ~18% of orders are permanently "blocked" and never scheduled. Oracle ceiling: **48.7% (simple) / 42.9% (eligibility + shift aware)** at 20 technicians / 12 bays. No scheduler, including CP-SAT, can beat that.
2. **The scheduler was also leaving a lot on the table**: FIFO reached 75% of that ceiling, EDD 62%. Root causes are architectural (pointer timelines, no backfilling, no promise awareness, no rollover policy, specialist-bay imbalance) - section 3.
3. **Reengineered planner ("Planner v3")**: gap-filling calendars + promise-first two-pass dispatch + flexibility-aware tie-breaks + independent verifier. On the old dataset it reaches **95.3% of the ceiling** (40.9% vs 32.4% FIFO-v1). On a causal workload (promises that can be kept) over **30 paired seeds**: **88.6% vs 71.7%** at load 0.8, **100% seed win rate**, 93% of the ceiling; at 10,000 orders: 88.2% vs 71.4% in ~8.5 s (median).
4. **90% requested-promise adherence is reachable only in part of the envelope** (load <= ~0.6 with typical promises: 93.1%; lenient promises up to load 0.8: 90.3%). At typical promises and load 0.8 we stop at 88.6% (ceiling 95.1%). We did **not** reach 90% there, and I am not claiming it.
5. **The honest route to "90% promise adherence" is committed (quoted) promises**: quote = reserved completion + margin. With margins of ~90 min + 25% of duration (load 0.6) or ~120 min + 50% (load 0.8), 94% and 93.6% of quoted promises are met under stochastic overruns - but only 21-38% of quotes are no later than what the customer asked for. That trade-off frontier is the product decision; it is in `docs/BENCHMARK_V3.md` section 5.

## 2. What I received and what I could not verify

* Uploaded: `PRAVEX_SCALE_STRESS_OPTIMIZED.zip` (the **earlier** scale-stress build, 49 backend tests) and the unified Stage 3 instruction file. The **"revised fixed-capacity workload" build (the 54/54-test one, FIFO 52.76% all-orders) was not in the upload**, so those exact numbers could not be reproduced. I rebuilt a fixed 20-technician / 12-bay setup from the uploaded generator; it reproduces the v1 scheduler's start times exactly (test `test_legacy_pointer_mode_reproduces_v1_scheduler_exactly`), so v1 conclusions are sound, but treat my v1 numbers as "this zip", not "the earlier session".
* OR-Tools was unavailable earlier; it installed here (`ortools 9.15.6755`) and CP-SAT ran, on **1 CPU**.
* Not run: frontend build, Playwright, Docker, the S-MATH-01 golden path beyond the existing pytest suite (59/59 pass: 49 original + 10 new).

## 3. Diagnosis: what held PRAVEX back (evidence in `analysis/` and `data/legacy_replay_20x12.json`)

| # | Root cause | Evidence | Effect |
|---|---|---|---|
| D1 | Promises are exogenous and often impossible: `promise = end_if_started_now + choice(-90,-60,-30,-15,0,15,30,60,90,120)` | 41.0% impossible at arrival, 9.9% zero slack (`analysis/diagnose_v1.py`) | Hard cap on the all-orders metric |
| D2 | 18% of orders (WAITING_PART / AWAITING_APPROVAL / physical state) are never scheduled | 18.06% blocked | Same cap; they can never be "on time" |
| D3 | Skill and bay equipment are conflated: any "electrical" skill needs an HV-isolation bay | Electrical-class bays (3 of 12) face **105% load** while total bay load is 62%; 71% of minutes can use only 3 bays; 1.2% of minutes have **no** eligible bay | Queue explodes on specialist bays even when the shop looks half empty |
| D4 | Pointer timeline: one `free_at` scalar per resource, no backfilling | Pointer mode reproduces v1 start times exactly; gap-filling alone fixes EDD ordering | "EDD worse than FIFO" is an implementation artifact, not a property of EDD |
| D5 | No rollover policy: jobs that miss their day are silently dropped | 67.5% assigned; and when rollover is added without admission control, **FIFO-GF/EDD-GF collapse** (typical, load 0.95: 24.5% / 13.7%) because already-late jobs hold prime slots (domino effect) | The drop was acting as hidden admission control |
| D6 | Promise-blind one-pass decisions: feasible and hopeless jobs compete equally | Promise-first two-pass alone moves EDD from 62% to 95% of ceiling on the old data | Biggest single lever |
| D7 | CP-SAT never exercised at scale | OR-Tools missing | Unknown; now measured (section 6) |

Also: the old report mixed three different metrics. Use these instead (defined in `planner/metrics.py`): **on-time (all orders)**, **on-time among schedulable orders**, **on-time among feasible-at-arrival promises**, and **attainment of the oracle ceiling**.

## 4. What I built (`backend/app/planner/`, all new; existing kernel/verifier untouched)

| Module | Role |
|---|---|
| `model.py` | Typed `Job/Tech/Bay` with explicit skill tokens, bay equipment, lift, express limit; `from_legacy()` adapter for the v1 dataset |
| `timeline.py` | Interval calendar per resource: daily shifts, absence/outage blocks, **gap-filling** `next_fit`, book/unbook |
| `dispatch.py` | Serial schedule generation with policies FIFO/EDD/SLACK/WEDD/MCF/ATC; `promise_first` two-pass (feasible-first, hopeless deferred); flexibility-aware tie-break (within 15 min, prefer the least flexible resource so specialists stay free); `gap_fill=False, rollover=False` reproduces v1 |
| `verify.py` | **Independent** schedule verifier (C1/C4 eligibility, C5 shifts/absences, C6 technician and C7 bay double-booking, ready-time, blocked-job). Does not call the scheduler's code. Negative tests included |
| `metrics.py` | Cohort-aware metrics + per-order oracle ceiling |
| `workload.py` | Causal v3 generator: fixed rooftop (8 general + 1 express + 1 alignment + 1 HV + 1 heavy bay, 20 technicians), RO mix, morning-peaked arrivals, explicit load factor rho and promise-slack profile (tight/typical/lenient/legacy), parts-stall 3.5%, approval waits 5%, technician absences, bay outages. Deterministic, SHA-256 per dataset. **Every distribution is an ASSUMPTION** |
| `cpsat.py` | Rolling-horizon CP-SAT improver (large-neighbourhood windows, incumbent as hint and acceptance test, fixed context incl. shifts/absences, lateness capped at 12 h in the objective) |
| `quoter.py` | Available-to-promise quoting + stochastic execution (mean-preserving lognormal overruns, 4% x1.8 complications) |
| `bench.py` + `scripts/render_benchmark_md.py` | Reproducible benchmark -> `data/benchmark_v3.json`, `docs/BENCHMARK_V3.md` (`make planner-bench`) |
| `tests/test_planner_v3.py` | 10 tests: timeline, gap-fill vs pointer, exact v1 reproduction, verifier negatives, determinism, ceiling never exceeded, CP-SAT stays verified, quote adherence |

## 5. Results (full tables: `docs/BENCHMARK_V3.md`)

Headline cell, typical promises, load 0.8, 20 techs / 12 bays, 1,500 orders x **30 paired seeds**, all 30/30 schedules verified:

| Policy | on-time % of all orders (mean) | p10 - p90 |
|---|---|---|
| FIFO-v1 (legacy semantics) | 71.71 | 66.9 - 75.1 |
| EDD-v1 | 73.95 | 70.1 - 76.9 |
| FIFO + gap-fill + rollover | 64.70 | 59.0 - 69.4 |
| ATC + gap-fill | 70.35 | 67.5 - 72.4 |
| **EDD promise-first (EDD-PF)** | **88.64** | 87.2 - 90.0 |
| Oracle ceiling | 95.08 | 94.3 - 95.5 |

Envelope of EDD-PF (on-time % of all orders, mean): typical 93.1 / 88.6 / 83.5 at load 0.6 / 0.8 / 0.95; tight 87.7 / 82.8 / 78.2; lenient 95.1 / 90.3 / 83.5. It beats FIFO-v1 in every cell by 5 to 37 points, win rate 100% (10-30 seeds per cell). On the legacy promise profile it attains 94-98% of that profile's ceiling (~55%).

Scale (fixed 20/12): 5,000 orders 88.66% (median 2.0 s), 10,000 orders 88.20% (median 8.5 s, P90 9.5 s over 3 repeats), both fully verified; FIFO-v1 70.6% / 71.4%. (The first-pass single-run timings of 1.7 s / 7.5 s were optimistic; medians are in `docs/VERIFICATION_REPORT.md`.)

## 6. CP-SAT: what the data says (and does not say)

* Rolling 2-day windows, 6 s each, 1 worker, ~160 free jobs per window: model is correct and verified, but **it did not beat promise-first EDD**: unweighted on-time changed by -0.7 to +0.2 points, weighted on-time by 0.0 to +0.3, and weighted late minutes got *worse* (the objective caps lateness at 12 h). Median window gap to CP-SAT's bound: 2-7% of the window objective; windows of <=40 jobs solve to OPTIMAL in under a second.
* Only **2 seeds per load** were run (time). Treat as a smoke study, not a 30-seed claim. The headline gain comes from structure (promise-first, backfilling), not from solver power.
* Where CP-SAT should still earn its place: small recovery windows after a disruption (<=40 jobs), as an optimality auditor, and with multi-core / longer limits. Not demonstrated here.

## 7. Where 90% is and is not reachable

* Reachable now (EDD-PF, requested promises): typical load 0.6 (93.1%), lenient load 0.6 (95.1%) and 0.8 (90.3%).
* Not reached: typical load 0.8 (88.6%), tight promises, any load 0.95. Remaining gap at typical/0.8 is ~6.4 points to the ceiling; I did not isolate its cause. Hypotheses to test: morning drop-off peak (55% of arrivals in 3 hours), HV/heavy/alignment single-bay contention, disruption shocks. Untested levers: appointment slotting to flatten the peak, overtime, earlier re-promising, longer multi-core CP-SAT.
* Committed-promise adherence >=90% is reachable via margins (section 1, point 5), at a lead-time cost.

## 8. Claim boundary (what you may and may not say)

Safe: "On a synthetic fixed rooftop (20 technicians, 12 bays), a promise-first, backfilling scheduler attains 93% of the achievable on-time ceiling and beats FIFO by 17 points over 30 paired seeds, with every schedule independently verified." "The old 90% target was infeasible by construction on the previous workload."
Not safe: any claim about real dealerships, real ROI, "90% promise adherence" without saying *which* metric (requested vs quoted) and which load/promise profile, CP-SAT superiority, or that parameters are calibrated. The v3 generator parameters are my assumptions and were not tuned toward any target; the slack profiles are the most influential ones - get real data (W9 dealer calls).

Known weaknesses: promise-first defers hopeless jobs, so at high load their lateness is deep (re-promise workflow needed); priority protection is not guaranteed (WEDD-PF lowers the count; per-priority results are computed in `metrics.py` but not reported in the benchmark); the quoting experiment excludes disruption shocks and its margin grid was not calibrated on held-out seeds.

## 9. Current implementation update (28 Nov 2026)

Implemented in the connected unified build:

- The primary operational navigation now uses v2 rooftop state for Overview, Workshop, Disruptions, Recovery, Promise Tracker, Verification, History/Audit and Analytics.
- Operations Hub remains the default landing screen.
- The original v1 application is preserved under `Classic v1` and can return to the unified v2 workspace; its golden-path behavior was not deleted.
- v2 rooftop state, proposal details, plan/resource versions, audit and outbox are saved to an atomic local JSON snapshot next to the configured SQLite DB. This is restart persistence for the single-machine synthetic demo, not production multi-user storage.
- Added v2 proposal detail and live Agent Arena routes; the arena verifies the stale contender is rejected with an unchanged business-state digest and outbox.
- Added hash chaining and audit-chain verification for new v2 audit records.
- Added backend restart/concurrency/audit tests and unified-workspace browser specs.

Fresh checks in this runtime: 65 backend tests pass; one existing CP-SAT-specific test cannot import OR-Tools. The full backend suite therefore reports 65 passed / 1 failed; excluding that environment-blocked test reports 65 passed / 1 deselected. Frontend TS/TSX syntax transpilation and a temporary-stub type check pass. Official `npm ci`, frontend build, Playwright, Docker, and CP-SAT execution are NOT VERIFIED because dependencies were unavailable or the install timed out.

Still open from the Stage 3 W0–W9 contract: Gate A CP-SAT install/build/browser proof; Gate B realistic `BLR-HERO-01` dataset and complete browser golden journey; multi-operation precedence support; customer tracker W5 beyond the synthetic read-only schedule projection; W6 source-grounded AI intake; W7 paired 30-seed benchmark/impact reconciliation; W8 demo assets; W9 dealer validation. No dealer data or validation is fabricated. The primary UI now has a unified operational source, but the preserved Classic v1 view remains a separate legacy demonstration by design.

## 9.1 Next verification priorities

1. Install locked frontend dependencies in a network-enabled environment; run `npm ci`, `npm run build`, and the Playwright unified + preserved v1 flows.
2. Install the pinned OR-Tools dependency and prove CP-SAT status/fallback semantics in the clean environment.
3. Complete the W1 realistic Bengaluru dataset and quality gate before claiming the hero journey.
4. Continue W2/W3 scope only after Gate A and Gate B evidence passes; then W5–W9 in the documented order.

## 10. Reproduce

```
pip install -r backend/requirements.txt
cd backend && python -m pytest -o addopts="" -q             # 59 passed
cd .. && python analysis/repro_headline.py                  # headline + scale reproduction (raw per-seed rows)
python analysis/diagnose_v1.py                    # D1-D3 evidence
python analysis/legacy_replay.py                           # old dataset through v1 and v3 schedulers
make planner-bench                                         # ~10 min on 1 CPU -> data/benchmark_v3.json + docs/BENCHMARK_V3.md
```
