from __future__ import annotations
import json, statistics as S, sys, time, hashlib, platform
from .workload import make_workload
from .dispatch import schedule
from .verify import verify_schedule
from .metrics import evaluate, ceilings
from .quoter import quote_and_execute
from .cpsat import rolling_improve
from .model import from_legacy

CONFIGS = {
    "FIFO-v1": ("FIFO", dict(gap_fill=False, rollover=False)),   # legacy semantics (pointer timeline, no rollover)
    "EDD-v1": ("EDD", dict(gap_fill=False, rollover=False)),
    "FIFO-GF": ("FIFO", {}), "EDD-GF": ("EDD", {}), "ATC-GF": ("ATC", {}),
    "EDD-PF": ("EDD", dict(promise_first=True)), "WEDD-PF": ("WEDD", dict(promise_first=True)),
    "ATC-PF": ("ATC", dict(promise_first=True)), "MCF-PF": ("MCF", dict(promise_first=True)),
}

def _agg(v):
    v = sorted(v)
    return {"mean": round(S.mean(v), 2), "median": round(S.median(v), 2), "p10": round(v[int(.1 * (len(v) - 1))], 2),
            "p90": round(v[int(.9 * (len(v) - 1))], 2), "n": len(v)}

def envelope(slacks, rhos, n_orders):
    out = {}
    for slack, ss in slacks:
        for rho in rhos:
            cell = {"ceiling_pct": [], **{k: {"on_time_all_pct": [], "weighted_on_time_pct": [], "attainment": [], "valid": 0, "wlate": []} for k in CONFIGS}}
            for seed in range(1, ss + 1):
                jobs, techs, bays, meta = make_workload(seed, n_orders, rho, slack)
                cc = ceilings(jobs, techs, bays); cell["ceiling_pct"].append(100 * cc / len(jobs))
                for name, (pol, kw) in CONFIGS.items():
                    p = schedule(jobs, techs, bays, pol, **kw)
                    m = evaluate(jobs, techs, bays, p.asg, cc)
                    c = cell[name]; c["on_time_all_pct"].append(m["on_time_all_pct"]); c["weighted_on_time_pct"].append(m["weighted_on_time_pct"])
                    c["attainment"].append(m["attainment_of_ceiling_pct"]); c["wlate"].append(m["weighted_late_min"])
                    c["valid"] += verify_schedule(jobs, techs, bays, p.asg)["valid"]
            res = {"seeds": ss, "orders_per_seed": n_orders, "ceiling_pct": _agg(cell["ceiling_pct"])}
            base = cell["FIFO-v1"]["on_time_all_pct"]
            for name in CONFIGS:
                c = cell[name]
                res[name] = {"on_time_all_pct": _agg(c["on_time_all_pct"]), "weighted_on_time_pct": _agg(c["weighted_on_time_pct"]),
                             "attainment_of_ceiling_pct": _agg(c["attainment"]), "verifier_valid_runs": f"{c['valid']}/{ss}",
                             "paired_gain_vs_FIFO_v1_pts": round(S.mean(a - b for a, b in zip(c["on_time_all_pct"], base)), 2),
                             "win_rate_vs_FIFO_v1_pct": round(100 * sum(a > b for a, b in zip(c["on_time_all_pct"], base)) / ss, 1)}
            out[f"{slack}|rho={rho}"] = res
            print("envelope", slack, rho, "EDD-PF", res["EDD-PF"]["on_time_all_pct"]["mean"], "FIFO-v1", res["FIFO-v1"]["on_time_all_pct"]["mean"], flush=True)
    return out

def scale(sizes):
    out = {}
    for n in sizes:
        jobs, techs, bays, meta = make_workload(7, n, 0.8, "typical")
        cc = ceilings(jobs, techs, bays); row = {"meta": meta, "ceiling_pct": round(100 * cc / n, 2)}
        for name in ("FIFO-v1", "EDD-v1", "FIFO-GF", "EDD-PF"):
            pol, kw = CONFIGS[name]; t = time.perf_counter(); p = schedule(jobs, techs, bays, pol, **kw); dt = time.perf_counter() - t
            m = evaluate(jobs, techs, bays, p.asg, cc)
            row[name] = {"runtime_s": round(dt, 2), "on_time_all_pct": m["on_time_all_pct"], "assigned_pct": m["assigned_pct"],
                         "attainment_of_ceiling_pct": m["attainment_of_ceiling_pct"], "valid": verify_schedule(jobs, techs, bays, p.asg)["valid"]}
        out[str(n)] = row; print("scale", n, row["EDD-PF"], flush=True)
    return out

