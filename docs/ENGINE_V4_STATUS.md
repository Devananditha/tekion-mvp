# PRAVEX Engine v4 - status (PARTIAL, SYNTHETIC)

Built: ensemble planner (A promise-first greedy, B ejection repair, C CP-SAT per-day selection, V verifier), recovery module
(3 disruption families), planner-scale Promise Kernel + fault injection + mutation check, Quoter v2, /api/v2 endpoints, "Engine v2" UI tab.

NOT finished: full benchmarks (resumable: `cd backend && python -m app.planner.bench_runner --budget 230`, repeat, then `--finalize`),
unit tests for the new modules, BENCHMARK_V4.md. Any bench_v4_*.json present in data/ is built from the checkpoints completed so far
(see `_ckpt/`), NOT the full study. Do not quote them as 30-seed results unless the cell's `seeds` list has 30 entries.

Evidence: all numbers synthetic, assumed distributions, not dealer data.
