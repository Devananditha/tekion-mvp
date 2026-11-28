from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
import itertools
import time

from app.domain.models import FallbackReason, SolverEngine, SolverStatus, TerminationReason
from app.services.eta_stats import evaluate_offer_eta
from app.services.ledger import (
    DEFAULT_OVERTIME_INR_PER_MIN,
    DEFAULT_OVERTIME_USD_PER_MIN,
    TICK_MINUTES,
    active_disruptions,
    future_parts_delay_overrides,
    iter_schedulable_units,
    orders_to_baseline_actions,
    priority_weight,
    reconcile_decision_ledger,
    resource_disruption_windows,
    scenario_currency,
)
from app.services.verifier import verify_actions


def _bay_supports_skills(bay: dict, needed_skills: set[str]) -> bool:
    caps = set(bay.get("capabilities", []))
    if needed_skills.issubset(caps):
        return True
    return needed_skills == {"general"} and "standard" in caps


def _offer_freight(offer: dict) -> float:
    return float(offer["freight_inr"] if "freight_inr" in offer else offer.get("freight", 0.0))


def _windows_overlap(a_start: int, a_end: int, b_start: int, b_end: int) -> bool:
    return a_start < b_end and b_start < a_end


def eligible_supplier_offers(state: dict, part_id: str) -> tuple[list[dict], list[dict]]:
    """Filter supplier offers by hard eligibility gates and attach streaming ETA stats."""
    part = state["parts"].get(part_id, {})
    tick_minutes = int(state.get("operating_calendar", {}).get("tick_minutes", TICK_MINUTES))
    accepted: list[dict] = []
    rejected: list[dict] = []

    for raw_offer in state["supplier_offers"]:
        if raw_offer.get("part_id") != part_id:
            continue
        offer = evaluate_offer_eta(raw_offer, tick_minutes=tick_minutes)
        reasons: list[str] = []
        fitment = offer.get("fitment")
        if (
            fitment != part.get("fitment")
            or fitment in {None, "", "UNKNOWN", "UNVERIFIED"}
            or offer.get("fitment_verified") is False
        ):
            reasons.append("FITMENT_MISMATCH_OR_UNKNOWN")
        if offer.get("quantity", 0) < part.get("quantity", 1):
            reasons.append("INSUFFICIENT_QUANTITY")
        if offer.get("stock_status") != "IN_STOCK":
            reasons.append("STOCK_NOT_CONFIRMED")
        if not offer.get("quote_valid"):
            reasons.append("QUOTE_EXPIRED")
        if not offer.get("fresh"):
            reasons.append("STALE_SUPPLIER_DATA")
        if not offer.get("geographically_feasible"):
            reasons.append("GEOGRAPHICALLY_INFEASIBLE")
        if offer.get("receiving_feasible") is False:
            reasons.append("RECEIVING_WINDOW_INFEASIBLE")

        item = deepcopy(offer)
        item["rejection_reasons"] = reasons
        (rejected if reasons else accepted).append(item)

    accepted.sort(key=lambda x: (x["eta_p50"], _offer_freight(x), x["supplier_id"]))
    return accepted, rejected


def pareto_frontier(offers: list[dict]) -> tuple[list[dict], list[dict]]:
    """Filter offers dominated on P50 ETA, freight, and ETA uncertainty spread."""
    frontier: list[dict] = []
    dominated: list[dict] = []
    for candidate in offers:
        spread = candidate["eta_p90"] - candidate["eta_p10"]
        cand_freight = _offer_freight(candidate)
        is_dominated = False
        for other in offers:
            if other is candidate:
                continue
            other_spread = other["eta_p90"] - other["eta_p10"]
            other_freight = _offer_freight(other)
            no_worse = (
                other["eta_p50"] <= candidate["eta_p50"]
                and other_freight <= cand_freight
                and other_spread <= spread
            )
            strictly = (
                other["eta_p50"] < candidate["eta_p50"]
                or other_freight < cand_freight
                or other_spread < spread
            )
            if no_worse and strictly:
                is_dominated = True
                break
        if is_dominated:
            item = deepcopy(candidate)
            item["rejection_reasons"] = ["PARETO_DOMINATED_ON_ETA_FREIGHT_UNCERTAINTY"]
            dominated.append(item)
        else:
            frontier.append(candidate)
    return frontier, dominated


def branch_and_bound_supplier_search(
    offers: list[dict],
    promise_min: int,
    operation_duration: int,
) -> dict | None:
    """Deterministic one-part branch-and-bound; lateness dominates freight and ETA spread."""
    ordered = sorted(offers, key=lambda x: (x["eta_p50"], _offer_freight(x), x["supplier_id"]))
    best: dict | None = None
    best_score: tuple[int, float, int] | None = None
    for offer in ordered:
        lower_bound_lateness = max(0, offer["eta_p50"] + operation_duration - promise_min)
        score = (lower_bound_lateness, _offer_freight(offer), offer["eta_p90"] - offer["eta_p10"])
        if best_score is not None and score[0] > best_score[0]:
            break
        if best_score is None or score < best_score:
            best = offer
            best_score = score
    return best


def _part_ready_map(state: dict, part_ready_overrides: dict[str, int]) -> dict[str, int]:
    """Compute earliest part-ready minute per schedulable operation."""
    parts = state.get("parts", {})
    future_overrides = future_parts_delay_overrides(state)
    ready_by_op: dict[str, int] = {}
    for unit in iter_schedulable_units(state):
        op_id = unit["operation_id"]
        ready = 0
        for part_id in unit.get("required_parts", []):
            if part_id in part_ready_overrides:
                ready = max(ready, int(part_ready_overrides[part_id]))
            elif part_id in future_overrides:
                ready = max(ready, int(future_overrides[part_id]))
            else:
                part = parts.get(part_id, {})
                ready = max(ready, int(part.get("ready_at", 0)))
        ready_by_op[op_id] = ready
    return ready_by_op


def _determine_tick_unit(state: dict, part_ready_by_op: dict[str, int]) -> int:
    """Use configured 5-minute tick when all inputs align, else fall back to 1-minute ticks."""
    calendar = state["operating_calendar"]
    configured = int(calendar.get("tick_minutes", TICK_MINUTES))
    if configured <= 1:
        return 1
    values: list[int] = [int(calendar["open_min"]), int(calendar["close_min"])]
    if state.get("now_min") is not None:
        values.append(int(state["now_min"]))
    if calendar.get("overtime_close_min") is not None:
        values.append(int(calendar["overtime_close_min"]))
    for tech in state.get("technicians", []):
        values.extend([int(tech["available_from"]), int(tech["available_to"])])
    for unit in iter_schedulable_units(state):
        values.extend(
            [
                int(unit["duration_min"]),
                int(unit["start_min"]),
                int(unit["promise_min"]),
                int(unit["earliest_start_min"]),
                int(part_ready_by_op.get(unit["operation_id"], 0)),
            ]
        )
        if unit.get("bay_occupied_since_min") is not None:
            values.append(int(unit["bay_occupied_since_min"]))
    tech_outages, bay_outages = resource_disruption_windows(state)
    for wins in list(tech_outages.values()) + list(bay_outages.values()):
        for o_s, o_e in wins:
            values.extend([int(o_s), int(o_e)])
    return configured if all(v % configured == 0 for v in values) else 1


