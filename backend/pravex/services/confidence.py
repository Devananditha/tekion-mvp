"""Promise Confidence: the probability that each customer promise is kept by the current plan.

A plan is a point estimate. Parts arrive somewhere between their P50 and P90 quote, and jobs run
shorter or longer than book time. This module replays the plan many times with sampled part arrivals
and job durations and keeps every scheduling rule the plan already obeys:

  * a job starts no earlier than its planned start, its part arrival, its predecessor jobs, and the
    moment its technician and its bay are free (the plan's dispatch order is kept);
  * completed jobs are fixed; in-progress jobs keep their start and sample only their duration;
  * a job the plan carries over to tomorrow means the promise is already broken (probability 0), and a
    sampled job that would run more than ``overrun_grace_min`` past its technician's shift end or the
    workshop's close is not finished today in that simulated day.

The result per repair order is P(on time), P50/P90 finish and the main reason for the risk. Promises
the plan still shows as on time but whose probability is below the watch threshold are the
**early-warning list**: PRAVEX can protect them before they break (``protect_plan_snapshot``).

Uncertainty model (tenant configuration, to be calibrated from DMS clock-in history in a pilot):
  * part arrival: log-normal through the supplier's P50 and P90 quotes;
  * job duration: log-normal with median = book time and P90 = book time x ``duration_p90_ratio``.
Everything here is read-only: it never changes state and never calls the planner.
"""

from __future__ import annotations

import math
import time
import zlib
from dataclasses import dataclass
from typing import Any

import numpy as np

from pravex.domain.models import Operation, OperationState, RooftopSnapshot

Z90 = 1.2815515655446004


@dataclass(frozen=True)
class ConfidenceModel:
    samples: int = 600
    duration_median_ratio: float = 1.0  # actual / book time; 1.0 until calibrated from clock-in history
    duration_p90_ratio: float = 1.25
    part_spread_scale: float = 1.0  # observed (arrival - quoted P50) at P90 / (quoted P90 - quoted P50)
    overrun_grace_min: int = 30  # a technician finishes the job in hand up to this long past shift end
    part_default_spread_min: int = 45  # inventory with only a ready time: assumed P90 - P50
    watch_threshold: float = 0.80
    seed: int = 20261204


def _z(seed: int, key: str, n: int) -> np.ndarray:
    """Standard normals tied to an entity id, so every candidate plan sees the same simulated days
    (common random numbers): comparisons between plans are then not noise."""
    out: np.ndarray = np.random.default_rng([seed, zlib.crc32(key.encode())]).standard_normal(n)
    return out


def _lognormal(z: np.ndarray, p50: float, p90: float) -> np.ndarray:
    p50 = max(1.0, p50)
    p90 = max(p50 * 1.0001, p90)
    sigma = math.log(p90 / p50) / Z90
    out: np.ndarray = p50 * np.exp(sigma * z)
    return out


Sampler = Any  # (key, p50, p90, n) -> np.ndarray, used by evaluations to swap in a different "reality"


