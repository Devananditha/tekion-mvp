# PRAVEX
### Promise Recovery and Assurance through Verified Execution

PRAVEX keeps the promises a dealership service drive makes. When a part is late, a technician is out or a lift fails, it re-plans the whole workshop in seconds, checks the plan independently, commits it only after the service manager approves, and records every kept promise in a ledger the dealer can verify.

Built by team **Ops, We Did It** (Devananditha V and Bedagya Bordoloi) for **Tek-Qubit 2026, Theme 1: AI and Automation**.

**Stack:** Python 3.12 · FastAPI · PostgreSQL 16 (row-level security) · SQLAlchemy 2 · Alembic · Google OR-Tools CP-SAT · React 19 · TypeScript · three.js · Vite · pytest · Hypothesis · Playwright

![Operations Hub after a recovery](docs/img/hub_recovery_promise_first.png)

---

## 1. The Problem

A service manager promises about forty cars a day, and each promise is usually a guess made at the front desk. One late part, a technician out sick or a failed lift quietly breaks a dozen of them, and nobody can re-plan a whole workshop by hand in time. The customer finds out when they arrive and the car isn't ready. Every broken promise costs a loaner, a goodwill discount, advisor time and, often, the customer's next visit.

Fixing that takes more than a faster scheduler. A plan has to respect technician skills and certifications, bay capability, part arrival times, job dependencies and the operating calendar. It has to put promises ahead of cost. And it must never reach the dealership on an AI's word alone.

---

## 2. What PRAVEX Does

- **Recovery (`planning/`, `services/recovery.py`):** re-plans the whole day in under five seconds when a disruption hits. Plans are ranked by broken promises first and cost second, so a cheaper plan can never buy a broken promise. Today's advisor rule and three other baselines are shown next to it.
- **Verification (`verify/`, `kernel/`):** seven fail-closed constraint checks (C1–C7) run on live state, and the manager approves under their own signed identity. Only the Promise Kernel can change workshop state.
- **Promise Confidence and Protect (`services/confidence.py`):** the chance each open promise is kept, from 600 simulated days of late parts and overrunning jobs. **Protect** re-plans around weak promises before they break.
- **Promise Quote (`services/promise_quote.py`):** at write-up, the time the store can promise at 80, 90 or 95% confidence without moving anyone else's work, calibrated per store on its own history.
- **Promise Network (`services/promise_network.py`):** for dealer groups, a same-day slot at a sister store when the home store is full, offered only if it weakens none of that store's promises.
- **Data intake (`adapters/dealer_import.py`, `agents/`):** imports the open-RO export from any DMS layout (CSV, TSV, Excel, JSON), and turns supplier chat messages into draft ETAs that a person confirms. Messages that try to give orders are refused.
- **Verified Promise Ledger (`impact/`, `services/ledger.py`):** outcome billing tied to approved, committed plans in a hash-chained audit log, re-verified on every read.
- **Operations Hub and Cabin (`frontend/`):** a cockpit for the service manager, and a customer view of the same verified facts, limited to their own car.

---

## 3. Why PRAVEX Is Different

- **Promises come first, provably.** The objective is lexicographic: fewest broken promises, then cost. No cost saving can trade away a customer's promise.
- **AI proposes, it never decides.** Planners and AI agents only submit proposals. A single kernel checks policy, read-set freshness and the verifier on live state, then commits in one transaction with a hash-chained audit row. Import rules enforce this on every build.
- **Independently checked.** The verifier shares no code with the planner, and a second oracle written from the domain rules alone re-checks every benchmark plan. 100% of plans pass both.
- **Honest evidence.** Results are reported on holdout days never used for tuning, with 95% confidence intervals, alongside first-run scores and the one target we missed.
- **Built like a product.** PostgreSQL row-level security per tenant, RS256 sign-in through JWKS, crash-only planner workers on a `SKIP LOCKED` job queue, and an outbox to the DMS behind a shadow mode.

---

## 4. Formulation

**Recovery objective (lexicographic).** For a schedule $\sigma$, with $f_r(\sigma)$ the finish time of repair order $r$ and $p_r$ its promise:

$$
\min_{\sigma}\ \big(B(\sigma),\ C(\sigma)\big),
\qquad
B(\sigma)=\sum_{r\in R}\mathbb{1}\left[f_r(\sigma)>p_r\right]
$$

$C(\sigma)$ is the single cost function shared by every planner, baseline and the ledger: lateness, carry-over to tomorrow, freight, overtime, churn risk and a small price on the worst-served customer's lateness.

