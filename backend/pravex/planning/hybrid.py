"""Hybrid recovery planner: a portfolio whose members cover each other's weaknesses.

  * List-scheduling rules (EDD, slack, ATC, FIFO): milliseconds, always produce a plan, but each
    is myopic in a different way, and none prices freight against lateness.
  * Sourcing enumeration: every rule is run under every supplier choice (wait / hotshot / transfer),
    so "should we pay for the faster part?" is answered in dollars, not by habit.
  * Iterated-greedy local search: repairs the specific late or carried-over jobs the rules got wrong,
    scaling to large shops where an exact model is too slow.
  * CP-SAT joint model: chooses suppliers and the whole schedule together, warm-started from the best
    candidate above, and returns a proven lower bound, so the optimality gap is measured, not guessed.

Every member is priced by the same function (``economics.economic_cost``) and ranked promise-first
(``economics.plan_rank``): fewest broken promises, then fewest dollars. The advisor's own plan is
always in the portfolio, so PRAVEX can never break more promises than today's practice. If CP-SAT times out or is unavailable, the heuristic
answer stands: the portfolio degrades in quality, never in availability.
"""

from __future__ import annotations

import itertools
import os
import time
from dataclasses import dataclass, field
from typing import Any

from pravex.domain.models import Operation, OperationState, RooftopSnapshot, SupplierOffer, VehiclePhysicalState
from pravex.planning.economics import CostBreakdown, EconomicWeights, economic_cost, is_better
from pravex.planning.heuristic import plan_heuristic

RULES = ("edd", "slack", "atc", "fifo")
MAX_COMBOS = 27


@dataclass(frozen=True)
class SourcingOption:
    part_id: str
    offer_id: str | None  # None = wait for the current supply
    eta_p90_min: int
    freight_usd: float


@dataclass
class PlanCandidate:
    method: str
    ops: list[Operation]
    sourcing: dict[str, SourcingOption]
    cost: CostBreakdown
    model_objective_usd: float | None = None

    @property
    def total_usd(self) -> float:
        return self.cost.total_usd

    @property
    def eta_override(self) -> dict[str, int]:
        return {p: o.eta_p90_min for p, o in self.sourcing.items() if o.offer_id is not None}

    @property
    def freight_usd(self) -> float:
        return round(sum(o.freight_usd for o in self.sourcing.values()), 2)


@dataclass
class HybridResult:
    best: PlanCandidate
    by_method: dict[str, float] = field(default_factory=dict)
    lower_bound_usd: float | None = None
    cpsat_status: str = "NOT_RUN"
    timings_ms: dict[str, float] = field(default_factory=dict)
    evaluations: int = 0
    rule_cache: dict[Any, PlanCandidate] = field(default_factory=dict)  # rule plans reused as baselines

    @property
    def optimality_gap(self) -> float | None:
        if self.lower_bound_usd is None or self.best.total_usd <= 0:
            return None
        return max(0.0, (self.best.total_usd - self.lower_bound_usd) / self.best.total_usd)


# ---------------------------------------------------------------------------------------------------
def _current_ready(snapshot: RooftopSnapshot, part_id: str) -> int:
    inv = {p.part_id: p for p in snapshot.parts}.get(part_id)
    etas = [r.eta_p90_min for o in snapshot.operations for r in o.required_parts if r.part_id == part_id and r.eta_p90_min is not None]
    if etas:
        return max(etas)
    return inv.ready_at_min if inv else snapshot.calendar.close_min + 1


def decision_parts(snapshot: RooftopSnapshot) -> dict[str, list[SourcingOption]]:
    """Parts needed by pending work for which an eligible, faster supplier offer exists."""
    demand: dict[str, int] = {}
    for op in snapshot.operations:
        if op.state == OperationState.PENDING:
            for r in op.required_parts:
                demand[r.part_id] = demand.get(r.part_id, 0) + r.qty
    by_part: dict[str, list[SupplierOffer]] = {}
    for off in snapshot.supplier_offers:
        by_part.setdefault(off.part_id, []).append(off)
    out: dict[str, list[SourcingOption]] = {}
    for pid, offs in sorted(by_part.items()):
        if pid not in demand:
            continue
        wait_eta = _current_ready(snapshot, pid)
        opts = [SourcingOption(pid, None, wait_eta, 0.0)]
        for o in sorted(offs, key=lambda x: (x.eta_p90_min, x.freight_usd, x.offer_id)):
            eligible = o.fitment_verified and o.quote_fresh and o.geo_reachable and o.receiving_feasible and o.qty_available >= demand[pid]
            if eligible and o.eta_p90_min < wait_eta:
                opts.append(SourcingOption(pid, o.offer_id, o.eta_p90_min, o.freight_usd))
        if len(opts) > 1:
            out[pid] = opts
    return out


def combo_key(sourcing: dict[str, SourcingOption]) -> tuple[tuple[str, str | None], ...]:
    return tuple(sorted((p, o.offer_id) for p, o in sourcing.items()))


def _sourcing_combos(options: dict[str, list[SourcingOption]]) -> list[dict[str, SourcingOption]]:
    if not options:
        return [{}]
    parts = sorted(options)
    total = 1
    for p in parts:
        total *= len(options[p])
    if total <= MAX_COMBOS:
        return [dict(zip(parts, combo, strict=True)) for combo in itertools.product(*(options[p] for p in parts))]
    # Too many: all-wait, all-fastest, all-cheapest-faster, and each part's options one at a time.
    base = {p: options[p][0] for p in parts}
    combos = [base, {p: options[p][1] for p in parts}, {p: min(options[p][1:], key=lambda o: o.freight_usd) for p in parts}]
    for p in parts:
        for o in options[p][1:]:
            c = dict(base)
            c[p] = o
            combos.append(c)
    return combos[: MAX_COMBOS * 2]


def _evaluate(
    snapshot: RooftopSnapshot,
    weights: EconomicWeights,
    sourcing: dict[str, SourcingOption],
    *,
    strategy: str = "edd",
    order: list[str] | None = None,
    method: str = "",
) -> PlanCandidate | None:
    eta = {p: o.eta_p90_min for p, o in sourcing.items() if o.offer_id is not None}
    ok, ops = plan_heuristic(snapshot, strategy=strategy, part_eta_override=eta, order=order, allow_spill=True)
    if not ok:
        return None
    freight = sum(o.freight_usd for o in sourcing.values())
    return PlanCandidate(method or strategy, ops, dict(sourcing), economic_cost(snapshot, ops, freight_usd=freight, weights=weights))


def _order_of(c: PlanCandidate, snapshot: RooftopSnapshot) -> list[str]:
    pend = [o for o in c.ops if snapshot_state(snapshot, o.op_id) == OperationState.PENDING]
    placed = sorted([o for o in pend if o.start_min is not None], key=lambda o: (o.start_min, o.op_id))
    spilled = [o for o in pend if o.start_min is None]
    return [o.op_id for o in placed] + [o.op_id for o in spilled]


