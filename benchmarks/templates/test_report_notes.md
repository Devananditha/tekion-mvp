## How each area was tested

### Is the schedule correct?

`tests/production/test_schedule_correctness.py` and `oracle.py`.

The product has its own verifier (C1–C7). A second check written by the same team could share its blind spots, so the test suite adds an **independent oracle**, written from the domain rules alone and sharing no code with the planner or the verifier. It checks:

- bay capability, lift rating, and technician skill, certificate and shift for every job;
- no overlap on any bay or technician (touching intervals are allowed);
- dependencies inside a repair order;
- parts on hand before a job starts;
- nothing in the past moved, and started or completed work untouched.

| Test | What it shows |
| --- | --- |
| Feasibility | Every plan on 14 disrupted days, at every size, passes the oracle and the verifier |
| Optimality | On small days PRAVEX matches the CP-SAT proven optimum on at least 90% of days. On tiny shops a brute-force enumeration of every order agrees with CP-SAT |
| Mutation testing | Eleven kinds of planner mistake are injected into correct plans, for example a double-booked technician, a job before its part arrives or a job in an offline bay. Over at least 40 mutated plans, the verifier and the oracle each catch all of them |
| Metamorphic | On proven-optimal solves, adding a technician never breaks more promises, and moving every promise an hour later never breaks more |
| JSPLIB | Standard job-shop instances with proven optimal schedules |

### Situations a service manager meets

`test_scenarios.py` runs 21 named scenarios, each with a stated expectation. Examples: a technician goes home at ten, a lift fails under a car, a part slips past closing, three disruptions at once, every heavy bay down, nobody has the skill, a certificate expires at two, an immobilised vehicle stays in its bay, an empty workshop. Small hand-checkable cases confirm that the earliest promise goes first, a waiter beats a drop-off, and PRAVEX expedites a part only when that saves a promise.

### Kernel invariants

`test_golden_kernel.py`.

| Invariant | Check |
| --- | --- |
| K1 | Commits are atomic: a failure in the outbox or the outcome update rolls back state, audit and outbox together |
| K2 | A stale plan is refused |
| K3 | An approval is bound to the plan hash, the person and the role |
| K4 | No tenant or rooftop reaches another's data |
| K5 | Twelve concurrent approvals of one plan produce exactly one commit |
| K6 | Forty random histories of proposals and approvals, including impossible ones, keep every record in agreement, and the audit chain verifies |
| K7 | The audit names the plan it committed |

### Security

`test_security_matrix.py` and `tests/adversarial/`.

- Every route is called by five identities (anonymous, viewer, agent, customer, manager), more than 200 calls. None may answer 5xx; each must refuse what its role does not allow.
- Forged tokens get 401: wrong secret, expired, wrong audience, wrong issuer, garbage, empty, unsigned, and a role changed after signing.
- RS256 tokens are checked against a live JWKS endpoint: a token signed by another key, an algorithm-confusion token, an expired token and a wrong audience are refused.
- Property-based fuzzing sends random JSON bodies to every write route.
- Hostile strings in paths and bodies (SQL injection, path traversal, script, NUL, `${jndi:…}`, 5,000-character ids) never reach a 5xx.
- The intake's prompt-injection sets are reported in the scorecard.
- Repair-order import: corrupt, binary and empty uploads, invalid base64 and files over 2 MB are answered with a report or a 4xx, never a 5xx, and only managers can import (`test_import_api.py`, `test_dealer_import.py`).

### Resilience

`test_resilience.py`.

| Situation | Result |
| --- | --- |
| OR-Tools missing | Rules and local search still return a verified plan |
| A 50 ms budget | A feasible plan still comes back |
| Database unreachable | `/readyz` returns 503 while `/healthz` stays 200 |
| The DMS drops messages | Delivery happens exactly once after recovery |
| A permanent DMS rejection | The message is parked, not retried forever |
| A planner worker crashes on a job | The job is claimed again after 90 s; after three crashes it reads as failed |

### Scale and load

- **Curve:** one disrupted day per size from 30 to 2,000 jobs, with plan time, end-to-end time, oracle result and broken promises against the advisor rule.
- **Budget study:** 1,000 jobs at 4.4, 15 and 30 s.
- **Fleets:** 400 rooftops (about 200,000 jobs) and 1,000 busy real-shaped rooftops (about 201,000 jobs), each end to end through the product path on two worker processes.
- **Load:** `benchmarks/api_load.py` runs many rooftops at once against the real API on PostgreSQL. Each has a manager running recoveries and approvals and readers polling the screens. It reports p50, p95 and p99 per route, the error rate and the server's peak memory, with recoveries either in-process or through planner workers.
- **Tekion scale:** a busy day for 3,000 real-shaped rooftops is loaded into PostgreSQL (610,561 jobs). The same rooftops are probed through the API before and after, and the fleet run gives recoveries per core-hour. The cores needed for a peak hour assume 6 re-plans per rooftop on a busy day, 15% of them in the busiest hour.