def simulate_plan(
    snap: RooftopSnapshot,
    ops: list[Operation] | tuple[Operation, ...],
    model: ConfidenceModel | None = None,
    *,
    duration_sampler: Sampler | None = None,
    arrival_sampler: Sampler | None = None,
) -> dict[str, Any]:
    """Monte Carlo replay of a plan. Returns per-RO finish samples summarised, plus totals."""
    m = model or ConfidenceModel()
    seed = m.seed + snap.state_version
    n = m.samples
    now = float(snap.now_min)
    inv = {p.part_id: p for p in snap.parts}
    cal = snap.calendar
    horizon = float(cal.overtime_close_min if cal.overtime_approved else cal.close_min)
    shift_end = {t.tech_id: float(t.available_to) for t in snap.technicians}

    # one arrival sample per part, shared by every job that uses it (common supply)
    arrival: dict[str, np.ndarray] = {}
    for op in ops:
        for r in op.required_parts:
            if r.part_id in arrival:
                continue
            if r.eta_p90_min is not None:
                p90 = float(r.eta_p90_min)
                p50 = float(r.eta_p50_min) if r.eta_p50_min is not None else max(now, p90 - m.part_default_spread_min)
            elif r.part_id in inv:
                ready_at = float(inv[r.part_id].ready_at_min)
                if ready_at <= now:
                    arrival[r.part_id] = np.full(n, now)
                    continue
                p50, p90 = ready_at, ready_at + m.part_default_spread_min
            else:
                arrival[r.part_id] = np.full(n, 10.0**6)
                continue
            if p90 <= now:
                arrival[r.part_id] = np.full(n, now)
                continue
            # sample the remaining wait (time from now), not the clock time
            if arrival_sampler is not None:
                wait = arrival_sampler("part:" + r.part_id, max(1.0, p50 - now), max(2.0, p90 - now), n)
            else:
                w50 = max(1.0, p50 - now)
                wait = _lognormal(_z(seed, "part:" + r.part_id, n), w50, max(w50 + 1.0, w50 + m.part_spread_scale * max(1.0, p90 - p50)))
            arrival[r.part_id] = now + wait

    scheduled = [o for o in ops if o.start_min is not None and o.end_min is not None and o.state != OperationState.CANCELLED]
    carried_ros = {o.ro_id for o in ops if o.state == OperationState.PENDING and (o.start_min is None or o.end_min is None)}
    order = sorted(scheduled, key=lambda o: (o.start_min or 0, o.op_id))
    end: dict[str, np.ndarray] = {}
    tech_free: dict[str, np.ndarray] = {}
    bay_free: dict[str, np.ndarray] = {}
    part_wait: dict[str, np.ndarray] = {}  # extra start delay caused by parts, per RO (for the driver)
    labour_slip: dict[str, np.ndarray] = {}
    for o in order:
        assert o.start_min is not None and o.end_min is not None
        if o.state == OperationState.COMPLETED:
            e = np.full(n, float(o.end_min))
        else:
            start = np.full(n, float(o.start_min))
            if o.state == OperationState.PENDING:
                ready = np.full(n, max(now, float(o.start_min)))
                pw = np.zeros(n)
                for r in o.required_parts:
                    a = arrival.get(r.part_id)
                    if a is not None:
                        pw = np.maximum(pw, a - ready)
                        ready = np.maximum(ready, a)
                for d in o.depends_on:
                    if d in end:
                        ready = np.maximum(ready, end[d])
                if o.tech_id in tech_free:
                    ready = np.maximum(ready, tech_free[o.tech_id])
                if o.bay_id in bay_free:
                    ready = np.maximum(ready, bay_free[o.bay_id])
                start = ready
                part_wait[o.ro_id] = np.maximum(part_wait.get(o.ro_id, np.zeros(n)), pw)
            if duration_sampler is not None:
                dur = duration_sampler("op:" + o.op_id, float(o.duration_min), float(o.duration_min) * m.duration_p90_ratio, n)
            else:
                dur = _lognormal(_z(seed, "op:" + o.op_id, n), float(o.duration_min) * m.duration_median_ratio, float(o.duration_min) * m.duration_p90_ratio)
            if o.state == OperationState.IN_PROGRESS:
                # only the remaining part of the job is uncertain
                done = max(0.0, now - float(o.start_min))
                dur = np.maximum(dur, done + 1.0)
            e = start + dur
            limit = min(horizon, shift_end.get(o.tech_id or "", horizon)) + m.overrun_grace_min
            e = np.where(e > limit, np.inf, e)  # not finished today in that simulated day
            labour_slip[o.ro_id] = labour_slip.get(o.ro_id, np.zeros(n)) + (dur - o.duration_min)
        end[o.op_id] = e
        if o.tech_id:
            tech_free[o.tech_id] = e
        if o.bay_id:
            bay_free[o.bay_id] = e

    finish: dict[str, np.ndarray] = {}
    planned: dict[str, int] = {}
    for o in scheduled:
        finish[o.ro_id] = np.maximum(finish.get(o.ro_id, np.zeros(n)), end[o.op_id])
        planned[o.ro_id] = max(planned.get(o.ro_id, 0), o.end_min or 0)
    return {"finish": finish, "planned": planned, "carried": carried_ros, "part_wait": part_wait, "labour_slip": labour_slip, "n": n}


