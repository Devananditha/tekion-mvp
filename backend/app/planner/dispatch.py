from __future__ import annotations
from typing import Callable
from .model import Job, Tech, Bay, eligible_techs, eligible_bays, DAY
from .timeline import Timeline, INF

# ---------------- priority keys (lower sorts first) ----------------
def k_fifo(j, ctx): return (j.ready, j.id)
def k_edd(j, ctx): return (j.promise, j.id)
def k_slack(j, ctx): return (j.promise - j.ready - j.dur, j.ready, j.id)
def k_wedd(j, ctx): return (j.promise / j.w, j.id)
def k_mcf(j, ctx):  # most-constrained-first, then slack
    return (ctx["nel"][j.id], j.promise - j.ready - j.dur, j.id)
def k_atc(j, ctx):
    """Apparent-tardiness-cost style: weight / duration discounted by slack."""
    slack = max(0, j.promise - j.ready - j.dur)
    return (-(j.w / j.dur) * (2.718281828 ** (-slack / 90.0)), j.id)

POLICIES: dict[str, Callable] = {"FIFO": k_fifo, "EDD": k_edd, "SLACK": k_slack, "WEDD": k_wedd, "MCF": k_mcf, "ATC": k_atc}


class Plan:
    """Resource timelines + assignments. Supports incremental insertion (quote/dispatch) and removal."""
    def __init__(self, techs: list[Tech], bays: list[Bay]):
        self.techs, self.bays = techs, bays
        self.tt = [Timeline(t.start, t.end, t.blocks) for t in techs]
        self.bt = [Timeline(b.start, b.end, b.blocks) for b in bays]
        self.asg: dict[str, tuple[int, int, int]] = {}   # job id -> (start, tech idx, bay idx)
        self._cache: dict = {}
        self.jidx: dict[str, int] = {}        # job id -> small int stored in the timelines (enables blocker lookup)
        self.jname: list[str] = []
        self._dur: dict[str, int] = {}

    def elig(self, j: Job):
        key = (j.tech_req, j.equip_req, j.lift, j.dur)
        v = self._cache.get(key)
        if v is None:
            v = (eligible_techs(j, self.techs), eligible_bays(j, self.bays))
            self._cache[key] = v
        return v

    def best_slot(self, j: Job, ready: int | None = None, eps: int = 15, limit: int = INF):
        """Earliest joint (tech,bay) slot; among candidates within eps minutes of the earliest that do not
        turn an on-time job late, prefer the least flexible resources (protects scarce specialists)."""
        et, eb = self.elig(j)
        if not et or not eb:
            return None
        r = j.ready if ready is None else max(j.ready, ready)
        d = j.dur
        tl = sorted((self.tt[i].next_fit(r, d, limit), i) for i in et)
        bl = sorted((self.bt[i].next_fit(r, d, limit), i) for i in eb)
        if tl[0][0] >= INF or bl[0][0] >= INF:
            return None
        cands = []
        best = INF
        for t1, ti in tl:
            if t1 > best + eps or t1 >= INF:
                break
            for b1, bi in bl:
                lb = max(t1, b1)
                if lb > best + eps or b1 >= INF:
                    break
                t = lb
                while True:
                    a = self.tt[ti].next_fit(t, d, limit)
                    if a >= INF: break
                    b = self.bt[bi].next_fit(a, d, limit)
                    if b == a or b >= INF: break
                    t = b
                if a >= INF or b != a:
                    continue
                cands.append((a, ti, bi))
                if a < best:
                    best = a
        if not cands:
            return None
        pool = [c for c in cands if c[0] <= best + eps]
        if best + d <= j.promise:
            pool = [c for c in pool if c[0] + d <= j.promise] or pool
        pool.sort(key=lambda c: (self.techs[c[1]].flex + self.bays[c[2]].flex, c[0]))
        # never trade more than eps minutes for flexibility
        return pool[0]

    def place(self, j: Job, slot):
        a, ti, bi = slot
        k = self.jidx.get(j.id)
        if k is None:
            k = self.jidx[j.id] = len(self.jname); self.jname.append(j.id)
        self.tt[ti].book(a, a + j.dur, k); self.bt[bi].book(a, a + j.dur, k)
        self.asg[j.id] = (a, ti, bi); self._dur[j.id] = j.dur

    def remove(self, j: Job):
        a, ti, bi = self.asg.pop(j.id)
        self.tt[ti].unbook(a, a + j.dur); self.bt[bi].unbook(a, a + j.dur)


def schedule(jobs: list[Job], techs: list[Tech], bays: list[Bay], policy: str = "FIFO", *, gap_fill: bool = True,
             rollover: bool = True, promise_first: bool = False, eps: int = 15, max_extra_days: int = 6,
             plan: Plan | None = None) -> Plan:
    """Serial schedule generation. gap_fill=False reproduces the v1 'pointer' behaviour (resource only moves forward)."""
    plan = plan or Plan(techs, bays)
    todo = [j for j in jobs if not j.blocked]
    ctx = {"nel": {}}
    for j in todo:
        et, eb = plan.elig(j)
        ctx["nel"][j.id] = len(et) * len(eb)
    key = POLICIES[policy]
    last_day = max((j.day for j in todo), default=0)
    horizon = (last_day + max_extra_days + 1) * DAY
    todo.sort(key=lambda j: key(j, ctx))
    passes = [todo]
    if promise_first:
        feas = [j for j in todo if j.ready + j.dur <= j.promise]
        rest = [j for j in todo if j.ready + j.dur > j.promise]
        passes = [feas, rest]
    pointer_t = {}; pointer_b = {}
    for batch in passes:
        deferred = []
        for j in batch:
            if not gap_fill:
                slot = _pointer_slot(plan, j, pointer_t, pointer_b, rollover, horizon)
            else:
                slot = plan.best_slot(j, limit=horizon if rollover else (j.day + 1) * DAY, eps=eps)
            if slot is None:
                continue
            if promise_first and batch is passes[0] and len(passes) == 2 and slot[0] + j.dur > j.promise:
                deferred.append(j); continue          # would be late anyway: schedule after all feasible ones
            plan.place(j, slot)
            if not gap_fill:
                pointer_t[slot[1]] = slot[0] + j.dur; pointer_b[slot[2]] = slot[0] + j.dur
        if deferred:
            passes[1] = deferred + passes[1]
    return plan


def _pointer_slot(plan, j, pt, pb, rollover, horizon):
    """Legacy semantics: a resource can only be used after its last booked job (no backfilling)."""
    et, eb = plan.elig(j)
    best = None
    for ti in et:
        for bi in eb:
            r = max(j.ready, pt.get(ti, 0), pb.get(bi, 0))
            t = r
            while True:
                a = plan.tt[ti].next_fit(t, j.dur, horizon)
                if a >= INF: break
                b = plan.bt[bi].next_fit(a, j.dur, horizon)
                if b == a or b >= INF: break
                t = b
            if a >= INF or b != a or (not rollover and a // DAY != j.day):
                continue
            c = (a, ti, bi)
            if best is None or c < best:
                best = c
    return best
