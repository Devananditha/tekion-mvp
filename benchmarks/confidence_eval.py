"""Does Promise Confidence tell the truth, and does protecting promises prevent real breaks?

For every synthetic day: plan the recovery with PRAVEX, predict P(on time) for each promise, then
replay the plan on K "reality" days drawn from a DIFFERENT uncertainty model than the one PRAVEX
assumes (the prediction is therefore tested under model mis-specification):

  * job durations: gamma, mean 1.05 x book time, CV 0.22, plus a 6% chance of a 1.5x overrun;
  * part arrivals: the supplier's P50 plus an exponential tail, plus a 5% chance of a 2-hour no-show.

Metrics
  * Brier score of the predicted probabilities vs the outcomes, and its skill against the
    deterministic plan ("on time on paper" = probability 1, late = 0);
  * early-warning recall: of the promises that are on time on paper but broke in reality, the share
    PRAVEX had flagged AT_RISK (P < 0.8) before the day started; and its precision;
  * protection: run ``robust_protect`` on the same plan and replay both plans on the SAME reality days
    (common random numbers); report the reduction in promises actually broken.

Usage: PYTHONPATH=backend python benchmarks/confidence_eval.py --seeds 6 --out docs/confidence_results.json
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import zlib
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from pravex.planning.economics import EconomicWeights  # noqa: E402
from pravex.planning.hybrid import plan_hybrid  # noqa: E402
from pravex.services.confidence import ConfidenceModel, calibrate, promise_confidence, robust_protect, simulate_plan  # noqa: E402
from pravex.sim.generator import generate_scenario  # noqa: E402

W = EconomicWeights()
K = 300  # reality days per scenario


def reality_samplers(seed: int):
    def dur(key: str, book: float, _p90: float, n: int) -> np.ndarray:
        rng = np.random.default_rng([seed, zlib.crc32(key.encode()), 1])
        mean, cv = 1.05 * book, 0.22
        shape = 1.0 / cv**2
        d = rng.gamma(shape, mean / shape, n)
        return np.where(rng.random(n) < 0.06, d * 1.5, d)

    def arr(key: str, p50: float, p90: float, n: int) -> np.ndarray:
        rng = np.random.default_rng([seed, zlib.crc32(key.encode()), 2])
        tail = max(1.0, (p90 - p50) / 2.3)
        w = p50 + rng.exponential(tail, n) - 0.3 * tail
        return np.maximum(1.0, np.where(rng.random(n) < 0.05, w + 120.0, w))

    return dur, arr


def outcomes(snap, ops, seed: int) -> dict[str, np.ndarray]:
    dur, arr = reality_samplers(seed)
    sim = simulate_plan(snap, ops, ConfidenceModel(samples=K), duration_sampler=dur, arrival_sampler=arr)
    out = {}
    for ro in snap.repair_orders:
        if ro.ro_id in sim["carried"]:
            out[ro.ro_id] = np.zeros(K, dtype=bool)
        elif ro.ro_id in sim["finish"]:
            out[ro.ro_id] = sim["finish"][ro.ro_id] <= ro.promise_min
    return out


def history_model() -> ConfidenceModel:
    """Calibrate on 400 past jobs and 120 past deliveries drawn from the reality model with seeds that
    are never used for test days (the onboarding step a pilot does from DMS history)."""
    dur, arr = reality_samplers(99_001)
    books = np.array([30, 45, 60, 90, 120, 180] * 70)[:400].astype(float)
    ratios = [float(dur(f"hist-op-{i}", b, b * 1.25, 1)[0] / b) for i, b in enumerate(books)]
    deliveries = []
    for i in range(120):
        q50, q90 = 60.0 + 5 * (i % 7), 120.0 + 5 * (i % 7)
        deliveries.append((q50, q90, float(arr(f"hist-part-{i}", q50, q90, 1)[0])))
    return calibrate(ratios, deliveries)


def run(seeds: int, archetypes: list[str], start: int = 2000, model: ConfidenceModel | None = None) -> dict:
    m = model or ConfidenceModel()
    rows = []
    for arch in archetypes:
        for seed in range(start, start + seeds):
            snap = generate_scenario(seed, arch).snapshot
            plan = plan_hybrid(snap, weights=W).best
            planned = snap.model_copy(update={"operations": tuple(plan.ops)})
            conf = promise_confidence(planned, model=m)
            kept = outcomes(planned, plan.ops, seed)
            brier = brier_det = 0.0
            n = 0
            flagged_breaks = breaks_on_paper_ok = flags = flags_that_broke = 0
            for r in conf["promises"]:
                o = kept.get(r["ro_id"])
                if o is None or r["planned_finish_min"] is None:
                    continue
                rate = float(o.mean())
                brier += float(np.mean((r["p_on_time"] - o.astype(float)) ** 2))
                brier_det += float(np.mean((float(r["planned_on_time"]) - o.astype(float)) ** 2))
                n += 1
                if r["planned_on_time"]:
                    broke = 1.0 - rate  # expected breaks of a promise that is fine on paper
                    breaks_on_paper_ok += broke
                    if r["band"] == "AT_RISK":
                        flagged_breaks += broke
                        flags += 1
                        flags_that_broke += broke
            prot = robust_protect(planned, W, budget_s=6.0, model=m)
            broken_before = sum(float((~v).mean()) for v in kept.values())
            if prot is not None:
                kept2 = outcomes(planned, prot.ops, seed)
                broken_after = sum(float((~v).mean()) for v in kept2.values())
            else:
                broken_after = broken_before
            rows.append(
                {
                    "archetype": arch,
                    "seed": seed,
                    "promises_scored": n,
                    "brier": brier / max(1, n),
                    "brier_deterministic": brier_det / max(1, n),
                    "paper_ok_breaks": breaks_on_paper_ok,
                    "flagged_breaks": flagged_breaks,
                    "flags": flags,
                    "flags_that_broke": flags_that_broke,
                    "real_broken_before_protect": broken_before,
                    "real_broken_after_protect": broken_after,
                    "protected": prot is not None,
                }
            )
            r = rows[-1]
            print(
                f"{arch:11s} {seed} brier {r['brier']:.3f} vs det {r['brier_deterministic']:.3f} | early-warning "
                f"{r['flagged_breaks']:.2f}/{r['paper_ok_breaks']:.2f} | broken {broken_before:.2f} -> {broken_after:.2f}",
                flush=True,
            )
    b = statistics.fmean(x["brier"] for x in rows)
    bd = statistics.fmean(x["brier_deterministic"] for x in rows)
    rec_den = sum(x["paper_ok_breaks"] for x in rows)
    prec_den = sum(x["flags"] for x in rows)
    before = sum(x["real_broken_before_protect"] for x in rows)
    after = sum(x["real_broken_after_protect"] for x in rows)
    return {
        "n_days": len(rows),
        "reality_days_per_scenario": K,
        "brier": round(b, 4),
        "brier_deterministic_plan": round(bd, 4),
        "brier_skill_pct": round(100 * (1 - b / bd), 1) if bd > 0 else None,
        "early_warning_recall_pct": round(100 * sum(x["flagged_breaks"] for x in rows) / rec_den, 1) if rec_den else None,
        "early_warning_precision_pct": round(100 * sum(x["flags_that_broke"] for x in rows) / prec_den, 1) if prec_den else None,
        "real_broken_promises_per_day_before": round(before / len(rows), 2),
        "real_broken_promises_per_day_after_protect": round(after / len(rows), 2),
        "protect_reduction_pct": round(100 * (1 - after / before), 1) if before else None,
        "days_protect_found_a_safer_plan_pct": round(100 * sum(x["protected"] for x in rows) / len(rows), 1),
        "rows": rows,
        "model": {k: getattr(m, k) for k in ("duration_median_ratio", "duration_p90_ratio", "part_spread_scale", "watch_threshold")},
        "label": "Synthetic. Reality model deliberately differs from the model PRAVEX assumes (gamma durations with overrun shocks, exponential part tails with no-shows).",
    }


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=6)
    ap.add_argument("--archetypes", default="small,metro,high_volume")
    ap.add_argument("--out", type=Path, default=Path("docs/confidence_results.json"))
    ap.add_argument("--mode", choices=["default", "calibrated", "both"], default="both")
    a = ap.parse_args()
    res = {}
    if a.mode in ("default", "both"):
        res["default_model"] = run(a.seeds, a.archetypes.split(","))
    if a.mode in ("calibrated", "both"):
        res["calibrated_on_history"] = run(a.seeds, a.archetypes.split(","), model=history_model())
    a.out.write_text(json.dumps(res, indent=2))
    print(json.dumps({k: {kk: vv for kk, vv in v.items() if kk != "rows"} for k, v in res.items()}, indent=2))
