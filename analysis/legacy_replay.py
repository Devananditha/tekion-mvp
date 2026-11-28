"""Replay the ZIP's own generator (v1, fixed 20 technicians / 12 bays, 72 orders/day, 5,000 orders) through v1 and v3 schedulers."""
import json, sys, time
sys.path.insert(0, "backend"); sys.path.insert(0, "analysis")
from diagnose_v1 import build, ceilings as c_v1, load, eligibility
from app.planner.model import from_legacy
from app.planner.dispatch import schedule
from app.planner.verify import verify_schedule
from app.planner.metrics import evaluate, ceilings
ds = build(5000, 20, 12, 72)
st = {"repair_orders": ds["repair_orders"], "technicians": ds["technicians"], "bays": ds["bays"]}
jobs, techs, bays = from_legacy(st); cc = ceilings(jobs, techs, bays)
out = {"workload": load(ds), "simple_ceiling_v1": c_v1(ds), "eligibility_minutes_pct": eligibility(ds), "oracle_ceiling_all_pct": round(100 * cc / len(jobs), 2), "runs": {}}
for name, (pol, kw) in {"FIFO-v1": ("FIFO", dict(gap_fill=False, rollover=False)), "EDD-v1": ("EDD", dict(gap_fill=False, rollover=False)),
                        "FIFO-GF": ("FIFO", {}), "EDD-GF": ("EDD", {}), "EDD-PF": ("EDD", dict(promise_first=True)), "MCF-PF": ("MCF", dict(promise_first=True))}.items():
    t = time.perf_counter(); p = schedule(jobs, techs, bays, pol, **kw); dt = time.perf_counter() - t
    m = evaluate(jobs, techs, bays, p.asg, cc); m["runtime_s"] = round(dt, 2); m["verifier_valid"] = verify_schedule(jobs, techs, bays, p.asg)["valid"]
    out["runs"][name] = {k: m[k] for k in ("on_time_all_pct", "assigned_pct", "attainment_of_ceiling_pct", "bay_util_pct", "runtime_s", "verifier_valid")}
json.dump(out, open("data/legacy_replay_20x12.json", "w"), indent=1); print(json.dumps(out, indent=1)[:1800])
