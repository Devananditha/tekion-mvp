from __future__ import annotations

from collections import defaultdict
import heapq
import time
from typing import Any

from app.planner.timeline import INF, Timeline
from app.services.ledger import PRIORITY_WEIGHTS


def _bay_supports_skills(bay: dict[str, Any], needed_skills: set[str]) -> bool:
    caps = set(bay.get("capabilities", []))
    if needed_skills.issubset(caps):
        return True
    return needed_skills == {"general"} and "standard" in caps


def _windows_overlap(a_start: int, a_end: int, b_start: int, b_end: int) -> bool:
    return a_start < b_end and b_start < a_end


def _compute_remaining_chain(units: list[dict[str, Any]]) -> dict[str, int]:
    """Longest path duration (including self) from each op to any sink in its RO DAG."""
    by_op = {u["operation_id"]: u for u in units}
    children: dict[str, list[str]] = defaultdict(list)
    for u in units:
        for d in u.get("dependencies", []):
            if d in by_op:
                children[d].append(u["operation_id"])
    memo: dict[str, int] = {}

    def dfs(op_id: str) -> int:
        if op_id in memo:
            return memo[op_id]
        dur = int(by_op[op_id]["duration_min"])
        best_child = max((dfs(ch) for ch in children.get(op_id, [])), default=0)
        memo[op_id] = dur + best_child
        return memo[op_id]

    for u in units:
        dfs(u["operation_id"])
    return memo


def _score_actions(
    actions: list[dict[str, Any]],
    orders_by_id: dict[str, dict[str, Any]],
    unit_by_op: dict[str, dict[str, Any]],
) -> tuple[int, int, int, int]:
    """4-tier proxy matching ledger.py: (weighted_lateness, heavy_bay_blocked, churn_min, moved_ops)."""
    ro_end: dict[str, int] = {}
    ro_start: dict[str, int] = {}
    churn_min = 0
    moved_ops = 0
    for a in actions:
        ro_id = a["repair_order_id"]
        op_id = a["operation_id"]
        s = int(a["start_min"])
        e = int(a["end_min"])
        ro_end[ro_id] = max(ro_end.get(ro_id, 0), e)
        ro_start[ro_id] = min(ro_start.get(ro_id, s), s)
        u = unit_by_op[op_id]
        orig_s = int(u.get("start_min", s))
        churn_min += abs(s - orig_s)
        if s != orig_s or a["technician_id"] != u.get("technician_id") or a["bay_id"] != u.get("bay_id"):
            moved_ops += 1

    w_late = 0
    heavy_blocked = 0
    for ro_id, order in orders_by_id.items():
        if ro_id not in ro_end:
            continue
        w = PRIORITY_WEIGHTS.get(order.get("priority", "NORMAL"), 1)
        late = max(0, ro_end[ro_id] - int(order["promise_min"]))
        w_late += w * late
        if order.get("physical_state") == "IMMOBILISED":
            occ_s = min(ro_start[ro_id], int(order["bay_occupied_since_min"])) if order.get("bay_occupied_since_min") is not None else ro_start[ro_id]
            heavy_blocked += max(0, ro_end[ro_id] - occ_s)

    return (w_late, heavy_blocked, churn_min, moved_ops)