def calibrate(
    duration_ratios: list[float], part_lateness: list[tuple[float, float, float]] | None = None, base: ConfidenceModel | None = None
) -> ConfidenceModel:
    """Fit the uncertainty model to a rooftop's own history (the pilot onboarding step).

    ``duration_ratios``: actual / book time for completed jobs (from DMS clock-in records).
    ``part_lateness``: (quoted P50, quoted P90, actual arrival) for received parts, as minutes.
    """
    b = base or ConfidenceModel()
    r = np.asarray(duration_ratios, dtype=float)
    med = float(np.median(r)) if r.size else b.duration_median_ratio
    p90 = float(np.percentile(r, 90)) if r.size else b.duration_p90_ratio
    scale = b.part_spread_scale
    if part_lateness:
        k = [(a - q50) / max(1.0, q90 - q50) for q50, q90, a in part_lateness]
        scale = max(0.5, float(np.percentile(np.asarray(k), 90)))
    from dataclasses import replace

    return replace(b, duration_median_ratio=round(med, 3), duration_p90_ratio=round(max(p90, med * 1.01), 3), part_spread_scale=round(scale, 3))


def promise_confidence(
    snap: RooftopSnapshot, ops: list[Operation] | tuple[Operation, ...] | None = None, model: ConfidenceModel | None = None
) -> dict[str, Any]:
    """P(on time) for every open promise under the given plan (default: the current plan)."""
    m = model or ConfidenceModel()
    plan = list(ops) if ops is not None else list(snap.operations)
    sim = simulate_plan(snap, plan, m)
    rows: list[dict[str, Any]] = []
    by_ro: dict[str, list[Operation]] = {}
    for o in plan:
        if o.state != OperationState.CANCELLED:
            by_ro.setdefault(o.ro_id, []).append(o)
    for ro in snap.repair_orders:
        mine = by_ro.get(ro.ro_id, [])
        if not mine or all(o.state == OperationState.COMPLETED for o in mine):
            continue
        if ro.ro_id in sim["carried"]:
            rows.append(
                {
                    "ro_id": ro.ro_id,
                    "promise_min": ro.promise_min,
                    "planned_finish_min": None,
                    "p_on_time": 0.0,
                    "p50_finish_min": None,
                    "p90_finish_min": None,
                    "planned_on_time": False,
                    "band": "BROKEN",
                    "driver": "carried over to tomorrow by the plan",
                    "priority": ro.priority,
                }
            )
            continue
        f = sim["finish"].get(ro.ro_id)
        if f is None:
            continue
        p = float(np.mean(f <= ro.promise_min))
        planned_finish = sim["planned"][ro.ro_id]
        planned_ok = planned_finish <= ro.promise_min
        pw = float(np.mean(sim["part_wait"].get(ro.ro_id, np.zeros(1))))
        ls = float(np.mean(sim["labour_slip"].get(ro.ro_id, np.zeros(1))))
        fin = f[np.isfinite(f)]
        upstream = (float(np.mean(fin)) if fin.size else float(planned_finish)) - planned_finish - max(0.0, pw) - max(0.0, ls)
        drivers = sorted(
            [(pw, "part may arrive late"), (ls, "labour may overrun book time"), (upstream, "earlier jobs on the same technician or bay may overrun")],
            reverse=True,
        )
        band = "BROKEN" if not planned_ok else ("AT_RISK" if p < m.watch_threshold else "LIKELY")
        rows.append(
            {
                "ro_id": ro.ro_id,
                "promise_min": ro.promise_min,
                "planned_finish_min": planned_finish,
                "p_on_time": round(p, 3),
                "p50_finish_min": _pct(f, 50),
                "p90_finish_min": _pct(f, 90),
                "planned_on_time": planned_ok,
                "band": band,
                "driver": drivers[0][1] if drivers[0][0] > 1.0 else "low uncertainty",
                "priority": ro.priority,
            }
        )
    rows.sort(key=lambda r: (r["p_on_time"], -r["priority"], r["ro_id"]))
    open_rows = [r for r in rows if r["band"] != "BROKEN"]
    expected_kept = sum(r["p_on_time"] for r in rows)
    return {
        "state_version": snap.state_version,
        "now_min": snap.now_min,
        "samples": m.samples,
        "watch_threshold": m.watch_threshold,
        "promises": rows,
        "summary": {
            "open_promises": len(rows),
            "planned_on_time": len(open_rows),
            "at_risk": sum(1 for r in rows if r["band"] == "AT_RISK"),
            "already_broken": sum(1 for r in rows if r["band"] == "BROKEN"),
            "expected_kept": round(expected_kept, 1),
            "expected_broken": round(len(rows) - expected_kept, 1),
        },
        "model": {
            "part_arrival": "log-normal through supplier P50/P90",
            "duration": f"log-normal, median = {m.duration_median_ratio:.2f} x book time, P90 = {m.duration_p90_ratio:.2f} x book time",
            "label": "modelled uncertainty on synthetic data; calibrate from DMS clock-in history in a pilot",
        },
    }