def _is_op_disrupted(
    unit: dict,
    tech_outages: dict,
    bay_outages: dict,
    part_ready_by_op: dict[str, int] | None = None,
) -> bool:
    if unit.get("status") == "COMPLETED":
        return False
    s_min = int(unit["start_min"])
    e_min = int(unit["end_min"])
    if part_ready_by_op and int(part_ready_by_op.get(unit["operation_id"], 0)) > s_min:
        return True
    for o_s, o_e in tech_outages.get(unit["technician_id"], []):
        if _windows_overlap(s_min, e_min, o_s, o_e):
            return True
    for o_s, o_e in bay_outages.get(unit["bay_id"], []):
        if _windows_overlap(s_min, e_min, o_s, o_e):
            return True
    return False


def greedy_schedule(
    state: dict,
    part_ready_by_op: dict[str, int],
    *,
    sort_key_fn=None,
    strict_equipment: bool = True,
) -> list[dict] | None:
    """Deterministic single/multi-op greedy topological scheduler obeying C1-C7."""
    calendar = state["operating_calendar"]
    overtime_approved = bool(calendar.get("overtime_approved", False))
    horizon = int(calendar.get("overtime_close_min", calendar["close_min"]) if overtime_approved else calendar["close_min"])
    open_min = int(calendar["open_min"])
    tick_unit = int(calendar.get("tick_minutes", TICK_MINUTES))
    working_days = set(calendar.get("working_days", [0, 1, 2, 3, 4, 5]))
    techs = state["technicians"]
    bays = state["bays"]
    tech_outages, bay_outages = resource_disruption_windows(state)
    units = iter_schedulable_units(state)

    tech_busy: dict[str, list[tuple[int, int]]] = {t["id"]: list(tech_outages.get(t["id"], [])) for t in techs}
    bay_busy: dict[str, list[tuple[int, int]]] = {b["id"]: list(bay_outages.get(b["id"], [])) for b in bays}

    if sort_key_fn is None:
        sort_key_fn = lambda u: (
            0 if u.get("status") == "COMPLETED" else (1 if u.get("status") == "IN_PROGRESS" else 2),
            -priority_weight(u.get("priority", "NORMAL")),
            int(u["promise_min"]),
            int(u.get("sequence", 1)),
            u["operation_id"],
        )

    planned: dict[str, dict] = {}
    remaining = {u["operation_id"]: u for u in units}
    ro_order_idx = {o["id"]: idx for idx, o in enumerate(state.get("repair_orders", []))}
    ro_total_ops: dict[str, int] = defaultdict(int)
    ro_units_map: dict[str, list[dict]] = defaultdict(list)
    for u in units:
        ro_total_ops[u["repair_order_id"]] += 1
        ro_units_map[u["repair_order_id"]].append(u)

    immob_holds: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for o in state.get("repair_orders", []):
        if o.get("physical_state") == "IMMOBILISED" and o.get("bay_id"):
            ro_u = ro_units_map.get(o["id"], [])
            if not ro_u:
                continue
            min_s = min(int(x["start_min"]) for x in ro_u)
            occ = min(min_s, int(o["bay_occupied_since_min"])) if o.get("bay_occupied_since_min") is not None else min_s
            immob_holds[o["bay_id"]].append((o["id"], occ))

    # Lock pre-existing COMPLETED ops first (history before disruption).
    for unit in sorted(units, key=lambda u: (u["start_min"], u["operation_id"])):
        if unit.get("status") != "COMPLETED":
            continue
        if unit.get("physical_state") in {None, "", "UNKNOWN"}:
            return None
        op_id = unit["operation_id"]
        s_min, e_min = int(unit["start_min"]), int(unit["end_min"])
        t_id, b_id = unit["technician_id"], unit["bay_id"]
        tech_busy.setdefault(t_id, []).append((s_min, e_min))
        bay_busy.setdefault(b_id, []).append((s_min, e_min))
        planned[op_id] = {
            "operation_id": op_id,
            "repair_order_id": unit["repair_order_id"],
            "start_min": s_min,
            "end_min": e_min,
            "technician_id": t_id,
            "bay_id": b_id,
            "required_skills": unit["required_skills"],
            "required_certifications": unit["required_certifications"],
            "required_parts": unit["required_parts"],
            "dependencies": unit["dependencies"],
            "vehicle_movable": unit["vehicle_movable"],
            "physical_state": unit["physical_state"],
            "movement_required": False,
        }
        remaining.pop(op_id, None)

    # Topological wave scheduling for pending & active operations.
    while remaining:
        ready_units = [u for u in remaining.values() if all(dep in planned for dep in u["dependencies"])]
        if not ready_units:
            return None
        ready_units.sort(key=lambda u: (sort_key_fn(u), ro_order_idx.get(u["repair_order_id"], 0)))
        chosen_unit = ready_units[0]
        op_id = chosen_unit["operation_id"]
        if chosen_unit.get("physical_state") in {None, "", "UNKNOWN"}:
            return None
        if chosen_unit.get("scheduled_day") is not None and chosen_unit["scheduled_day"] not in working_days:
            return None

        duration = int(chosen_unit["duration_min"])
        dep_end = max([planned[d]["end_min"] for d in chosen_unit["dependencies"]], default=0)
        is_in_progress = chosen_unit.get("status") == "IN_PROGRESS" and not _is_op_disrupted(
            chosen_unit, tech_outages, bay_outages, part_ready_by_op
        )
        is_immobilised = chosen_unit.get("physical_state") == "IMMOBILISED"

        needed_skills = set(chosen_unit.get("required_skills", []))
        needed_certs = set(chosen_unit.get("required_certifications", []))
        needed_equip = set(chosen_unit.get("required_equipment", []))
        needed_lift = int(chosen_unit.get("required_lift_capacity_kg", 0))

        cand_techs = [
            t for t in techs
            if (not is_in_progress or t["id"] == chosen_unit["technician_id"])
            and needed_skills.issubset(set(t.get("skills", [])))
            and needed_certs.issubset(set(t.get("certifications", [])))
        ]
        cand_techs.sort(key=lambda t: (0 if t["id"] == chosen_unit["technician_id"] else 1, t["id"]))
        cand_bays = [
            b for b in bays
            if (not is_in_progress or b["id"] == chosen_unit["bay_id"])
            and (not is_immobilised or b["id"] == chosen_unit["order_bay_id"])
            and b.get("online")
            and _bay_supports_skills(b, needed_skills)
            and int(b.get("lift_capacity_kg", 0)) >= needed_lift
            and (not strict_equipment or needed_equip.issubset(set(b.get("equipment", []))))
        ]
        cand_bays.sort(key=lambda b: (0 if b["id"] == chosen_unit["bay_id"] else 1, b["id"]))
        if not cand_techs or not cand_bays:
            return None

        if is_in_progress:
            min_start = int(chosen_unit["start_min"])
            max_start = min_start
        else:
            explicit_now = state.get("now_min")
            causal_now = (
                int(explicit_now)
                if explicit_now is not None
                and chosen_unit.get("status") not in {"COMPLETED", "IN_PROGRESS"}
                and (int(chosen_unit["start_min"]) >= int(explicit_now) or chosen_unit.get("status") == "WAITING_PARTS")
                else 0
            )
            min_start = max(
                open_min,
                int(chosen_unit["earliest_start_min"]),
                int(part_ready_by_op.get(op_id, 0)),
                dep_end,
                causal_now,
            )
            max_start = horizon - duration

        placed = None
        for s_min in range(min_start, max_start + 1, tick_unit if min_start % tick_unit == 0 else 1):
            e_min = s_min + duration
            occ_start = s_min
            if is_immobilised and chosen_unit.get("bay_occupied_since_min") is not None:
                prior_ro_ops = [p for p in planned.values() if p["repair_order_id"] == chosen_unit["repair_order_id"]]
                occ_start = min(s_min, int(chosen_unit["bay_occupied_since_min"]))
                if prior_ro_ops:
                    occ_start = max(occ_start, max(p["end_min"] for p in prior_ro_ops))
            for bay in cand_bays:
                if any(iv[0] < e_min and iv[1] > occ_start for iv in bay_busy[bay["id"]]):
                    continue
                blocked_by_hold = False
                for hold_ro, hold_occ in immob_holds.get(bay["id"], []):
                    if hold_ro == chosen_unit["repair_order_id"]:
                        continue
                    ro_planned = [p for p in planned.values() if p["repair_order_id"] == hold_ro]
                    hold_end = max(p["end_min"] for p in ro_planned) if len(ro_planned) == ro_total_ops[hold_ro] else horizon
                    if e_min > hold_occ and hold_end > s_min:
                        blocked_by_hold = True
                        break
                if blocked_by_hold:
                    continue
                for tech in cand_techs:
                    if s_min < int(tech["available_from"]) or e_min > int(tech["available_to"]):
                        continue
                    if any(iv[0] < e_min and iv[1] > s_min for iv in tech_busy[tech["id"]]):
                        continue
                    tech_busy[tech["id"]].append((s_min, e_min))
                    bay_busy[bay["id"]].append((occ_start, e_min))
                    placed = (s_min, e_min, tech["id"], bay["id"])
                    break
                if placed:
                    break
            if placed:
                break

        if not placed:
            return None

        s_min, e_min, t_id, b_id = placed
        planned[op_id] = {
            "operation_id": op_id,
            "repair_order_id": chosen_unit["repair_order_id"],
            "start_min": s_min,
            "end_min": e_min,
            "technician_id": t_id,
            "bay_id": b_id,
            "required_skills": chosen_unit["required_skills"],
            "required_certifications": chosen_unit["required_certifications"],
            "required_parts": chosen_unit["required_parts"],
            "dependencies": chosen_unit["dependencies"],
            "vehicle_movable": chosen_unit["vehicle_movable"],
            "physical_state": chosen_unit["physical_state"],
            "movement_required": False,
        }
        remaining.pop(op_id)

    return [planned[u["operation_id"]] for u in units]


