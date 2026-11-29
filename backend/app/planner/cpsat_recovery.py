from __future__ import annotations

from collections import defaultdict
import time
from typing import Any

from app.services.ledger import PRIORITY_WEIGHTS


def _windows_overlap(a_start: int, a_end: int, b_start: int, b_end: int) -> bool:
    return a_start < b_end and b_start < a_end


def _bay_supports_skills(bay: dict[str, Any], needed_skills: set[str]) -> bool:
    caps = set(bay.get("capabilities", []))
    if needed_skills.issubset(caps):
        return True
    return needed_skills == {"general"} and "standard" in caps


def _determine_tick_unit(
    state: dict[str, Any],
    units: list[dict[str, Any]],
    part_ready_by_op: dict[str, int],
    tech_outages: dict[str, list[tuple[int, int]]],
    bay_outages: dict[str, list[tuple[int, int]]],
) -> int:
    calendar = state["operating_calendar"]
    configured = int(calendar.get("tick_minutes", 5))
    if configured <= 1:
        return 1
    values: list[int] = [int(calendar["open_min"]), int(calendar["close_min"])]
    if state.get("now_min") is not None:
        values.append(int(state["now_min"]))
    if calendar.get("overtime_close_min") is not None:
        values.append(int(calendar["overtime_close_min"]))
    for t in state.get("technicians", []):
        values.extend([int(t["available_from"]), int(t["available_to"])])
    for u in units:
        values.extend([
            int(u["duration_min"]),
            int(u["start_min"]),
            int(u["promise_min"]),
            int(u["earliest_start_min"]),
            int(part_ready_by_op.get(u["operation_id"], 0)),
        ])
        if u.get("bay_occupied_since_min") is not None:
            values.append(int(u["bay_occupied_since_min"]))
    for wins in list(tech_outages.values()) + list(bay_outages.values()):
        for os_, oe in wins:
            values.extend([int(os_), int(oe)])
    return configured if all(v % configured == 0 for v in values) else 1