def _pct(f: np.ndarray, q: float) -> int | None:
    v = float(np.percentile(f, q, method="inverted_cdf"))
    return None if not math.isfinite(v) else int(v)


def watch_list(conf: dict[str, Any]) -> list[dict[str, Any]]:
    """Promises the plan still keeps on paper but which are below the watch threshold."""
    return [r for r in conf["promises"] if r["band"] == "AT_RISK"]


def expected_kept(snap: RooftopSnapshot, ops: list[Operation] | tuple[Operation, ...], model: ConfidenceModel | None = None) -> float:
    """Expected number of today's open promises kept by a plan (fast path for search)."""
    sim = simulate_plan(snap, ops, model)
    total = 0.0
    open_ros = {o.ro_id for o in ops if o.state != OperationState.COMPLETED}
    for ro in snap.repair_orders:
        if ro.ro_id in sim["carried"]:
            continue
        f = sim["finish"].get(ro.ro_id)
        if f is not None and ro.ro_id in open_ros:
            total += float(np.mean(f <= ro.promise_min))
    return total


@dataclass
class ProtectResult:
    ops: list[Operation]
    sourcing: dict[str, Any]
    expected_kept_before: float
    expected_kept_after: float
    extra_cost_usd: float
    evaluations: int
    moves: list[str]