def _fallback_plan(state: dict, part_ready_by_op: dict[str, int]) -> list[dict] | None:
    """Deterministic fail-closed fallback enforcing hard equipment capability checks."""
    return greedy_schedule(state, part_ready_by_op, strict_equipment=True)


def _cp_sat_plan(
    state: dict,
    part_ready_by_op: dict[str, int],
    supplier_freight_cost: float = 0.0,
    stage_time_limit_sec: float = 3.0,
    deadline: float | None = None,
) -> dict:
    """Solve single-op or multi-op whole-shop scheduling in discrete ticks via OR-Tools CP-SAT."""
    started_at = time.perf_counter()
    try:
        from ortools.sat.python import cp_model
    except Exception:
        return {
            "actions": None,
            "engine": SolverEngine.CP_SAT.value,
            "solver_status": SolverStatus.NOT_RUN.value,
            "termination_reason": TerminationReason.DEPENDENCY_UNAVAILABLE.value,
            "fallback_reason": FallbackReason.ORTOOLS_NOT_INSTALLED.value,
            "solve_time_ms": round((time.perf_counter() - started_at) * 1000.0, 2),
        }

    def _infeasible_result() -> dict:
        return {
            "actions": None,
            "engine": SolverEngine.CP_SAT.value,
            "solver_status": SolverStatus.INFEASIBLE.value,
            "termination_reason": TerminationReason.NO_SOLUTION.value,
            "fallback_reason": FallbackReason.CP_SAT_INFEASIBLE.value,
            "solve_time_ms": round((time.perf_counter() - started_at) * 1000.0, 2),
        }

    def _map_non_solution(native_status: int) -> dict:
        ms = round((time.perf_counter() - started_at) * 1000.0, 2)
        if native_status == cp_model.MODEL_INVALID:
            return {
                "actions": None,
                "engine": SolverEngine.CP_SAT.value,
                "solver_status": SolverStatus.MODEL_INVALID.value,
                "termination_reason": TerminationReason.MODEL_INVALID.value,
                "fallback_reason": FallbackReason.CP_SAT_MODEL_INVALID.value,
                "solve_time_ms": ms,
            }
        if native_status == cp_model.INFEASIBLE:
            return _infeasible_result()
        return {
            "actions": None,
            "engine": SolverEngine.CP_SAT.value,
            "solver_status": SolverStatus.UNKNOWN.value,
            "termination_reason": TerminationReason.TIME_LIMIT.value,
            "fallback_reason": FallbackReason.CP_SAT_TIME_LIMIT.value,
            "solve_time_ms": ms,
        }

    currency = scenario_currency(state)
    calendar = state["operating_calendar"]
    tick_unit = _determine_tick_unit(state, part_ready_by_op)
    to_ticks = lambda m: int(m) // tick_unit
    to_mins = lambda t: int(t) * tick_unit

    overtime_approved = bool(calendar.get("overtime_approved", False))
    open_tick = to_ticks(calendar["open_min"])
    close_tick = to_ticks(calendar["close_min"])
    horizon_min = int(calendar.get("overtime_close_min", calendar["close_min"]) if overtime_approved else calendar["close_min"])
    horizon_tick = to_ticks(horizon_min)
    default_ot = DEFAULT_OVERTIME_INR_PER_MIN if currency == "INR" else DEFAULT_OVERTIME_USD_PER_MIN
    ot_key = "overtime_inr_per_min" if currency == "INR" else "overtime_usd_per_min"
    overtime_rate_cents_per_tick = int(round(float(calendar.get(ot_key, default_ot)) * tick_unit * 100))
    freight_cents = int(round(float(supplier_freight_cost) * 100))

    units = iter_schedulable_units(state)
    tech_outages, bay_outages = resource_disruption_windows(state)

    model = cp_model.CpModel()
    techs = state["technicians"]
    bays = state["bays"]
    working_days = set(calendar.get("working_days", [0, 1, 2, 3, 4, 5]))
    starts: dict[str, cp_model.IntVar] = {}
    ends: dict[str, cp_model.IntVar] = {}
    chosen_techs: dict[str, list[tuple[cp_model.IntVar, str]]] = {}
    chosen_bays: dict[str, list[tuple[cp_model.IntVar, str]]] = {}
    tech_intervals: dict[str, list] = {t["id"]: [] for t in techs}
    bay_intervals: dict[str, list] = {b["id"]: [] for b in bays}
    baseline_start_ticks = {u["operation_id"]: to_ticks(u["start_min"]) for u in units}
    ops_by_ro: dict[str, list[dict]] = defaultdict(list)

    # Fixed outage blockers for technician absences and bay outages.
    for tid, wins in tech_outages.items():
        if tid in tech_intervals:
            for idx, (o_s, o_e) in enumerate(wins):
                s_t, e_t = max(open_tick, to_ticks(o_s)), min(horizon_tick, to_ticks(o_e))
                if e_t > s_t:
                    tech_intervals[tid].append(model.new_fixed_size_interval_var(s_t, e_t - s_t, f"t_out_{tid}_{idx}"))
    for bid, wins in bay_outages.items():
        if bid in bay_intervals:
            for idx, (o_s, o_e) in enumerate(wins):
                s_t, e_t = max(open_tick, to_ticks(o_s)), min(horizon_tick, to_ticks(o_e))
                if e_t > s_t:
                    bay_intervals[bid].append(model.new_fixed_size_interval_var(s_t, e_t - s_t, f"b_out_{bid}_{idx}"))

    for unit in units:
        if unit.get("physical_state") in {None, "", "UNKNOWN"}:
            return _infeasible_result()
        if unit.get("scheduled_day") is not None and unit["scheduled_day"] not in working_days:
            return _infeasible_result()
        op_id = unit["operation_id"]
        ro_id = unit["repair_order_id"]
        ops_by_ro[ro_id].append(unit)
        duration_tick = to_ticks(unit["duration_min"])
        is_completed = unit.get("status") == "COMPLETED"
        is_locked = is_completed or (
            unit.get("status") == "IN_PROGRESS"
            and not _is_op_disrupted(unit, tech_outages, bay_outages, part_ready_by_op)
        )
        is_immobilised = unit.get("physical_state") == "IMMOBILISED"

        if is_locked:
            earliest_tick = to_ticks(unit["start_min"])
            latest_start_tick = earliest_tick
        else:
            explicit_now = state.get("now_min")
            causal_now = (
                int(explicit_now)
                if explicit_now is not None
                and unit.get("status") not in {"COMPLETED", "IN_PROGRESS"}
                and (int(unit["start_min"]) >= int(explicit_now) or unit.get("status") == "WAITING_PARTS")
                else 0
            )
            earliest_min = max(
                int(calendar["open_min"]),
                int(unit["earliest_start_min"]),
                int(part_ready_by_op.get(op_id, 0)),
                causal_now,
            )
            earliest_tick = to_ticks(earliest_min)
            latest_start_tick = horizon_tick - duration_tick

        if earliest_tick > latest_start_tick or earliest_tick + duration_tick > horizon_tick:
            return _infeasible_result()

        start = model.new_int_var(earliest_tick, latest_start_tick, f"start_{op_id}")
        end = model.new_int_var(earliest_tick + duration_tick, horizon_tick, f"end_{op_id}")
        model.add(end == start + duration_tick)
        starts[op_id] = start
        ends[op_id] = end

        needed_skills = set(unit.get("required_skills", []))
        needed_certs = set(unit.get("required_certifications", []))
        needed_equip = set(unit.get("required_equipment", []))
        needed_lift = int(unit.get("required_lift_capacity_kg", 0))

        tech_cands: list[tuple[cp_model.IntVar, str]] = []
        for tech in techs:
            if is_locked and tech["id"] != unit["technician_id"]:
                continue
            if not needed_skills.issubset(set(tech.get("skills", []))):
                continue
            if not needed_certs.issubset(set(tech.get("certifications", []))):
                continue
            tech_from_tick = to_ticks(tech["available_from"])
            tech_to_tick = to_ticks(tech["available_to"])
            if earliest_tick + duration_tick > tech_to_tick or latest_start_tick < tech_from_tick:
                continue
            t_pres = model.new_bool_var(f"t_{op_id}_{tech['id']}")
            tech_iv = model.new_optional_interval_var(
                start, duration_tick, end, t_pres, f"tiv_{op_id}_{tech['id']}"
            )
            if tech_from_tick > earliest_tick:
                model.add(start >= tech_from_tick).only_enforce_if(t_pres)
            if tech_to_tick < horizon_tick:
                model.add(end <= tech_to_tick).only_enforce_if(t_pres)
            tech_intervals[tech["id"]].append(tech_iv)
            tech_cands.append((t_pres, tech["id"]))

        bay_cands: list[tuple[cp_model.IntVar, str]] = []
        for bay in bays:
            if is_locked and bay["id"] != unit["bay_id"]:
                continue
            if is_immobilised and bay["id"] != unit["order_bay_id"]:
                continue
            if not bay.get("online"):
                continue
            if not _bay_supports_skills(bay, needed_skills):
                continue
            if int(bay.get("lift_capacity_kg", 0)) < needed_lift:
                continue
            if not needed_equip.issubset(set(bay.get("equipment", []))):
                continue
            b_pres = model.new_bool_var(f"b_{op_id}_{bay['id']}")
            if not is_immobilised:
                bay_iv = model.new_optional_interval_var(
                    start, duration_tick, end, b_pres, f"biv_{op_id}_{bay['id']}"
                )
                bay_intervals[bay["id"]].append(bay_iv)
            bay_cands.append((b_pres, bay["id"]))

        if not tech_cands or not bay_cands:
            return _infeasible_result()
        model.add_exactly_one([x[0] for x in tech_cands])
        model.add_exactly_one([x[0] for x in bay_cands])
        chosen_techs[op_id] = tech_cands
        chosen_bays[op_id] = bay_cands

    # Immobilised ROs reserve one continuous span [occ_tick, max_ro_end] on their occupied bay
    # and enforce pairwise non-overlap across their own operations.
    ro_ends: dict[str, cp_model.IntVar] = {}
    ro_active_ticks: dict[str, int] = {}
    ro_occ_vars: dict[str, cp_model.IntVar] = {}
    orders_by_id = {o["id"]: o for o in state.get("repair_orders", [])}

    for ro_id, ro_units in ops_by_ro.items():
        order = orders_by_id[ro_id]
        op_start_vars = [starts[u["operation_id"]] for u in ro_units]
        op_end_vars = [ends[u["operation_id"]] for u in ro_units]
        ro_end_var = model.new_int_var(open_tick, horizon_tick, f"ro_end_{ro_id}")
        model.add_max_equality(ro_end_var, op_end_vars)
        ro_ends[ro_id] = ro_end_var
        ro_active_ticks[ro_id] = sum(to_ticks(u["duration_min"]) for u in ro_units)

        if len(ro_units) > 1:
            same_ro_bay_ivs = [
                model.new_interval_var(
                    starts[u["operation_id"]],
                    to_ticks(u["duration_min"]),
                    ends[u["operation_id"]],
                    f"self_bay_{u['operation_id']}",
                )
                for u in ro_units
            ]
            model.add_no_overlap(same_ro_bay_ivs)

        if order.get("physical_state") == "IMMOBILISED":
            if order.get("bay_occupied_since_min") is not None:
                fixed_occ = to_ticks(order["bay_occupied_since_min"])
                occ_lb = min(open_tick, fixed_occ)
                occ_start_var = model.new_int_var(occ_lb, horizon_tick, f"occ_start_{ro_id}")
                const_occ = model.new_int_var(fixed_occ, fixed_occ, f"occ_const_{ro_id}")
                model.add_min_equality(occ_start_var, [*op_start_vars, const_occ])
            else:
                occ_lb = open_tick
                occ_start_var = model.new_int_var(open_tick, horizon_tick, f"occ_start_{ro_id}")
                model.add_min_equality(occ_start_var, op_start_vars)
            ro_occ_vars[ro_id] = occ_start_var
            lock_span = model.new_int_var(ro_active_ticks[ro_id], horizon_tick - occ_lb, f"occ_span_{ro_id}")
            model.add(lock_span == ro_end_var - occ_start_var)
            lock_iv = model.new_interval_var(occ_start_var, lock_span, ro_end_var, f"immob_lock_{ro_id}")
            lock_bay_id = order.get("bay_id") or ro_units[0]["order_bay_id"]
            bay_intervals[lock_bay_id].append(lock_iv)

    for intervals in list(tech_intervals.values()) + list(bay_intervals.values()):
        if len(intervals) > 1:
            model.add_no_overlap(intervals)

    for unit in units:
        for dep in unit.get("dependencies", []):
            if dep in ends:
                model.add(ends[dep] <= starts[unit["operation_id"]])

    hint_actions = greedy_schedule(state, part_ready_by_op)
    if hint_actions:
        hint_by_op = {a["operation_id"]: a for a in hint_actions}
        for op_id, s_var in starts.items():
            ha = hint_by_op.get(op_id)
            if not ha:
                continue
            model.add_hint(s_var, to_ticks(ha["start_min"]))
            model.add_hint(ends[op_id], to_ticks(ha["end_min"]))
            for t_var, tid in chosen_techs[op_id]:
                model.add_hint(t_var, 1 if tid == ha["technician_id"] else 0)
            for b_var, bid in chosen_bays[op_id]:
                model.add_hint(b_var, 1 if bid == ha["bay_id"] else 0)

    def _transfer_hints(from_solver: cp_model.CpSolver) -> None:
        model.clear_hints()
        for op_id, s_var in starts.items():
            model.add_hint(s_var, int(from_solver.value(s_var)))
            model.add_hint(ends[op_id], int(from_solver.value(ends[op_id])))
            for t_var, _ in chosen_techs[op_id]:
                model.add_hint(t_var, int(from_solver.value(t_var)))
            for b_var, _ in chosen_bays[op_id]:
                model.add_hint(b_var, int(from_solver.value(b_var)))

    # Tier 1: Minimise weighted customer lateness across ROs.
    weighted_lateness = []
    for order in state["repair_orders"]:
        oid = order["id"]
        if oid not in ro_ends:
            continue
        promise_tick = to_ticks(order["promise_min"])
        late = model.new_int_var(0, horizon_tick, f"late_{oid}")
        model.add(late >= ro_ends[oid] - promise_tick)
        weighted_lateness.append(priority_weight(order.get("priority", "NORMAL")) * late)
    tier1_expr = sum(weighted_lateness)

    def _solve_stage() -> tuple[cp_model.CpSolver, int]:
        s = cp_model.CpSolver()
        stage_cap = float(stage_time_limit_sec)
        if deadline is not None:
            rem = deadline - time.perf_counter()
            if rem <= 0.002:
                return s, cp_model.UNKNOWN
            stage_cap = min(stage_cap, rem)
        s.parameters.max_time_in_seconds = max(0.001, stage_cap)
        s.parameters.num_search_workers = 1
        s.parameters.random_seed = 42
        return s, s.solve(model)

    model.minimize(tier1_expr)
    solver, status = _solve_stage()
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return _map_non_solution(status)

    solver_status = SolverStatus.OPTIMAL if status == cp_model.OPTIMAL else SolverStatus.FEASIBLE
    termination_reason = (
        TerminationReason.PROVEN_OPTIMAL if status == cp_model.OPTIMAL else TerminationReason.TIME_LIMIT
    )

    if status == cp_model.OPTIMAL:
        best_tier1 = int(solver.value(tier1_expr))
        model.add(tier1_expr == best_tier1)
        _transfer_hints(solver)

        # Tier 2: Minimise idle immobilised bay blocked time (skip stage if no immobilised ROs).
        proceed_tier3 = True
        if ro_occ_vars:
            blocked_terms = []
            for ro_id, occ_var in ro_occ_vars.items():
                blocked = model.new_int_var(0, horizon_tick, f"blocked_{ro_id}")
                model.add(blocked >= ro_ends[ro_id] - occ_var - ro_active_ticks[ro_id])
                blocked_terms.append(blocked)
            tier2_expr = sum(blocked_terms)
            model.minimize(tier2_expr)
            solver2, status2 = _solve_stage()
            if status2 in (cp_model.OPTIMAL, cp_model.FEASIBLE):
                solver = solver2
                if status2 == cp_model.FEASIBLE:
                    solver_status = SolverStatus.FEASIBLE
                    termination_reason = TerminationReason.TIME_LIMIT
                    proceed_tier3 = False
                else:
                    best_tier2 = int(solver.value(tier2_expr))
                    model.add(tier2_expr == best_tier2)
                    _transfer_hints(solver)
            elif status2 == cp_model.UNKNOWN:
                solver_status = SolverStatus.FEASIBLE
                termination_reason = TerminationReason.TIME_LIMIT
                proceed_tier3 = False
            else:
                solver_status = SolverStatus.FEASIBLE
                termination_reason = (
                    TerminationReason.NO_SOLUTION
                    if status2 == cp_model.INFEASIBLE
                    else TerminationReason.MODEL_INVALID
                )
                proceed_tier3 = False

        if proceed_tier3:
            # Tier 3: Minimise incremental sourcing and overtime cost.
            overtime_terms = []
            for oid, ro_end_var in ro_ends.items():
                ot = model.new_int_var(0, horizon_tick, f"ot_{oid}")
                model.add(ot >= ro_end_var - close_tick)
                overtime_terms.append(ot * overtime_rate_cents_per_tick)
            tier3_expr = freight_cents + sum(overtime_terms)
            model.minimize(tier3_expr)
            solver3, status3 = _solve_stage()
            if status3 in (cp_model.OPTIMAL, cp_model.FEASIBLE):
                solver = solver3
                if status3 == cp_model.FEASIBLE:
                    solver_status = SolverStatus.FEASIBLE
                    termination_reason = TerminationReason.TIME_LIMIT
                else:
                    best_tier3 = int(solver.value(tier3_expr))
                    model.add(tier3_expr == best_tier3)
                    _transfer_hints(solver)

                    # Tier 4: Minimise schedule churn across operations.
                    churn_terms = []
                    for unit in units:
                        op_id = unit["operation_id"]
                        delta = model.new_int_var(0, horizon_tick, f"churn_{op_id}")
                        model.add_abs_equality(delta, starts[op_id] - baseline_start_ticks[op_id])
                        churn_terms.append(delta)
                    model.minimize(sum(churn_terms))
                    solver4, status4 = _solve_stage()
                    if status4 in (cp_model.OPTIMAL, cp_model.FEASIBLE):
                        solver = solver4
                        if status4 == cp_model.FEASIBLE:
                            solver_status = SolverStatus.FEASIBLE
                            termination_reason = TerminationReason.TIME_LIMIT
                    elif status4 == cp_model.UNKNOWN:
                        solver_status = SolverStatus.FEASIBLE
                        termination_reason = TerminationReason.TIME_LIMIT
                    else:
                        solver_status = SolverStatus.FEASIBLE
                        termination_reason = (
                            TerminationReason.NO_SOLUTION
                            if status4 == cp_model.INFEASIBLE
                            else TerminationReason.MODEL_INVALID
                        )
            elif status3 == cp_model.UNKNOWN:
                solver_status = SolverStatus.FEASIBLE
                termination_reason = TerminationReason.TIME_LIMIT
            else:
                solver_status = SolverStatus.FEASIBLE
                termination_reason = (
                    TerminationReason.NO_SOLUTION
                    if status3 == cp_model.INFEASIBLE
                    else TerminationReason.MODEL_INVALID
                )

    plan: list[dict] = []
    for unit in units:
        op_id = unit["operation_id"]
        selected_tech = next((x[1] for x in chosen_techs[op_id] if solver.value(x[0]) == 1), None)
        selected_bay = next((x[1] for x in chosen_bays[op_id] if solver.value(x[0]) == 1), None)
        if not selected_tech or not selected_bay:
            return _infeasible_result()
        s_tick = int(solver.value(starts[op_id]))
        e_tick = int(solver.value(ends[op_id]))
        plan.append(
            {
                "operation_id": op_id,
                "repair_order_id": unit["repair_order_id"],
                "start_min": to_mins(s_tick),
                "end_min": to_mins(e_tick),
                "start_tick": s_tick,
                "end_tick": e_tick,
                "tick_minutes": tick_unit,
                "technician_id": selected_tech,
                "bay_id": selected_bay,
                "required_skills": unit["required_skills"],
                "required_certifications": unit["required_certifications"],
                "required_parts": unit["required_parts"],
                "dependencies": unit["dependencies"],
                "vehicle_movable": unit["vehicle_movable"],
                "physical_state": unit["physical_state"],
                "movement_required": False,
            }
        )
    return {
        "actions": plan,
        "engine": SolverEngine.CP_SAT.value,
        "solver_status": solver_status.value,
        "termination_reason": termination_reason.value,
        "fallback_reason": None,
        "solve_time_ms": round((time.perf_counter() - started_at) * 1000.0, 2),
    }


