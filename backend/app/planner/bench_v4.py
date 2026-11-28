"""Benchmark v4 - Module 1 (PLAN). Same synthetic workload generator as v3, paired seeds, every plan verified.
Policies: FIFO-v1, EDD-v1 (legacy semantics), EDD-PF (Engine A), A+B (promise-first + repair), PRAVEX-E (A+B+C)."""
from __future__ import annotations
import json, statistics as S, sys, time, platform
from .workload import make_workload
from .dispatch import schedule
from .verify import verify_schedule
from .metrics import evaluate, ceilings
from .repair import repair, set_bias
from .ensemble import plan_ensemble

CELLS_FULL = [("typical", 0.8, 30)]
CELLS_ENVELOPE = [("typical", 0.6, 6), ("typical", 0.95, 6), ("tight", 0.8, 6), ("lenient", 0.8, 6)]


def _stats(xs):
    xs = sorted(xs); n = len(xs)
    q = lambda p: xs[min(n - 1, int(p * (n - 1) + .5))]
    return {"mean": round(S.mean(xs), 2), "median": round(S.median(xs), 2), "p10": round(q(.1), 2), "p90": round(q(.9), 2), "min": round(xs[0], 2), "max": round(xs[-1], 2), "n": n}


def run_row(profile: str, rho: float, seed: int, *, orders: int = 1500, time_per_day: float = 3.0) -> dict:
    if True:
        jobs, techs, bays, meta = make_workload(seed, orders, rho, profile)
        cc = ceilings(jobs, techs, bays); row = {"seed": seed, "dataset_sha256": meta["dataset_sha256"], "ceiling_pct": round(100 * cc / len(jobs), 2)}
        def rec(name, plan, secs):
            m = evaluate(jobs, techs, bays, plan.asg, cc); v = verify_schedule(jobs, techs, bays, plan.asg)
            row[name] = {"on_time_all_pct": m["on_time_all_pct"], "weighted_on_time_pct": m["weighted_on_time_pct"], "weighted_late_min": m["weighted_late_min"],
                         "by_priority": m["on_time_by_priority_pct"], "verified": v["valid"], "violations": v["violation_count"], "seconds": round(secs, 2)}
        set_bias(0.3)
        t = time.perf_counter(); p = schedule(jobs, techs, bays, "FIFO", gap_fill=False, rollover=False); rec("FIFO-v1", p, time.perf_counter() - t)
        t = time.perf_counter(); p = schedule(jobs, techs, bays, "EDD", gap_fill=False, rollover=False); rec("EDD-v1", p, time.perf_counter() - t)
        t = time.perf_counter(); p = schedule(jobs, techs, bays, "EDD", promise_first=True); rec("EDD-PF", p, time.perf_counter() - t)
        repair(p, jobs); rec("PF+repair", p, time.perf_counter() - t)
        t = time.perf_counter(); r = plan_ensemble(jobs, techs, bays, time_per_day=time_per_day); rec("PRAVEX-E", r["plan"], time.perf_counter() - t)
        row["PRAVEX-E"]["engine_log"] = {"chosen": r["log"]["chosen"], "cpsat_days": len(r["log"].get("C_days", [])),
                                         "cpsat_optimal_days": sum(1 for x in r["log"].get("C_days", []) if x["status"] == "OPTIMAL")}
        return row


def run_cell(profile: str, rho: float, seeds: list[int], *, orders: int = 1500, time_per_day: float = 3.0, log=print) -> dict:
    per = []
    for seed in seeds:
        row = run_row(profile, rho, seed, orders=orders, time_per_day=time_per_day); per.append(row)
        log(f"{profile} rho={rho} seed={seed} " + " ".join(f"{k}={row[k]['on_time_all_pct']}" for k in ("FIFO-v1", "EDD-PF", "PRAVEX-E")) + f" ceil={row['ceiling_pct']}")
    return aggregate_cell(profile, rho, seeds, per, orders)


def aggregate_cell(profile, rho, seeds, per, orders=1500) -> dict:
    pol = ("FIFO-v1", "EDD-v1", "EDD-PF", "PF+repair", "PRAVEX-E")
    summ = {k: _stats([r[k]["on_time_all_pct"] for r in per]) for k in pol}
    summ["ceiling"] = _stats([r["ceiling_pct"] for r in per])
    gains = [r["PRAVEX-E"]["on_time_all_pct"] - r["FIFO-v1"]["on_time_all_pct"] for r in per]
    gains_pf = [r["PRAVEX-E"]["on_time_all_pct"] - r["EDD-PF"]["on_time_all_pct"] for r in per]
    n = len(per)
    se = lambda xs: (S.stdev(xs) / n ** .5) if n > 1 else 0.0
    return {"profile": profile, "rho": rho, "orders": orders, "seeds": seeds, "summary": summ,
            "paired_gain_vs_FIFO_v1": {"mean": round(S.mean(gains), 2), "ci95_half": round(1.96 * se(gains), 2), "wins": sum(g > 0 for g in gains), "n": n},
            "paired_gain_vs_EDD_PF": {"mean": round(S.mean(gains_pf), 2), "ci95_half": round(1.96 * se(gains_pf), 2), "wins": sum(g > 0 for g in gains_pf), "ties": sum(g == 0 for g in gains_pf), "n": n},
            "share_of_seeds_ge_90": round(100 * sum(r["PRAVEX-E"]["on_time_all_pct"] >= 90 for r in per) / n, 1),
            "critical_on_time_mean": {k: round(S.mean(r[k]["by_priority"]["CRITICAL"] for r in per), 2) for k in ("FIFO-v1", "EDD-PF", "PRAVEX-E")},
            "runtime_s_mean": {k: round(S.mean(r[k]["seconds"] for r in per), 2) for k in pol},
            "verified_runs": {k: f"{sum(r[k]['verified'] for r in per)}/{n}" for k in pol}, "per_seed": per}


def main(out="data/bench_v4_plan.json", envelope=True):
    t0 = time.time(); cells = []
    for prof, rho, n in CELLS_FULL + (CELLS_ENVELOPE if envelope else []):
        cells.append(run_cell(prof, rho, list(range(1, n + 1)), log=lambda s: print(s, flush=True)))
        json.dump({"module": "PLAN", "python": platform.python_version(), "wall_s": round(time.time() - t0), "evidence": "SYNTHETIC", "cells": cells}, open(out, "w"), indent=1)
    print("done", round(time.time() - t0), "s", flush=True)


if __name__ == "__main__":
    main(envelope="--no-envelope" not in sys.argv)
