from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.planning.benchmark_v4_paired import run_v4_paired_benchmark  # noqa: E402


def render_md(report: dict) -> str:
    lines = [
        "# PRAVEX — V4 Paired Benchmark Through Canonical Planner Port",
        "",
        f"> **{report['evidence_label']}** — Runs both `baseline` and `v4_ensemble` through `RecoveryApplicationService` and the independent `C1–C7` verifier on identical immutable snapshots.",
        "",
        f"- **Config SHA-256:** `{report['config_hash']}`",
        f"- **Scenarios per Family:** `{report['seeds_per_family']}` (`{report['total_scenarios']}` total paired scenarios)",
        f"- **Wall Runtime:** `{report['runtime_sec']} s`",
        "",
        "| Planner Strategy | Verified Feasible / Denom | Feasible Rate | Promise Adherence | Fallbacks | Mean Runtime (ms) |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for strat, st in report["summary"].items():
        lines.append(
            f"| `{strat}` | `{st['verified_feasible_count']}/{st['denominator']}` | "
            f"{st['feasible_rate_pct']}% | {st['promise_adherence_pct']}% | "
            f"{st['fallback_count']} ({st['fallback_rate_pct']}%) | {st['mean_runtime_ms']} |"
        )
    lines.append("")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run V4 vs Baseline paired benchmark through RecoveryApplicationService.")
    parser.add_argument("--seeds", type=int, default=5, help="Seeds per disruption family")
    parser.add_argument("--timeout", type=float, default=2.0, help="Per-call time limit in seconds")
    args = parser.parse_args()

    out_jsonl = ROOT / "data" / "v4_paired_benchmark.jsonl"
    out_json = ROOT / "data" / "v4_paired_benchmark.json"
    out_md = ROOT / "docs" / "V4_PAIRED_BENCHMARK_REPORT.md"

    report = run_v4_paired_benchmark(
        seeds_per_family=args.seeds,
        time_limit_sec=args.timeout,
        jsonl_path=out_jsonl,
    )
    out_json.write_text(json.dumps(report, indent=2), encoding="utf-8")
    out_md.write_text(render_md(report), encoding="utf-8")
    print(f"V4 paired benchmark complete ({report['total_scenarios']} scenarios, {report['runtime_sec']}s) -> {out_jsonl}")


if __name__ == "__main__":
    main()