def _find_disrupted_part_ids(state: dict) -> list[str]:
    """Return ordered unique active disrupted/delayed required part IDs observed by now_min."""
    parts = state.get("parts", {})
    future_overrides = future_parts_delay_overrides(state)
    seen: list[str] = []

    def _push(pid: str) -> None:
        if pid and pid not in future_overrides and pid not in seen:
            seen.append(pid)

    for order in state.get("repair_orders", []):
        if order.get("status") == "WAITING_PARTS":
            for pid in order.get("required_parts", []):
                _push(str(pid))
    for unit in iter_schedulable_units(state):
        if unit.get("status") == "WAITING_PARTS":
            for pid in unit.get("required_parts", []):
                _push(str(pid))
        for pid in unit.get("required_parts", []):
            if str(pid) not in future_overrides and parts.get(pid, {}).get("status") not in {"READY", "IN_STOCK", "LOW_STOCK", "AVAILABLE"}:
                _push(str(pid))
    for disruption in active_disruptions(state):
        dtype = disruption.get("type") or disruption.get("event_type")
        if dtype == "PARTS_DELAY":
            pid = disruption.get("part_id") or (disruption.get("target") if str(disruption.get("target", "")).startswith("PART-") else None)
            if pid:
                _push(str(pid))
    return seen