def _run_single_policy(
    policy: str,
    *,
    state: dict[str, Any],
    units: list[dict[str, Any]],
    part_ready_by_op: dict[str, int],
    immutable_ops: set[str],
    tech_outages: dict[str, list[tuple[int, int]]],
    bay_outages: dict[str, list[tuple[int, int]]],
    rem_chain: dict[str, int],
    boosted_ros: set[str] | None = None,
    failed_ro_out: list[str] | None = None,
) -> list[dict[str, Any]] | None:
    boosted_ros = boosted_ros or set()
    calendar = state["operating_calendar"]
    open_min = int(calendar.get("open_min", 480))
    effective_close = int(
        calendar.get("overtime_close_min", calendar["close_min"])
        if calendar.get("overtime_approved")
        else calendar["close_min"]
    )
    explicit_now = state.get("now_min")
    now_m = int(explicit_now) if explicit_now is not None else None

    techs = state["technicians"]
    bays = state["bays"]
    orders_by_id = {o["id"]: o for o in state.get("repair_orders", [])}
    tech_idx_by_id = {t["id"]: i for i, t in enumerate(techs)}
    bay_idx_by_id = {b["id"]: i for i, b in enumerate(bays)}
    unit_by_op = {u["operation_id"]: u for u in units}

    # Build Timelines
    t_tls: list[Timeline] = []
    t_flex: list[int] = []
    for t in techs:
        ts = max(open_min, int(t.get("available_from", open_min)))
        te = min(effective_close, int(t.get("available_to", effective_close)))
        t_tls.append(Timeline(ts, te, tech_outages.get(t["id"], [])))
        t_flex.append(len(t.get("skills", [])) + len(t.get("certifications", [])))

    b_tls: list[Timeline] = []
    b_flex: list[int] = []
    for b in bays:
        blocks = list(bay_outages.get(b["id"], []))
        if not b.get("online", True):
            blocks.append((0, 10**6))
        b_tls.append(Timeline(open_min, effective_close, blocks))
        b_flex.append(len(b.get("capabilities", [])) + len(b.get("equipment", [])))

    ro_tls: dict[str, Timeline] = {ro_id: Timeline(0, 10**6) for ro_id in orders_by_id}

    # Precompute eligibility and static ready lower bounds
    elig_t_map: dict[str, list[int]] = {}
    elig_b_map: dict[str, list[int]] = {}
    static_ready: dict[str, int] = {}

    for u in units:
        op_id = u["operation_id"]
        ro_id = u["repair_order_id"]
        order = orders_by_id[ro_id]
        dur = int(u["duration_min"])
        is_completed = u.get("status") == "COMPLETED" or order.get("status") == "COMPLETED"
        is_immob = order.get("physical_state") == "IMMOBILISED"

        if is_completed and u.get("technician_id") in tech_idx_by_id:
            elig_t = [tech_idx_by_id[u["technician_id"]]]
        else:
            req_sk = set(u.get("required_skills", []))
            req_cert = set(u.get("required_certifications", []))
            elig_t = [
                i
                for i, t in enumerate(techs)
                if req_sk <= set(t.get("skills", []))
                and req_cert <= set(t.get("certifications", []))
                and min(effective_close, int(t["available_to"])) - max(open_min, int(t["available_from"])) >= dur
            ]
        if not elig_t:
            return None

        if is_immob:
            auth_bay_id = order.get("bay_id") or u.get("order_bay_id")
            if auth_bay_id not in bay_idx_by_id or not bays[bay_idx_by_id[auth_bay_id]].get("online", True):
                return None
            bi = bay_idx_by_id[auth_bay_id]
            b_obj = bays[bi]
            if (
                not _bay_supports_skills(b_obj, set(u.get("required_skills", [])))
                or not (set(u.get("required_equipment", [])) <= set(b_obj.get("equipment", [])))
                or int(b_obj.get("lift_capacity_kg", 0)) < int(u.get("required_lift_capacity_kg", 0))
            ):
                return None
            elig_b = [bi]
        else:
            req_sk = set(u.get("required_skills", []))
            req_eq = set(u.get("required_equipment", []))
            req_lift = int(u.get("required_lift_capacity_kg", 0))
            elig_b = [
                i
                for i, b in enumerate(bays)
                if b.get("online", True)
                and _bay_supports_skills(b, req_sk)
                and req_eq <= set(b.get("equipment", []))
                and int(b.get("lift_capacity_kg", 0)) >= req_lift
            ]
        if not elig_b:
            return None

        elig_t_map[op_id] = elig_t
        elig_b_map[op_id] = elig_b

        r = max(open_min, int(u.get("earliest_start_min", open_min)))
        if not is_completed:
            r = max(r, int(part_ready_by_op.get(op_id, 0)))
            if now_m is not None and u.get("status") not in {"COMPLETED", "IN_PROGRESS"}:
                if int(u.get("start_min", 0)) >= now_m or u.get("status") == "WAITING_PARTS":
                    r = max(r, now_m)
        static_ready[op_id] = r

    placed: dict[str, tuple[int, int, int]] = {}  # op_id -> (start, ti, bi)
    children: dict[str, list[str]] = defaultdict(list)
    indeg: dict[str, int] = {}
    for u in units:
        op_id = u["operation_id"]
        deps = [d for d in u.get("dependencies", []) if d in unit_by_op]
        indeg[op_id] = len(deps)
        for d in deps:
            children[d].append(op_id)

    # Book immutable operations first
    for u in units:
        op_id = u["operation_id"]
        if op_id not in immutable_ops:
            continue
        ti = tech_idx_by_id.get(u.get("technician_id"))
        bi = bay_idx_by_id.get(u.get("bay_id"))
        if ti is None or bi is None or ti not in elig_t_map[op_id] or bi not in elig_b_map[op_id]:
            return None
        s = int(u["start_min"])
        d = int(u["duration_min"])
        # Check conflicts with non-completed outages or already placed items
        is_completed = u.get("status") == "COMPLETED" or orders_by_id[u["repair_order_id"]].get("status") == "COMPLETED"
        if not is_completed:
            if t_tls[ti].overlapping(s, s + d) or b_tls[bi].overlapping(s, s + d) or ro_tls[u["repair_order_id"]].overlapping(s, s + d):
                return None
        t_tls[ti].book(s, s + d, 1)
        b_tls[bi].book(s, s + d, 1)
        ro_tls[u["repair_order_id"]].book(s, s + d, 1)
        placed[op_id] = (s, ti, bi)

    # Decrement indeg for placed immutable ops
    for op_id in list(placed.keys()):
        for ch in children.get(op_id, []):
            indeg[ch] -= 1

    # Track IMMOBILISED ROs so we book their full hold as soon as their last op is placed
    ops_by_ro: dict[str, list[str]] = defaultdict(list)
    for u in units:
        ops_by_ro[u["repair_order_id"]].append(u["operation_id"])
    immob_hold_booked: set[str] = set()

    def _maybe_book_immob_hold(ro_id: str) -> bool:
        order = orders_by_id[ro_id]
        if order.get("physical_state") != "IMMOBILISED" or ro_id in immob_hold_booked:
            return True
        ro_ops = ops_by_ro[ro_id]
        if not all(oid in placed for oid in ro_ops):
            return True
        auth_bay_id = order.get("bay_id") or unit_by_op[ro_ops[0]].get("order_bay_id")
        bi = bay_idx_by_id[auth_bay_id]
        ro_min_s = min(placed[oid][0] for oid in ro_ops)
        ro_max_e = max(placed[oid][0] + int(unit_by_op[oid]["duration_min"]) for oid in ro_ops)
        occ_s = min(ro_min_s, int(order["bay_occupied_since_min"])) if order.get("bay_occupied_since_min") is not None else ro_min_s
        # Check if any OTHER RO already overlaps [occ_s, ro_max_e) on bi
        # Note: our own ops are in b_tls[bi], so check against all placed ops of OTHER ROs + bay_outages
        for os_, oe in bay_outages.get(auth_bay_id, []):
            if _windows_overlap(occ_s, ro_max_e, os_, oe):
                return False
        for oid, (ps, _, pbi) in placed.items():
            if pbi == bi and unit_by_op[oid]["repair_order_id"] != ro_id:
                pe = ps + int(unit_by_op[oid]["duration_min"])
                if _windows_overlap(occ_s, ro_max_e, ps, pe):
                    return False
        b_tls[bi].book(occ_s, ro_max_e, 1)
        immob_hold_booked.add(ro_id)
        return True

    for ro_id in orders_by_id:
        if not _maybe_book_immob_hold(ro_id):
            return None

    def _priority_tuple(u: dict[str, Any]) -> tuple:
        op_id = u["operation_id"]
        ro_id = u["repair_order_id"]
        order = orders_by_id[ro_id]
        w = PRIORITY_WEIGHTS.get(order.get("priority", "NORMAL"), 1)
        promise = int(order["promise_min"])
        is_immob = 0 if order.get("physical_state") == "IMMOBILISED" else 1
        boost = 0 if ro_id in boosted_ros else 1
        r = static_ready[op_id]
        for dep in u.get("dependencies", []):
            if dep in placed:
                r = max(r, placed[dep][0] + int(unit_by_op[dep]["duration_min"]))
        slack = promise - r - rem_chain[op_id]
        nel_b = len(elig_b_map[op_id])
        nel = len(elig_t_map[op_id]) * nel_b
        if policy == "STABILITY":
            return (boost, is_immob, int(u.get("start_min", r)), -w, promise, op_id)
        if policy == "CHAIN_SLACK":
            return (boost, is_immob, -w if slack < 60 else 0, slack, -w, -rem_chain[op_id], op_id)
        if policy == "MCF_CHAIN":
            return (boost, is_immob, nel, slack, -w, op_id)
        if policy == "SCARCE_BAY":
            return (boost, is_immob, nel_b, -rem_chain[op_id], slack, -w, op_id)
        # WEDD
        return (boost, is_immob, promise - 30 * (w - 1), -w, slack, op_id)

    heap: list[tuple[tuple, str]] = []
    for u in units:
        op_id = u["operation_id"]
        if op_id not in placed and indeg[op_id] == 0:
            heapq.heappush(heap, (_priority_tuple(u), op_id))

    def _find_best_slot(u: dict[str, Any], r: int) -> tuple[int, int, int] | None:
        op_id = u["operation_id"]
        ro_id = u["repair_order_id"]
        d = int(u["duration_min"])
        et = elig_t_map[op_id]
        eb = elig_b_map[op_id]
        orig_s = int(u.get("start_min", r))
        orig_ti = tech_idx_by_id.get(u.get("technician_id"))
        orig_bi = bay_idx_by_id.get(u.get("bay_id"))

        # In STABILITY policy, try exact original slot first!
        if policy == "STABILITY" and orig_s >= r and orig_s + d <= effective_close and orig_ti in et and orig_bi in eb:
            if (
                t_tls[orig_ti].in_hours(orig_s, d)
                and b_tls[orig_bi].in_hours(orig_s, d)
                and not t_tls[orig_ti].overlapping(orig_s, orig_s + d)
                and not b_tls[orig_bi].overlapping(orig_s, orig_s + d)
                and not ro_tls[ro_id].overlapping(orig_s, orig_s + d)
            ):
                return (orig_s, orig_ti, orig_bi)

        best_start = INF
        cands: list[tuple[int, int, int]] = []
        tl = sorted((t_tls[ti].next_fit(r, d, effective_close), ti) for ti in et)
        bl = sorted((b_tls[bi].next_fit(r, d, effective_close), bi) for bi in eb)
        if not tl or not bl or tl[0][0] >= INF or bl[0][0] >= INF:
            return None

        eps = 15
        for t1, ti in tl:
            if t1 > best_start + eps or t1 >= INF:
                break
            for b1, bi in bl:
                lb = max(t1, b1)
                if lb > best_start + eps or b1 >= INF:
                    break
                cur = lb
                while True:
                    a = t_tls[ti].next_fit(cur, d, effective_close)
                    if a >= INF:
                        break
                    b = b_tls[bi].next_fit(a, d, effective_close)
                    if b >= INF:
                        a = INF
                        break
                    c = ro_tls[ro_id].next_fit(b, d, effective_close)
                    if c == a:
                        break
                    cur = max(b, c)
                if a >= INF or a + d > effective_close:
                    continue
                cands.append((a, ti, bi))
                if a < best_start:
                    best_start = a
        if not cands:
            return None
        promise = int(orders_by_id[ro_id]["promise_min"])
        pool = [c for c in cands if c[0] <= best_start + eps]
        if best_start + d <= promise:
            pool = [c for c in pool if c[0] + d <= promise] or pool
        pool.sort(
            key=lambda c: (
                0 if (c[0] == orig_s and c[1] == orig_ti and c[2] == orig_bi) else 1,
                t_flex[c[1]] + b_flex[c[2]],
                c[0],
            )
        )
        return pool[0]

    while heap:
        _, op_id = heapq.heappop(heap)
        if op_id in placed:
            continue
        u = unit_by_op[op_id]
        r = static_ready[op_id]
        for dep in u.get("dependencies", []):
            if dep in placed:
                r = max(r, placed[dep][0] + int(unit_by_op[dep]["duration_min"]))
        slot = _find_best_slot(u, r)
        if slot is None:
            if failed_ro_out is not None:
                failed_ro_out.append(u["repair_order_id"])
            return None
        s, ti, bi = slot
        d = int(u["duration_min"])
        t_tls[ti].book(s, s + d, 1)
        b_tls[bi].book(s, s + d, 1)
        ro_tls[u["repair_order_id"]].book(s, s + d, 1)
        placed[op_id] = (s, ti, bi)
        if not _maybe_book_immob_hold(u["repair_order_id"]):
            return None
        for ch in children.get(op_id, []):
            indeg[ch] -= 1
            if indeg[ch] == 0:
                heapq.heappush(heap, (_priority_tuple(unit_by_op[ch]), ch))

    if len(placed) != len(units):
        return None

    actions: list[dict[str, Any]] = []
    for u in units:
        op_id = u["operation_id"]
        ro_id = u["repair_order_id"]
        order = orders_by_id[ro_id]
        s, ti, bi = placed[op_id]
        d = int(u["duration_min"])
        tech_id = techs[ti]["id"]
        bay_id = bays[bi]["id"]
        actions.append(
            {
                "repair_order_id": ro_id,
                "operation_id": op_id,
                "technician_id": tech_id,
                "bay_id": bay_id,
                "start_min": s,
                "end_min": s + d,
                "duration_min": d,
                "physical_state": order.get("physical_state", "STABLE"),
                "status": "RESCHEDULED"
                if (s != int(u.get("start_min", s)) or bay_id != u.get("bay_id") or tech_id != u.get("technician_id"))
                else "SCHEDULED",
            }
        )
    return actions


