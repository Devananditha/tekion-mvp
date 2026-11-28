"""Resumable benchmark runner for all three modules (1-CPU friendly).
  python -m app.planner.bench_runner --budget 270     # do as many pending tasks as fit, checkpointing each
  python -m app.planner.bench_runner --finalize       # aggregate checkpoints -> data/bench_v4_*.json
Every task is deterministic (seeded, CP-SAT on deterministic time), so chunked and one-shot runs give identical results."""
from __future__ import annotations
import json, os, platform, statistics as S, sys, time
from pathlib import Path
from . import bench_v4, recover, quote_v2, assure

DATA = Path(os.getenv("PRAVEX_DATA_DIR", Path(__file__).resolve().parents[3] / "data")); CK = DATA / "_ckpt"
REC_SEEDS = {"standard": 30, "severe": 12}
QUOTE_CAL = [101, 102, 103, 104]; QUOTE_TARGETS = (0.88, 0.90, 0.92, 0.94); QUOTE_SEEDS = 30


def tasks():
    for prof, rho, n in bench_v4.CELLS_FULL + bench_v4.CELLS_ENVELOPE:
        for s in range(1, n + 1): yield ("plan", f"{prof}_{rho}_{s}", dict(profile=prof, rho=rho, seed=s))
    yield ("assure", "all", {})
    for s in QUOTE_CAL: yield ("quote", f"cal_{s}", dict(seed=s, cal=True))
    for sev, n in REC_SEEDS.items():
        for s in range(1, n + 1):
            for fam in recover.FAMILIES: yield ("recover", f"{sev}_{fam}_{s}", dict(seed=s, family=fam, severity=sev))
    for s in range(1, QUOTE_SEEDS + 1): yield ("quote", f"run_{s}", dict(seed=s, cal=False))


def _path(mod, key): return CK / f"{mod}__{key}.json"


def execute(mod, key, a):
    if mod == "plan": return bench_v4.run_row(a["profile"], a["rho"], a["seed"])
    if mod == "assure":
        r = assure.run_fault_injection(trials_per_fault=40, valid_trials=200, contention_rounds=40); r["mutation_check"] = assure.mutation_check(); return r
    if mod == "recover": return recover.run_trial(a["seed"], a["family"], severity=a["severity"], time_per_day=2.0)
    if mod == "quote":
        if a["cal"]: return quote_v2.run_seed(a["seed"], 0.0, targets=QUOTE_TARGETS, baselines=False)
        tg = json.loads((CK / "quote_target.json").read_text())["target"]
        return quote_v2.run_seed(a["seed"], 0.0, targets=(tg,), baselines=True)


def run(budget: float):
    CK.mkdir(parents=True, exist_ok=True); t0 = time.time(); done = 0; pending = 0
    for mod, key, a in tasks():
        if _path(mod, key).exists(): continue
        if mod == "quote" and not a["cal"] and not (CK / "quote_target.json").exists():
            if not finalize_quote_calibration(): continue
        if time.time() - t0 > budget: pending += 1; continue
        r = execute(mod, key, a); _path(mod, key).write_text(json.dumps(r)); done += 1
        print("done", mod, key, round(time.time() - t0), "s", flush=True)
    left = sum(1 for m, k, _ in tasks() if not _path(m, k).exists())
    print(f"chunk finished: {done} tasks, {left} remaining", flush=True)
    return left


def finalize_quote_calibration():
    rows = [json.loads(_path("quote", f"cal_{s}").read_text()) for s in QUOTE_CAL if _path("quote", f"cal_{s}").exists()]
    if len(rows) < len(QUOTE_CAL): return False
    table = {}; chosen = None
    for tg in QUOTE_TARGETS:
        ad = S.mean(r["QUOTER-v2"][str(tg)]["quote_adherence_pct"] for r in rows); wi = S.mean(r["QUOTER-v2"][str(tg)]["quote_within_request_pct"] for r in rows)
        table[str(tg)] = {"adherence_pct": round(ad, 2), "within_request_pct": round(wi, 2)}
        if chosen is None and ad >= 92.0: chosen = tg           # smallest target with >=2 points of safety margin on HELD-OUT seeds
    chosen = chosen or QUOTE_TARGETS[-1]
    (CK / "quote_target.json").write_text(json.dumps({"target": chosen, "calibration_seeds": QUOTE_CAL, "table": table, "rule": "smallest target with mean held-out adherence >= 92%"}))
    return True


