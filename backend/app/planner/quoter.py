from __future__ import annotations
import math, random
from dataclasses import replace
from .model import Job, DAY
from .dispatch import Plan

def actual_duration(j: Job, rng: random.Random, sigma: float = 0.30, p_complication: float = 0.04) -> int:
    """Mean-preserving lognormal overrun + 4% complications (x1.8). ASSUMPTION: no dealer duration data exists yet."""
    x = j.dur * math.exp(rng.gauss(-sigma * sigma / 2, sigma))
    if rng.random() < p_complication: x *= 1.8
    return max(10, round(x))

def quote_and_execute(jobs: list[Job], techs, bays, *, beta: float = 0.0, margin_min: int = 0, margin_frac: float = 0.0,
                      sigma: float = 0.30, seed: int = 11, extra_days: int = 4, mode: str = "atp") -> dict:
    """mode='atp': reserve slots on arrival with buffered duration; promise = reserved completion (stable, no displacement).
       mode='naive': advisor quotes the requested promise unchanged; slots are still gap-filled FIFO (no buffer)."""
    rng = random.Random(seed)
    plan = Plan(techs, bays)
    order = sorted([j for j in jobs if not j.blocked], key=lambda j: (j.ready, j.id))
    quoted: dict[str, int] = {}; planned: dict[str, tuple] = {}; refused = 0
    horizon = (max((j.day for j in order), default=0) + extra_days + 1) * DAY
    for j in order:
        jp = replace(j, dur=math.ceil(j.dur * (1 + beta))) if mode == "atp" else j
        slot = plan.best_slot(jp, limit=horizon)
        if slot is None: refused += 1; continue
        plan.place(jp, slot)
        planned[j.id] = slot
        quoted[j.id] = (slot[0] + jp.dur + margin_min + math.ceil(margin_frac * j.dur)) if mode == "atp" else j.promise
    # stochastic execution: right-shift on both resources, never earlier than planned start
    tf = [0] * len(techs); bf = [0] * len(bays); ends = {}; overtime = 0
    byid = {j.id: j for j in order}
    for jid in sorted(planned, key=lambda i: (planned[i][0], i)):
        a, ti, bi = planned[jid]; j = byid[jid]
        s = max(a, tf[ti], bf[bi]); e = s + actual_duration(j, rng, sigma)
        tf[ti] = bf[bi] = e; ends[jid] = e
        k = s // DAY
        overtime += max(0, e - (k * DAY + min(techs[ti].end, bays[bi].end)))
    n = len(order)
    kept_quote = sum(1 for i in ends if ends[i] <= quoted[i])
    kept_req = sum(1 for i in ends if ends[i] <= byid[i].promise)
    accepted_as_requested = sum(1 for i in quoted if quoted[i] <= byid[i].promise)
    delay = [max(0, quoted[i] - byid[i].promise) for i in quoted]
    delay.sort()
    return {"mode": mode, "beta": beta, "margin_min": margin_min, "margin_frac": margin_frac, "orders": n, "refused_beyond_horizon": refused,
            "quote_adherence_pct": round(100 * kept_quote / max(1, n), 2),
            "requested_promise_met_pct": round(100 * kept_req / max(1, n), 2),
            "quote_within_request_pct": round(100 * accepted_as_requested / max(1, n), 2),
            "mean_quote_vs_request_min": round(sum(delay) / max(1, len(delay)), 1),
            "p90_quote_vs_request_min": delay[int(.9 * (len(delay) - 1))] if delay else 0,
            "overtime_min_per_day": round(overtime / max(1, max(j.day for j in order) + 1), 1)}