def solve_heuristic_portfolio(
    *,
    state: dict[str, Any],
    units: list[dict[str, Any]],
    part_ready_by_op: dict[str, int],
    immutable_ops: set[str],
    tech_outages: dict[str, list[tuple[int, int]]],
    bay_outages: dict[str, list[tuple[int, int]]],
) -> dict[str, Any]:
    """Run 4 complementary constructive policies and pick the lexicographically best feasible schedule."""
    t0 = time.perf_counter()
    orders_by_id = {o["id"]: o for o in state.get("repair_orders", [])}
    unit_by_op = {u["operation_id"]: u for u in units}
    rem_chain = _compute_remaining_chain(units)

    best_actions: list[dict[str, Any]] | None = None
    best_score: tuple[int, int, int, int] | None = None
    best_policy = ""
    policy_results: list[dict[str, Any]] = []

    failed_ros: set[str] = set()
    for policy in ("STABILITY", "CHAIN_SLACK", "MCF_CHAIN", "SCARCE_BAY", "WEDD"):
        f_out: list[str] = []
        actions = _run_single_policy(
            policy,
            state=state,
            units=units,
            part_ready_by_op=part_ready_by_op,
            immutable_ops=immutable_ops,
            tech_outages=tech_outages,
            bay_outages=bay_outages,
            rem_chain=rem_chain,
            failed_ro_out=f_out,
        )
        if actions is None:
            failed_ros.update(f_out)
            policy_results.append({"policy": policy, "feasible": False})
            continue
        score = _score_actions(actions, orders_by_id, unit_by_op)
        policy_results.append({"policy": policy, "feasible": True, "score": score})
        if best_score is None or score < best_score:
            best_score = score
            best_actions = actions
            best_policy = policy

    if best_actions is None and failed_ros:
        boosted = set(failed_ros)
        for policy in ("CHAIN_SLACK", "MCF_CHAIN"):
            f_out = []
            actions = _run_single_policy(
                policy,
                state=state,
                units=units,
                part_ready_by_op=part_ready_by_op,
                immutable_ops=immutable_ops,
                tech_outages=tech_outages,
                bay_outages=bay_outages,
                rem_chain=rem_chain,
                boosted_ros=boosted,
                failed_ro_out=f_out,
            )
            if actions is not None:
                score = _score_actions(actions, orders_by_id, unit_by_op)
                policy_results.append({"policy": f"{policy}_BOOST", "feasible": True, "score": score})
                if best_score is None or score < best_score:
                    best_score = score
                    best_actions = actions
                    best_policy = f"{policy}_BOOST"
            else:
                boosted.update(f_out)
                policy_results.append({"policy": f"{policy}_BOOST", "feasible": False})

    runtime_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return {
        "feasible": best_actions is not None,
        "actions": best_actions or [],
        "best_policy": best_policy,
        "best_score": best_score,
        "policy_results": policy_results,
        "runtime_ms": runtime_ms,
    }