def cpsat_study(rhos, seeds, n_orders, tl):
    out = {}
    for rho in rhos:
        rows = []
        for seed in range(1, seeds + 1):
            jobs, techs, bays, meta = make_workload(seed, n_orders, rho, "typical"); cc = ceilings(jobs, techs, bays)
            p = schedule(jobs, techs, bays, "EDD", promise_first=True); m0 = evaluate(jobs, techs, bays, p.asg, cc)
            t = time.perf_counter(); r = rolling_improve(p, jobs, time_limit=tl); dt = time.perf_counter() - t
            m1 = evaluate(jobs, techs, bays, p.asg, cc); v = verify_schedule(jobs, techs, bays, p.asg)
            gaps = [(w["bound"] - w["new_objective"]) / max(1, abs(w["bound"])) * 100 for w in r["windows"] if w.get("bound") is not None and w.get("new_objective") is not None and w["bound"] > 1e6]
            rows.append({"seed": seed, "heuristic": {k: m0[k] for k in ("on_time_all_pct", "weighted_on_time_pct", "weighted_late_min")},
                         "with_cpsat": {k: m1[k] for k in ("on_time_all_pct", "weighted_on_time_pct", "weighted_late_min")},
                         "ceiling_pct": m0["hard_ceiling_all_pct"], "windows": r["status_counts"], "improved_windows": r["improved_windows"],
                         "median_window_gap_pct": round(S.median(gaps), 2) if gaps else None, "seconds": round(dt, 1), "verifier_valid": v["valid"]})
            print("cpsat", rho, seed, rows[-1]["heuristic"], rows[-1]["with_cpsat"], flush=True)
        out[f"rho={rho}"] = {"time_limit_s_per_window": tl, "orders": n_orders, "runs": rows}
    return out

def atp(rhos, margins, seeds):
    out = {}
    for rho in rhos:
        W = {s: make_workload(s, 1000, rho, "typical", disruptions=False) for s in range(1, seeds + 1)}
        rows = []
        for mm, mf in margins:
            r = [quote_and_execute(W[s][0], W[s][1], W[s][2], margin_min=mm, margin_frac=mf, seed=s) for s in W]
            rows.append({"margin_min": mm, "margin_frac_of_duration": mf,
                         **{k: round(S.mean(x[k] for x in r), 1) for k in ("quote_adherence_pct", "quote_within_request_pct", "requested_promise_met_pct", "mean_quote_vs_request_min", "p90_quote_vs_request_min")}})
        naive = [quote_and_execute(W[s][0], W[s][1], W[s][2], mode="naive", seed=s) for s in W]
        out[f"rho={rho}"] = {"naive_requested_promise_adherence_pct": round(S.mean(x["requested_promise_met_pct"] for x in naive), 1), "frontier": rows}
        print("atp", rho, flush=True)
    return out

def main(out="../data/benchmark_v3.json", quick=False):
    t0 = time.time()
    H, O = (30, 10) if not quick else (3, 2)
    n = 1500 if not quick else 400
    rep = {"benchmark": "PRAVEX-PLANNER-V3", "evidence": "SYNTHETIC - assumptions, not dealer observations", "python": platform.python_version(),
           "configs": {k: {"policy": v[0], **v[1]} for k, v in CONFIGS.items()}}
    rep["envelope"] = envelope([("typical", H), ("tight", O), ("lenient", O), ("legacy", O)], (0.6, 0.8, 0.95), n)
    rep["scale"] = scale([5000, 10000] if not quick else [1000])
    rep["atp_frontier"] = atp((0.6, 0.8), [(0, 0), (30, .25), (60, .25), (90, .25), (120, .5), (180, .5)], 3 if not quick else 1)
    rep["cpsat"] = cpsat_study((0.8, 0.95), 2 if not quick else 1, 420 if not quick else 200, 6.0 if not quick else 2.0)
    rep["wall_seconds"] = round(time.time() - t0, 1)
    json.dump(rep, open(out, "w"), indent=1)
    print("DONE", rep["wall_seconds"], flush=True)

if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    main(*(args[:1] or ["../data/benchmark_v3.json"]), quick="--quick" in sys.argv)
