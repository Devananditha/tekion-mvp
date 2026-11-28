from __future__ import annotations
import time
from ortools.sat.python import cp_model
from .model import Job, DAY
from .dispatch import Plan

CAP = 720  # tardiness beyond 12h is not distinguished in the objective (documented in the guide)

def _obj_value(j: Job, end: int, big: int) -> int:
    return (big * j.w if end <= j.promise else 0) - j.w * min(CAP, max(0, end - j.promise))

def improve_window(plan: Plan, jobs: dict[str, Job], lo: int, hi: int, *, time_limit: float = 5.0, max_free: int = 170,
                   max_backlog: int = 30, seed: int = 7, max_tech_cands: int = 4) -> dict:
    """Large-neighbourhood step: re-optimise all jobs placed in [lo,hi) (+ a few backlog jobs) with everything else fixed.
    The incumbent is the hint and the acceptance test, so the result is never worse on the objective."""
    inc = [(jid, a) for jid, (a, _, _) in plan.asg.items() if lo <= a < hi]
    free = [jobs[jid] for jid, _ in inc]
    backlog = sorted((jobs[jid] for jid, (a, _, _) in plan.asg.items() if a >= hi and jobs[jid].ready < hi),
                     key=lambda j: (j.promise, j.id))[:max_backlog]
    free = (free + backlog)[:max_free + max_backlog]
    if len(free) < 2:
        return {"status": "SKIPPED", "free": len(free)}
    fid = {j.id for j in free}
    big = sum(j.w for j in free) * CAP + 1
    hi2 = max(hi, max(plan.asg[j.id][0] + j.dur for j in free))
    m = cp_model.CpModel()
    S, tech_lits, bay_lits = {}, {}, {}
    t_iv = {i: [] for i in range(len(plan.techs))}; b_iv = {i: [] for i in range(len(plan.bays))}
    for j in free:
        et, eb = plan.elig(j)
        a0, ti_inc, bi_inc = plan.asg[j.id]
        if len(et) > max_tech_cands:      # technicians are rarely binding: keep incumbent + least-loaded alternatives
            extra = [i for i in et if i != ti_inc][:max_tech_cands - 1]
            et = [ti_inc] + extra
        s = m.NewIntVar(max(j.ready, lo), hi2 - j.dur, f"s{j.id}")
        S[j.id] = s
        tl, bl = [], []
        for ti in et:
            lit = m.NewBoolVar(f"t{j.id}_{ti}"); tl.append((ti, lit))
            t_iv[ti].append(m.NewOptionalFixedSizeIntervalVar(s, j.dur, lit, f"ti{j.id}_{ti}"))
        for bi in eb:
            lit = m.NewBoolVar(f"b{j.id}_{bi}"); bl.append((bi, lit))
            b_iv[bi].append(m.NewOptionalFixedSizeIntervalVar(s, j.dur, lit, f"bi{j.id}_{bi}"))
        m.AddExactlyOne([l for _, l in tl]); m.AddExactlyOne([l for _, l in bl])
        tech_lits[j.id], bay_lits[j.id] = tl, bl
        a, ti0, bi0 = plan.asg[j.id]
        m.AddHint(s, a)
        for ti, l in tl: m.AddHint(l, 1 if ti == ti0 else 0)
        for bi, l in bl: m.AddHint(l, 1 if bi == bi0 else 0)
    d0, d1 = lo // DAY, hi2 // DAY + 1
    fixed_t = {i: [] for i in range(len(plan.techs))}; fixed_b = {i: [] for i in range(len(plan.bays))}
    for jid, (a, ti, bi) in plan.asg.items():
        if jid in fid: continue
        e = a + jobs[jid].dur
        if e > lo and a < hi2:
            fixed_t[ti].append((a, e)); fixed_b[bi].append((a, e))
    def add_union(ivs, spans):
        spans = sorted((max(a, lo), min(b, hi2)) for a, b in spans if b > lo and a < hi2)
        cur = None
        for a, b in spans:
            if cur and a <= cur[1]: cur[1] = max(cur[1], b)
            else:
                if cur: ivs.append(m.NewFixedSizeIntervalVar(cur[0], cur[1] - cur[0], "fx"))
                cur = [a, b]
        if cur: ivs.append(m.NewFixedSizeIntervalVar(cur[0], cur[1] - cur[0], "fx"))
    for res_list, ivmap, fixed in ((plan.techs, t_iv, fixed_t), (plan.bays, b_iv, fixed_b)):
        for i, r in enumerate(res_list):
            spans = list(r.blocks) + fixed[i]
            for d in range(d0, d1):
                spans += [(d * DAY, d * DAY + r.start), (d * DAY + r.end, (d + 1) * DAY)]
            add_union(ivmap[i], spans)
    for ivs in list(t_iv.values()) + list(b_iv.values()):
        if len(ivs) > 1: m.AddNoOverlap(ivs)
    terms = []
    for j in free:
        on = m.NewBoolVar(f"on{j.id}")
        l0 = m.NewIntVar(0, 10**6, f"r{j.id}")
        late = m.NewIntVar(0, CAP, f"l{j.id}")
        m.AddMaxEquality(l0, [S[j.id] + j.dur - j.promise, 0])
        m.AddMinEquality(late, [l0, CAP])
        m.Add(S[j.id] + j.dur <= j.promise).OnlyEnforceIf(on)
        e0 = plan.asg[j.id][0] + j.dur
        m.AddHint(on, 1 if e0 <= j.promise else 0); m.AddHint(l0, max(0, e0 - j.promise)); m.AddHint(late, min(CAP, max(0, e0 - j.promise)))
        terms.append(big * j.w * on - j.w * late)
    m.Maximize(sum(terms))
    sv = cp_model.CpSolver()
    sv.parameters.max_time_in_seconds = time_limit; sv.parameters.num_workers = 1; sv.parameters.random_seed = seed; sv.parameters.repair_hint = True; sv.parameters.hint_conflict_limit = 50
    t0 = time.perf_counter()
    st = sv.Solve(m)
    out = {"status": sv.StatusName(st), "free": len(free), "seconds": round(time.perf_counter() - t0, 2), "improved": False}
    if st not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return out
    inc_obj = sum(_obj_value(j, plan.asg[j.id][0] + j.dur, big) for j in free)
    new = {}
    for j in free:
        a = sv.Value(S[j.id])
        ti = next(i for i, l in tech_lits[j.id] if sv.Value(l)); bi = next(i for i, l in bay_lits[j.id] if sv.Value(l))
        new[j.id] = (a, ti, bi)
    new_obj = sum(_obj_value(j, new[j.id][0] + j.dur, big) for j in free)
    out.update(incumbent_objective=inc_obj, new_objective=new_obj, bound=sv.BestObjectiveBound())
    if new_obj > inc_obj:
        for j in free: plan.remove(j)
        for j in free: plan.place(j, new[j.id])
        out["improved"] = True
    return out


def rolling_improve(plan: Plan, jobs_list: list[Job], *, window_days: int = 2, step_days: int = 1, time_limit: float = 5.0,
                    max_windows: int | None = None) -> dict:
    jobs = {j.id: j for j in jobs_list}
    last = max((a for a, _, _ in plan.asg.values()), default=0) // DAY
    log, d, n = [], 0, 0
    while d <= last and (max_windows is None or n < max_windows):
        r = improve_window(plan, jobs, d * DAY, (d + window_days) * DAY, time_limit=time_limit)
        r["window_day"] = d; log.append(r); d += step_days; n += 1
    return {"windows": log, "improved_windows": sum(1 for r in log if r.get("improved")),
            "status_counts": {k: sum(1 for r in log if r["status"] == k) for k in {r["status"] for r in log}}}