**Constraints (C1–C7).** Each job goes to a technician with the skill, certification and shift to finish it, in an online bay with the right capability and lift rating. No job starts before its parts' P90 arrival. Dependencies are kept and started work never moves. Everything stays inside the operating calendar, and no technician or bay is double-booked. In CP-SAT these are interval variables with `NoOverlap` per technician and per bay.

**Promise Confidence.** The current plan is replayed on $N=600$ simulated days, with part arrivals log-normal through the supplier's P50 and P90 quotes and durations log-normal around book time:

$$
\hat{\pi}_r=\frac{1}{N}\sum_{k=1}^{N}\mathbb{1}\left[f_r^{(k)}\le p_r\right]
$$

**Promise Quote and calibration.** For a target $\alpha\in\{0.80,\,0.90,\,0.95\}$, the quote is the earliest time the store keeps with probability at least $\alpha$:

$$
q_\alpha=\inf\left\{t:\ \hat{P}\left(f\le t\right)\ge\alpha\right\}
$$

Calibration, in the spirit of split-conformal prediction, replaces $\alpha$ with the lowest model quantile whose past promises at that store were kept at least $\alpha$ of the time, capped at 0.99.

**Forecast quality.** Confidence is scored by Brier skill against simply trusting the plan:

$$
\mathrm{BSS}=1-\frac{\mathrm{BS}_{\text{model}}}{\mathrm{BS}_{\text{plan}}},
\qquad
\mathrm{BS}=\frac{1}{n}\sum_{i=1}^{n}\left(\hat{\pi}_i-y_i\right)^2
$$

---

## 5. Data and Verification Summary

```text
DMS export (CSV · TSV · Excel · JSON)        supplier chat message
        |                                             |
        v                                             v
decode, find header, score columns          AI draft, then a person confirms
by name AND by value profile                (orders inside a message are refused)
        |                                             |
        v                                             |
row outcomes: loaded / set aside with a reason        |
              / skipped / duplicate                   |
        |                                             |
        +--------------------> Promise Kernel <-------+
                                     |
                                     v
                  PostgreSQL (row-level security), VINs stored only as keyed tokens
```

- **Synthetic data, as the organisers advised.** 24 disrupted days across three shop sizes, on holdout days that no parameter was tuned on.
- **Real public dealer history.** 60 days of a public VW dealer's service history (real arrivals and work content, modelled clock times). Raw files are kept outside the repository, and `scripts/fetch_public_data.sh` downloads them. PRAVEX reads only date, model and invoice amount, never the personal data the files contain.
- **Messy dealer exports.** The importer was scored on 360 generated export files and 25 hand-written ones. On the two sets written after it was frozen and scored once, it handled **100%** of 4,522 generated rows and **100%** of 15 hand-written rows correctly. `docs/EVIDENCE.md` lists every set's first-run history.
- **Validation.** 286 automated tests on SQLite and 283 on PostgreSQL as the restricted role, none failed; 91% coverage. They include kernel invariants K1–K7, an independent schedule oracle, mutation and metamorphic tests, Hypothesis property tests, a route-by-role security matrix, prompt-injection attacks, resilience tests and browser tests of the hub and Cabin.

---

## 6. Results

All figures come from result files generated by the scripts in `benchmarks/`; none is typed by hand. `docs/TEST_REPORT.md` has every gated check (63 of 64 pass).

**Synthetic dealership days (holdout, 95% confidence intervals)**

| Measure | Result |
|---|---|
| Broken promises prevented, against today's advisor rule | **45.9%** (38.3–52.0%); 9.5 to 5.2 a day |
| Days on which PRAVEX broke more promises than the advisor rule | **0 of 24** |
| Against the best of four rules / the published ATC rule | 35.4% / 47.7% of their broken promises prevented |
| Modelled cost against the best rule | 20.5% lower (saving $453–795 a day) |
| Worst-served customer's lateness, median day | 69.5 min (advisor) to 10 min |
| Plans passing the verifier and the independent oracle | 100% |
| Planner time, p95 | 4.4 s |

On the development days used for tuning, the same benchmark gives 44.3% (39.5–49.2%), so the result does not depend on the tuning days.

**Real VW dealer history (60 days)**

| Measure | Result |
|---|---|
| Broken promises prevented, against the advisor rule | 19.6% (15.3–24.5%), never worse on any day |
| Promise Quote at 90%, promises kept | 96.7% against 82.1% for the advisor's habit, same median time |
| Calibrated 90% promise, kept on held-out days | **91.9%** (91.1–92.6%), a median 15 minutes earlier |
| Promise Network, vehicles served the same day (20 groups of 4 stores) | 74.7% to 77.0%; moved vehicles kept 98.6% of promises |

