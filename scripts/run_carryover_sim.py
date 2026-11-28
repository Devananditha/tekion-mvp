from __future__ import annotations

import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services.carryover import run_carryover_simulation  # noqa: E402


def render_carryover_markdown(report: dict) -> str:
    fifo = report["fifo"]
    prx = report["pravex_integrated"]
    lines = [
        "## 30-Day Sequential Carryover Simulation (`FIFO` vs `PRAVEX_INTEGRATED`)",
        "",
        f"> **{report['evidence_label']}** — `{report['days_simulated']}` consecutive working days (`{report['total_ros_processed']}` fresh ROs processed, base seed `{report['base_seed']}`).",
        "",
        "| Policy | Total Carryover ROs | Peak Daily Carryover WIP | Multi-Day Late Promises | Cumulative Blocked Bay Hours |",
        "|---|---:|---:|---:|---:|",
        f"| `FIFO` | {fifo['total_carryover_ros']} | {fifo['peak_daily_carryover_wip']} | {fifo['multi_day_late_promises']} | {fifo['cumulative_blocked_bay_hours']} h |",
        f"| `PRAVEX_INTEGRATED` | {prx['total_carryover_ros']} | {prx['peak_daily_carryover_wip']} | {prx['multi_day_late_promises']} | {prx['cumulative_blocked_bay_hours']} h |",
        "",
        f"- **Exact Rerun Command:** `{report['rerun_command']}`",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    report = run_carryover_simulation(days=30, base_seed=20260501, stage_time_limit_sec=1.5)
    out_json = ROOT / "data" / "carryover_results.json"
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(report, indent=2), encoding="utf-8")

    md_path = ROOT / "docs" / "BENCHMARK_REPORT.md"
    if md_path.exists():
        existing = md_path.read_text(encoding="utf-8")
        marker = "## 30-Day Sequential Carryover Simulation"
        if marker in existing:
            existing = existing.split(marker)[0].rstrip() + "\n\n"
        else:
            existing = existing.rstrip() + "\n\n"
        md_path.write_text(existing + render_carryover_markdown(report), encoding="utf-8")

    print(
        f"Carryover sim complete ({report['days_simulated']}d, {report['total_ros_processed']} ROs): "
        f"FIFO carryover={report['fifo']['total_carryover_ros']} vs "
        f"PRAVEX={report['pravex_integrated']['total_carryover_ros']} -> {out_json}"
    )


if __name__ == "__main__":
    main()
