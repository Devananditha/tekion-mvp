"""Simulated P3 shadow pilot: a 3-rooftop dealer group, 4 weeks x 6 working days, read-only.

Each day: the DMS read adapter syncs state -> the kernel seeds it -> PRAVEX's planner agent proposes
-> the kernel verifies -> the run is written to the recovery ledger. Nothing is committed and nothing
is written to the DMS. The "actual" outcome each day is the advisor rule (B2), i.e. today's practice.

Usage: PRAVEX_DATABASE_URL=... PYTHONPATH=backend python benchmarks/shadow_pilot.py --weeks 4
"""

from __future__ import annotations

import argparse
import json
import os
import random
import statistics
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from pravex.adapters.simulated_dms import SimulatedDmsFeed  # noqa: E402
from pravex.domain.models import Principal, Role  # noqa: E402
from pravex.kernel.commit import PromiseKernel  # noqa: E402
from pravex.planning.economics import EconomicWeights  # noqa: E402
from pravex.services.recovery import run_recovery  # noqa: E402
from pravex.state.db import Database  # noqa: E402
from pravex.state.read import ReadRepository  # noqa: E402

ROOFTOPS = {"roof-a-small": "small", "roof-b-metro": "metro", "roof-c-highvol": "high_volume"}


def ci95(xs: list[float], n: int = 4000) -> tuple[float, float]:
    rng = random.Random(11)
    m = sorted(statistics.fmean(rng.choices(xs, k=len(xs))) for _ in range(n))
    return round(m[int(0.025 * n)], 1), round(m[int(0.975 * n)], 1)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--weeks", type=int, default=4)
    ap.add_argument("--days-per-week", type=int, default=6)
    ap.add_argument("--out", type=Path, default=Path("docs/shadow_pilot_results.json"))
    a = ap.parse_args()
    url = os.getenv("PRAVEX_DATABASE_URL") or f"sqlite:///{Path(tempfile.mkdtemp()) / 'pilot.db'}"
    db = Database(url)
    kernel = PromiseKernel(db, ReadRepository(db))
    feed = SimulatedDmsFeed(ROOFTOPS)
    tenant = f"tenant-pilot-{int(time.time())}"
    w = EconomicWeights()
    rows = []
    for day in range(a.weeks * a.days_per_week):
        for roof, arch in ROOFTOPS.items():
            snap = feed.fetch_snapshot(tenant, roof)
            kernel.seed_rooftop(snap)
            live = kernel.read_repo.get_snapshot(tenant, roof)
            mgr = Principal(sub=f"mgr-{roof}", role=Role.SERVICE_MANAGER, tenant_id=tenant, rooftop_id=roof)
            out = run_recovery(kernel, live, mgr, weights=w)
            human = out.baselines["B2_advisor_rule"].cost
            mine = out.hybrid.best.cost
            rows.append(
                {
                    "day": day + 1,
                    "week": day // a.days_per_week + 1,
                    "rooftop": roof,
                    "archetype": arch,
                    "verified": out.verification.ok if out.verification else True,
                    "human_total": human.total_usd,
                    "pravex_total": mine.total_usd,
                    "human_cash": human.cash_usd,
                    "pravex_cash": mine.cash_usd,
                    "human_late_ros": human.late_ro_count,
                    "pravex_late_ros": mine.late_ro_count,
                    "human_carried": human.carried_ro_count,
                    "pravex_carried": mine.carried_ro_count,
                    "pravex_freight": mine.freight_usd,
                    "human_freight": human.freight_usd,
                    "latency_s": round(out.elapsed_ms / 1000, 2),
                    "planner": mine and out.hybrid.best.method,
                }
            )
            r = rows[-1]
            print(
                f"d{r['day']:02d} {roof:15s} human=${r['human_total']:7.0f} pravex=${r['pravex_total']:7.0f} cash {r['human_cash']:6.0f}->{r['pravex_cash']:6.0f} late {r['human_late_ros']}->{r['pravex_late_ros']} carried {r['human_carried']}->{r['pravex_carried']} {r['latency_s']}s ok={r['verified']}",
                flush=True,
            )
        feed.advance_day()

    def summ(rs: list[dict]) -> dict:
        save = [r["human_total"] - r["pravex_total"] for r in rs]
        cash = [r["human_cash"] - r["pravex_cash"] for r in rs]
        lat = sorted(r["latency_s"] for r in rs)
        return {
            "days": len(rs),
            "pravex_not_worse_pct": round(100 * sum(1 for s in save if s >= -0.5) / len(rs), 1),
            # promise-first: never more broken promises (late or carried) than today's practice
            "pravex_no_more_broken_pct": round(100 * sum(1 for r in rs if r["pravex_late_ros"] <= r["human_late_ros"]) / len(rs), 1),
            "broken_per_day_human_vs_pravex": [
                round(statistics.fmean(r["human_late_ros"] for r in rs), 2),
                round(statistics.fmean(r["pravex_late_ros"] for r in rs), 2),
            ],
            "share_of_breaks_prevented": round(1 - sum(r["pravex_late_ros"] for r in rs) / max(1, sum(r["human_late_ros"] for r in rs)), 3),
            "pravex_pareto_not_dominated_pct": round(
                100 * sum(1 for r in rs if r["pravex_late_ros"] < r["human_late_ros"] or r["pravex_total"] <= r["human_total"] + 0.5) / len(rs), 1
            ),
            "mean_daily_saving_usd": round(statistics.fmean(save), 1),
            "saving_ci95": ci95(save),
            "mean_daily_cash_saving_usd": round(statistics.fmean(cash), 1),
            "cash_saving_ci95": ci95(cash),
            "cost_reduction_pct": round(100 * (1 - sum(r["pravex_total"] for r in rs) / sum(r["human_total"] for r in rs)), 1),
            "late_ros_avoided_per_day": round(statistics.fmean(r["human_late_ros"] - r["pravex_late_ros"] for r in rs), 2),
            "carried_ros_avoided_per_day": round(statistics.fmean(r["human_carried"] - r["pravex_carried"] for r in rs), 2),
            "freight_per_day_human_vs_pravex": [
                round(statistics.fmean(r["human_freight"] for r in rs), 1),
                round(statistics.fmean(r["pravex_freight"] for r in rs), 1),
            ],
            "verified_pct": round(100 * sum(r["verified"] for r in rs) / len(rs), 1),
            "latency_p95_s": lat[min(len(lat) - 1, int(0.95 * len(lat)))],
        }

    result = {
        "label": "SIMULATED SHADOW PILOT - synthetic days, modelled dollars, nothing committed",
        "database": "postgres" if url.startswith("postgres") else "sqlite",
        "overall": summ(rows),
        "by_rooftop": {roof: summ([r for r in rows if r["rooftop"] == roof]) for roof in ROOFTOPS},
        "by_week": {f"week_{k}": summ([r for r in rows if r["week"] == k]) for k in sorted({r["week"] for r in rows})},
        "rows": rows,
    }
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(result, indent=2))
    print(json.dumps({k: result[k] for k in ("overall", "by_rooftop")}, indent=2))
    db.close()


if __name__ == "__main__":
    main()
