"""Module 2 - disruption recovery on the same engines.

Three disruption families (parts delay, technician absence, bay outage) hit a *running* day. Work that already
started is frozen; everything else is re-planned. Four policies are compared on identical disrupted inputs:
  PATCH      keep every still-valid booking, slot only the displaced jobs into gaps (what a dispatcher does by hand)
  FIFO       full re-plan, first-in-first-out
  PF         full re-plan, promise-first EDD (Engine A)
  PRAVEX-E   best verified plan among {PATCH, PF, ensemble A+B+C}, plus supplier expedite choice for parts delays"""
from __future__ import annotations
import itertools, random
from dataclasses import dataclass, replace
from .model import Job, Tech, Bay, DAY
from .dispatch import Plan, schedule
from .verify import verify_schedule
from .repair import value, set_bias
from .ensemble import plan_ensemble, _prebooked
from .workload import make_workload

FAMILIES = ("PARTS_DELAY", "TECH_ABSENCE", "BAY_OUTAGE")
PROMISE_VALUE_USD = 60.0       # ASSUMPTION: synthetic value of keeping one promise (used only to trade off expedite freight)
EXPRESS_FREIGHT_USD = (45, 120)


@dataclass
class Disruption:
    family: str
    t: int
    detail: dict


def _clone_res(techs, bays):
    return ([replace(t, blocks=list(t.blocks)) for t in techs], [replace(b, blocks=list(b.blocks)) for b in bays])


def baseline_plan(seed: int, n_orders: int = 400, rho: float = 0.8, time_per_day: float = 3.0):
    jobs, techs, bays, meta = make_workload(seed, n_orders, rho, "typical", disruptions=False)
    r = plan_ensemble(jobs, techs, bays, time_per_day=time_per_day)
    return jobs, techs, bays, r["plan"], meta


SEVERITY = {"standard": (4, 3, 2), "severe": (8, 6, 4)}      # (delayed parts, absent technicians, bays out)


