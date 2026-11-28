"""Module 3b - Promise Quoter v2: calibrated, committed promises.
Engines combined: (1) the planner ensemble produces a robust plan on *buffered* durations; (2) a Monte-Carlo execution
model (lognormal overruns + complications, right-shift cascade) estimates each job's completion-time distribution
*given that plan's queue structure*; (3) the quote is the requested promise when its simulated probability of being met
is >= target, otherwise the target-quantile completion time. Quotes are then scored on INDEPENDENT stochastic draws."""
from __future__ import annotations
import math, random, statistics as S
from dataclasses import replace
from .model import Job, DAY
from .quoter import actual_duration
from .workload import make_workload
from .ensemble import plan_ensemble
from .dispatch import schedule
from .repair import set_bias

TARGET = 0.93


def execute(asg: dict, jobs_by_id: dict, techs, bays, rng: random.Random, sigma: float = 0.30) -> dict:
    """Right-shift execution: a job never starts before its planned start, nor before its technician and bay are free."""
    tf = [0] * len(techs); bf = [0] * len(bays); ends = {}
    for jid in sorted(asg, key=lambda i: (asg[i][0], i)):
        a, ti, bi = asg[jid]; j = jobs_by_id[jid]
        s = max(a, tf[ti], bf[bi]); e = s + actual_duration(j, rng, sigma)
        tf[ti] = bf[bi] = e; ends[jid] = e
    return ends


def _q(xs, p):
    xs = sorted(xs); return xs[min(len(xs) - 1, math.ceil(p * len(xs)) - 1)]


def build_plan(jobs, techs, bays, beta: float, time_per_day: float = 2.0):
    infl = [replace(j, dur=math.ceil(j.dur * (1 + beta))) for j in jobs]
    r = plan_ensemble(infl, techs, bays, time_per_day=time_per_day)
    return r["plan"], {j.id: j for j in infl}


def issue_quotes(jobs, techs, bays, plan, *, target: float = TARGET, M: int = 60, seed: int = 11, sigma: float = 0.30) -> dict:
    byid = {j.id: j for j in jobs}; rng = random.Random(seed); samples = {k: [] for k in plan.asg}
    for _ in range(M):
        e = execute(plan.asg, byid, techs, bays, rng, sigma)
        for k, v in e.items(): samples[k].append(v)
    quotes = {}
    for k, xs in samples.items():
        qt = math.ceil(_q(xs, target) / 5) * 5
        quotes[k] = byid[k].promise if qt <= byid[k].promise else qt
    return quotes


def score(jobs, techs, bays, plan, quotes, *, draws: int = 30, seed: int = 9001, sigma: float = 0.30) -> dict:
    byid = {j.id: j for j in jobs}; rng = random.Random(seed); kept = req = 0; tot = 0
    for _ in range(draws):
        e = execute(plan.asg, byid, techs, bays, rng, sigma)
        for k, v in e.items():
            tot += 1; kept += v <= quotes[k]; req += v <= byid[k].promise
    n = len(plan.asg); within = sum(1 for k in quotes if quotes[k] <= byid[k].promise)
    delay = sorted(max(0, quotes[k] - byid[k].promise) for k in quotes)
    return {"quote_adherence_pct": round(100 * kept / tot, 2), "requested_met_pct": round(100 * req / tot, 2),
            "quote_within_request_pct": round(100 * within / n, 2), "mean_quote_vs_request_min": round(S.mean(delay), 1),
            "p90_quote_vs_request_min": delay[int(.9 * (len(delay) - 1))], "orders": n}


def run_seed(seed: int, beta: float, *, n_orders: int = 400, targets=(TARGET,), time_per_day: float = 2.0, baselines: bool = True) -> dict:
    set_bias(0.3)
    jobs, techs, bays, meta = make_workload(seed, n_orders, 0.8, "typical", disruptions=False)
    out = {"seed": seed}
    # (1) NAIVE: nominal plan, advisor quotes what the customer asked for
    p0 = schedule(jobs, techs, bays, "EDD", promise_first=True)
    byid = {j.id: j for j in jobs}
    if baselines:
        out["NAIVE"] = score(jobs, techs, bays, p0, {k: byid[k].promise for k in p0.asg})
    # (2) FLAT margin quoting on the nominal plan (v3 style: +120 min +50% of duration)
    if baselines:
        fq = {k: v[0] + byid[k].dur + 120 + math.ceil(.5 * byid[k].dur) for k, v in p0.asg.items()}
        out["FLAT-MARGIN"] = score(jobs, techs, bays, p0, fq)
    # (3) QUOTER v2 on the ensemble plan with buffered reservations
    plan, infl = build_plan(jobs, techs, bays, beta, time_per_day)
    # executed durations are the NOMINAL ones in the buffered slots
    out["QUOTER-v2"] = {}
    for tg in targets:
        quotes = issue_quotes(jobs, techs, bays, plan, target=tg)
        out["QUOTER-v2"][str(tg)] = score(jobs, techs, bays, plan, quotes)
    out["beta"] = beta
    return out
