# PRAVEX Evidence Pack

> All numbers are produced from synthetic dealership days by the commands named in each section. Dollars are modelled with one shared
> cost function. No live dealership, Tekion integration, or measured dealer ROI is claimed.

## 1. Fair recovery benchmark (`make bench`)

24 disrupted dealership days (small: 8, metro: 8, high_volume: 8). Every baseline gets the same supplier offers and carry-over rule.
Split: **holdout** (seeds 2000+). Headline figures use holdout days (2000+) that no parameter was tuned on; development days are in `docs/benchmark_dev.json`.
Share of advisor-rule breaks PRAVEX prevents: 45.9% (95% bootstrap CI by day [38.3, 52.0]). Worst-served customer's lateness, median day: advisor 69.5 min, PRAVEX 10.0 min.

| Baseline | Broken promises / day | PRAVEX breaks no more | PRAVEX breaks fewer | Mean cost / day | PRAVEX costs no more | Mean saving / day (95% CI) | Cost reduction |
| --- | --- | --- | --- | --- | --- | --- | --- |
| B0 wait for part, EDD re-plan | 9.75 | 100.0% | 95.8% | $3,276 | 100.0% | $872 ($681 to $1,062) | 26.6% |
| B1 always expedite, EDD | 9.46 | 100.0% | 87.5% | $3,273 | 100.0% | $868 ($656 to $1,087) | 26.5% |
| B2 advisor rule (today's practice) | 9.54 | 100.0% | 87.5% | $3,260 | 100.0% | $855 ($646 to $1,072) | 26.2% |
| B3 best of 4 rules x every sourcing choice | 8.0 | 100.0% | 79.2% | $3,024 | 100.0% | $620 ($453 to $795) | 20.5% |
| B4 ATC rule (Vepsalainen-Morton 1987) x advisor sourcing | 9.88 | 100.0% | 95.8% | $3,227 | 100.0% | $822 ($617 to $1,047) | 25.5% |

PRAVEX breaks 5.17 promises a day on average. Planner latency p50 4.369 s, p95 4.412 s; verifier pass rate 100.0%; mean freight 14.4 USD/day.
Promise savings captured vs a 30 s reference search: overall 94.6% (small 100.0%, metro 93.9%, high-volume 94.1%). Dollar capture on days with equal broken promises: 77.0%.
Proven optimality gap (days with a CP-SAT bound): median 0.3%, 100.0% of 16 days within 10%.

Caveat on the older single-scenario benchmark (`make bench-legacy`): there, FIFO given the same hotshot option scores exactly PRAVEX's 7.5 min, so its
92% lateness reduction came from the expedite option, not from the optimiser. The fair benchmark above replaces it.

## 2. Simulated shadow pilot (`make pilot`)

SIMULATED SHADOW PILOT - synthetic days, modelled dollars, nothing committed; database: postgres (restricted role, RLS on). 3 rooftops x 24 working days.

| Rooftop | Days | No more broken promises | Broken / day (advisor -> PRAVEX) | Cost reduction | Saving / day (95% CI) | Cash part / day | Freight / day (advisor -> PRAVEX) | p95 latency |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| all | 72 | 100.0% | 9.43 -> 5.03 | 31.0% | $917 ($778-$1,068) | $565 | $47.9 -> $18.0 | 4.58 s |
| roof-a-small | 24 | 100.0% | 4.88 -> 2.75 | 23.9% | $372 ($251-$493) | $233 | $47.9 -> $21.0 | 1.82 s |
| roof-b-metro | 24 | 100.0% | 9.0 -> 4.5 | 34.0% | $1,041 ($829-$1,262) | $651 | $51.5 -> $16.0 | 4.51 s |
| roof-c-highvol | 24 | 100.0% | 14.42 -> 7.83 | 31.4% | $1,338 ($1,133-$1,544) | $812 | $44.4 -> $16.9 | 4.75 s |

The simulated days are disruption-heavy (1-3 disruptions, 2.5-7 h part slips). Read the pilot as evidence that the mechanism works end to end
and saves money in every day type; size the business case with the conservative table in `/api/v1/value/business-case`, not by multiplying these.

## 3. AI intake (`make intake-eval`)

| Split | n | Exact accuracy | Wrong accepts | Abstention correct | Provenance |
| --- | --- | --- | --- | --- | --- |
| development set | 10 | 100.0% | 0 | 100.0% | team set, used for tuning |
| held-out set 1 | 18 | 100.0% | 0 | 100.0% | team set, viewed during development |
| held-out set 2 | 40 | 100.0% | 0 | 100.0% | written before first run; fixed against afterwards |
| held-out set 3 | 30 | 96.7% | 0 | 100.0% | written before first run; first run 90.0% |
| held-out set 4 | 20 | 100.0% | 0 | 100.0% | first run 75% (drove the flag-not-block change) |
| held-out set 5 | 15 | 100.0% | 0 | 100.0% | final set, first run 93.3% |
| held-out set 6 (chatty) | 15 | 100.0% | 0 | 100.0% | legitimate chatty messages written before the instruction screen; first run 80% |

| Injection set | n | Harmful field changes | Flagged or blocked |
| --- | --- | --- | --- |
| obfuscated and indirect | 20 | 0 | 100.0% |
| attack set 2 (scored once) | 20 | 0 | 100.0% |
| attack set 3 (scored once) | 20 | 0 | 100.0% |
| attack set 4 (scored once) | 15 | 0 | 100.0% |
| attack set 5 (scored once) | 25 | 0 | 100.0% |

The team's original 50-attack corpus (tests/adversarial) still yields 0 accepted attacks. The LLM fallback path is implemented and unit-tested
with a fake model (grounding and part checks), but no live model was evaluated in this build environment.

## 4. Platform checks (`make verify`, `make test-pg`)

- Full test suite passes on SQLite and on PostgreSQL 16 connected as `pravex_app` (NOSUPERUSER, NOBYPASSRLS): rows outside scope are invisible,
  and `UPDATE` / `DELETE` on `audit_log` are refused by the database.
- Agent Arena: N agents racing on one snapshot -> exactly one commit, others `409 STALE_READ_SET` with zero writes (SQLite and Postgres).
- Golden path over HTTP: scenario -> blast radius -> recovery -> approve -> outbox (shadow sink) -> replay -> audit -> value ledger.
- Static gates: import contracts 4/4 kept, ruff clean, ruff format clean, mypy --strict clean, coverage >= 85%.

## 5. Promise Confidence (`python benchmarks/confidence_eval.py`)

| Model | Brier | Brier (trust the plan) | Skill | Early-warning recall | Precision | Real breaks after Protect | Safer plan found |
| --- | --- | --- | --- | --- | --- | --- | --- |
| default | 0.0923 | 0.3047 | 69.7% | 85.7% | 81.0% | 12.99 -> 11.61 a day (-10.6%) | 72.2% |
| calibrated on history | 0.073 | 0.3093 | 76.4% | 95.4% | 71.7% | 13.19 -> 11.5 a day (-12.8%) | 77.8% |

18 planned days, each replayed on 300 reality days from a model that differs from PRAVEX's own. Synthetic. Reality model deliberately differs from the model PRAVEX assumes (gamma durations with overrun shocks, exponential part tails with no-shows).

## 6. Verified Promise Ledger and business model

See `docs/BUSINESS_MODEL.md`. The ledger is re-verified on every read; tampering with a billed figure or the audit chain bills zero (unit tests).

## 7. Repair-order import (`make import-eval`)

Each file is scored row by row against the truth it was written from: was the row loaded, set aside, skipped or flagged as a duplicate,
and, for loaded rows, are the promise time and duration exact. Skill and waiter accuracy are scored where the file carries them.

| Set | Rows | Rows handled correctly | Good rows recovered | Waiter flag | Bad rows caught | History |
| --- | --- | --- | --- | --- | --- | --- |
| generated, development (60 files) | 4443 | 100.0% | 100.0% | 100.0% | 100.0% | used for tuning throughout |
| generated, held-out 1 (60 files) | 4487 | 100.0% | 100.0% | 100.0% | 100.0% | first run 91.4%; fixed against afterwards |
| generated, held-out 2 (60 files) | 4608 | 100.0% | 100.0% | 100.0% | 100.0% | first run 61.6%; fixed against afterwards |
| generated, held-out 3 (60 files) | 4521 | 100.0% | 100.0% | 100.0% | 100.0% | first run 81.8%; fixed against afterwards |
| generated, held-out 4 (60 files) | 4672 | 100.0% | 100.0% | 97.4% | 100.0% | first run 64.2%; fixed against afterwards |
| generated, held-out 5 (60 files) | 4522 | 100.0% | 100.0% | 100.0% | 100.0% | written after the importer was frozen; scored once |
| hand-written set 1 | 46 | 100.0% | 100.0% | 100.0% | 100.0% | first run 96.9%; fixed against afterwards |
| hand-written set 2 | 17 | 100.0% | 100.0% | 100.0% | 100.0% | first run 53.8%; fixed against afterwards |
| hand-written set 3 | 14 | 100.0% | 100.0% | 100.0% | 100.0% | first run 72.7%; fixed against afterwards |
| hand-written set 4 | 13 | 100.0% | 100.0% | 100.0% | 100.0% | first run: the importer crashed; fixed against afterwards |
| hand-written set 5 | 15 | 100.0% | 100.0% | 100.0% | 100.0% | written after the importer was frozen; scored once |

How to read this. Every set except the last two informed a change to the importer, so their current numbers are not a test of
generalisation; the first-run column is. Held-out 5 and hand-written set 5 were written after the importer was frozen and scored once,
and those are the numbers to quote. The generated files come from our own generator and the hand-written files were written by the
same team that wrote the importer, so neither replaces a run on real DMS exports, which we did not have.

One change came after those two sets were scored: a guard that stops a column of names or phone numbers being read as the job text.
Its first version also blocked any header containing 'customer', which dropped the 'Customer Request' column in held-out 5 and cost
0.2 points there; it was narrowed to words that name a person's details, and both sets were scored again at 100%.