**Scheduling accuracy, confidence and scale**

| Measure | Result |
|---|---|
| JSPLIB (64 instances with proven optima), every promise kept with a 5% buffer | 95.3% in 4.4 s |
| JSPLIB, exact optimum within 30 s | 76.6%, short of the 90% stretch target (the one failed check, explained in `docs/TEST_REPORT.md`) |
| Promise Confidence against a different "reality" model | Brier skill 0.76; 95% of real breaks flagged in advance; Protect cuts broken promises by a further 13% |
| Scale: busy day for 3,000 rooftops (610,561 jobs) in PostgreSQL | Flat read latency; screen reads 25 ms p95 while recoveries run |
| Planner throughput | About 790 recoveries per core-hour; a 3,000-rooftop peak hour needs about 3.4 cores |

---

## 7. Architecture

```mermaid
flowchart LR
    DMS["DMS export<br/>CSV · Excel · JSON"] --> IMP["Repair-order<br/>importer"]
    SUP["Supplier chat<br/>messages"] --> AI["AI intake<br/>draft only"]
    IMP --> K
    AI -->|person confirms| K
    K["Promise Kernel<br/>the only writer"] --> DB[("PostgreSQL<br/>row-level security")]
    DB --> PL["Hybrid planner<br/>rules · LNS · CP-SAT"]
    PL --> V["Verifier<br/>checks C1–C7"]
    V --> M["Manager<br/>approves"]
    M -->|re-verify on live state| K
    K --> AUD["Hash-chained<br/>audit log"]
    AUD --> LED["Verified Promise<br/>Ledger"]
    K --> OUT["Outbox to DMS<br/>shadow in demo"]
    DB --> CONF["Promise Confidence<br/>Quote · Network"]
    DB --> UI["Operations Hub<br/>and Cabin"]
```

- **One writer.** Only the Promise Kernel changes workshop state. A plan built on data that has since changed is refused (`STALE_READ_SET`).
- **One cost function.** Every planner, baseline and ledger entry is priced by the same function, and a test checks that the CP-SAT objective agrees with it.
- **Hybrid planner.** List rules (EDD, slack, ATC, FIFO) give a plan in milliseconds and a warm start; local search repairs late jobs; CP-SAT solves small days jointly with supplier choice; large-neighbourhood search handles big shops.
- **Planner workers.** Recoveries can run in crash-only worker processes behind a database job queue, so screens stay fast under load.

Details: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

---

## 8. Business Model

PRAVEX is sold inside the DMS as a per-rooftop add-on, priced on outcomes the dealer can verify in the ledger: $249 a month plus a fee per promise protected and per bay-hour recovered, capped at $2,000 a month (₹6,000 and ₹40,000 in the India price book).

| Typical North American rooftop | Dealer net a year | Return on fees |
|---|---:|---:|
| Conservative case | **$512k** | 20.0× |
| Loss case (gains halved, no hours counted) | $148k | 8.9× |

In a 10,000-draw Monte Carlo over every assumption, both the dealer and PRAVEX come out ahead in every draw. See [docs/BUSINESS_MODEL.md](docs/BUSINESS_MODEL.md) for the price books, both regions and which assumptions matter most.

---

## 9. Quick Start

**Requirements:** Python 3.12+ and Node 20+ on the PATH. Docker is optional.

- **Windows:** double-click `start_windows.bat`. It installs what is missing, builds the hub once, picks a free port and opens the browser. Run `start_windows.bat -Test` for the test suite.
- **macOS or Linux:**
  ```bash
  make install                 # Python package with test extras, frontend dependencies
  make hub-build && make hub   # API and hub on http://127.0.0.1:8000 with SQLite and the demo day
  ```
- **Full stack with Docker** (PostgreSQL, migrations as the owner, API and planner workers as the restricted role, nginx):
  ```bash
  make up                                  # http://localhost:8080
  docker compose up -d --scale planner=2   # more planner workers
  ```
- **Run every release gate** (lint, types, import rules, tests, coverage ≥ 85%):
  ```bash
  make verify
  make test-pg                   # the full suite on PostgreSQL as the restricted role
  PRAVEX_E2E=1 pytest tests/e2e  # browser tests of the hub and the Cabin (needs Chrome)
  ```
