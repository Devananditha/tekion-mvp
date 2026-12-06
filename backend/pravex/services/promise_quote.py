"""Promise Quote: the promise time to give a customer at write-up, priced by probability.

Today an advisor promises "drop-off + book time + a buffer" from habit. That promise is set before anyone
knows how the day is loaded, and it is the promise PRAVEX later fights to keep. Promise Quote moves the
decision to where it is cheapest: it slots the new job into the live plan without moving anyone else's
work, replays the day (the same Monte Carlo model as Promise Confidence) and returns the earliest time that
will be met with 80 / 90 / 95 % probability, plus what the insertion does to promises already made.

Read-only: nothing is written; the RO is created by the DMS write-up, with the quoted promise.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np

from pravex.domain.models import Operation, OperationState, PartRequirement, RepairOrder, RooftopSnapshot
from pravex.services.confidence import ConfidenceModel, simulate_plan

QUOTE_RO = "RO-QUOTE"
ROUND_MIN = 15


@dataclass(frozen=True)
class JobSpec:
    duration_min: int
    required_skill: str = "general"
    required_bay_capability: str = "general"
    required_cert: str | None = None
    vehicle_weight_kg: int = 1800
    parts: tuple[PartRequirement, ...] = ()


def _busy(ops: list[Operation]) -> tuple[dict[str, list[tuple[int, int]]], dict[str, list[tuple[int, int]]]]:
    bays: dict[str, list[tuple[int, int]]] = {}
    techs: dict[str, list[tuple[int, int]]] = {}
    for o in ops:
        if o.state == OperationState.CANCELLED or o.start_min is None or o.end_min is None:
            continue
        if o.bay_id:
            bays.setdefault(o.bay_id, []).append((o.start_min, o.end_min))
        if o.tech_id:
            techs.setdefault(o.tech_id, []).append((o.start_min, o.end_min))
    return bays, techs


def _earliest(iv: list[tuple[int, int]], lo: int, hi: int, dur: int) -> int | None:
    """Earliest start >= lo with [s, s + dur) free of every interval and s + dur <= hi."""
    s = lo
    for a, b in sorted(iv):
        if b <= s:
            continue
        if a >= s + dur:
            break
        s = max(s, b)
    return s if s + dur <= hi else None


def insert_jobs(snap: RooftopSnapshot, jobs: list[JobSpec], *, arrival_min: int | None = None, ro_id: str = QUOTE_RO) -> list[Operation] | None:
    """Place the jobs, in order, at the earliest time a qualified bay and technician are both free,
    around the current plan (nobody else's work moves). None when today cannot fit them."""
    cal = snap.calendar
    close = cal.overtime_close_min if cal.overtime_approved else cal.close_min
    now = max(snap.now_min, cal.open_min, arrival_min or 0)
    bays_busy, techs_busy = _busy(list(snap.operations))
    inv = {p.part_id: p for p in snap.parts}
    out: list[Operation] = []
    prev_end = now
    for k, j in enumerate(jobs):
        ready = prev_end
        for r in j.parts:
            eta = r.eta_p90_min if r.eta_p90_min is not None else (inv[r.part_id].ready_at_min if r.part_id in inv else None)
            if eta is None:
                return None
            ready = max(ready, eta)
        bays = [b for b in snap.bays if b.online and j.required_bay_capability in b.capabilities and b.max_lift_kg >= j.vehicle_weight_kg]
        techs = [t for t in snap.technicians if j.required_skill in t.skills and (j.required_cert is None or j.required_cert in t.certifications)]
        best: tuple[int, int, int, str, str] | None = None
        # each resource's own earliest free window is a lower bound on any pair it is in: scan pairs in
        # bound order and stop once a bound cannot beat the best start found
        b_lb = sorted(
            ((x, b) for b in bays if (x := _earliest(bays_busy.get(b.bay_id, []), ready, close, j.duration_min)) is not None), key=lambda z: (z[0], z[1].bay_id)
        )
        t_lb = []
        for t in techs:
            t_hi = min(close, t.available_to, t.cert_valid_until_min)
            x = _earliest(techs_busy.get(t.tech_id, []), max(ready, t.available_from), t_hi, j.duration_min)
            if x is not None:
                t_lb.append((x, t, t_hi))
        t_lb.sort(key=lambda z: (z[0], z[1].tech_id))
        for lt, t, t_hi in t_lb:
            if best is not None and lt > best[0]:
                break
            for lb, b in b_lb:
                if best is not None and max(lt, lb) > best[0]:
                    break
                s0: int | None = max(lt, lb)
                for _ in range(64):  # alternate until both resources agree on a start
                    assert s0 is not None
                    sb = _earliest(bays_busy.get(b.bay_id, []), s0, close, j.duration_min)
                    st = None if sb is None else _earliest(techs_busy.get(t.tech_id, []), sb, t_hi, j.duration_min)
                    if st is None or st == sb:
                        s0 = st
                        break
                    s0 = st
                else:
                    s0 = None
                if s0 is None:
                    continue
                key = (s0, len(b.capabilities), len(t.skills) + len(t.certifications), b.bay_id, t.tech_id)  # earliest, then least versatile
                if best is None or key < best:
                    best = key
        if best is None:
            return None
        s0, _, _, bay_id, tech_id = best
        op = Operation(
            op_id=f"OP-QUOTE-{k + 1}",
            ro_id=ro_id,
            duration_min=j.duration_min,
            required_skill=j.required_skill,
            required_cert=j.required_cert,
            required_bay_capability=j.required_bay_capability,
            vehicle_weight_kg=j.vehicle_weight_kg,
            required_parts=j.parts,
            depends_on=(out[-1].op_id,) if out else (),
            start_min=s0,
            end_min=s0 + j.duration_min,
            bay_id=bay_id,
            tech_id=tech_id,
        )
        bays_busy.setdefault(bay_id, []).append((s0, s0 + j.duration_min))
        techs_busy.setdefault(tech_id, []).append((s0, s0 + j.duration_min))
        out.append(op)
        prev_end = s0 + j.duration_min
    return out


def working_plan(snap: RooftopSnapshot) -> tuple[RooftopSnapshot, str]:
    """The plan the shop will actually run. If a disruption has broken the current plan and no recovery is
    committed yet, quote against a fast repair that spends nothing (the dispatcher every recovery starts
    from), not against jobs that cannot happen."""
    from pravex.planning.heuristic import plan_heuristic
    from pravex.services.recovery import blast_radius

    br = blast_radius(snap)
    n = len(br["broken_jobs"]) + len(br.get("interrupted_jobs", []))
    if not n:
        return snap, "current plan"
    _, ops = plan_heuristic(snap, strategy="edd", allow_spill=True)  # no money spent: parts arrive when they arrive
    return snap.model_copy(update={"operations": tuple(ops)}), f"repaired plan (the current plan has {n} broken jobs)"


def _round_up(m: float) -> int:
    return int(math.ceil(m / ROUND_MIN) * ROUND_MIN)


def quote_promise(
    snap: RooftopSnapshot,
    jobs: list[JobSpec],
    *,
    targets: tuple[float, ...] = (0.8, 0.9, 0.95),
    arrival_min: int | None = None,
    model: ConfidenceModel | None = None,
    duration_sampler: Any = None,
    arrival_sampler: Any = None,
    calibration: dict[float, float] | None = None,
    return_samples: bool = False,
) -> dict[str, Any]:
    """``calibration`` maps a confidence the customer is told (0.9) to the model quantile that, on this
    rooftop's own history of quotes, was actually kept that often (see ``fit_calibration``)."""
    m = model or ConfidenceModel()
    cal = snap.calendar
    close = cal.overtime_close_min if cal.overtime_approved else cal.close_min
    snap, based_on = working_plan(snap)
    placed = insert_jobs(snap, jobs, arrival_min=arrival_min)
    if not placed:
        return {
            "same_day": False,
            "options": [],
            "based_on": based_on,
            "reason": "no qualified bay and technician are free long enough today without moving promised work",
            "next_day_open_min": 1440 + cal.open_min,
        }
    ro = RepairOrder(
        ro_id=QUOTE_RO,
        vehicle_token="tok_quote",  # noqa: S106 - a placeholder token, not a secret
        promise_min=close,
        priority=2,
        gross_contribution_usd=0.0,
        lateness_penalty_usd_per_min=1.0,
    )
    snap2 = snap.model_copy(update={"repair_orders": (*snap.repair_orders, ro), "operations": (*snap.operations, *placed)})
    after = simulate_plan(snap2, list(snap2.operations), m, duration_sampler=duration_sampler, arrival_sampler=arrival_sampler)
    before = simulate_plan(snap, list(snap.operations), m, duration_sampler=duration_sampler, arrival_sampler=arrival_sampler)
    f = after["finish"][QUOTE_RO]
    p_today = float(np.mean(np.isfinite(f)))
    planned_finish = placed[-1].end_min or close
    options = []
    for q in targets:
        level = (calibration or {}).get(q, q)  # the model quantile that history says delivers confidence q
        if p_today < level:
            options.append({"confidence": q, "promise_min": None, "same_day": False})
            continue
        fs = np.sort(f)
        v = float(fs[max(0, math.ceil(level * fs.size) - 1)])  # smallest time met in at least `level` of the simulated days
        if not math.isfinite(v):
            options.append({"confidence": q, "promise_min": None, "same_day": False})
            continue
        t = _round_up(max(v, planned_finish))
        if t > close:
            options.append({"confidence": q, "promise_min": None, "same_day": False})
            continue
        options.append({"confidence": q, "promise_min": t, "same_day": True, "p_on_time": round(float(np.mean(f <= t)), 3)})
    # what the new job does to promises already made (same simulated days before and after: common random numbers)
    hit: list[dict[str, Any]] = []
    for r in snap.repair_orders:
        fb, fa = before["finish"].get(r.ro_id), after["finish"].get(r.ro_id)
        if fb is None or fa is None or r.ro_id in before["carried"]:
            continue
        pb, pa = float(np.mean(fb <= r.promise_min)), float(np.mean(fa <= r.promise_min))
        if pb - pa >= 0.02:
            hit.append({"ro_id": r.ro_id, "p_before": round(pb, 3), "p_after": round(pa, 3)})
    rec = next((o for o in options if o["confidence"] == 0.9 and o["promise_min"] is not None), None)
    out_extra: dict[str, Any] = {"finish_samples": f} if return_samples else {}
    return out_extra | {
        "calibrated": bool(calibration),
        "same_day": any(o["promise_min"] is not None for o in options),
        "based_on": based_on,
        "planned_finish_min": planned_finish,
        "p_finish_today": round(p_today, 3),
        "options": options,
        "recommended": rec,
        "placement": [{"op_id": o.op_id, "start_min": o.start_min, "end_min": o.end_min, "bay_id": o.bay_id, "tech_id": o.tech_id} for o in placed],
        "existing_promises_affected": sorted(hit, key=lambda x: float(x["p_after"]) - float(x["p_before"])),
        "model": {"samples": m.samples, "duration_p90_ratio": m.duration_p90_ratio, "part_spread_scale": m.part_spread_scale},
    }


CAL_LEVELS = tuple(round(0.5 + 0.025 * k, 3) for k in range(19))  # 0.50 .. 0.95


def fit_calibration(
    history: list[tuple[np.ndarray, float]], targets: tuple[float, ...] = (0.8, 0.9, 0.95), planned: list[int] | None = None
) -> dict[float, float]:
    """Fit target confidence -> model quantile from past quotes: each entry is (the model's simulated finish
    times when the quote was made, the actual finish). For each target, the lowest model quantile whose
    promise (rounded up to 15 minutes, never before the planned finish) was kept at least that often.
    Split-conformal in spirit: fit on one set of days, check on others. Untouched targets map to themselves."""
    out: dict[float, float] = {}
    for q in targets:
        chosen = None
        for level in CAL_LEVELS + (0.975, 0.99):
            kept = 0
            for i, (f, actual) in enumerate(history):
                fs = np.sort(f)
                v = float(fs[max(0, math.ceil(level * fs.size) - 1)])
                if not math.isfinite(v):
                    continue
                t = _round_up(max(v, (planned or [0] * len(history))[i]))
                kept += actual <= t
            if history and kept / len(history) >= q:
                chosen = level
                break
        # when even the highest quantile is not kept often enough, the model is optimistic for this rooftop:
        # use the highest quantile (the most conservative promise) rather than the uncalibrated one
        out[q] = chosen if chosen is not None else (CAL_LEVELS + (0.975, 0.99))[-1] if history else q
    return out