### Statistics

Headline benchmark figures use **holdout days** (seeds 2000 and up) that no parameter was tuned on; development days (seeds 1000 and up) are reported next to them. Confidence intervals are 95% bootstrap intervals that resample whole days (or whole dealer groups), because promises on the same day are correlated. They describe variation across the simulated or recorded days, not across dealerships.

## Why the failing row fails

**JSPLIB, proven-optimal schedule at 30 s: 76.6% against a 90% stretch target.** The row asks the planner to close a research benchmark instance exactly, which is harder than any promise a dealer makes; several of these instances took the research community years to solve. On two cores, PRAVEX finds the optimum on 77% in 30 s and comes within 5% on 91%. Every row with a realistic promise buffer passes: 95.3% at 5% and at 10%, in 4.4 s.

What was tried to lift it:

- A first phase that minimises the worst lateness: rejected, 48 broken against 36 on 16 hard instances at 4.4 s.
- One CP-SAT worker per core for sequencing models: adopted, 27 broken against 38.
- The fairness term in the sequencing search: it slowed proofs (71.9% at 30 s), so sequencing models search without it and their plans are still priced with it.

The remaining gap needs more cores or more time, not a different model.

## Trade-offs measured, not assumed

- **Shorter budget under load.** While other recoveries wait, the in-process route plans with 2 s instead of 4.4 s. On 12 metro and high-volume days, that prevents 41.6% of breaks against 48.1% (`docs/queue_budget_tradeoff.json`). Planner workers remove the need for it.
- **Calibration.** Uncalibrated 90% quotes were kept 96.6% of the time: safe, but later than necessary. Calibrated on alternating real days, they are kept 91.9% (91.1–92.6%) and are a median 15 minutes earlier.
- **Fairness.** Pricing the worst-served customer's lateness lowered the median day's worst lateness from 69.5 minutes (advisor rule) to 10 minutes, with broken promises essentially unchanged.

## Bugs the test campaign found and fixed

| Found by | Bug | Fix |
| --- | --- | --- |
| Scenario catalogue | The verifier re-checked work already in progress, so a lift failing under a car blocked every recovery | Started work only occupies its bay and technician; it is reported as interrupted |
| Scenario catalogue | The planner failed near closing time; the generator failed with zero disruptions | Range guards |
| Security matrix | A long `asset_id` returned 500 and was a path-traversal risk; bad tokens returned 403 | Id pattern check; 401 for authentication failures |
| Resilience | With OR-Tools missing, neighbourhood search spun on empty iterations | Stops and keeps the rule or local-search plan |
| JSPLIB | 30 s results were worse than 4.4 s on job-shop models | Model routing by real problem size |
| 200,000-job fleet | 8 of 400 large rooftops got a double-booked technician from a decomposed sub-model; the verifier refused them, so nothing reached a dealer | Sub-models see the whole timeline of every resource they touch; regression test on the failing seeds |
| Scale curve | End-to-end time at 1,000–2,000 jobs exceeded 5 s because several scans were quadratic | Baselines reused from the planner; linear grouping |
| PostgreSQL campaign | The same supplier message confirmed at two rooftops collided on a global event id | Event ids scoped to tenant, rooftop and state version |
| Load test | CPU-bound recoveries starved screen reads (p95 2.2 s) | Bounded planner slots, then lower thread priority for planning, then separate planner workers |
| Import contracts | The API wrote dealer-group membership directly, breaking "only the kernel writes" | Membership goes through the kernel and is audited |
| Calibration tests | For an over-optimistic store, calibration fell back to the uncalibrated level instead of the most cautious one | Falls back to the 0.99 quantile |
| Architecture guard | The planner worker caught every exception, which would have hidden real bugs as failed jobs | Expected failures are recorded; anything else stops the worker |
| Browser tests, repeated runs | A background data refresh re-exploded a car part the manager had just put back together | The 3D view reacts to what a binding says, not to a new copy of the same binding |
| Browser tests, repeated runs | Protect's "recover first" answer was cleared from the status line by the screen refresh that followed it | The answer is shown after the refresh |

## Limits

- All benchmark days are synthetic, or real days with modelled clock times.
- The value of a promise and of a bay-hour are assumptions; `docs/BUSINESS_MODEL.md` shows which ones matter.
- Load and scale figures come from a 2-core machine and show the shape, not a capacity guarantee.
- Nothing has run with a live dealership or with Tekion's systems.