def solve_joint_cpsat(
    *,
    state: dict[str, Any],
    units: list[dict[str, Any]],
    part_ready_by_op: dict[str, int],
    immutable_ops: set[str],
    tech_outages: dict[str, list[tuple[int, int]]],
    bay_outages: dict[str, list[tuple[int, int]]],
    time_limit_sec: float = 2.0,
    seed: int = 20261127,
    workers: int = 1,
    hint_actions: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Full-DAG joint CP-SAT recovery solver with exact C1-C7 parity and 4-tier objective."""
    from ortools.sat.python import cp_model

    t0 = time.perf_counter()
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

    tick = _determine_tick_unit(state, units, part_ready_by_op, tech_outages, bay_outages)

    def to_t(m: int) -> int:
        return m // tick

    open_t = to_t(open_min)
    close_t = to_t(effective_close)

    m = cp_model.CpModel()
    S: dict[str, cp_model.IntVar] = {}
    E: dict[str, cp_model.IntVar] = {}
    op_tech_vars: dict[str, list[tuple[int, cp_model.IntVar]]] = {}
    op_bay_vars: dict[str, list[tuple[int, cp_model.IntVar]]] = {}

    # Separate non-completed intervals vs completed intervals on resources so outages don't clash with historical COMPLETED ops
    tech_noncomp_ivs: dict[int, list[cp_model.IntervalVar]] = defaultdict(list)
    tech_all_ivs: dict[int, list[cp_model.IntervalVar]] = defaultdict(list)
    bay_noncomp_ivs: dict[int, list[cp_model.IntervalVar]] = defaultdict(list)
    bay_all_ivs: dict[int, list[cp_model.IntervalVar]] = defaultdict(list)
    ro_ivs: dict[str, list[cp_model.IntervalVar]] = defaultdict(list)

    hint_by_op = {a["operation_id"]: a for a in (hint_actions or [])}
    unit_by_op = {u["operation_id"]: u for u in units}
    ops_by_ro: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for u in units:
        ops_by_ro[u["repair_order_id"]].append(u)

    immobilised_ros: set[str] = {
        ro_id for ro_id, ro in orders_by_id.items() if ro.get("physical_state") == "IMMOBILISED"
    }

    obj_terms: list[cp_model.LinearExpr] = []

    for u in units:
        op_id = u["operation_id"]
        ro_id = u["repair_order_id"]
        order = orders_by_id[ro_id]
        dur_min = int(u["duration_min"])
        dur_t = to_t(dur_min)
        is_completed = u.get("status") == "COMPLETED" or order.get("status") == "COMPLETED"
        is_imm = op_id in immutable_ops
        is_immob_ro = ro_id in immobilised_ros

        # Eligible technicians
        if is_completed and u.get("technician_id") in tech_idx_by_id:
            elig_t = [tech_idx_by_id[u["technician_id"]]]
        elif is_imm and u.get("technician_id") in tech_idx_by_id:
            t_obj = techs[tech_idx_by_id[u["technician_id"]]]
            if set(u.get("required_skills", [])) <= set(t_obj.get("skills", [])) and set(
                u.get("required_certifications", [])
            ) <= set(t_obj.get("certifications", [])):
                elig_t = [tech_idx_by_id[u["technician_id"]]]
            else:
                return {"status": "INFEASIBLE", "reason": "IMMUTABLE_OP_UNQUALIFIED_TECH", "actions": []}
        else:
            req_sk = set(u.get("required_skills", []))
            req_cert = set(u.get("required_certifications", []))
            elig_t = [
                i
                for i, t in enumerate(techs)
                if req_sk <= set(t.get("skills", []))
                and req_cert <= set(t.get("certifications", []))
                and int(t["available_to"]) - int(t["available_from"]) >= dur_min
            ]
        if not elig_t:
            return {"status": "INFEASIBLE", "reason": "NO_ELIGIBLE_TECH", "actions": []}

        # Eligible bays
        if is_immob_ro:
            auth_bay_id = order.get("bay_id") or u.get("order_bay_id")
            if auth_bay_id not in bay_idx_by_id or not bays[bay_idx_by_id[auth_bay_id]].get("online", True):
                return {"status": "INFEASIBLE", "reason": "IMMOBILISED_BAY_UNAVAILABLE", "actions": []}
            bi = bay_idx_by_id[auth_bay_id]
            b_obj = bays[bi]
            if (
                not _bay_supports_skills(b_obj, set(u.get("required_skills", [])))
                or not (set(u.get("required_equipment", [])) <= set(b_obj.get("equipment", [])))
                or int(b_obj.get("lift_capacity_kg", 0)) < int(u.get("required_lift_capacity_kg", 0))
            ):
                return {"status": "INFEASIBLE", "reason": "IMMOBILISED_BAY_INCAPABLE", "actions": []}
            elig_b = [bi]
        elif is_imm and u.get("bay_id") in bay_idx_by_id:
            elig_b = [bay_idx_by_id[u["bay_id"]]]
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
            return {"status": "INFEASIBLE", "reason": "NO_ELIGIBLE_BAY", "actions": []}

        # Bounds for start_t
        if is_imm:
            lb_t = ub_t = to_t(int(u["start_min"]))
        else:
            lb_min = max(open_min, int(u.get("earliest_start_min", open_min)))
            if not is_completed:
                lb_min = max(lb_min, int(part_ready_by_op.get(op_id, 0)))
                if now_m is not None and u.get("status") not in {"COMPLETED", "IN_PROGRESS"}:
                    if int(u.get("start_min", 0)) >= now_m or u.get("status") == "WAITING_PARTS":
                        lb_min = max(lb_min, now_m)
            lb_min = max(lb_min, min(max(open_min, int(techs[i]["available_from"])) for i in elig_t))
            ub_min = min(effective_close, max(min(effective_close, int(techs[i]["available_to"])) for i in elig_t)) - dur_min
            if ub_min < lb_min:
                return {"status": "INFEASIBLE", "reason": "EMPTY_TIME_WINDOW", "actions": []}
            lb_t = to_t(lb_min)
            ub_t = to_t(ub_min)

        s = m.NewIntVar(lb_t, ub_t, f"s_{op_id}")
        e = m.NewIntVar(lb_t + dur_t, ub_t + dur_t, f"e_{op_id}")
        m.Add(e == s + dur_t)
        S[op_id] = s
        E[op_id] = e

        # Intra-RO non-overlap
        ro_ivs[ro_id].append(m.NewFixedSizeIntervalVar(s, dur_t, f"ro_{op_id}"))

        h = hint_by_op.get(op_id)
        if h and not is_imm:
            m.AddHint(s, min(max(to_t(int(h["start_min"])), lb_t), ub_t))

        # Tech assignment
        t_vars: list[tuple[int, cp_model.IntVar]] = []
        for ti in elig_t:
            t_obj = techs[ti]
            tv = m.NewBoolVar(f"t_{op_id}_{ti}") if len(elig_t) > 1 else m.NewConstant(1)
            t_vars.append((ti, tv))
            if not is_imm:
                t_start_t = to_t(max(open_min, int(t_obj["available_from"])))
                t_end_t = to_t(min(effective_close, int(t_obj["available_to"])))
                if len(elig_t) > 1:
                    m.Add(s >= t_start_t).OnlyEnforceIf(tv)
                    m.Add(e <= t_end_t).OnlyEnforceIf(tv)
                else:
                    m.Add(s >= t_start_t)
                    m.Add(e <= t_end_t)
            if len(elig_t) > 1:
                iv = m.NewOptionalFixedSizeIntervalVar(s, dur_t, tv, f"tiv_{op_id}_{ti}")
            else:
                iv = m.NewFixedSizeIntervalVar(s, dur_t, f"tiv_{op_id}_{ti}")
            tech_all_ivs[ti].append(iv)
            if not is_completed:
                tech_noncomp_ivs[ti].append(iv)
            if h and len(elig_t) > 1 and not is_imm:
                m.AddHint(tv, 1 if techs[ti]["id"] == h.get("technician_id") else 0)
        if len(elig_t) > 1:
            m.Add(sum(tv for _, tv in t_vars) == 1)
        op_tech_vars[op_id] = t_vars

        # Bay assignment
        b_vars: list[tuple[int, cp_model.IntVar]] = []
        for bi in elig_b:
            bv = m.NewBoolVar(f"b_{op_id}_{bi}") if len(elig_b) > 1 else m.NewConstant(1)
            b_vars.append((bi, bv))
            if len(elig_b) > 1:
                iv = m.NewOptionalFixedSizeIntervalVar(s, dur_t, bv, f"biv_{op_id}_{bi}")
            else:
                iv = m.NewFixedSizeIntervalVar(s, dur_t, f"biv_{op_id}_{bi}")
            if not is_immob_ro:
                bay_all_ivs[bi].append(iv)
                if not is_completed:
                    bay_noncomp_ivs[bi].append(iv)
            if h and len(elig_b) > 1 and not is_imm:
                m.AddHint(bv, 1 if bays[bi]["id"] == h.get("bay_id") else 0)
        if len(elig_b) > 1:
            m.Add(sum(bv for _, bv in b_vars) == 1)
        op_bay_vars[op_id] = b_vars

        # Churn term (Tier 4)
        if not is_imm:
            orig_s_t = to_t(int(u["start_min"]))
            delta_t = m.NewIntVar(0, close_t - open_t, f"ch_{op_id}")
            m.AddAbsEquality(delta_t, s - orig_s_t)
            obj_terms.append(10 * tick * delta_t)

            # Moved indicator
            orig_ti = tech_idx_by_id.get(u.get("technician_id"))
            orig_bi = bay_idx_by_id.get(u.get("bay_id"))
            same_s = m.NewBoolVar(f"ss_{op_id}")
            m.Add(s == orig_s_t).OnlyEnforceIf(same_s)
            m.Add(s != orig_s_t).OnlyEnforceIf(same_s.Not())
            moved_op = m.NewBoolVar(f"mv_{op_id}")
            m.Add(moved_op == 1).OnlyEnforceIf(same_s.Not())
            if orig_ti is not None and any(ti == orig_ti for ti, _ in t_vars):
                tv_orig = next(tv for ti, tv in t_vars if ti == orig_ti)
                if len(t_vars) > 1:
                    m.Add(moved_op == 1).OnlyEnforceIf(tv_orig.Not())
            else:
                m.Add(moved_op == 1)
            if orig_bi is not None and any(bi == orig_bi for bi, _ in b_vars):
                bv_orig = next(bv for bi, bv in b_vars if bi == orig_bi)
                if len(b_vars) > 1:
                    m.Add(moved_op == 1).OnlyEnforceIf(bv_orig.Not())
            else:
                m.Add(moved_op == 1)
            obj_terms.append(moved_op)

    # Fix bay_all_ivs / bay_noncomp_ivs for IMMOBILISED ROs:
    # Remove individual op intervals of immobilised ROs from bay_all_ivs/bay_noncomp_ivs and replace with ONE hold interval per immobilised RO!
    # Wait: easier — let's rebuild bay_all_ivs / bay_noncomp_ivs cleanly or only skip adding them above!
    # Let's check: above we already added them. Let's NOT add them above for immobilised ROs, wait — let's handle that cleanly by checking `if not is_immob_ro:` above?
    # Actually, let's just rebuild bay_all_ivs/bay_noncomp_ivs? No, even cleaner: in the loop above, `bay_all_ivs` and `bay_noncomp_ivs` are only needed if `not is_immob_ro`, and for `is_immob_ro`, we add the single hold interval `[occ_start_t, ro_max_e_t)` on `auth_bay_idx`!
    # Wait: since we already appended to `bay_all_ivs` above, let's instead filter or better yet, let's check: we can just NOT append if `is_immob_ro`! Let's do that when we edit or right now? Wait — we are writing this file for the first time, so let's make sure we don't have self-overlap! Let's fix it right here before writing? Oh, we're in the middle of writing the tool call, so let's write it cleanly without appending for `is_immob_ro`! Wait — I am writing the file right now in this tool call. Let's make sure `if not is_immob_ro:` wraps `bay_all_ivs[bi].append(iv)` and `bay_noncomp_ivs[bi].append(iv)`!

    # Precedence (C3)
    for u in units:
        op_id = u["operation_id"]
        for dep_id in u.get("dependencies", []):
            if dep_id in E:
                m.Add(S[op_id] >= E[dep_id])

    # Intra-RO NoOverlap (C3)
    for ro_id, ivs in ro_ivs.items():
        if len(ivs) > 1:
            m.AddNoOverlap(ivs)

    # RO completion & Tier 1 weighted lateness
    for ro_id, ro_ops in ops_by_ro.items():
        order = orders_by_id[ro_id]
        promise_t = to_t(int(order["promise_min"]))
        w = PRIORITY_WEIGHTS.get(order.get("priority", "NORMAL"), 1)
        ro_end_t = m.NewIntVar(open_t, close_t, f"roend_{ro_id}")
        m.AddMaxEquality(ro_end_t, [E[u["operation_id"]] for u in ro_ops])
        late_t = m.NewIntVar(0, close_t, f"late_{ro_id}")
        m.Add(late_t >= ro_end_t - promise_t)
        obj_terms.append(100_000 * w * tick * late_t)

        if ro_id in immobilised_ros:
            auth_bay_id = order.get("bay_id") or ro_ops[0].get("order_bay_id")
            bi = bay_idx_by_id[auth_bay_id]
            ro_min_s_t = m.NewIntVar(open_t, close_t, f"romins_{ro_id}")
            m.AddMinEquality(ro_min_s_t, [S[u["operation_id"]] for u in ro_ops])
            if order.get("bay_occupied_since_min") is not None:
                occ_bound_t = to_t(int(order["bay_occupied_since_min"]))
                occ_start_t = m.NewIntVar(min(open_t, occ_bound_t), close_t, f"occ_{ro_id}")
                m.AddMinEquality(occ_start_t, [ro_min_s_t, m.NewConstant(occ_bound_t)])
            else:
                occ_start_t = ro_min_s_t
            hold_dur_t = m.NewIntVar(1, close_t - min(open_t, 0) + 1000, f"hdur_{ro_id}")
            m.Add(hold_dur_t == ro_end_t - occ_start_t)
            hold_iv = m.NewIntervalVar(occ_start_t, hold_dur_t, ro_end_t, f"hold_{ro_id}")
            bay_all_ivs[bi].append(hold_iv)
            bay_noncomp_ivs[bi].append(hold_iv)

    # Resource NoOverlap (C6, C7) + Outages (C4, C5)
    for ti, t_obj in enumerate(techs):
        tid = t_obj["id"]
        if len(tech_all_ivs[ti]) > 1:
            m.AddNoOverlap(tech_all_ivs[ti])
        out_ivs = [
            m.NewFixedSizeIntervalVar(to_t(os_), to_t(oe - os_), f"tout_{ti}_{idx}")
            for idx, (os_, oe) in enumerate(tech_outages.get(tid, []))
            if oe > os_
        ]
        if out_ivs and tech_noncomp_ivs[ti]:
            m.AddNoOverlap(tech_noncomp_ivs[ti] + out_ivs)

    for bi, b_obj in enumerate(bays):
        bid = b_obj["id"]
        if len(bay_all_ivs[bi]) > 1:
            m.AddNoOverlap(bay_all_ivs[bi])
        out_ivs = [
            m.NewFixedSizeIntervalVar(to_t(os_), to_t(oe - os_), f"bout_{bi}_{idx}")
            for idx, (os_, oe) in enumerate(bay_outages.get(bid, []))
            if oe > os_
        ]
        if out_ivs and bay_noncomp_ivs[bi]:
            m.AddNoOverlap(bay_noncomp_ivs[bi] + out_ivs)

    m.Minimize(sum(obj_terms))

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = float(time_limit_sec)
    solver.parameters.num_workers = int(workers)
    solver.parameters.random_seed = int(seed)
    solver.parameters.repair_hint = True

    st = solver.Solve(m)
    status_name = solver.StatusName(st)
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    if st not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return {
            "status": status_name,
            "feasible": False,
            "actions": [],
            "runtime_ms": elapsed_ms,
        }

    actions: list[dict[str, Any]] = []
    for u in units:
        op_id = u["operation_id"]
        ro_id = u["repair_order_id"]
        order = orders_by_id[ro_id]
        s_min = int(solver.Value(S[op_id])) * tick
        dur_min = int(u["duration_min"])
        e_min = s_min + dur_min
        ti = next(idx for idx, tv in op_tech_vars[op_id] if solver.Value(tv))
        bi = next(idx for idx, bv in op_bay_vars[op_id] if solver.Value(bv))
        tech_id = techs[ti]["id"]
        bay_id = bays[bi]["id"]
        actions.append(
            {
                "repair_order_id": ro_id,
                "operation_id": op_id,
                "technician_id": tech_id,
                "bay_id": bay_id,
                "start_min": s_min,
                "end_min": e_min,
                "duration_min": dur_min,
                "physical_state": order.get("physical_state", "STABLE"),
                "status": "RESCHEDULED"
                if (s_min != int(u.get("start_min", s_min)) or bay_id != u.get("bay_id") or tech_id != u.get("technician_id"))
                else "SCHEDULED",
            }
        )

    return {
        "status": status_name,
        "feasible": True,
        "actions": actions,
        "runtime_ms": elapsed_ms,
        "objective_value": solver.ObjectiveValue(),
        "best_bound": solver.BestObjectiveBound(),
    }