def finalize():
    meta = {"python": platform.python_version(), "evidence": "SYNTHETIC - assumptions, not dealer observations", "solver": "OR-Tools CP-SAT, deterministic-time limits, 1 worker"}
    cells = []
    for prof, rho, n in bench_v4.CELLS_FULL + bench_v4.CELLS_ENVELOPE:
        rows = [json.loads(_path("plan", f"{prof}_{rho}_{s}").read_text()) for s in range(1, n + 1) if _path("plan", f"{prof}_{rho}_{s}").exists()]
        if rows: cells.append(bench_v4.aggregate_cell(prof, rho, list(range(1, len(rows) + 1)), rows))
    (DATA / "bench_v4_plan.json").write_text(json.dumps({"module": "PLAN", **meta, "cells": cells}, indent=1))
    # recovery
    out = {}
    for sev, n in REC_SEEDS.items():
        for fam in recover.FAMILIES:
            rows = [json.loads(_path("recover", f"{sev}_{fam}_{s}").read_text()) for s in range(1, n + 1) if _path("recover", f"{sev}_{fam}_{s}").exists()]
            if not rows: continue
            pol = {}
            for p in ("PATCH", "FIFO", "PF", "PRAVEX-E"):
                base = sum(r["baseline_on_time"] for r in rows)
                on_after = sum(round(r["policies"][p]["on_time_window_pct"] * r["window_jobs"] / 100) for r in rows)
                thr = sum(r["policies"]["PATCH"]["threatened"] for r in rows)
                saved = sum(round((r["policies"][p]["saved_of_threatened_pct"] or 0) * r["policies"]["PATCH"]["threatened"] / 100) for r in rows)
                pol[p] = {"preservation_pct_pooled": round(100 * on_after / base, 2),
                          "retention_pct_mean": round(S.mean(r["policies"][p]["retention_pct"] for r in rows), 2),
                          "on_time_window_pct_mean": round(S.mean(r["policies"][p]["on_time_window_pct"] for r in rows), 2),
                          "threatened_pooled": thr, "saved_of_threatened_pct_pooled": round(100 * saved / thr, 1) if thr else None,
                          "weighted_late_min_mean": round(S.mean(r["policies"][p]["weighted_late_min"] for r in rows)),
                          "verified": f"{sum(r['policies'][p]['verified'] for r in rows)}/{len(rows)}"}
            g = [r["policies"]["PRAVEX-E"]["on_time_window_pct"] - r["policies"]["PATCH"]["on_time_window_pct"] for r in rows]
            gf = [r["policies"]["PRAVEX-E"]["on_time_window_pct"] - r["policies"]["FIFO"]["on_time_window_pct"] for r in rows]
            se = (S.stdev(g) / len(g) ** .5) if len(g) > 1 else 0
            out[f"{sev}|{fam}"] = {"severity": sev, "family": fam, "trials": len(rows), "policies": pol,
                                   "paired_gain_vs_PATCH_pts": {"mean": round(S.mean(g), 2), "ci95_half": round(1.96 * se, 2), "wins": sum(x > 0 for x in g), "ties": sum(x == 0 for x in g), "losses": sum(x < 0 for x in g)},
                                   "paired_gain_vs_FIFO_pts": {"mean": round(S.mean(gf), 2), "wins": sum(x > 0 for x in gf)},
                                   "engine_chosen": {k: sum(1 for r in rows if r["engine"] == k) for k in {r["engine"] for r in rows}},
                                   "mean_freight_usd": round(S.mean(r["policies"]["PRAVEX-E"]["freight_usd"] for r in rows), 1)}
    (DATA / "bench_v4_recover.json").write_text(json.dumps({"module": "RECOVER", **meta, "cells": out}, indent=1))
    # quote
    tg = json.loads((CK / "quote_target.json").read_text()) if (CK / "quote_target.json").exists() else None
    qrows = [json.loads(_path("quote", f"run_{s}").read_text()) for s in range(1, QUOTE_SEEDS + 1) if _path("quote", f"run_{s}").exists()]
    if qrows and tg:
        t = str(tg["target"]); agg = {}
        for name in ("NAIVE", "FLAT-MARGIN", "QUOTER-v2"):
            get = (lambda r: r["QUOTER-v2"][t]) if name == "QUOTER-v2" else (lambda r, n=name: r[n])
            agg[name] = {k: round(S.mean(get(r)[k] for r in qrows), 2) for k in ("quote_adherence_pct", "requested_met_pct", "quote_within_request_pct", "mean_quote_vs_request_min", "p90_quote_vs_request_min")}
            a = sorted(get(r)["quote_adherence_pct"] for r in qrows); agg[name]["adherence_min_seed"] = a[0]; agg[name]["adherence_p10"] = a[int(.1 * (len(a) - 1))]
        agg["QUOTER-v2"]["seeds_with_adherence_ge_90"] = sum(1 for r in qrows if r["QUOTER-v2"][t]["quote_adherence_pct"] >= 90)
        (DATA / "bench_v4_quote.json").write_text(json.dumps({"module": "QUOTE", **meta, "calibration": tg, "seeds": len(qrows), "summary": agg, "per_seed": qrows}, indent=1))
    if _path("assure", "all").exists():
        (DATA / "bench_v4_assure.json").write_text(json.dumps({"module": "ASSURE", **meta, **json.loads(_path("assure", "all").read_text())}, indent=1))
    print("finalized", [p.name for p in DATA.glob("bench_v4_*.json")])


if __name__ == "__main__":
    if "--finalize" in sys.argv: finalize()
    else: run(float(sys.argv[sys.argv.index("--budget") + 1]) if "--budget" in sys.argv else 270)
