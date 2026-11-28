"""P0 reproduction: (A) 30-seed paired headline (typical, rho=0.8, 1,500 orders) with raw per-seed rows;
(B) fixed-capacity scale 1k/1.5k/5k/10k with repeated timings, verifier time separate, peak RSS per size (subprocess)."""
import json, os, platform, statistics as S, subprocess, sys, time, hashlib
sys.path.insert(0, "backend")
from app.planner.workload import make_workload
from app.planner.dispatch import schedule
from app.planner.verify import verify_schedule
from app.planner.metrics import evaluate, ceilings

def part_a():
    rows = []
    for seed in range(1, 31):
        jobs, techs, bays, meta = make_workload(seed, 1500, 0.8, "typical"); cc = ceilings(jobs, techs, bays)
        row = {"seed": seed, "dataset_sha256": meta["dataset_sha256"], "orders": len(jobs), "technicians": len(techs), "bays": len(bays), "ceiling_pct": round(100 * cc / len(jobs), 2)}
        for name, pol, kw in (("FIFO-v1", "FIFO", dict(gap_fill=False, rollover=False)), ("EDD-PF", "EDD", dict(promise_first=True))):
            p = schedule(jobs, techs, bays, pol, **kw); m = evaluate(jobs, techs, bays, p.asg, cc); v = verify_schedule(jobs, techs, bays, p.asg)
            row[name] = {"on_time_all_pct": m["on_time_all_pct"], "assigned_pct": m["assigned_pct"], "on_time_feasible_cohort_pct": m["on_time_feasible_cohort_pct"],
                         "verifier_valid": v["valid"], "verifier_violations": v["violation_count"], "denominator": m["orders"]}
        rows.append(row)
    return rows

def part_b_child(n):
    import resource
    reps = 5 if n <= 5000 else 3; out = {"orders": n, "repeats": reps}
    jobs, techs, bays, meta = make_workload(7, n, 0.8, "typical"); cc = ceilings(jobs, techs, bays)
    assert len(techs) == 20 and len(bays) == 12, "capacity must stay fixed"
    for name, pol, kw in (("FIFO-v1", "FIFO", dict(gap_fill=False, rollover=False)), ("EDD-PF", "EDD", dict(promise_first=True))):
        pt, vt = [], []
        for _ in range(reps):
            t = time.perf_counter(); p = schedule(jobs, techs, bays, pol, **kw); pt.append(time.perf_counter() - t)
            t = time.perf_counter(); v = verify_schedule(jobs, techs, bays, p.asg); vt.append(time.perf_counter() - t)
        m = evaluate(jobs, techs, bays, p.asg, cc); pt.sort(); vt.sort()
        out[name] = {"planner_runtime_median_s": round(S.median(pt), 2), "planner_runtime_p90_s": round(pt[min(len(pt) - 1, int(.9 * len(pt)))], 2), "verifier_runtime_median_s": round(S.median(vt), 2),
                     "on_time_all_pct": m["on_time_all_pct"], "assigned_pct": m["assigned_pct"], "on_time_feasible_cohort_pct": m["on_time_feasible_cohort_pct"],
                     "ceiling_pct": round(100 * cc / n, 2), "verifier_valid": v["valid"], "technicians": len(techs), "bays": len(bays)}
    out["peak_rss_mb"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)
    print(json.dumps(out))

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "child": part_b_child(int(sys.argv[2])); sys.exit()
    t0 = time.time(); rows = part_a(); rows2 = part_a()
    deterministic = json.dumps(rows, sort_keys=True) == json.dumps(rows2, sort_keys=True)
    mean = lambda k, n: round(S.mean(r[n][k] for r in rows), 2)
    bench = json.load(open("data/benchmark_v3.json"))["envelope"]["typical|rho=0.8"]
    summary = {"FIFO-v1_mean": mean("on_time_all_pct", "FIFO-v1"), "EDD-PF_mean": mean("on_time_all_pct", "EDD-PF"),
               "wins": sum(r["EDD-PF"]["on_time_all_pct"] > r["FIFO-v1"]["on_time_all_pct"] for r in rows), "verifier_failures": sum(r[n]["verifier_violations"] for r in rows for n in ("FIFO-v1", "EDD-PF")),
               "reported_FIFO-v1_mean": bench["FIFO-v1"]["on_time_all_pct"]["mean"], "reported_EDD-PF_mean": bench["EDD-PF"]["on_time_all_pct"]["mean"],
               "min_gain_pts": round(min(r["EDD-PF"]["on_time_all_pct"] - r["FIFO-v1"]["on_time_all_pct"] for r in rows), 2), "deterministic_rerun_identical": deterministic,
               "same_denominator_all_rows": all(r[n]["denominator"] == r["orders"] for r in rows for n in ("FIFO-v1", "EDD-PF"))}
    summary["reproduces_reported_headline"] = abs(summary["FIFO-v1_mean"] - summary["reported_FIFO-v1_mean"]) < .01 and abs(summary["EDD-PF_mean"] - summary["reported_EDD-PF_mean"]) < .01
    scale = []
    for n in (1000, 1500, 5000, 10000):
        r = subprocess.run([sys.executable, __file__, "child", str(n)], capture_output=True, text=True); scale.append(json.loads(r.stdout.strip().splitlines()[-1]))
    machine = {"python": platform.python_version(), "platform": platform.platform(), "cpus": os.cpu_count(), "pinned_requirements_sha256": hashlib.sha256(open("backend/requirements.txt", "rb").read()).hexdigest()[:16]}
    json.dump({"machine": machine, "summary": summary, "per_seed": rows, "scale": scale, "wall_s": round(time.time() - t0, 1)}, open("data/repro_headline.json", "w"), indent=1)
    print(json.dumps(summary, indent=1)); [print(json.dumps({k: (v if k in ("orders", "peak_rss_mb") else {a: b for a, b in v.items() if a in ("planner_runtime_median_s", "planner_runtime_p90_s", "verifier_runtime_median_s", "on_time_all_pct", "verifier_valid")}) for k, v in s.items() if k in ("orders", "peak_rss_mb", "EDD-PF", "FIFO-v1")})) for s in scale]
