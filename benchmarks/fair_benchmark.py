"""Fair, paired recovery benchmark: every baseline gets the SAME supplier offers and spill rules.

Baselines (what a dealership does today, from simplest to strongest):
  B0  EDD re-plan, always wait for the original part supply
  B1  EDD re-plan, always buy the fastest eligible offer for every delayed part
  B2  Advisor rule: expedite a part only if, without it, its RO would be >60 min late or carried over
  B3  Smart rules: best of {EDD, slack, ATC, FIFO} x every sourcing combination (PRAVEX stage 1 alone)
PRAVEX: hybrid portfolio (B3 + local search + joint CP-SAT / LNS), size-scaled budget (1.8 s up to 30 jobs, 4.4 s beyond).
REF:    same portfolio with a 30 s budget and another seed: the best plan we know for that day, used to
        measure how much of the reachable saving PRAVEX captures inside its interactive budget.

All costs come from pravex.planning.economics.economic_cost; every PRAVEX plan is checked by the
independent verifier. Usage: PYTHONPATH=backend python benchmarks/fair_benchmark.py --seeds 20
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from benchmarks.stats import ci_pct, ratio_of_sums  # noqa: E402

from pravex.agents.reference_agents import build_recovery_proposal  # noqa: E402
from pravex.planning.baselines import baseline_plans  # noqa: E402
from pravex.planning.economics import EconomicWeights, plan_rank  # noqa: E402
from pravex.planning.hybrid import plan_hybrid  # noqa: E402
from pravex.sim.generator import generate_scenario  # noqa: E402
from pravex.verify.constraints import IndependentVerifier  # noqa: E402

W = EconomicWeights()
TOL = 0.5  # dollars; a tie within 50 cents counts as "not worse"


def worst_lateness(snap, ops) -> int:
    """Fairness metric: minutes the worst-served customer finishes after their promise (0 = all on time),
    over ROs finished today. Carried-over ROs are counted separately (they are already broken promises)."""
    end: dict[str, int] = {}
    carried: set[str] = set()
    for o in ops:
        if o.state.value == "CANCELLED":
            continue
        if o.end_min is None:
            carried.add(o.ro_id)
        else:
            end[o.ro_id] = max(end.get(o.ro_id, 0), o.end_min)
    return max([0] + [end[r.ro_id] - r.promise_min for r in snap.repair_orders if r.ro_id in end and r.ro_id not in carried])


def baselines(snap):
    out = {}
    for k, v in baseline_plans(snap, W).items():
        out[k] = v.total_usd
        out[f"{k}_broken"] = v.cost.late_ro_count
        out[f"{k}_spill_min"] = v.cost.spilled_labour_min
        out[f"{k}_worst_late_min"] = worst_lateness(snap, v.ops)
    return out


def bootstrap_ci(xs, n=4000, seed=7):
    rng = random.Random(seed)
    means = sorted(statistics.fmean(rng.choices(xs, k=len(xs))) for _ in range(n))
    return means[int(0.025 * n)], means[int(0.975 * n)]


def run(seeds: int, archetypes: list[str], budget: float, ref_budget: float, start_seed: int = 1000):
    verifier = IndependentVerifier()
    rows = []
    for arch in archetypes:
        for seed in range(start_seed, start_seed + seeds):
            sc = generate_scenario(seed, arch)
            snap = sc.snapshot
            base = baselines(snap)
            t = time.perf_counter()
            res = plan_hybrid(snap, weights=W, budget_s=budget if budget > 0 else None)
            dt = time.perf_counter() - t
            prop = build_recovery_proposal(snap, res.best.ops, res.best.sourcing, proposer_id="bench", idempotency_key=f"b-{arch}-{seed}")
            ok = verifier.verify(prop, snap).ok if prop else True
            ref = plan_hybrid(snap, weights=W, budget_s=ref_budget, num_workers=2, seed=97) if ref_budget > 0 else res
            # best known plan under the same promise-first ranking the product uses
            known = min((ref.best, res.best), key=lambda c: plan_rank(c.cost, W))
            best_known = known.total_usd
            rows.append(
                {
                    "archetype": arch,
                    "seed": seed,
                    "disruptions": [d.kind for d in sc.disruptions],
                    "pending_ops": sum(1 for o in snap.operations if o.state.value == "PENDING"),
                    **base,
                    "PRAVEX": res.best.total_usd,
                    "PRAVEX_method": res.best.method,
                    "REF": best_known,
                    "REF_broken": known.cost.late_ro_count,
                    "PRAVEX_broken": res.best.cost.late_ro_count,
                    "PRAVEX_spill_min": res.best.cost.spilled_labour_min,
                    "PRAVEX_worst_late_min": worst_lateness(snap, res.best.ops),
                    "LB": max(res.lower_bound_usd or 0.0, ref.lower_bound_usd or 0.0),
                    "freight_pravex": res.best.freight_usd,
                    "cash_pravex": res.best.cost.cash_usd,
                    "carried_pravex": res.best.cost.carried_ro_count,
                    "late_pravex": res.best.cost.late_ro_count,
                    "time_s": round(dt, 3),
                    "verified": ok,
                }
            )
            r = rows[-1]
            print(
                f"{arch:11s} {seed} brk B2={r['B2_advisor_rule_broken']} P={r['PRAVEX_broken']} R={r['REF_broken']} | B0={r['B0_wait']:7.0f} B1={r['B1_always_expedite']:7.0f} B2={r['B2_advisor_rule']:7.0f} B3={r['B3_best_rule']:7.0f} PRAVEX={r['PRAVEX']:7.0f} REF={r['REF']:7.0f} LB={r['LB']:7.0f} {dt:.2f}s ok={ok}",
                flush=True,
            )
    return rows


def summarise(rows):
    out = {"n": len(rows)}
    p = [r["PRAVEX"] for r in rows]
    for b in ("B0_wait", "B1_always_expedite", "B2_advisor_rule", "B3_best_rule", "B4_ATC_literature"):
        diffs = [r[b] - r["PRAVEX"] for r in rows]
        lo, hi = bootstrap_ci(diffs)
        out[b] = {
            "mean_cost_usd": round(statistics.fmean(r[b] for r in rows), 1),
            "pravex_not_worse_pct": round(100 * sum(1 for r in rows if r["PRAVEX"] <= r[b] + TOL) / len(rows), 1),
            "pravex_strictly_better_pct": round(100 * sum(1 for r in rows if r["PRAVEX"] < r[b] - TOL) / len(rows), 1),
            "mean_saving_usd": round(statistics.fmean(diffs), 1),
            "saving_ci95": [round(lo, 1), round(hi, 1)],
            "cost_reduction_pct": round(100 * (1 - sum(p) / sum(r[b] for r in rows)), 1),
            "broken_promises_mean": round(statistics.fmean(r[f"{b}_broken"] for r in rows), 2),
            "pravex_no_more_broken_pct": round(100 * sum(1 for r in rows if r["PRAVEX_broken"] <= r[f"{b}_broken"]) / len(rows), 1),
            "pravex_fewer_broken_pct": round(100 * sum(1 for r in rows if r["PRAVEX_broken"] < r[f"{b}_broken"]) / len(rows), 1),
            "promises_saved_total": sum(r[f"{b}_broken"] - r["PRAVEX_broken"] for r in rows),
            "breaks_prevented_pct": round(100 * (1 - sum(r["PRAVEX_broken"] for r in rows) / max(1, sum(r[f"{b}_broken"] for r in rows))), 1),
            "breaks_prevented_ci95": [round(100 - x, 1) for x in reversed(ci_pct(rows, ratio_of_sums("PRAVEX_broken", f"{b}_broken")))],
            "worst_late_min_median": statistics.median(r[f"{b}_worst_late_min"] for r in rows),
        }
    events = sum(len(r["disruptions"]) for r in rows) or 1
    out["per_event_vs_advisor"] = {
        "promises_protected": round(sum(r["B2_advisor_rule_broken"] - r["PRAVEX_broken"] for r in rows) / events, 2),
        "bay_hours_recovered": round(sum(max(0, r["B2_advisor_rule_spill_min"] - r["PRAVEX_spill_min"]) for r in rows) / 60.0 / events, 2),
        "events": events,
    }
    b2_broken = sum(r["B2_advisor_rule_broken"] for r in rows)
    out["share_of_advisor_breaks_prevented"] = round(1 - sum(r["PRAVEX_broken"] for r in rows) / b2_broken, 3) if b2_broken else None
    out["pravex_broken_promises_mean"] = round(statistics.fmean(r["PRAVEX_broken"] for r in rows), 2)
    out["pravex_worst_late_min_median"] = statistics.median(r["PRAVEX_worst_late_min"] for r in rows)
    adv_ref = sum(r["B2_advisor_rule_broken"] - r["REF_broken"] for r in rows)
    out["promise_capture_vs_ref_pct"] = round(100 * sum(r["B2_advisor_rule_broken"] - r["PRAVEX_broken"] for r in rows) / adv_ref, 1) if adv_ref else 100.0
    out["promise_capture_vs_ref_ci95"] = ci_pct(
        rows,
        lambda rs: sum(r["B2_advisor_rule_broken"] - r["PRAVEX_broken"] for r in rs) / max(1, sum(r["B2_advisor_rule_broken"] - r["REF_broken"] for r in rs)),
    )
    out["matches_ref_on_promises_pct"] = round(100 * sum(1 for r in rows if r["PRAVEX_broken"] <= r["REF_broken"]) / len(rows), 1)
    cap = []
    for r in rows:
        if r["PRAVEX_broken"] > r["REF_broken"]:
            cap.append(0.0)  # the reference kept a promise PRAVEX broke: no credit that day
        elif r["PRAVEX_broken"] < r["REF_broken"]:
            cap.append(1.0)
        elif r["B0_wait"] - r["REF"] > 1.0:
            cap.append((r["B0_wait"] - r["PRAVEX"]) / (r["B0_wait"] - r["REF"]))
    out["savings_capture_vs_ref_pct"] = round(100 * statistics.fmean(min(1.0, max(0.0, c)) for c in cap), 1) if cap else None
    gaps = [(r["PRAVEX"] - r["LB"]) / r["PRAVEX"] for r in rows if r["PRAVEX"] > 1 and r["LB"] > 0 and r["PRAVEX_broken"] == r["REF_broken"]]
    out["proven_gap"] = {
        "n_with_bound": len(gaps),
        "median_pct": round(100 * statistics.median(gaps), 1) if gaps else None,
        "within_10pct_share": round(100 * sum(1 for g in gaps if g <= 0.10) / len(gaps), 1) if gaps else None,
    }
    times = sorted(r["time_s"] for r in rows)
    out["time_p50_s"] = times[len(times) // 2]
    out["time_p95_s"] = times[min(len(times) - 1, int(0.95 * len(times)))]
    out["verified_pct"] = round(100 * sum(1 for r in rows if r["verified"]) / len(rows), 1)
    out["freight_mean_usd"] = round(statistics.fmean(r["freight_pravex"] for r in rows), 1)
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=20)
    ap.add_argument("--archetypes", default="small,metro,high_volume")
    ap.add_argument("--budget", type=float, default=0.0, help="0 = size-scaled default (2/3.5/5 s)")
    ap.add_argument("--ref-budget", type=float, default=30.0)
    ap.add_argument("--out", type=Path, default=Path("docs/benchmark_results.json"))
    ap.add_argument("--start-seed", type=int, default=1000, help="2000+ = holdout days never used for tuning")
    a = ap.parse_args()
    rows = run(a.seeds, a.archetypes.split(","), a.budget, a.ref_budget, start_seed=a.start_seed)
    by_arch = {arch: summarise([r for r in rows if r["archetype"] == arch]) for arch in a.archetypes.split(",")}
    result = {
        "overall": summarise(rows),
        "by_archetype": by_arch,
        "rows": rows,
        "weights": W.__dict__,
        "start_seed": a.start_seed,
        "split": "holdout" if a.start_seed >= 2000 else "development",
    }
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(result, indent=2))
    print(json.dumps({"overall": result["overall"], "by_archetype": by_arch}, indent=2))
