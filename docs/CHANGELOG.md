# Changelog

## 1.0.0 (2026-12-05)

First complete release, submitted to Tek-Qubit 2026 (Theme 1, AI and Automation).

- **Promise Kernel:** the single writer, with policy, optimistic concurrency, re-verification on live state, a hash-chained audit log and a transactional outbox.
- **Hybrid planner:** list rules, local search, CP-SAT and large-neighbourhood search, ranked promise-first with a fairness term for the worst-served customer.
- **Verification:** constraint checks C1–C7, plus an independent oracle in the test suite.
- **Promise Confidence and Protect:** chance each promise is kept, early protection of weak promises.
- **Promise Quote:** promises priced by probability at write-up, calibrated per store on its own history.
- **Promise Network:** same-day capacity at the nearest sister stores, read-only, opt-in, data-minimal.
- **Supplier-message intake:** a guarded AI reads supplier chat into a draft ETA, which a person confirms.
- **Repair-order import:** a dealer's open-RO export in any common layout (CSV, TSV, Excel, JSON), checked row by row before it loads; bad rows are set aside with a reason.
- **Verified Promise Ledger:** outcome billing with India and North America price books and a monthly fee ceiling.
- **Operations Hub and Cabin:** manager cockpit and customer view over the same workshop facts.
- **Operations:** planner workers behind a database job queue, RS256 sign-in through JWKS, row-level security per rooftop.
- **Evidence:** holdout benchmark with bootstrap confidence intervals and five baselines, real VW dealer days, JSPLIB, load and Tekion-scale tests, and a business model with sensitivity analysis.