_STATE_CACHE: dict[int, tuple[tuple[Operation, ...], dict[str, OperationState]]] = {}


def snapshot_state(snapshot: RooftopSnapshot, op_id: str) -> OperationState:
    """State of a job in the snapshot, O(1): the map is cached per operations tuple (held, so its id stays unique)."""
    ops = snapshot.operations
    hit = _STATE_CACHE.get(id(ops))
    if hit is None or hit[0] is not ops:
        if len(_STATE_CACHE) > 16:
            _STATE_CACHE.clear()
        hit = (ops, {o.op_id: o.state for o in ops})
        _STATE_CACHE[id(ops)] = hit
    return hit[1].get(op_id, OperationState.PENDING)


def local_search(snapshot: RooftopSnapshot, weights: EconomicWeights, start: PlanCandidate, *, deadline: float) -> tuple[PlanCandidate, int]:
    """Iterated greedy over the dispatch order: pull the ops of the costliest ROs forward."""
    best = start
    order = _order_of(start, snapshot)
    ros = {r.ro_id: r for r in snapshot.repair_orders}
    deps = {o.op_id: o.depends_on for o in snapshot.operations}
    evals = 0
    improved = True
    while improved and time.perf_counter() < deadline:
        improved = False
        by_ro: dict[str, list[Operation]] = {}
        for o in best.ops:
            by_ro.setdefault(o.ro_id, []).append(o)
        bad: list[tuple[float, str]] = []
        for ro_id, ops in by_ro.items():
            ro = ros[ro_id]
            if any(o.start_min is None and snapshot_state(snapshot, o.op_id) == OperationState.PENDING for o in ops):
                bad.append((1e6 + ro.lateness_penalty_usd_per_min, ro_id))
            else:
                ends = [o.end_min for o in ops if o.end_min is not None]
                if ends and max(ends) > ro.promise_min:
                    # promise-first: any broken promise outranks every merely expensive one
                    bump = 1e5 if weights.promise_first else 0.0
                    bad.append((bump + (max(ends) - ro.promise_min) * ro.lateness_penalty_usd_per_min, ro_id))
        bad.sort(reverse=True)
        for _, ro_id in bad:
            if time.perf_counter() >= deadline:
                break
            ro_of = {o.op_id: o.ro_id for o in best.ops}
            ro_ops = [oid for oid in order if ro_of.get(oid) == ro_id]
            if not ro_ops:
                continue
            ro_set = set(ro_ops)
            first = order.index(ro_ops[0])
            for target in sorted({0, first // 4, first // 2, max(0, first - 3)}):
                if target >= first or time.perf_counter() >= deadline:
                    continue
                moved = [oid for oid in order if oid not in ro_set]
                for k, oid in enumerate(ro_ops):
                    moved.insert(min(target + k, len(moved)), oid)
                # keep predecessors before successors
                pos = {oid: i for i, oid in enumerate(moved)}
                if any(pos.get(d, -1) > pos[oid] for oid in ro_ops for d in deps.get(oid, ())):
                    continue
                cand = _evaluate(snapshot, weights, best.sourcing, order=moved, method="local_search")
                evals += 1
                if cand is not None and is_better(cand.cost, best.cost, weights):
                    best, order, improved = cand, moved, True
                    break
            if improved:
                break
        if not improved:
            # second neighbourhood: adjacent swaps among the first half of the order
            for i in range(min(len(order) - 1, 40)):
                if time.perf_counter() >= deadline:
                    break
                sw = list(order)
                sw[i], sw[i + 1] = sw[i + 1], sw[i]
                cand = _evaluate(snapshot, weights, best.sourcing, order=sw, method="local_search")
                evals += 1
                if cand is not None and is_better(cand.cost, best.cost, weights):
                    best, order, improved = cand, sw, True
                    break
    return best, evals


def promise_repair(snapshot: RooftopSnapshot, weights: EconomicWeights, start: PlanCandidate, *, deadline: float) -> tuple[PlanCandidate, int]:
    """Moore-Hodgson style search for fewer broken promises.

    Minimising the *number* of late jobs is classically solved by letting one long job go late so that
    several others make their due time. For the earliest broken promise, try moving each competing RO
    (one that holds the same technicians or bays earlier in the day) behind it in the dispatch order, or
    pulling the broken RO to the front; keep any move that ranks better (fewer broken, then cheaper).
    """
    best = start
    order = _order_of(start, snapshot)
    ros = {r.ro_id: r for r in snapshot.repair_orders}
    deps = {o.op_id: o.depends_on for o in snapshot.operations}
    evals = 0
    tried: set[tuple[str, str]] = set()

    def valid(seq: list[str]) -> bool:
        pos = {oid: i for i, oid in enumerate(seq)}
        return not any(pos.get(d, -1) > pos[oid] for oid in seq for d in deps.get(oid, ()) if d in pos)

    while time.perf_counter() < deadline:
        by_ro: dict[str, list[Operation]] = {}
        for o in best.ops:
            if snapshot_state(snapshot, o.op_id) == OperationState.PENDING:
                by_ro.setdefault(o.ro_id, []).append(o)
        broken = []
        for ro_id, ops in by_ro.items():
            ends = [o.end_min for o in ops if o.end_min is not None]
            if any(o.start_min is None for o in ops) or (ends and max(ends) > ros[ro_id].promise_min):
                broken.append((ros[ro_id].promise_min, ro_id))
        broken.sort()
        improved = False
        for _, ro_id in broken:
            if time.perf_counter() >= deadline:
                break
            mine = by_ro[ro_id]
            res_t = {o.tech_id for o in mine if o.tech_id}
            res_b = {o.bay_id for o in mine if o.bay_id}
            fin = max((o.end_min or 0) for o in mine) if all(o.end_min is not None for o in mine) else ros[ro_id].promise_min
            rivals: list[tuple[int, str]] = []
            for other, ops in by_ro.items():
                if other == ro_id or (ro_id, other) in tried:
                    continue
                if any(o.start_min is not None and o.start_min < fin and (o.tech_id in res_t or o.bay_id in res_b) for o in ops):
                    rivals.append((-sum(o.duration_min for o in ops), other))
            rivals.sort()
            moves: list[list[str]] = []
            mine_set = {o.op_id for o in mine}
            mine_ids = [oid for oid in order if oid in mine_set]
            front = mine_ids + [oid for oid in order if oid not in mine_set]
            moves.append(front)
            for _, other in rivals[:6]:
                tried.add((ro_id, other))
                their_set = {o.op_id for o in by_ro[other]}
                theirs = [oid for oid in order if oid in their_set]
                rest = [oid for oid in order if oid not in their_set]
                rest_pos = {oid: i for i, oid in enumerate(rest)}
                last_mine = max((rest_pos[oid] for oid in mine_ids if oid in rest_pos), default=len(rest) - 1)
                moves.append(rest[: last_mine + 1] + theirs + rest[last_mine + 1 :])
                moves.append(rest + theirs)
            for seq in moves:
                if time.perf_counter() >= deadline:
                    break
                if not valid(seq):
                    continue
                cand = _evaluate(snapshot, weights, best.sourcing, order=seq, method="promise_repair")
                evals += 1
                if cand is not None and is_better(cand.cost, best.cost, weights):
                    best, order, improved = cand, seq, True
                    break
            if improved:
                break
        if not improved:
            break
    return best, evals


class SharedIncumbent:
    """Thread-safe best-so-far plan shared by parallel LNS workers."""

    def __init__(self, start: PlanCandidate, weights: EconomicWeights | None = None) -> None:
        import threading

        self._lock = threading.Lock()
        self._best = start
        self._w = weights or EconomicWeights()

    def get(self) -> PlanCandidate:
        with self._lock:
            return self._best

    def offer(self, cand: PlanCandidate) -> bool:
        with self._lock:
            if is_better(cand.cost, self._best.cost, self._w):
                self._best = cand
                return True
            return False


# ---------------------------------------------------------------------------------------------------
# Sub-problems are small and re-solved many times: skip presolve and LP linearisation (measured faster).
DECOMPOSE_ABOVE_PENDING = 150  # larger shops solve LNS neighbourhoods on the resources they can touch only
SOFT_TARGET_USD = 2000.0  # below one broken promise (broken_promise_usd), above any single job's cost
LNS_ELIGIBLE_NEIGHBOURS = False  # measured: no gain on metro, worse on 60+ job shops
LNS_PROMISE_PHASE = 0.3  # first 30% of LNS time counts broken promises only (high-volume: 71 -> 68 broken over 8 days, metro 32 -> 30.5)
LS_SHARE_LARGE = 0.08
PR_SHARE = 0.15
LNS_SOLVER_PARAMS: dict[str, Any] = {"cp_model_presolve": False, "linearization_level": 0}
_MIL = 6000  # objective unit: 1/6000 dollar, so $/hour rates divide exactly into per-minute integers


def solve_joint_cpsat(
    snapshot: RooftopSnapshot,
    weights: EconomicWeights,
    options: dict[str, list[SourcingOption]],
    *,
    hint: PlanCandidate | None,
    time_limit_s: float,
    seed: int = 1,
    num_workers: int = 4,
    force_absent: set[str] | None = None,
    price_snapshot: RooftopSnapshot | None = None,
    bay_pool: set[str] | None = None,
    promise_only: bool = False,
    soft_targets: dict[str, int] | None = None,
    tech_pool: set[str] | None = None,
    fairness_in_objective: bool = True,
    scope: tuple[set[str], set[str]] | None = None,
    min_lateness_phase: bool = False,
) -> tuple[PlanCandidate | None, float | None, str]:
    """Joint supplier choice + schedule, minimising the same dollars as ``economic_cost``.

    ``min_lateness_phase``: every job must be scheduled and the objective is the worst lateness of any RO
    (negative = slack). A min-max objective propagates far better than a count of late ROs, so on
    sequencing problems this phase finds promise-keeping schedules the count objective misses.

    Returns (candidate, lower_bound_usd, status). Jobs that cannot fit today are optional
    (carried over at their capacity and customer cost), so the model is always feasible.

    ``scope`` = (technicians, bays) whose whole timeline is in ``snapshot``: a decomposed sub-model may only
    place work there, because every other resource's existing jobs were left out of it.
    """
    try:
        from ortools.sat.python import cp_model
    except ImportError:
        return None, None, "ORTOOLS_UNAVAILABLE"

    cal = snapshot.calendar
    horizon = cal.overtime_close_min if cal.overtime_approved else cal.close_min
    now = max(snapshot.now_min, cal.open_min)
    ros = {r.ro_id: r for r in snapshot.repair_orders}
    online_bays = [b for b in snapshot.bays if b.online]
    m = cp_model.CpModel()

    fixed = [
        o
        for o in snapshot.operations
        if o.state in (OperationState.COMPLETED, OperationState.IN_PROGRESS) and o.start_min is not None and o.end_min is not None
    ]
    pending = [o for o in snapshot.operations if o.state == OperationState.PENDING]
    bay_ivs: dict[str, list[Any]] = {b.bay_id: [] for b in snapshot.bays}
    tech_ivs: dict[str, list[Any]] = {t.tech_id: [] for t in snapshot.technicians}
    for o in fixed:
        assert o.start_min is not None
        if o.bay_id in bay_ivs:
            bay_ivs[o.bay_id].append(m.new_fixed_size_interval_var(o.start_min, o.duration_min, f"fb_{o.op_id}"))
        if o.tech_id in tech_ivs:
            tech_ivs[o.tech_id].append(m.new_fixed_size_interval_var(o.start_min, o.duration_min, f"ft_{o.op_id}"))

    choice: dict[tuple[str, int], Any] = {}
    for pid, opts in options.items():
        lits = []
        for k in range(len(opts)):
            lit = m.new_bool_var(f"c_{pid}_{k}")
            choice[(pid, k)] = lit
            lits.append(lit)
        m.add_exactly_one(lits)

    def static_ready(op: Operation) -> int:
        r = now
        for req in op.required_parts:
            if req.part_id in options:
                r = max(r, min(o.eta_p90_min for o in options[req.part_id]))
            else:
                r = max(r, _current_ready(snapshot, req.part_id))
        return r

    pres: dict[str, Any] = {}
    s_v: dict[str, Any] = {}
    e_v: dict[str, Any] = {}
    yb: dict[tuple[str, str], Any] = {}
    yt: dict[tuple[str, str], Any] = {}
    obj_terms: list[Any] = []
    gross_mil = int(round(weights.gross_per_bay_min_usd * _MIL))

    for op in pending:
        ro = ros[op.ro_id]
        p = m.new_bool_var(f"p_{op.op_id}")
        pres[op.op_id] = p
        earliest = static_ready(op)
        if ro.vehicle_state == VehiclePhysicalState.IMMOBILISED and ro.immobilised_bay_id:
            bays = [
                b
                for b in online_bays
                if b.bay_id == ro.immobilised_bay_id and op.required_bay_capability in b.capabilities and b.max_lift_kg >= op.vehicle_weight_kg
            ]
        else:
            bays = [b for b in online_bays if op.required_bay_capability in b.capabilities and b.max_lift_kg >= op.vehicle_weight_kg]
            if bay_pool:
                pooled = [b for b in bays if b.bay_id in bay_pool]
                if pooled:
                    bays = pooled
        tlist = []
        for t in snapshot.technicians:
            if op.required_skill not in t.skills or (op.required_cert and op.required_cert not in t.certifications):
                continue
            lo, hi = max(earliest, t.available_from), min(horizon, t.available_to, t.cert_valid_until_min)
            if hi - lo >= op.duration_min:
                tlist.append(t)
        if tech_pool:
            pooled_t = [t for t in tlist if t.tech_id in tech_pool]
            if pooled_t:
                tlist = pooled_t
        if scope is not None:
            tlist = [t for t in tlist if t.tech_id in scope[0]]
            bays = [b for b in bays if b.bay_id in scope[1]]
        lo_all = earliest
        hi_all = horizon - op.duration_min
        if not bays or not tlist or hi_all < lo_all or (force_absent and op.op_id in force_absent):
            m.add(p == 0)
            s = m.new_int_var(0, 0, f"s_{op.op_id}")
            e = m.new_int_var(0, 0, f"e_{op.op_id}")
            s_v[op.op_id], e_v[op.op_id] = s, e
        else:
            s = m.new_int_var(lo_all, hi_all, f"s_{op.op_id}")
            e = m.new_int_var(lo_all + op.duration_min, horizon, f"e_{op.op_id}")
            m.add(e == s + op.duration_min)
            s_v[op.op_id], e_v[op.op_id] = s, e
            bl = []
            for b in bays:
                lit = m.new_bool_var(f"yb_{op.op_id}_{b.bay_id}")
                yb[(op.op_id, b.bay_id)] = lit
                bl.append(lit)
                bay_ivs[b.bay_id].append(m.new_optional_fixed_size_interval_var(s, op.duration_min, lit, f"ib_{op.op_id}_{b.bay_id}"))
            m.add(sum(bl) == p)
            tl = []
            for t in tlist:
                lit = m.new_bool_var(f"yt_{op.op_id}_{t.tech_id}")
                yt[(op.op_id, t.tech_id)] = lit
                tl.append(lit)
                m.add(s >= t.available_from).only_enforce_if(lit)
                m.add(e <= min(t.available_to, t.cert_valid_until_min)).only_enforce_if(lit)
                tech_ivs[t.tech_id].append(m.new_optional_fixed_size_interval_var(s, op.duration_min, lit, f"it_{op.op_id}_{t.tech_id}"))
            m.add(sum(tl) == p)
            for req in op.required_parts:
                if req.part_id in options:
                    for k, opt in enumerate(options[req.part_id]):
                        m.add(s >= opt.eta_p90_min).only_enforce_if([choice[(req.part_id, k)], p])
        # capacity lost if carried over
        obj_terms.append((1 - p) * (gross_mil * op.duration_min))
        # churn and reassignment vs the current plan
        if op.start_min is not None:
            diff = m.new_int_var(0, horizon, f"d_{op.op_id}")
            m.add_abs_equality(diff, s - op.start_min)
            diff_eff = m.new_int_var(0, horizon, f"de_{op.op_id}")
            m.add(diff_eff == diff).only_enforce_if(p)
            m.add(diff_eff == 0).only_enforce_if(p.negated())
            obj_terms.append(diff_eff * int(round(weights.churn_usd_per_min * _MIL)))
            if op.tech_id is not None:
                keep = yt.get((op.op_id, op.tech_id))
                cost = int(round(weights.reassign_usd * _MIL))
                obj_terms.append((p - keep) * cost if keep is not None else p * cost)
        if cal.overtime_approved and horizon > cal.close_min:
            ot = m.new_int_var(0, op.duration_min, f"ot_{op.op_id}")
            m.add(ot >= e - cal.close_min).only_enforce_if(p)
            obj_terms.append(ot * int(round(cal.overtime_usd_per_min * _MIL)))

    for ivs in list(bay_ivs.values()) + list(tech_ivs.values()):
        if len(ivs) > 1:
            m.add_no_overlap(ivs)
    fixed_end = {o.op_id: o.end_min for o in fixed}
    for op in pending:
        for d in op.depends_on:
            if d in pres:
                m.add_implication(pres[op.op_id], pres[d])
                m.add(s_v[op.op_id] >= e_v[d]).only_enforce_if(pres[op.op_id])
            elif d in fixed_end and fixed_end[d] is not None:
                m.add(s_v[op.op_id] >= fixed_end[d]).only_enforce_if(pres[op.op_id])

    # customer lateness per RO (same capped rule as economic_cost)
    const_mil = 0
    const_broken = 0
    cap = weights.lateness_cap_min
    big = int(round(weights.broken_promise_usd * _MIL)) if weights.promise_first else 0
    brk_terms: list[Any] = []
    lmax_terms: list[Any] = []
    fair_terms: list[Any] = []
    const_worst = 0
    pend_by_ro: dict[str, list[Operation]] = {}
    fixed_by_ro: dict[str, list[Operation]] = {}
    for o in pending:
        pend_by_ro.setdefault(o.ro_id, []).append(o)
    for o in fixed:
        fixed_by_ro.setdefault(o.ro_id, []).append(o)
    for ro in snapshot.repair_orders:
        ro_p = pend_by_ro.get(ro.ro_id, [])
        ro_f = fixed_by_ro.get(ro.ro_id, [])
        rate = int(round(ro.lateness_penalty_usd_per_min * _MIL))
        carry_cost = int(round((weights.overnight_cost_usd + ro.lateness_penalty_usd_per_min * cap) * _MIL))
        if not ro_p:
            if ro_f:
                late = max(0, max(o.end_min or 0 for o in ro_f) - ro.promise_min)
                const_mil += rate * min(late, cap)
                const_worst = max(const_worst, late)
                const_broken += int(late > 0)
            continue
        cr = m.new_bool_var(f"cr_{ro.ro_id}")
        for o in ro_p:
            m.add_implication(pres[o.op_id].negated(), cr)
        m.add_bool_or([pres[o.op_id].negated() for o in ro_p]).only_enforce_if(cr)
        ends: list[Any] = []
        for o in ro_p:
            ee = m.new_int_var(0, horizon, f"ee_{o.op_id}")
            m.add(ee == e_v[o.op_id]).only_enforce_if(pres[o.op_id])
            m.add(ee == 0).only_enforce_if(pres[o.op_id].negated())
            ends.append(ee)
        for o in ro_f:
            ends.append(o.end_min)
        comp_v = m.new_int_var(0, horizon, f"comp_{ro.ro_id}")
        m.add_max_equality(comp_v, ends)
        if min_lateness_phase:
            m.add(cr == 0)
            lmax_terms.append(comp_v - ro.promise_min)
        late_v = m.new_int_var(0, horizon, f"late_{ro.ro_id}")
        m.add_max_equality(late_v, [0, comp_v - ro.promise_min])
        if weights.fairness_usd_per_min > 0:
            fl = m.new_int_var(0, horizon, f"fl_{ro.ro_id}")  # lateness if finished today, 0 if carried
            m.add(fl == late_v).only_enforce_if(cr.negated())
            m.add(fl == 0).only_enforce_if(cr)
            fair_terms.append(fl)
        late_c = m.new_int_var(0, cap, f"latec_{ro.ro_id}")
        m.add_min_equality(late_c, [late_v, cap])
        late_eff = m.new_int_var(0, cap, f"latee_{ro.ro_id}")
        m.add(late_eff == late_c).only_enforce_if(cr.negated())
        m.add(late_eff == 0).only_enforce_if(cr)
        obj_terms.append(late_eff * rate)
        obj_terms.append(cr * carry_cost)
        if big:
            # promise-first: one broken promise outweighs any day's cost, so the model is lexicographic
            lt = m.new_bool_var(f"lt_{ro.ro_id}")
            m.add(late_v >= 1).only_enforce_if(lt)
            m.add(late_v == 0).only_enforce_if(lt.negated())
            brk = m.new_bool_var(f"brk_{ro.ro_id}")
            m.add_max_equality(brk, [lt, cr])
            obj_terms.append(brk * big)
            brk_terms.append(brk)
        if soft_targets and ro.ro_id in soft_targets:
            # protection: a safety target earlier than the promise, one level below real promises
            mt = m.new_bool_var(f"mt_{ro.ro_id}")
            m.add(comp_v <= soft_targets[ro.ro_id]).only_enforce_if(mt.negated())
            obj_terms.append(mt * int(round(SOFT_TARGET_USD * _MIL)))

    for (pid, k), lit in choice.items():
        obj_terms.append(lit * int(round(options[pid][k].freight_usd * _MIL)))
    # fairness: price the worst-served customer's lateness. Left out of the search objective for pure
    # sequencing models (JSPLIB-like, never dealer days): there a max term slowed proofs, 71.9% vs 76.6% exact at 30 s.
    # The returned plan is still priced with it, so ranking is unchanged.
    fair_rate = int(round(weights.fairness_usd_per_min * _MIL)) if fairness_in_objective else 0
    if fair_rate and fair_terms:
        worst_v = m.new_int_var(0, horizon, "worst_late")
        m.add_max_equality(worst_v, [*fair_terms, const_worst])
        obj_terms.append(worst_v * fair_rate)
    elif fair_rate:
        const_mil += fair_rate * const_worst

    if min_lateness_phase and lmax_terms:
        lmax = m.new_int_var(-horizon, horizon, "lmax")
        for t in lmax_terms:
            m.add(lmax >= t)
        m.minimize(lmax)
    elif promise_only and brk_terms:
        m.minimize(sum(brk_terms))  # phase 1 of LNS: count broken promises only (small, fast sub-problems)
    else:
        m.minimize(sum(obj_terms))

    if hint is not None:
        by_id = {o.op_id: o for o in hint.ops}
        for op in pending:
            h = by_id.get(op.op_id)
            if h is None:
                continue
            present = h.start_min is not None
            m.add_hint(pres[op.op_id], int(present))
            if h.start_min is not None:
                m.add_hint(s_v[op.op_id], h.start_min)
                for (oid, bid), lit in yb.items():
                    if oid == op.op_id:
                        m.add_hint(lit, int(bid == h.bay_id))
                for (oid, tid), lit in yt.items():
                    if oid == op.op_id:
                        m.add_hint(lit, int(tid == h.tech_id))
        for pid, opts in options.items():
            chosen = hint.sourcing.get(pid)
            for k, opt in enumerate(opts):
                m.add_hint(choice[(pid, k)], int(chosen is not None and chosen.offer_id == opt.offer_id))

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = max(0.05, time_limit_s)
    solver.parameters.random_seed = seed
    solver.parameters.num_search_workers = num_workers
    if force_absent is not None:
        for key, val in LNS_SOLVER_PARAMS.items():
            setattr(solver.parameters, key, val)
    status = solver.solve(m)
    name = solver.status_name(status)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return None, None, name

    sourcing: dict[str, SourcingOption] = {}
    for pid, opts in options.items():
        for k, opt in enumerate(opts):
            if solver.value(choice[(pid, k)]):
                sourcing[pid] = opt
    out: list[Operation] = []
    for op in snapshot.operations:
        if op.op_id not in pres:
            out.append(op)
            continue
        if not solver.value(pres[op.op_id]):
            out.append(op.model_copy(update={"start_min": None, "end_min": None, "bay_id": None, "tech_id": None}))
            continue
        st = int(solver.value(s_v[op.op_id]))
        bay = next(b for (oid, b), lit in yb.items() if oid == op.op_id and solver.value(lit))
        tech = next(t for (oid, t), lit in yt.items() if oid == op.op_id and solver.value(lit))
        out.append(op.model_copy(update={"start_min": st, "end_min": st + op.duration_min, "bay_id": bay, "tech_id": tech}))
    # Freight for parts that are not decision parts is zero; cost re-priced by the shared function.
    freight = sum(o.freight_usd for o in sourcing.values())
    pricing = price_snapshot or snapshot
    cand = PlanCandidate("cpsat_joint", out, sourcing, economic_cost(pricing, out, freight_usd=freight, weights=weights))
    # The bound mixes promises and dollars. For plans breaking as many promises as this one, the
    # dollar part is at least bound - big x (its broken promises): that is the dollar bound reported.
    if (promise_only and brk_terms) or min_lateness_phase:
        return cand, None, name
    broken_now = cand.cost.late_ro_count - const_broken
    lb = max(0.0, (solver.best_objective_bound - big * broken_now + const_mil) / _MIL)
    cand.model_objective_usd = (solver.objective_value - big * broken_now + const_mil) / _MIL
    return cand, lb, name


def lns_cpsat(
    snapshot: RooftopSnapshot,
    weights: EconomicWeights,
    options: dict[str, list[SourcingOption]],
    start: PlanCandidate,
    *,
    deadline: float,
    neighbourhood_ros: int = 8,
    sub_time_s: float = 0.2,
    seed: int = 1,
    num_workers: int = 1,
    bay_spare: int = 3,
    shared: SharedIncumbent | None = None,
    promise_phase: float = 0.0,
    soft_targets: dict[str, int] | None = None,
    key_fn: Any = None,
    decompose: bool | None = None,
) -> tuple[PlanCandidate, int]:
    """Adaptive large-neighbourhood search around an incumbent plan.

    With ``promise_phase`` > 0 the first share of the time re-solves neighbourhoods on broken-promise
    count alone (faster sub-problems), then switches to the full promise-first objective.

    Each iteration frees a handful of ROs and re-solves them exactly with CP-SAT while every other
    job stays where it is. Neighbourhoods alternate between (a) the costliest ROs plus ROs sharing
    their bays/technicians and (b) every RO active in a random time window. The size adapts: grow
    while sub-problems solve to optimality quickly, shrink when they time out.
    """
    import random

    rng = random.Random(seed)
    best = start
    iters = 0
    size = neighbourhood_ros
    ros = {r.ro_id: r for r in snapshot.repair_orders}
    pending_ids = {o.op_id for o in snapshot.operations if o.state == OperationState.PENDING}
    pend_ros = sorted({o.ro_id for o in snapshot.operations if o.op_id in pending_ids})
    real = {o.op_id: o for o in snapshot.operations}
    if not pend_ros:
        return best, 0
    cal = snapshot.calendar
    if decompose is None:
        decompose = len(pending_ids) > DECOMPOSE_ABOVE_PENDING
    t_lns0 = time.perf_counter()
    phase_end = t_lns0 + promise_phase * max(0.0, deadline - t_lns0)
    eligible_t: dict[str, set[str]] = {}
    eligible_b: dict[str, set[str]] = {}
    for op in snapshot.operations:
        if op.op_id in pending_ids:
            eligible_t.setdefault(op.ro_id, set()).update(
                t.tech_id for t in snapshot.technicians if op.required_skill in t.skills and (not op.required_cert or op.required_cert in t.certifications)
            )
            eligible_b.setdefault(op.ro_id, set()).update(
                b.bay_id for b in snapshot.bays if b.online and op.required_bay_capability in b.capabilities and b.max_lift_kg >= op.vehicle_weight_kg
            )
    while time.perf_counter() + 0.05 < deadline:
        iters += 1
        if shared is not None:
            best = shared.get()
        cur = {o.op_id: o for o in best.ops}
        ro_ops: dict[str, list[Operation]] = {}
        for oid in pending_ids:
            ro_ops.setdefault(cur[oid].ro_id, []).append(cur[oid])
        chosen: set[str] = set()
        if iters % 2 == 1:
            scored = []
            for ro_id in pend_ros:
                mine = ro_ops.get(ro_id, [])
                ro = ros[ro_id]
                if any(o.start_min is None for o in mine):
                    sc = 1e6
                else:
                    late = max(0, max(o.end_min or 0 for o in mine) - ro.promise_min)
                    sc = late * ro.lateness_penalty_usd_per_min + (1e5 if late > 0 and weights.promise_first else 0.0)
                scored.append((sc * (0.5 + rng.random()), ro_id))
            scored.sort(reverse=True)
            for sc, r in scored[: max(1, size // 2)]:
                if sc > 0:
                    chosen.add(r)
            hot_b = {o.bay_id for r in chosen for o in ro_ops.get(r, []) if o.bay_id}
            hot_t = {o.tech_id for r in chosen for o in ro_ops.get(r, []) if o.tech_id}
            # a carried or late RO competes for every technician and bay that *could* do its work, not
            # only the ones it holds now; free the jobs on those resources before its promise
            horizon_r = max((ros[r].promise_min for r in chosen), default=cal.close_min)
            if LNS_ELIGIBLE_NEIGHBOURS:
                for r in chosen:
                    hot_t |= eligible_t.get(r, set())
                    hot_b |= eligible_b.get(r, set())
            neigh = [
                r
                for r in pend_ros
                if r not in chosen and any((o.bay_id in hot_b or o.tech_id in hot_t) and (o.start_min or 0) < horizon_r for o in ro_ops.get(r, []))
            ]
            rng.shuffle(neigh)
            # prefer neighbours with the most slack: they are the ones that can be pushed back
            neigh.sort(key=lambda r: -(ros[r].promise_min - max((o.end_min or 0) for o in ro_ops.get(r, [])) if ro_ops.get(r) else 0))
            if LNS_ELIGIBLE_NEIGHBOURS:
                neigh = neigh[: max(2, size)] if rng.random() < 0.7 else neigh
            for r in neigh:
                if len(chosen) >= size:
                    break
                chosen.add(r)
        else:
            lo_t = max(cal.open_min, snapshot.now_min)
            t0 = rng.randint(lo_t, max(lo_t, cal.close_min - 60))  # near closing the window collapses to "now"
            win = [r for r in pend_ros if any(o.start_min is not None and o.start_min < t0 + 90 and (o.end_min or 0) > t0 for o in ro_ops.get(r, []))]
            carried = [r for r in pend_ros if any(o.start_min is None for o in ro_ops.get(r, []))]
            rng.shuffle(win)
            rng.shuffle(carried)
            for r in win[: max(1, size - 2)] + carried[:2]:
                chosen.add(r)
        if len(chosen) < size:
            rest = [r for r in pend_ros if r not in chosen]
            rng.shuffle(rest)
            chosen.update(rest[: size - len(chosen)])

        frozen_ops: list[Operation] = []
        absent: set[str] = set()
        for op in snapshot.operations:
            if op.op_id not in pending_ids or op.ro_id in chosen:
                frozen_ops.append(op)
                continue
            c = cur[op.op_id]
            if c.start_min is None:
                absent.add(op.op_id)
                frozen_ops.append(op)
            else:
                frozen_ops.append(c.model_copy(update={"state": OperationState.IN_PROGRESS}))
        part_users = {r.part_id for o in snapshot.operations if o.ro_id in chosen for r in o.required_parts}
        sub_opts = {p: (opts if p in part_users else [best.sourcing.get(p, opts[0])]) for p, opts in options.items()}
        # Symmetry reduction: bays already used by the freed jobs plus the least-loaded bays.
        load: dict[str, int] = {b.bay_id: 0 for b in snapshot.bays if b.online}
        for o in best.ops:
            if o.bay_id in load and o.start_min is not None and o.ro_id not in chosen:
                load[o.bay_id] += o.duration_min
        pool = {o.bay_id for o in best.ops if o.ro_id in chosen and o.bay_id}
        pool.update(sorted(load, key=lambda b: (load[b], b))[:bay_spare])
        tpool: set[str] | None = None
        if decompose:
            # Large shop: solve only the part of the workshop the freed jobs can touch. Techs and bays outside
            # the pools, and the jobs on them, are left out of the sub-model entirely .
            tload: dict[str, int] = {t.tech_id: 0 for t in snapshot.technicians}
            for o in best.ops:
                if o.tech_id in tload and o.start_min is not None and o.ro_id not in chosen:
                    tload[o.tech_id] += o.duration_min
            tpool = {o.tech_id for o in best.ops if o.ro_id in chosen and o.tech_id}
            tpool.update(sorted(tload, key=lambda t: (tload[t], t))[: bay_spare + 2])
            freed = [o for o in snapshot.operations if o.ro_id in chosen and o.op_id in pending_ids]
            u_t, u_b = set(tpool), set(pool)
            for o in freed:
                q_t = {t.tech_id for t in snapshot.technicians if o.required_skill in t.skills and (not o.required_cert or o.required_cert in t.certifications)}
                if not (q_t & tpool):
                    u_t |= q_t
                q_b = {b.bay_id for b in snapshot.bays if b.online and o.required_bay_capability in b.capabilities and b.max_lift_kg >= o.vehicle_weight_kg}
                if not (q_b & pool):
                    u_b |= q_b
            frozen_ops = [o for o in frozen_ops if o.ro_id in chosen or o.tech_id in u_t or o.bay_id in u_b]
            frozen_ids = {o.op_id for o in frozen_ops}
            absent = {a for a in absent if a in frozen_ids}
        sub_snap = snapshot.model_copy(update={"operations": tuple(frozen_ops)})
        budget = min(sub_time_s, max(0.03, deadline - time.perf_counter() - 0.02))
        t_sub = time.perf_counter()
        cand, _, status = solve_joint_cpsat(
            sub_snap,
            weights,
            sub_opts,
            hint=best,
            time_limit_s=budget,
            seed=seed + iters,
            num_workers=num_workers,
            force_absent=absent,
            price_snapshot=snapshot,
            bay_pool=pool,
            promise_only=weights.promise_first and time.perf_counter() < phase_end,
            soft_targets=soft_targets,
            tech_pool=tpool,
            scope=(u_t, u_b) if decompose else None,
        )
        elapsed = time.perf_counter() - t_sub
        if status == "ORTOOLS_UNAVAILABLE":
            break  # no optimiser installed: keep the rule/local-search incumbent instead of spinning
        if status == "OPTIMAL" and elapsed < 0.5 * budget:
            size = min(size + 1, 20)
        elif status != "OPTIMAL":
            size = max(4, size - 1)
        if cand is None:
            continue
        cmap = {c.op_id: c for c in cand.ops}
        merged = [(cmap.get(o.op_id) or o).model_copy(update={"state": real[o.op_id].state}) for o in best.ops]
        freight = sum(o.freight_usd for o in cand.sourcing.values())
        priced = PlanCandidate("cpsat_lns", merged, cand.sourcing, economic_cost(snapshot, merged, freight_usd=freight, weights=weights))
        if shared is not None:
            shared.offer(priced)
        elif key_fn is not None:
            if key_fn(priced) < key_fn(best):
                best = priced
        elif is_better(priced.cost, best.cost, weights):
            best = priced
    return (shared.get() if shared is not None else best), iters


# ---------------------------------------------------------------------------------------------------
_ADVISOR_CACHE: dict[int, tuple[RooftopSnapshot, dict[str, SourcingOption]]] = {}


def advisor_sourcing(snapshot: RooftopSnapshot, options: dict[str, list[SourcingOption]], weights: EconomicWeights) -> dict[str, SourcingOption]:
    """Today's practice: expedite a part only if, waiting for it, its RO is >60 min late or carried over.

    Computed once per snapshot object: the planner and the baselines both need it, and at 2,000 jobs the
    dispatcher run behind it costs ~0.3 s. (Options derive from the snapshot, so the snapshot is the key.)"""
    hit = _ADVISOR_CACHE.get(id(snapshot))
    if hit is not None and hit[0] is snapshot:
        return dict(hit[1])
    adv = _advisor_sourcing(snapshot, options, weights)
    if len(_ADVISOR_CACHE) > 8:
        _ADVISOR_CACHE.clear()
    _ADVISOR_CACHE[id(snapshot)] = (snapshot, adv)
    return dict(adv)


def _advisor_sourcing(snapshot: RooftopSnapshot, options: dict[str, list[SourcingOption]], weights: EconomicWeights) -> dict[str, SourcingOption]:
    wait = {p: o[0] for p, o in options.items()}
    fast = {p: min(o[1:], key=lambda x: (x.eta_p90_min, x.freight_usd)) for p, o in options.items()}
    _, b0_ops = plan_heuristic(snapshot, strategy="edd", part_eta_override={}, allow_spill=True)
    ros = {r.ro_id: r for r in snapshot.repair_orders}
    adv = dict(wait)
    for pid in options:
        affected = {o.ro_id for o in snapshot.operations if any(r.part_id == pid for r in o.required_parts)}
        for ro_id in affected:
            mine = [o for o in b0_ops if o.ro_id == ro_id]
            if any(o.start_min is None for o in mine) or max((o.end_min or 0) for o in mine) > ros[ro_id].promise_min + 60:
                adv[pid] = fast[pid]
    return adv


SPARSE_FREEDOM_MAX = 4.0
SEQ_LMAX_SHARE = 0.0  # a min-max-lateness first phase was tried: made 4.4 s results worse (48 vs 36 broken on 16 hard JSPLIB instances); off
SPARSE_LITERALS_MAX = 2000


def assignment_literals(snapshot: RooftopSnapshot) -> tuple[int, int]:
    """(pending jobs, bay + technician choices summed over them): the size of the joint CP-SAT model."""
    online = [b for b in snapshot.bays if b.online]
    n = lits = 0
    for o in snapshot.operations:
        if o.state != OperationState.PENDING:
            continue
        n += 1
        lits += sum(1 for b in online if o.required_bay_capability in b.capabilities and b.max_lift_kg >= o.vehicle_weight_kg)
        lits += sum(1 for t in snapshot.technicians if o.required_skill in t.skills and (not o.required_cert or o.required_cert in t.certifications))
    return n, lits


def is_sequencing_problem(snapshot: RooftopSnapshot) -> bool:
    """Few bay/technician choices per job (a classic job shop): the work is in the order, not the assignment.

    CP-SAT's no-overlap reasoning is strongest there and neighbourhood search adds little, so the exact model
    gets the whole budget. Dealer days have ~13-25 choices per job and never qualify."""
    n, lits = assignment_literals(snapshot)
    return 0 < n and lits <= SPARSE_LITERALS_MAX and lits / n <= SPARSE_FREEDOM_MAX


def default_budget_s(snapshot: RooftopSnapshot) -> float:
    """Planner budget used by the product and by every benchmark: 1.8 s (<=30 jobs), 4.4 s beyond.

    The end-to-end target is 5 s from click to verified proposal, so ~0.6 s is left for baselines,
    Promise Confidence, the verifier and the database."""
    n = sum(1 for o in snapshot.operations if o.state == OperationState.PENDING)
    return 1.8 if n <= 30 else 4.4


def plan_hybrid(
    snapshot: RooftopSnapshot,
    *,
    weights: EconomicWeights | None = None,
    budget_s: float | None = None,
    use_cpsat: bool = True,
    use_local_search: bool = True,
    full_model_max_pending_ops: int = 30,
    hybrid_model_max_pending_ops: int = 60,
    seed: int = 1,
    num_workers: int = 4,
) -> HybridResult:
    w = weights or EconomicWeights()
    try:  # load the optimiser before the clock starts: a cold import must not eat a 1.8 s budget
        from ortools.sat.python import cp_model as _warm  # noqa: F401
    except ImportError:
        pass
    t0 = time.perf_counter()
    if budget_s is None:
        budget_s = default_budget_s(snapshot)
    deadline = t0 + budget_s
    options = decision_parts(snapshot)
    combos = _sourcing_combos(options)
    adv = advisor_sourcing(snapshot, options, w)
    fast = {p: min(o[1:], key=lambda x: (x.eta_p90_min, x.freight_usd)) for p, o in options.items()}
    # most useful first: today's practice, waiting, expediting everything; then the rest
    ordered: list[dict[str, SourcingOption]] = []
    for cb in [adv, combos[0] if combos else {}, fast, *combos]:
        if cb not in ordered:
            ordered.append(cb)
    combos = ordered
    pending_large = sum(1 for o in snapshot.operations if o.state == OperationState.PENDING) > DECOMPOSE_ABOVE_PENDING
    rules_deadline = t0 + budget_s * (0.25 if pending_large else 10.0)
    rule_cache: dict[tuple[str, tuple[tuple[str, str | None], ...]], PlanCandidate] = {}
    by_method: dict[str, float] = {}
    timings: dict[str, float] = {}
    best: PlanCandidate | None = None
    evals = 0

    if pending_large:
        # large shop: the dispatcher plans the baselines need (EDD x advisor / wait / fastest) come first, so
        # they are cached for the comparison; the deadline is then checked after every plan
        head = [(cb, "edd") for cb in combos[:3]]
        plan_order = head + [(cb, r) for k, cb in enumerate(combos) for r in RULES if not (k < 3 and r == "edd")]
    else:
        plan_order = [(cb, r) for cb in combos for r in RULES]
    for k_eval, (combo, rule) in enumerate(plan_order):
        n_head = 3 if pending_large else 0  # the baseline plans are needed anyway: never cut them
        if best is not None and k_eval >= n_head and time.perf_counter() > rules_deadline and (pending_large or k_eval % len(RULES) == 0):
            break  # large shop: leave the time to the optimiser
        c = _evaluate(snapshot, w, combo, strategy=rule)
        evals += 1
        if c is None:
            continue
        rule_cache[(rule, combo_key(combo))] = c
        by_method[rule] = min(by_method.get(rule, float("inf")), c.total_usd)
        if best is None or is_better(c.cost, best.cost, w):
            best = c
    timings["rules_ms"] = (time.perf_counter() - t0) * 1000.0
    if best is None:  # pragma: no cover - plan_heuristic with spill always succeeds
        raise RuntimeError("no feasible candidate")

    pending_n = sum(1 for o in snapshot.operations if o.state == OperationState.PENDING)
    run_cp = use_cpsat and pending_n > 0
    if use_local_search:
        t1 = time.perf_counter()
        ls_share = (0.2 if pending_n <= full_model_max_pending_ops else LS_SHARE_LARGE) if run_cp else 0.9
        ls_deadline = min(deadline, t1 + max(0.0, deadline - t1) * ls_share)
        improved, n = local_search(snapshot, w, best, deadline=ls_deadline)
        evals += n
        by_method["local_search"] = improved.total_usd
        if is_better(improved.cost, best.cost, w):
            best = improved
        if w.promise_first and best.cost.late_ro_count:
            t_pr = time.perf_counter()
            pr_deadline = min(deadline, t_pr + max(0.0, deadline - t_pr) * (PR_SHARE if run_cp else 0.9))
            repaired, n = promise_repair(snapshot, w, best, deadline=pr_deadline)
            evals += n
            by_method["promise_repair"] = repaired.total_usd
            if is_better(repaired.cost, best.cost, w):
                best = repaired
            timings["promise_repair_ms"] = (time.perf_counter() - t_pr) * 1000.0
        timings["local_search_ms"] = (time.perf_counter() - t1) * 1000.0

    lb: float | None = None
    status = "SKIPPED"
    sequencing = run_cp and pending_n > full_model_max_pending_ops and is_sequencing_problem(snapshot)
    if run_cp and (pending_n <= full_model_max_pending_ops or sequencing):
        t2 = time.perf_counter()
        remaining = max(0.1, deadline - t2 - 0.02)
        if sequencing and SEQ_LMAX_SHARE > 0 and best.cost.late_ro_count > 0:
            # phase 1: minimise the worst lateness (strong propagation); phase 2 below polishes with it as hint
            c1, _, _ = solve_joint_cpsat(
                snapshot, w, options, hint=best, time_limit_s=SEQ_LMAX_SHARE * remaining, seed=seed, num_workers=num_workers, min_lateness_phase=True
            )
            if c1 is not None and is_better(c1.cost, best.cost, w):
                best = c1
                by_method["cpsat_min_lateness"] = c1.total_usd
            remaining = max(0.1, deadline - time.perf_counter() - 0.02)
        # sequencing models: one search worker per core (measured: 27 vs 38 broken on 16 hard JSPLIB instances at 4.4 s)
        workers = min(num_workers, os.cpu_count() or 1) if sequencing else num_workers
        cand, lb, status = solve_joint_cpsat(
            snapshot, w, options, hint=best, time_limit_s=remaining, seed=seed, num_workers=workers, fairness_in_objective=not sequencing
        )
        timings["cpsat_ms"] = (time.perf_counter() - t2) * 1000.0
        if cand is not None:
            by_method["cpsat_joint"] = cand.total_usd
            if is_better(cand.cost, best.cost, w):
                best = cand
    elif run_cp:
        # Mid-size: race the exact joint model (bound + strong on <=60 jobs) against LNS.
        # Large: two LNS workers with different seeds sharing one incumbent.
        # CP-SAT releases the GIL while searching, so threads use separate cores.
        from concurrent.futures import ThreadPoolExecutor

        t2 = time.perf_counter()
        remaining = max(0.1, deadline - t2 - 0.03)
        shared = SharedIncumbent(best, w)
        with ThreadPoolExecutor(max_workers=2) as pool:
            full_fut = None
            lns2_fut = None
            if pending_n <= hybrid_model_max_pending_ops:
                full_fut = pool.submit(solve_joint_cpsat, snapshot, w, options, hint=best, time_limit_s=remaining, seed=seed, num_workers=1)
            else:
                lns2_fut = pool.submit(
                    lns_cpsat, snapshot, w, options, best, deadline=deadline - 0.03, seed=seed + 101, shared=shared, promise_phase=LNS_PROMISE_PHASE
                )
            fut_b = pool.submit(lns_cpsat, snapshot, w, options, best, deadline=deadline - 0.03, seed=seed, shared=shared, promise_phase=LNS_PROMISE_PHASE)
            lns_best, iters = fut_b.result()
            if full_fut is not None:
                cand, lb, full_status = full_fut.result()
                status = f"{full_status}|LNS_{iters}"
                if cand is not None:
                    by_method["cpsat_joint"] = cand.total_usd
                    shared.offer(cand)
            elif lns2_fut is not None:
                _, iters2 = lns2_fut.result()
                status = f"LNS2x_{iters}+{iters2}"
        by_method["cpsat_lns"] = lns_best.total_usd
        if is_better(shared.get().cost, best.cost, w):
            best = shared.get()
        timings["cpsat_race_ms"] = (time.perf_counter() - t2) * 1000.0
    timings["total_ms"] = (time.perf_counter() - t0) * 1000.0
    return HybridResult(best=best, by_method=by_method, lower_bound_usd=lb, cpsat_status=status, timings_ms=timings, evaluations=evals, rule_cache=rule_cache)