def robust_protect(
    snap: RooftopSnapshot, weights: Any, *, budget_s: float = 3.6, usd_per_expected_promise: float | None = None, model: ConfidenceModel | None = None
) -> ProtectResult | None:
    """Search for the plan that keeps the most promises *in expectation*, not just on paper.

    Starting from the current plan, the planner's CP-SAT neighbourhood search re-solves small groups of
    repair orders against promises that are due earlier by part or all of their risk margin, so it
    builds slack in front of the weak promises without re-dispatching the whole day. Every candidate is
    replayed on the same simulated days (common random numbers) and is accepted only if it breaks no
    promise the current plan keeps on paper and its score = expected promises kept - extra modelled
    cost / ``usd_per_expected_promise`` beats the current plan. Returns None when nothing improves.
    """
    from pravex.planning.economics import economic_cost
    from pravex.planning.hybrid import PlanCandidate, decision_parts, lns_cpsat

    m = model or ConfidenceModel()  # the same simulated days the API reports, so the gain found is the gain shown
    if usd_per_expected_promise is None:
        # what one broken promise costs in the economic model: a capped lateness at the default rate plus an overnight carry
        usd_per_expected_promise = weights.lateness_cap_min * 2.5 + weights.overnight_cost_usd
    t0 = time.perf_counter()
    cur_ops = list(snap.operations)
    cur_cost = economic_cost(snap, cur_ops, weights=weights)
    base_kept = expected_kept(snap, cur_ops, m)
    conf = promise_confidence(snap, cur_ops, m)
    if not any(r["band"] == "AT_RISK" for r in conf["promises"]):
        return None

    rate = float(usd_per_expected_promise)

    def score(cost_usd: float, kept: float) -> float:
        return kept - max(0.0, cost_usd - cur_cost.total_usd) / rate

    best_src: dict[str, Any] = {}
    best_ops, best_kept, best_cost = cur_ops, base_kept, cur_cost
    best_score = base_kept
    evals = 0
    moves: list[str] = []

    def misses(c: PlanCandidate, targets: dict[str, int]) -> int:
        fin: dict[str, int] = {}
        for o in c.ops:
            if o.ro_id in targets:
                fin[o.ro_id] = max(fin.get(o.ro_id, 0), o.end_min if o.end_min is not None else 10**6)
        return sum(1 for r, t in targets.items() if fin.get(r, 10**6) > t)

    for i, frac in enumerate((0.5, 1.0, 0.5)):
        # each pass starts from the best plan so far, re-assessed
        base_snap = snap.model_copy(update={"operations": tuple(best_ops)})
        live = conf if best_ops is cur_ops else promise_confidence(base_snap, best_ops, m)
        tight, margins = protect_plan_snapshot(base_snap, live, fraction=frac)
        if not margins:
            continue
        targets = {r.ro_id: r.promise_min for r in tight.repair_orders if r.ro_id in margins}
        start = PlanCandidate("current_plan", list(best_ops), dict(best_src), economic_cost(snap, list(best_ops), weights=weights))

        def key(c: PlanCandidate, t: dict[str, int] = targets) -> tuple[int, int, float]:
            return (c.cost.late_ro_count, misses(c, t), c.cost.total_usd)

        slot_end = t0 + budget_s * (i + 1) / 3
        cand, iters = lns_cpsat(
            snap, weights, decision_parts(snap), start, deadline=slot_end, neighbourhood_ros=6, sub_time_s=0.15, seed=7 + i, soft_targets=targets, key_fn=key
        )
        evals += iters
        real = cand.cost
        if real.late_ro_count > best_cost.late_ro_count:
            continue
        kept = expected_kept(snap, cand.ops, m)
        sc = score(real.total_usd, kept)
        # promise-first: fewer promises broken on paper always wins; otherwise the risk-adjusted score decides
        if real.late_ro_count < best_cost.late_ro_count or sc > best_score + 0.05:
            best_ops, best_src, best_kept, best_cost, best_score = cand.ops, cand.sourcing, kept, real, sc
            moves.append(f"slack for {len(margins)} weak promises at {int(frac * 100)}% of their risk margin")
    if best_ops is cur_ops or (best_cost.late_ro_count == cur_cost.late_ro_count and best_kept - base_kept < 0.3):
        return None
    return ProtectResult(
        list(best_ops), dict(best_src), round(base_kept, 2), round(best_kept, 2), round(best_cost.total_usd - cur_cost.total_usd, 2), evals, moves
    )


def protect_plan_snapshot(snap: RooftopSnapshot, conf: dict[str, Any], *, fraction: float = 1.0) -> tuple[RooftopSnapshot, dict[str, int]]:
    """A planning-only copy of the state in which at-risk promises are due earlier by their risk margin.

    The planner then builds slack in front of exactly those promises (earlier slot, faster part,
    a technician with free time after the job). The real promise times are untouched: the proposal
    is still verified and priced against the real state.
    """
    at_risk = {r["ro_id"]: r for r in conf["promises"] if r["band"] == "AT_RISK" or (r["band"] == "BROKEN" and r["planned_finish_min"] is not None)}
    margins: dict[str, int] = {}
    ros = []
    for ro in snap.repair_orders:
        r = at_risk.get(ro.ro_id)
        if r is None or r["planned_finish_min"] is None:
            ros.append(ro)
            continue
        # how far the plan would have to finish ahead of the promise so its P90 lands on the promise
        p90 = r["p90_finish_min"] if r["p90_finish_min"] is not None else r["planned_finish_min"] + 180
        margin = int(max(10, min(180, fraction * (p90 - r["planned_finish_min"]))))
        margins[ro.ro_id] = margin
        ros.append(ro.model_copy(update={"promise_min": max(snap.now_min, ro.promise_min - margin)}))
    return snap.model_copy(update={"repair_orders": tuple(ros)}), margins