def _find_disrupted_part_id(state: dict) -> str | None:
    """Return first active disrupted/delayed required part ID, or None if all active required parts are ready."""
    ids = _find_disrupted_part_ids(state)
    return ids[0] if ids else None


def _target_part_id(state: dict) -> str:
    """Discover disrupted/required part dynamically (with deterministic fallback key)."""
    found = _find_disrupted_part_id(state)
    if found:
        return found
    for order in state.get("repair_orders", []):
        if order.get("required_parts"):
            return order["required_parts"][0]
    return next(iter(state.get("parts", {}).keys()), "PART-SOLENOID")


def create_recovery(
    state: dict,
    *,
    baseline_state: dict | None = None,
    stage_time_limit_sec: float = 3.0,
    total_time_limit_sec: float = 6.0,
) -> dict:
    """Generate whole-shop recovery options across all 3 disruption families with truthful status."""
    started_at = time.perf_counter()
    deadline = started_at + max(0.001, float(total_time_limit_sec))
    currency = scenario_currency(state)
    comparator_baseline = baseline_state or state
    baseline_actions = orders_to_baseline_actions(comparator_baseline)
    disrupted_part_ids = _find_disrupted_part_ids(state)

    if len(disrupted_part_ids) == 1:
        part_id = disrupted_part_ids[0]
        accepted, rejected = eligible_supplier_offers(state, part_id)
        if not accepted:
            return {
                "status": "INFEASIBLE",
                "outcome": "NO_RECOVERY",
                "no_recovery_reason": "NO_ELIGIBLE_SUPPLIER",
                "currency": currency,
                "engine": SolverEngine.CP_SAT.value,
                "solver_status": SolverStatus.NOT_RUN.value,
                "termination_reason": TerminationReason.NO_SOLUTION.value,
                "fallback_reason": None,
                "solver_runtime_ms": round((time.perf_counter() - started_at) * 1000.0, 2),
                "reason": "No supplier offer passes fitment, quantity, stock, quote, freshness, receiving, and geography gates.",
                "accepted_offers": [],
                "pareto_frontier": [],
                "rejected_offers": rejected,
                "actions": [],
            }
        frontier, dominated = pareto_frontier(accepted)
        rejected.extend(dominated)
        candidate_combos: list[dict[str, dict]] = [{part_id: off} for off in frontier]
    elif len(disrupted_part_ids) >= 2:
        accepted = []
        frontier = []
        rejected = []
        seen_acc: set[str] = set()
        seen_front: set[str] = set()
        per_part_front: dict[str, list[dict]] = {}
        target_pids = disrupted_part_ids[:3]
        for pid in target_pids:
            acc_p, rej_p = eligible_supplier_offers(state, pid)
            rejected.extend(rej_p)
            if not acc_p:
                return {
                    "status": "INFEASIBLE",
                    "outcome": "NO_RECOVERY",
                    "no_recovery_reason": "NO_ELIGIBLE_SUPPLIER",
                    "currency": currency,
                    "engine": SolverEngine.CP_SAT.value,
                    "solver_status": SolverStatus.NOT_RUN.value,
                    "termination_reason": TerminationReason.NO_SOLUTION.value,
                    "fallback_reason": None,
                    "solver_runtime_ms": round((time.perf_counter() - started_at) * 1000.0, 2),
                    "reason": f"No supplier offer for {pid} passes fitment, quantity, stock, quote, freshness, receiving, and geography gates.",
                    "accepted_offers": accepted,
                    "pareto_frontier": frontier,
                    "rejected_offers": rejected,
                    "actions": [],
                }
            for o in acc_p:
                if o["supplier_id"] not in seen_acc:
                    seen_acc.add(o["supplier_id"])
                    accepted.append(o)
            front_p, dom_p = pareto_frontier(acc_p)
            rejected.extend(dom_p)
            per_part_front[pid] = front_p[:3]
            for o in per_part_front[pid]:
                if o["supplier_id"] not in seen_front:
                    seen_front.add(o["supplier_id"])
                    frontier.append(o)
        candidate_combos = [
            {pid: off for pid, off in zip(target_pids, combo)}
            for combo in itertools.product(*(per_part_front[pid] for pid in target_pids))
        ]
    else:
        accepted, frontier, rejected = [], [], []
        candidate_combos = [{}]

    feasible_candidates: list[tuple[tuple[int, int, int, int, str], dict[str, dict], list[dict], dict, dict]] = []
    infeasible_offers: list[dict] = []
    last_failure: dict = {
        "engine": SolverEngine.CP_SAT.value,
        "solver_status": SolverStatus.INFEASIBLE.value,
        "termination_reason": TerminationReason.NO_SOLUTION.value,
        "fallback_reason": FallbackReason.CP_SAT_INFEASIBLE.value,
        "no_recovery_reason": "NO_FEASIBLE_SCHEDULE",
    }

    pareto_truncated = False
    for idx, offer_map in enumerate(candidate_combos):
        remaining_sec = deadline - time.perf_counter()
        if remaining_sec <= 0.005:
            pareto_truncated = True
            if not feasible_candidates:
                last_failure = {
                    "engine": SolverEngine.CP_SAT.value,
                    "solver_status": SolverStatus.UNKNOWN.value,
                    "termination_reason": TerminationReason.TIME_LIMIT.value,
                    "fallback_reason": FallbackReason.CP_SAT_TIME_LIMIT.value,
                    "no_recovery_reason": "NO_FEASIBLE_SCHEDULE",
                }
            break

        overrides = {pid: int(off["eta_p50"]) for pid, off in offer_map.items()}
        ready_map = _part_ready_map(state, overrides)
        freight = sum(_offer_freight(off) for off in offer_map.values())
        primary_offer = next(iter(offer_map.values()), None)
        supplier_ids_map = {pid: off["supplier_id"] for pid, off in offer_map.items()}
        solved = _cp_sat_plan(
            state,
            ready_map,
            supplier_freight_cost=freight,
            stage_time_limit_sec=min(float(stage_time_limit_sec), remaining_sec),
            deadline=deadline,
        )

        if solved["actions"] is not None:
            actions = solved["actions"]
            solver_meta = {
                "engine": SolverEngine.CP_SAT.value,
                "solver_status": solved["solver_status"],
                "termination_reason": solved["termination_reason"],
                "fallback_reason": None,
                "solve_time_ms": solved["solve_time_ms"],
            }
        else:
            fallback = _fallback_plan(state, ready_map)
            if fallback is None:
                if primary_offer is not None:
                    infeasible_item = deepcopy(primary_offer)
                    infeasible_item["rejection_reasons"] = ["EXCEEDS_OPERATING_HOURS_OR_HARD_CONSTRAINTS"]
                    infeasible_offers.append(infeasible_item)
                if last_failure.get("no_recovery_reason") != "FALLBACK_VERIFICATION_FAILED":
                    last_failure = {
                        "engine": SolverEngine.DETERMINISTIC_FALLBACK.value,
                        "solver_status": solved["solver_status"],
                        "termination_reason": solved["termination_reason"],
                        "fallback_reason": solved["fallback_reason"],
                        "no_recovery_reason": "EXCEEDS_OPERATING_HOURS_OR_HARD_CONSTRAINTS",
                    }
                continue
            sup_id = primary_offer["supplier_id"] if primary_offer is not None else None
            fallback_check = verify_actions(
                "fallback-gate", fallback, state, sup_id, supplier_ids=supplier_ids_map or None
            )
            if fallback_check.verdict != "PASS":
                if primary_offer is not None:
                    infeasible_item = deepcopy(primary_offer)
                    infeasible_item["rejection_reasons"] = ["FALLBACK_VERIFICATION_FAILED"]
                    infeasible_item["verification_violations"] = fallback_check.violations
                    infeasible_offers.append(infeasible_item)
                last_failure = {
                    "engine": SolverEngine.DETERMINISTIC_FALLBACK.value,
                    "solver_status": solved["solver_status"],
                    "termination_reason": solved["termination_reason"],
                    "fallback_reason": solved["fallback_reason"],
                    "no_recovery_reason": "FALLBACK_VERIFICATION_FAILED",
                    "verification_violations": fallback_check.violations,
                }
                continue
            actions = fallback
            solver_meta = {
                "engine": SolverEngine.DETERMINISTIC_FALLBACK.value,
                "solver_status": solved["solver_status"],
                "termination_reason": solved["termination_reason"],
                "fallback_reason": solved["fallback_reason"],
                "solve_time_ms": solved["solve_time_ms"],
            }

        ledger_supplier = primary_offer
        if len(offer_map) > 1 and primary_offer is not None:
            ledger_supplier = {
                **primary_offer,
                "freight": round(sum(float(o.get("freight", 0.0)) for o in offer_map.values()), 2),
                "freight_inr": round(sum(float(o.get("freight_inr", o.get("freight", 0.0))) for o in offer_map.values()), 2),
            }
        ledger = reconcile_decision_ledger(
            state,
            baseline_actions,
            actions,
            selected_supplier=ledger_supplier,
            baseline_state=comparator_baseline,
        )
        rec = ledger["recovered"]
        sourcing_and_overtime_cents = int(round((rec["freight_cost"] + rec["overtime_cost"]) * 100))
        combo_key = ",".join(f"{pid}:{supplier_ids_map[pid]}" for pid in sorted(supplier_ids_map))
        rank_key = (
            int(rec["weighted_lateness_min"]),
            int(rec["heavy_bay_blocked_min"]),
            sourcing_and_overtime_cents,
            int(ledger["churn"]["churn_min"]),
            combo_key,
        )
        feasible_candidates.append((rank_key, offer_map, actions, solver_meta, ledger))
        if time.perf_counter() >= deadline and idx < len(candidate_combos) - 1:
            pareto_truncated = True
            break

    rejected.extend(infeasible_offers)

    if not feasible_candidates:
        failure_msg = (
            "Fallback schedule failed independent C1-C7 verification."
            if last_failure["no_recovery_reason"] == "FALLBACK_VERIFICATION_FAILED"
            else "No feasible recovery schedule satisfies operating calendar and hard constraints."
        )
        return {
            "status": "INFEASIBLE",
            "outcome": "NO_RECOVERY",
            "currency": currency,
            "solver_runtime_ms": round((time.perf_counter() - started_at) * 1000.0, 2),
            **last_failure,
            "reason": failure_msg,
            "accepted_offers": accepted,
            "pareto_frontier": frontier,
            "rejected_offers": rejected,
            "actions": [],
        }

    feasible_candidates.sort(key=lambda item: item[0])
    best_rank, selected_map, actions, solver_meta, ledger = feasible_candidates[0]
    selected = next(iter(selected_map.values()), None)
    selected_supplier_ids = {pid: off["supplier_id"] for pid, off in selected_map.items()}
    if pareto_truncated:
        solver_meta = dict(solver_meta)
        if solver_meta.get("solver_status") == SolverStatus.OPTIMAL.value:
            solver_meta["solver_status"] = SolverStatus.FEASIBLE.value
        solver_meta["termination_reason"] = TerminationReason.TIME_LIMIT.value

    winning_ids = set(selected_supplier_ids.values())
    seen_loser_ids: set[str] = set()
    for rank_key, loser_map, _, _, _ in feasible_candidates[1:]:
        for loser_offer in loser_map.values():
            sid = loser_offer["supplier_id"]
            if sid in winning_ids or sid in seen_loser_ids:
                continue
            seen_loser_ids.add(sid)
            loser = deepcopy(loser_offer)
            if rank_key[0] > best_rank[0]:
                loser["rejection_reasons"] = ["SCHEDULE_LATENESS_DOMINATED"]
            elif rank_key[1] > best_rank[1]:
                loser["rejection_reasons"] = ["BAY_BLOCKED_TIME_DOMINATED"]
            elif rank_key[2] > best_rank[2]:
                loser["rejection_reasons"] = ["FREIGHT_OR_OVERTIME_COST_DOMINATED"]
            else:
                loser["rejection_reasons"] = ["SCHEDULE_CHURN_DOMINATED"]
            rejected.append(loser)

    base = ledger["baseline"]
    rec = ledger["recovered"]
    delta = ledger["delta"]

    objective = {
        "currency": currency,
        "baseline": base["net_objective"],
        "recovered": rec["net_objective"],
        "delta": delta["net_objective_delta"],
        "baseline_gross": base["gross"],
        "baseline_lateness": base["lateness_cost"],
        "recovered_gross": rec["gross"],
        "recovered_lateness": rec["lateness_cost"],
        "recovered_freight": rec["freight_cost"],
        "recovered_overtime": rec["overtime_cost"],
        "delta_label": "synthetic objective delta — not dealer profit",
    }
    if currency == "USD":
        objective.update(
            {
                "baseline_usd": base["net_objective"],
                "recovered_usd": rec["net_objective"],
                "delta_usd": delta["net_objective_delta"],
                "baseline_gross_usd": base["gross"],
                "baseline_lateness_usd": base["lateness_cost"],
                "recovered_gross_usd": rec["gross"],
                "recovered_lateness_usd": rec["lateness_cost"],
                "recovered_freight_usd": rec["freight_cost"],
                "recovered_overtime_usd": rec["overtime_cost"],
            }
        )
    else:
        objective.update(
            {
                "baseline_inr": base["net_objective"],
                "recovered_inr": rec["net_objective"],
                "delta_inr": delta["net_objective_delta"],
                "baseline_gross_inr": base["gross"],
                "baseline_lateness_inr": base["lateness_cost"],
                "recovered_gross_inr": rec["gross"],
                "recovered_lateness_inr": rec["lateness_cost"],
                "recovered_freight_inr": rec["freight_cost"],
                "recovered_overtime_inr": rec["overtime_cost"],
            }
        )

    metrics = {
        "currency": currency,
        "critical_ro_id": rec["critical_ro_id"],
        "critical_completion_min": rec["critical_completion_min"],
        "critical_completion_tick": rec["critical_completion_tick"],
        "ro104_completion_min": rec["critical_completion_min"],
        "ro104_completion_tick": rec["critical_completion_tick"],
        "baseline_completion_min": base["critical_completion_min"],
        "baseline_completion_tick": base["critical_completion_tick"],
        "customer_promise_min": rec["critical_promise_min"],
        "customer_promise_tick": rec["critical_promise_tick"],
        "heavy_bay_blocked_before_min": base["heavy_bay_blocked_min"],
        "heavy_bay_blocked_after_min": rec["heavy_bay_blocked_min"],
        "heavy_bay_blocked_avoided_min": delta["heavy_bay_blocked_avoided_min"],
        "freight_cost": rec["freight_cost"],
    }
    if currency == "USD":
        metrics["freight_usd"] = rec["freight_cost"]
    else:
        metrics["freight_inr"] = rec["freight_cost"]

    eta_uncertainty = (
        {
            "selected_p10": selected["eta_p10"],
            "selected_p50": selected["eta_p50"],
            "selected_p90": selected["eta_p90"],
            "eta_stats": selected.get("eta_stats"),
            "planning_basis": "P50; P90 is not a guaranteed arrival",
        }
        if selected is not None
        else {"planning_basis": "No expedite supplier required for resource-only disruption"}
    )

    return {
        "status": "FEASIBLE",
        "currency": currency,
        "engine": solver_meta["engine"],
        "solver_status": solver_meta["solver_status"],
        "termination_reason": solver_meta["termination_reason"],
        "fallback_reason": solver_meta["fallback_reason"],
        "solver_runtime_ms": round((time.perf_counter() - started_at) * 1000.0, 2),
        "selected_supplier": selected,
        "selected_supplier_ids": selected_supplier_ids,
        "selected_suppliers": list(selected_map.values()),
        "accepted_offers": accepted,
        "pareto_frontier": frontier,
        "rejected_offers": rejected,
        "actions": actions,
        "objective_policy": ledger["objective_policy"],
        "objective_components": ledger["objective_components"],
        "objective": objective,
        "metrics": metrics,
        "ledger": ledger,
        "eta_uncertainty": eta_uncertainty,
    }
