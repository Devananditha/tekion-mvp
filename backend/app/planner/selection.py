"""Engine C - exact on-time *selection* per arrival day (CP-SAT), seeded by the greedy plan.

The metric that matters ("is the promise kept?") is a selection problem: choose the largest (value-weighted) set
of jobs that can all finish by their promise, then run everything else in leftover gaps. A greedy pass cannot
prove which jobs to sacrifice; CP-SAT can, but only on small models - so we decompose by arrival day, keep
each model to ~60-90 jobs, hint it with the greedy solution (never worse than greedy) and cap solve time."""
from __future__ import annotations
import time
from .model import Job, Tech, Bay, DAY
from .dispatch import Plan
from .repair import value

SCALE = 1_000_000


def _spans_for(res, d0: int, d1: int, fixed: list[tuple[int, int]]):
    spans = list(fixed)
    for a, b in res.blocks:
        if b > d0 * DAY and a < d1 * DAY:
            spans.append((a, b))
    for d in range(d0, d1):
        spans += [(d * DAY, d * DAY + res.start), (d * DAY + res.end, (d + 1) * DAY)]
    spans = sorted((a, b) for a, b in spans if b > a)
    out, cur = [], None
    for a, b in spans:
        if cur and a <= cur[1]:
            cur[1] = max(cur[1], b)
        else:
            if cur: out.append(tuple(cur))
            cur = [a, b]
    if cur: out.append(tuple(cur))
    return out


def solve_day(plan: Plan, day_jobs: list[Job], hint: dict, *, time_limit: float, max_tech: int = 3, seed: int = 7, workers: int = 1, compact_s: float = 1.5) -> dict:
    """Return {job id: (start, tech idx, bay idx)} for the selected on-time set. `plan` holds earlier days' bookings."""
    from ortools.sat.python import cp_model
    cand = [j for j in day_jobs if j.ready + j.dur <= j.promise and all(plan.elig(j))]
    if not cand:
        return {"sel": {}, "status": "EMPTY", "n": 0}
    d0 = min(j.ready for j in cand) // DAY
    d1 = max(j.promise for j in cand) // DAY + 1
    lo = d0 * DAY
    m = cp_model.CpModel()
    S, tl, bl, on = {}, {}, {}, {}
    t_iv = {i: [] for i in range(len(plan.techs))}; b_iv = {i: [] for i in range(len(plan.bays))}
    obj = []
    for j in cand:
        et, eb = plan.elig(j)
        h = hint.get(j.id)
        if len(et) > max_tech:
            keep = [h[1]] if h and h[1] in et else []
            rest = [i for i in sorted(et, key=lambda i: (plan.techs[i].flex, i)) if i not in keep]
            et = keep + rest[:max_tech - len(keep)]
        s = m.NewIntVar(j.ready, j.promise - j.dur, f"s{j.id}")
        o = m.NewBoolVar(f"o{j.id}")
        S[j.id], on[j.id] = s, o
        tls, bls = [], []
        for ti in et:
            l = m.NewBoolVar(""); tls.append((ti, l))
            t_iv[ti].append(m.NewOptionalFixedSizeIntervalVar(s, j.dur, l, ""))
        for bi in eb:
            l = m.NewBoolVar(""); bls.append((bi, l))
            b_iv[bi].append(m.NewOptionalFixedSizeIntervalVar(s, j.dur, l, ""))
        m.Add(sum(l for _, l in tls) == o); m.Add(sum(l for _, l in bls) == o)
        tl[j.id], bl[j.id] = tls, bls
        obj.append(int(round(value(j) * 100)) * SCALE * o - 0)
        if h:
            m.AddHint(o, 1 if h[0] + j.dur <= j.promise else 0); m.AddHint(s, min(max(h[0], j.ready), j.promise - j.dur))
            for ti, l in tls: m.AddHint(l, 1 if ti == h[1] and h[0] + j.dur <= j.promise else 0)
            for bi, l in bls: m.AddHint(l, 1 if bi == h[2] and h[0] + j.dur <= j.promise else 0)
        else:
            m.AddHint(o, 0)
    fx_t = {i: [] for i in range(len(plan.techs))}; fx_b = {i: [] for i in range(len(plan.bays))}
    hi = d1 * DAY
    for jid, (a, ti, bi) in plan.asg.items():
        e = a + plan._dur[jid]
        if e > lo and a < hi:
            fx_t[ti].append((a, e)); fx_b[bi].append((a, e))
    for res_list, ivm, fx in ((plan.techs, t_iv, fx_t), (plan.bays, b_iv, fx_b)):
        for i, r in enumerate(res_list):
            for a, b in _spans_for(r, d0, d1, fx[i]):
                ivm[i].append(m.NewFixedSizeIntervalVar(a, b - a, ""))
    for ivs in list(t_iv.values()) + list(b_iv.values()):
        if len(ivs) > 1: m.AddNoOverlap(ivs)
    m.Maximize(sum(obj))
    sv = cp_model.CpSolver(); p = sv.parameters
    p.max_deterministic_time = time_limit; p.max_time_in_seconds = time_limit * 4   # deterministic budget => reproducible plans
    p.num_workers = workers; p.random_seed = seed; p.repair_hint = True
    t0 = time.perf_counter(); st = sv.Solve(m)
    name = sv.StatusName(st)
    res = {"status": name, "n": len(cand), "seconds": round(time.perf_counter() - t0, 2), "sel": {}}
    if st not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return res
    res["bound"] = sv.BestObjectiveBound(); res["obj"] = sv.ObjectiveValue()
    if compact_s > 0:        # phase 2: keep the selected value, then pull jobs as early as possible (leaves room for spill-over/next day)
        best = int(sv.ObjectiveValue())
        m.Add(sum(obj) >= best)
        for j in cand:
            m.AddHint(on[j.id], sv.Value(on[j.id])); m.AddHint(S[j.id], sv.Value(S[j.id]))
            for ti, l in tl[j.id]: m.AddHint(l, sv.Value(l))
            for bi, l in bl[j.id]: m.AddHint(l, sv.Value(l))
        m.ClearObjective() if hasattr(m, "ClearObjective") else None
        m.Minimize(sum(S[j.id] - j.ready for j in cand))
        sv2 = cp_model.CpSolver(); q = sv2.parameters
        q.max_deterministic_time = compact_s; q.max_time_in_seconds = compact_s * 4; q.num_workers = workers; q.random_seed = seed; q.repair_hint = True
        st2 = sv2.Solve(m)
        if st2 in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            sv = sv2; res["compacted"] = True
    for j in cand:
        if sv.Value(on[j.id]):
            ti = next(i for i, l in tl[j.id] if sv.Value(l)); bi = next(i for i, l in bl[j.id] if sv.Value(l))
            res["sel"][j.id] = (sv.Value(S[j.id]), ti, bi)
    return res
