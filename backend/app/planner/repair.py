"""Ejection-chain ruin-and-recreate repair (Engine B).

Why it exists: promise-first EDD (Engine A) is a one-pass greedy. It cannot see that evicting one *loose* job from a
bay/technician slot lets a *tight* job make its promise (the Moore-Hodgson insight for 1||sum U_j, lifted to
parallel specialised resources). This engine finds such trades and accepts them only on strict objective gain,
so it can never make the constructive plan worse."""
from __future__ import annotations
from bisect import bisect_right
from .model import Job, DAY
from .dispatch import Plan
from .timeline import INF

_BIAS = {"bias": 0.0}      # 0 = pure on-time count; >0 adds priority preference (value = 1 + bias*(w-1)/9)


def set_bias(b: float) -> None:
    _BIAS["bias"] = b


def value(j: Job) -> float:
    return 1.0 + _BIAS["bias"] * (j.w - 1) / 9.0


def _on(j: Job, plan: Plan) -> bool:
    a = plan.asg.get(j.id)
    return a is not None and a[0] + j.dur <= j.promise


def _late(j: Job, plan: Plan) -> int:
    a = plan.asg.get(j.id)
    return 10**5 if a is None else max(0, a[0] + j.dur - j.promise)


def _starts(plan: Plan, j: Job, bi: int, horizon: int) -> list[int]:
    """Left-justified candidate starts on bay bi inside [ready, promise-dur]."""
    lo, hi = j.ready, j.promise - j.dur
    if hi < lo:
        return []
    bt = plan.bt[bi]
    c = {lo, hi}
    i = max(0, bisect_right(bt.s, lo) - 1)
    while i < len(bt.s) and bt.s[i] <= hi:
        if lo <= bt.e[i] <= hi:
            c.add(bt.e[i])
        i += 1
    out = []
    for t in sorted(c):
        k, m = divmod(t, DAY); b = plan.bays[bi]
        if m < b.start: t = k * DAY + b.start
        elif m + j.dur > b.end: t = (k + 1) * DAY + b.start
        if lo <= t <= hi and bt.in_hours(t, j.dur): out.append(t)
    return sorted(set(out))


def try_insert(plan: Plan, j: Job, byid: dict, *, tries: int = 6, horizon: int = INF) -> bool:
    et, eb = plan.elig(j)
    if not et or not eb:
        return False
    d, vj = j.dur, value(j)
    cands = []
    for bi in eb:
        for s in _starts(plan, j, bi, horizon):
            bb = plan.bt[bi].overlapping(s, s + d)
            if any(x[2] < 0 for x in bb):
                continue
            bcost = {x[2]: x for x in bb}
            best = None
            for ti in et:
                if not plan.tt[ti].in_hours(s, d):
                    continue
                tb = plan.tt[ti].overlapping(s, s + d)
                if any(x[2] < 0 for x in tb):
                    continue
                ids = (set(bcost) | {x[2] for x in tb}) - {plan.jidx.get(j.id, -9)}
                cost = 0.0
                for k in ids:
                    b = byid.get(plan.jname[k])
                    if b is None:           # frozen (already started) work is immovable
                        cost = 1e9
                        break
                    if _on(b, plan):
                        cost += value(b)
                    cost += 0.001
                if best is None or cost < best[0]:
                    best = (cost, ti, ids)
            if best and best[0] < vj:
                cands.append((best[0], s, bi, best[1], best[2]))
    cands.sort(key=lambda c: (c[0], c[1]))
    seen = set()
    n = 0
    for cost, s, bi, ti, ids in cands:
        key = frozenset(ids)
        if key in seen:
            continue
        seen.add(key); n += 1
        if n > tries:
            break
        victims = [byid[plan.jname[k]] for k in ids if plan.jname[k] in plan.asg]
        before = {v.id: plan.asg[v.id] for v in victims}
        v_before = sum(value(v) for v in victims if _on(v, plan)) + (vj if _on(j, plan) else 0)
        l_before = sum(_late(v, plan) * v.w for v in victims) + (_late(j, plan) * j.w)
        had_j = j.id in plan.asg
        old_j = plan.asg.get(j.id)
        if had_j:
            plan.remove(j)
        for v in victims:
            plan.remove(v)
        plan.place(j, (s, ti, bi))
        for v in sorted(victims, key=lambda x: (x.promise, x.id)):
            slot = plan.best_slot(v, limit=horizon)
            if slot is not None:
                plan.place(v, slot)
        v_after = sum(value(v) for v in victims if _on(v, plan)) + vj
        l_after = sum(_late(v, plan) * v.w for v in victims) + 0
        if v_after > v_before + 1e-9 or (abs(v_after - v_before) < 1e-9 and l_after < l_before):
            return True
        plan.remove(j)
        for v in victims:
            if v.id in plan.asg:
                plan.remove(v)
        if had_j:
            plan.place(j, old_j)
        for v in victims:
            plan.place(v, before[v.id])
    return False


def repair(plan: Plan, jobs: list[Job], *, rounds: int = 4, tries: int = 6, horizon: int = INF) -> dict:
    byid = {j.id: j for j in jobs}
    for j in jobs:                                   # make sure every placed job has a timeline index
        if j.id in plan.asg and j.id not in plan.jidx:
            raise ValueError("plan must be built with this Plan class (jidx missing)")
    total = 0; log = []
    for r in range(rounds):
        todo = sorted((j for j in jobs if not j.blocked and j.ready + j.dur <= j.promise and not _on(j, plan)),
                      key=lambda j: (j.promise, j.id))
        fixed = 0
        for j in todo:
            if try_insert(plan, j, byid, tries=tries, horizon=horizon):
                fixed += 1
        log.append({"round": r, "candidates": len(todo), "fixed": fixed}); total += fixed
        if not fixed:
            break
    return {"fixed": total, "rounds": log}
