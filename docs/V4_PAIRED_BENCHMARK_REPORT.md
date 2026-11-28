# PRAVEX — V4 Paired Benchmark Through Canonical Planner Port

> **SYNTHETIC DATA — DEMONSTRATION ONLY** — Runs both `baseline` and `v4_ensemble` through `RecoveryApplicationService` and the independent `C1–C7` verifier on identical immutable snapshots.

- **Config SHA-256:** `98bbbd68d8ebb45262041e72c6f55b335dba1f9a654434bb65c3f67f710ebbc7`
- **Scenarios per Family:** `5` (`15` total paired scenarios)
- **Wall Runtime:** `14.71 s`

| Planner Strategy | Verified Feasible / Denom | Feasible Rate | Promise Adherence | Fallbacks | Mean Runtime (ms) |
|---|---:|---:|---:|---:|---:|
| `baseline` | `14/15` | 93.33% | 100.0% | 1 (6.67%) | 895.45 |
| `v4_ensemble` | `14/15` | 93.33% | 100.0% | 1 (6.67%) | 47.38 |
