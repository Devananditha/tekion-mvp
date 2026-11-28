from __future__ import annotations
from .model import Job, Tech, Bay, DAY, eligible_techs, eligible_bays

def ceilings(jobs, techs, bays):
    """Per-order oracle: a promise is attainable only if the job is schedulable, eligible resources exist, and even an
    empty shop finishes it by the promise (first shift slot at/after ready). Capacity can only lower this further."""
    ok = 0
    for j in jobs:
        if j.blocked: continue
        et, eb = eligible_techs(j, techs), eligible_bays(j, bays)
        if not et or not eb: continue
        best = None
        for ti in et:
            for bi in eb:
                lo = max(techs[ti].start, bays[bi].start); hi = min(techs[ti].end, bays[bi].end)
                k, m = divmod(j.ready, DAY)
                s = j.ready if lo <= m and m + j.dur <= hi else (k * DAY + lo if m < lo else (k + 1) * DAY + lo)
                if best is None or s < best: best = s
        if best is not None and best + j.dur <= j.promise: ok += 1
    return ok

def evaluate(jobs: list[Job], techs, bays, asg: dict, ceiling_count: int | None = None) -> dict:
    N = len(jobs); byid = {j.id: j for j in jobs}
    sched = [(byid[i], a + byid[i].dur) for i, (a, _, _) in asg.items()]
    on = [j for j, e in sched if e <= j.promise]
    late = [(e - j.promise) for j, e in sched if e > j.promise]
    wlate = sum(max(0, e - j.promise) * j.w for j, e in sched)
    blocked = sum(1 for j in jobs if j.blocked)
    feas_ids = {j.id for j in jobs if not j.blocked and j.ready + j.dur <= j.promise}
    feas_on = sum(1 for j, e in sched if j.id in feas_ids and e <= j.promise)
    days = max((j.day for j in jobs), default=0) + 1
    bay_busy = sum(j.dur for j, _ in sched)
    late.sort()
    p90 = late[int(0.9 * (len(late) - 1))] if late else 0
    pri_on = {}
    for pr, w in (("CRITICAL", 10), ("HIGH", 3), ("NORMAL", 1)):
        tot = [j for j in jobs if j.w == w and not j.blocked]
        pri_on[pr] = round(100 * sum(1 for j, e in sched if j.w == w and e <= j.promise) / max(1, len(tot)), 2)
    out = {
        "orders": N, "blocked_orders": blocked, "assigned_pct": round(100 * len(sched) / max(1, N), 2),
        "on_time_all_pct": round(100 * len(on) / max(1, N), 2),
        "on_time_schedulable_pct": round(100 * len(on) / max(1, N - blocked), 2),
        "feasible_at_arrival_pct_of_all": round(100 * len(feas_ids) / max(1, N), 2),
        "on_time_feasible_cohort_pct": round(100 * feas_on / max(1, len(feas_ids)), 2),
        "weighted_late_min": int(wlate), "p90_lateness_min": int(p90),
        "bay_util_pct": round(100 * bay_busy / max(1, len(bays) * (bays[0].end - bays[0].start) * days), 2),
        "weighted_on_time_pct": round(100 * sum(j.w for j, e in sched if e <= j.promise) / max(1, sum(j.w for j in jobs)), 2),
        "on_time_by_priority_pct": pri_on,
    }
    if ceiling_count is not None:
        out["hard_ceiling_all_pct"] = round(100 * ceiling_count / max(1, N), 2)
        out["attainment_of_ceiling_pct"] = round(100 * len(on) / max(1, ceiling_count), 2)
    return out