- **Regenerate every number in the docs:**
  ```bash
  make bench bench-dev pilot confidence-eval intake-eval import-eval
  bash scripts/fetch_public_data.sh        # VW history and JSPLIB, kept outside the repository
  PYTHONPATH=backend:. python benchmarks/public_benchmarks.py --part vw
  PYTHONPATH=backend:. python benchmarks/quote_calibration_eval.py
  PYTHONPATH=backend:. python benchmarks/business_eval.py
  make evidence                            # rebuild EVIDENCE.md, SCORECARD.md, TEST_REPORT.md
  ```

Open `/` for the manager hub and `/cabin.html` for the customer view. **Reset demo** reloads the same starting day at any time. A three-minute demo script is in [docs/DEMO.md](docs/DEMO.md).

**Configuration:** copy `.env.example`. Production needs `PRAVEX_ENV=production`, a real database URL, a managed `PRAVEX_HMAC_KEY`, `PRAVEX_JWT_ALGORITHM=RS256` and `PRAVEX_JWT_JWKS_URL`. The service refuses to start with development secrets or demo routes outside development.

---

## 10. Repository Structure

```text
├── README.md
├── LICENSE
├── Makefile
├── pyproject.toml
├── docker-compose.yml
├── start_windows.bat
├── .env.example
├── backend/
│   └── pravex/
│       ├── domain/        # models, events, proposals, errors
│       ├── kernel/        # Promise Kernel: policy, commit, hash-chained audit
│       ├── planning/      # hybrid planner, CP-SAT, baselines, cost function
│       ├── verify/        # constraint checks C1–C7
│       ├── services/      # recovery, confidence, quote, network, ledger, cabin
│       ├── agents/        # supplier-message intake, agent SDK
│       ├── adapters/      # repair-order importer, public data, simulated DMS
│       ├── state/         # database access and Alembic migrations (row-level security)
│       ├── api/           # FastAPI routes, auth, schemas
│       ├── worker/        # planner workers
│       └── outbox/        # DMS outbox
├── frontend/              # Operations Hub and Cabin (React, TypeScript, three.js)
├── tests/                 # unit, property, integration, concurrency, adversarial,
│                          # production (oracle, scenarios, security matrix, resilience), e2e
├── benchmarks/            # benchmarks, evaluations and report builders
├── docs/                  # architecture, API, security, business model, evidence, screenshots
├── scripts/               # start scripts, verification, data download, demo helpers
├── tools/asset/           # 3D vehicle asset pipeline
└── deploy/                # PostgreSQL initialisation for Docker
```

---

## 11. Limitations, Roadmap and References

- **Limitations:** the main benchmark days are synthetic, and the VW evaluation uses real arrivals and work content with modelled clock times. The value of a kept promise and of a recovered bay-hour are planning assumptions. Nothing has run at a live dealership or against Tekion's systems, and DMS write-back is tested against a shadow sink only. Load figures come from a 2-core machine. The importer was tested on generated and hand-written exports, not real dealer files. The 3D vehicle is a representative model under a non-commercial licence.
- **Roadmap:** a shadow-mode pilot at one dealer, reading open repair orders and comparing promises kept; live DMS write-back; quote calibration on that dealer's own history.
- **References:** Google OR-Tools CP-SAT; JSPLIB job-shop benchmark instances; Vepsalainen and Morton, "Priority rules for job shops with weighted tardiness costs", *Management Science*, 1987 (ATC rule); Vovk, Gammerman and Shafer, *Algorithmic Learning in a Random World*, 2005, and Lei et al., *JASA*, 2018 (split-conformal calibration); NADA Data (market figures).
- **Further docs:** [Architecture](docs/ARCHITECTURE.md) · [API](docs/API.md) · [Security](docs/SECURITY.md) · [Business model](docs/BUSINESS_MODEL.md) · [Test report](docs/TEST_REPORT.md) · [Evidence](docs/EVIDENCE.md) · [Scorecard](docs/SCORECARD.md) · [Demo](docs/DEMO.md) · [Third-party credits](docs/THIRD_PARTY.md)

---

## Credits and Licence

PRAVEX's code is released under the MIT licence. The 3D vehicle is "Toyota Supra MK4 A80" by temich (CC BY-NC 4.0, modified). Fonts are Atkinson Hyperlegible (Braille Institute) and Barlow (Jeremy Tribby), under the SIL Open Font License. Public datasets, published methods and libraries are credited in [docs/THIRD_PARTY.md](docs/THIRD_PARTY.md).
