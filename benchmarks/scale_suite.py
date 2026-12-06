"""Scale and performance: one rooftop from 30 to 2,000 jobs, quality vs time on a huge shop, and a 2-lakh-job fleet.

curve  : the product's recovery path (planner at its own budget, baselines, Promise Confidence before and after)
         on each size; every plan is checked by the independent oracle and the C1-C7 verifier.
budget : the 1,000-job shop planned with 4.4 s, 15 s and 30 s, to show how quality grows with compute.
fleet  : N rooftops x M jobs planned through the same path in a process pool; throughput, p95 latency,
         verification rate and promises vs the advisor rule. Rooftops are independent (one serial writer each),
         so the fleet scales out by adding workers.

Usage: PYTHONPATH=backend:. python benchmarks/scale_suite.py --part all --out docs/scale_results.json
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT))

from tests.production.oracle import check_plan  # noqa: E402

from pravex.agents.reference_agents import build_recovery_proposal  # noqa: E402
from pravex.planning.baselines import baseline_plans  # noqa: E402
from pravex.planning.economics import EconomicWeights  # noqa: E402
from pravex.planning.hybrid import plan_hybrid  # noqa: E402
from pravex.services.confidence import promise_confidence  # noqa: E402
from pravex.sim.generator import generate_scenario  # noqa: E402
from pravex.verify.constraints import IndependentVerifier  # noqa: E402

W = EconomicWeights()


def one(arch: str, seed: int, budget: float | None = None) -> dict:
    snap = generate_scenario(seed, arch).snapshot
    pending = sum(1 for o in snap.operations if o.state.value == "PENDING")
    t0 = time.perf_counter()
    res = plan_hybrid(snap, weights=W, budget_s=budget)
    t_plan = time.perf_counter() - t0
    b = baseline_plans(snap, W, include_best_rule=False, cache=res.rule_cache)
    c_after = promise_confidence(snap, res.best.ops)
    c_before = promise_confidence(snap, b["B2_advisor_rule"].ops)
    t_path = time.perf_counter() - t0
    ov = {p: o.eta_p90_min for p, o in res.best.sourcing.items() if o.offer_id}
    oracle_ok = check_plan(snap, res.best.ops, ov).ok
    prop = build_recovery_proposal(snap, res.best.ops, res.best.sourcing, proposer_id="scale", idempotency_key=f"s-{arch}-{seed}")
    t1 = time.perf_counter()
    verified = prop is None or IndependentVerifier().verify(prop, snap).ok
    t_verify = time.perf_counter() - t1
    adv = b["B2_advisor_rule"].cost.late_ro_count
    return {
        "archetype": arch,
        "seed": seed,
        "jobs": len(snap.operations),
        "pending_jobs": pending,
        "repair_orders": len(snap.repair_orders),
        "budget_s": budget,
        "plan_s": round(t_plan, 3),
        "path_s": round(t_path, 3),
        "verify_ms": round(t_verify * 1000, 1),
        "broken_advisor": adv,
        "broken_pravex": res.best.cost.late_ro_count,
        "expected_kept_advisor": c_before["summary"]["expected_kept"],
        "expected_kept_pravex": c_after["summary"]["expected_kept"],
        "oracle_ok": oracle_ok,
        "verified": verified,
        "status": res.cpsat_status,
    }


def _fleet_job(args: tuple[str, int]) -> dict:
    return one(*args)


def summarise_fleet(rows: list[dict], wall: float, workers: int) -> dict:
    lat = sorted(r["path_s"] for r in rows)
    jobs = sum(r["jobs"] for r in rows)
    adv = sum(r["broken_advisor"] for r in rows)
    mine = sum(r["broken_pravex"] for r in rows)
    return {
        "rooftops": len(rows),
        "jobs": jobs,
        "workers": workers,
        "cpu_cores": os.cpu_count(),
        "wall_s": round(wall, 1),
        "jobs_per_s": round(jobs / wall, 1),
        "rooftop_recoveries_per_hour": round(3600 * len(rows) / wall),
        "latency_p50_s": lat[len(lat) // 2],
        "latency_p95_s": lat[min(len(lat) - 1, int(0.95 * len(lat)))],
        "verified_pct": round(100 * sum(r["verified"] for r in rows) / len(rows), 2),
        "oracle_ok_pct": round(100 * sum(r["oracle_ok"] for r in rows) / len(rows), 2),
        "no_more_broken_than_advisor_pct": round(100 * sum(r["broken_pravex"] <= r["broken_advisor"] for r in rows) / len(rows), 2),
        "broken_advisor": adv,
        "broken_pravex": mine,
        "breaks_prevented_pct": round(100 * (1 - mine / adv), 1) if adv else None,
    }


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--part", choices=["curve", "budget", "fleet", "all"], default="all")
    ap.add_argument("--fleet-rooftops", type=int, default=400)
    ap.add_argument("--fleet-archetype", default="scale_500")
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--out", type=Path, default=ROOT / "docs" / "scale_results.json")
    a = ap.parse_args()
    out = json.loads(a.out.read_text()) if a.out.exists() else {}
    if a.part in ("curve", "all"):
        curve = []
        for arch, seeds in [("small", 3), ("metro", 3), ("high_volume", 3), ("scale_250", 2), ("scale_500", 2), ("scale_1000", 2), ("scale_2000", 1)]:
            for s in range(seeds):
                r = one(arch, 4000 + s)
                curve.append(r)
                print(json.dumps(r), flush=True)
        out["curve"] = curve
    if a.part in ("budget", "all"):
        rows = []
        for budget in (4.4, 15.0, 30.0):
            r = one("scale_1000", 4100, budget)
            rows.append(r)
            print(json.dumps(r), flush=True)
        out["budget_scale_1000"] = rows
    if a.part in ("fleet", "all"):
        tasks = [(a.fleet_archetype, 5000 + i) for i in range(a.fleet_rooftops)]
        t0 = time.perf_counter()
        rows = []
        with ProcessPoolExecutor(max_workers=a.workers) as pool:
            for i, r in enumerate(pool.map(_fleet_job, tasks, chunksize=1)):
                rows.append(r)
                if i % 25 == 0:
                    print(f"fleet {i + 1}/{len(tasks)} jobs so far {sum(x['jobs'] for x in rows)}", flush=True)
        out["fleet"] = summarise_fleet(rows, time.perf_counter() - t0, a.workers)
        out["fleet_rows"] = [{k: r[k] for k in ("seed", "jobs", "path_s", "broken_advisor", "broken_pravex", "verified", "oracle_ok")} for r in rows]
        print(json.dumps(out["fleet"]), flush=True)
    a.out.write_text(json.dumps(out, indent=2))
    if "curve" in out:
        for r in out["curve"]:
            print(
                f"{r['archetype']:12s} jobs {r['jobs']:5d} path {r['path_s']:5.2f}s broken {r['broken_advisor']}->{r['broken_pravex']} verified {r['verified']} oracle {r['oracle_ok']}"
            )
    _ = statistics