def make_disruption(family: str, seed: int, jobs, techs, bays, base: Plan, t: int, severity: str = "standard") -> Disruption:
    rng = random.Random(seed * 7919 + FAMILIES.index(family))
    n_parts, n_techs, n_bays = SEVERITY[severity]
    byid = {j.id: j for j in jobs}
    future = [jid for jid, (a, _, _) in base.asg.items() if t <= a < t + DAY]
    if family == "PARTS_DELAY":
        pick = rng.sample(sorted(future), min(n_parts, len(future)))
        items = []
        for jid in pick:
            a = base.asg[jid][0]
            items.append({"job": jid, "delay": rng.randint(150, 360), "express_cost": rng.randint(*EXPRESS_FREIGHT_USD), "baseline_start": a})
        return Disruption(family, t, {"items": items})
    if family == "TECH_ABSENCE":
        busy = sorted({base.asg[j][1] for j in future})
        spec = [i for i in busy if len(techs[i].offers) > 2]
        chosen = set(rng.sample(spec, min(2 if n_techs > 3 else 1, len(spec)))) | set(rng.sample(busy, min(n_techs, len(busy))))
        chosen = sorted(chosen)[:n_techs]
        items = []
        for ti in chosen:
            cur_end = max([a + byid[j].dur for j, (a, tt, _) in base.asg.items() if tt == ti and a < t < a + byid[j].dur] or [t])
            items.append({"tech": ti, "from": max(t, cur_end), "to": (t // DAY + 1) * DAY + rng.choice([0, 600])})
        return Disruption(family, t, {"items": items})
    if family == "BAY_OUTAGE":
        busy = sorted({base.asg[j][2] for j in future})
        spec = [i for i in busy if len(bays[i].offers) > 1 or bays[i].max_dur < 10**6]
        chosen = set(rng.sample(spec, min(2 if n_bays > 2 else 1, len(spec)))) | set(rng.sample(busy, min(n_bays, len(busy))))
        items = []
        for bi in sorted(chosen)[:n_bays]:
            cur_end = max([a + byid[j].dur for j, (a, _, bb) in base.asg.items() if bb == bi and a < t < a + byid[j].dur] or [t])
            s = max(t, cur_end)
            items.append({"bay": bi, "from": s, "to": s + rng.randint(360, 600)})
        return Disruption(family, t, {"items": items})
    raise ValueError(family)


def apply_disruption(d: Disruption, jobs, techs, bays, express: dict | None = None):
    """Return disrupted copies of (jobs, techs, bays). `express` maps job id -> True when the express offer is taken."""
    express = express or {}
    techs2, bays2 = _clone_res(techs, bays)
    jobs2 = {j.id: replace(j) for j in jobs}
    if d.family == "PARTS_DELAY":
        for it in d.detail["items"]:
            j = jobs2[it["job"]]
            j.ready = max(j.ready, it["baseline_start"] + (45 if express.get(j.id) else it["delay"]))
    elif d.family == "TECH_ABSENCE":
        for it in d.detail["items"]:
            techs2[it["tech"]].blocks.append((it["from"], it["to"]))
    else:
        for it in d.detail["items"]:
            bays2[it["bay"]].blocks.append((it["from"], it["to"]))
    return list(jobs2.values()), techs2, bays2


def _valid_slot(j: Job, slot, techs, bays) -> bool:
    a, ti, bi = slot
    e = a + j.dur
    if a < j.ready:
        return False
    for res in (techs[ti], bays[bi]):
        for x, y in res.blocks:
            if a < y and e > x:
                return False
    return True


def split_frozen(jobs, base: Plan, t: int):
    byid = {j.id: j for j in jobs}
    frozen, rest = [], []
    for j in jobs:
        slot = base.asg.get(j.id)
        if slot is not None and slot[0] < t:
            frozen.append((j, slot))
        else:
            rest.append(j)
    return frozen, rest


def policy_patch(jobs2, techs2, bays2, base: Plan, t: int) -> Plan:
    frozen, rest = split_frozen(jobs2, base, t)
    plan = _prebooked(techs2, bays2, frozen)
    displaced = []
    for j in sorted(rest, key=lambda j: base.asg.get(j.id, (10**9,))[0]):
        slot = base.asg.get(j.id)
        if slot is not None and _valid_slot(j, slot, techs2, bays2) and slot[0] >= t:
            plan.place(j, slot)
        else:
            displaced.append(j)
    horizon = (max(j.day for j in jobs2) + 7) * DAY
    for j in sorted(displaced, key=lambda j: (j.promise, j.id)):
        s = plan.best_slot(replace(j, ready=max(j.ready, t)), limit=horizon)
        if s is not None:
            plan.place(j, s)
    return plan


def _replan_jobs(rest, t):
    return [replace(j, ready=max(j.ready, t)) for j in rest]


def policy_fifo(jobs2, techs2, bays2, base: Plan, t: int) -> Plan:
    frozen, rest = split_frozen(jobs2, base, t)
    return schedule(_replan_jobs(rest, t), techs2, bays2, "FIFO", plan=_prebooked(techs2, bays2, frozen))


def policy_pf(jobs2, techs2, bays2, base: Plan, t: int) -> Plan:
    frozen, rest = split_frozen(jobs2, base, t)
    return schedule(_replan_jobs(rest, t), techs2, bays2, "EDD", promise_first=True, plan=_prebooked(techs2, bays2, frozen))


def _score(plan: Plan, jobs) -> float:
    return sum(value(j) for j in jobs if j.id in plan.asg and plan.asg[j.id][0] + j.dur <= j.promise)


def policy_pravex(jobs2, techs2, bays2, base: Plan, t: int, *, time_per_day: float = 3.0, use_cpsat: bool = True):
    """Best verified plan among PATCH / PF / ensemble. Returns (plan, info)."""
    frozen, rest = split_frozen(jobs2, base, t)
    rest2 = _replan_jobs(rest, t)
    patch = policy_patch(jobs2, techs2, bays2, base, t)
    r = plan_ensemble(rest2, techs2, bays2, time_per_day=time_per_day, use_cpsat=use_cpsat, frozen=frozen, warm=dict(patch.asg))
    cands = [("ENSEMBLE", r["plan"]), ("PATCH", patch)]
    ok = [(n, p) for n, p in cands if verify_schedule(jobs2, techs2, bays2, p.asg)["valid"]]
    n, best = max(ok, key=lambda x: _score(x[1], jobs2))
    return best, {"chosen": n, "ensemble_log": r["log"]}


def run_trial(seed: int, family: str, *, severity: str = "standard", n_orders: int = 400, time_per_day: float = 3.0, use_cpsat: bool = True, cache: dict | None = None) -> dict:
    set_bias(0.3)
    key = (seed, n_orders)
    if cache is not None and key in cache:
        jobs, techs, bays, base, meta = cache[key]
    else:
        jobs, techs, bays, base, meta = baseline_plan(seed, n_orders, time_per_day=time_per_day)
        if cache is not None: cache[key] = (jobs, techs, bays, base, meta)
    t = DAY + 600
    d = make_disruption(family, seed, jobs, techs, bays, base, t, severity)
    byid = {j.id: j for j in jobs}
    frozen_ids = {j.id for j, _ in split_frozen(jobs, base, t)[0]}
    window = [j for j in jobs if j.id not in frozen_ids]
    on_base = {j.id for j in window if j.id in base.asg and base.asg[j.id][0] + j.dur <= j.promise}
    out = {"seed": seed, "family": family, "window_jobs": len(window), "baseline_on_time": len(on_base)}
    express_choice, expedite_cost = {}, 0
    # supplier choice (parts delay): enumerate express/standard on the cheap engines, trade freight against promises kept
    if family == "PARTS_DELAY":
        items = d.detail["items"]; best = None
        combos = itertools.product((False, True), repeat=len(items)) if len(items) <= 5 else \
            [tuple(i < k for i in range(len(items))) for k in range(len(items) + 1)]    # severe: nested 'expedite the first k' to keep it tractable
        for combo in combos:
            ex = {it["job"]: c for it, c in zip(items, combo)}
            j2, t2, b2 = apply_disruption(d, jobs, techs, bays, ex)
            p = policy_pf(j2, t2, b2, base, t)
            cost = sum(it["express_cost"] for it, c in zip(items, combo) if c)
            sc = _score(p, [x for x in j2 if x.id not in frozen_ids]) * PROMISE_VALUE_USD - cost
            if best is None or sc > best[0]: best = (sc, ex, cost)
        _, express_choice, expedite_cost = best
    res = {}
    j_std, t_std, b_std = apply_disruption(d, jobs, techs, bays, {})
    j_exp, t_exp, b_exp = apply_disruption(d, jobs, techs, bays, express_choice)
    plans = {"PATCH": (policy_patch(j_std, t_std, b_std, base, t), j_std, t_std, b_std),
             "FIFO": (policy_fifo(j_std, t_std, b_std, base, t), j_std, t_std, b_std),
             "PF": (policy_pf(j_std, t_std, b_std, base, t), j_std, t_std, b_std)}
    pr, info = policy_pravex(j_exp, t_exp, b_exp, base, t, time_per_day=time_per_day, use_cpsat=use_cpsat)
    plans["PRAVEX-E"] = (pr, j_exp, t_exp, b_exp)
    patch_late = {j.id for j in window if j.id in plans["PATCH"][0].asg and plans["PATCH"][0].asg[j.id][0] + j.dur > j.promise} | \
                 {j.id for j in window if j.id not in plans["PATCH"][0].asg}
    threatened = on_base & patch_late
    for name, (p, jj, tt, bb) in plans.items():
        v = verify_schedule(jj, tt, bb, p.asg)
        jj_by = {j.id: j for j in jj}
        on_after = {j.id for j in window if j.id in p.asg and p.asg[j.id][0] + jj_by[j.id].dur <= jj_by[j.id].promise}
        wl = sum(max(0, p.asg[j.id][0] + j.dur - j.promise) * j.w for j in window if j.id in p.asg)
        res[name] = {"retention_pct": round(100 * len(on_base & on_after) / max(1, len(on_base)), 2),
                     "on_time_window_pct": round(100 * len(on_after) / max(1, len(window)), 2),
                     "threatened": len(threatened),
                     "saved_of_threatened_pct": round(100 * len(threatened & on_after) / len(threatened), 2) if threatened else None,
                     "weighted_late_min": int(wl), "verified": v["valid"],
                     "freight_usd": expedite_cost if name == "PRAVEX-E" else 0}
    out.update({"severity": severity, "policies": res, "disruption": {"family": family, "detail": d.detail}, "engine": info["chosen"], "express": [k for k, v in express_choice.items() if v]})
    return out
