from __future__ import annotations

from copy import deepcopy

from app.domain.models import FallbackReason, SolverEngine, SolverStatus, TerminationReason
from app.services.eta_stats import evaluate_offer_eta
from app.services.ledger import (
    DEFAULT_OVERTIME_USD_PER_MIN,
    TICK_MINUTES,
    orders_to_baseline_actions,
    priority_weight,
    reconcile_decision_ledger,
)
from app.services.verifier import verify_actions


def _bay_supports_skills(bay: dict, needed_skills: set[str]) -> bool:
    caps = set(bay.get("capabilities", []))
    if needed_skills.issubset(caps):
        return True
    return needed_skills == {"general"} and "standard" in caps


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

    accepted.sort(key=lambda x: (x["eta_p50"], x["freight"], x["supplier_id"]))
    return accepted, rejected


def pareto_frontier(offers: list[dict]) -> tuple[list[dict], list[dict]]:
    """Filter offers dominated on P50 ETA, freight, and ETA uncertainty spread."""
    frontier: list[dict] = []
    dominated: list[dict] = []
    for candidate in offers:
        spread = candidate["eta_p90"] - candidate["eta_p10"]
        is_dominated = False
        for other in offers:
            if other is candidate:
                continue
            other_spread = other["eta_p90"] - other["eta_p10"]
            no_worse = (
                other["eta_p50"] <= candidate["eta_p50"]
                and other["freight"] <= candidate["freight"]
                and other_spread <= spread
            )
            strictly = (
                other["eta_p50"] < candidate["eta_p50"]
                or other["freight"] < candidate["freight"]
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
    ordered = sorted(offers, key=lambda x: (x["eta_p50"], x["freight"], x["supplier_id"]))
    best: dict | None = None
    best_score: tuple[int, float, int] | None = None
    for offer in ordered:
        lower_bound_lateness = max(0, offer["eta_p50"] + operation_duration - promise_min)
        score = (lower_bound_lateness, float(offer["freight"]), offer["eta_p90"] - offer["eta_p10"])
        if best_score is not None and score[0] > best_score[0]:
            # Sorted by P50 ETA: later branches cannot improve the primary lateness bound.
            break
        if best_score is None or score < best_score:
            best = offer
            best_score = score
    return best


def _part_ready_map(state: dict, part_ready_overrides: dict[str, int]) -> dict[str, int]:
    """Compute earliest part-ready minute per repair order."""
    parts = state.get("parts", {})
    ready_by_order: dict[str, int] = {}
    for order in state.get("repair_orders", []):
        oid = order["id"]
        ready = 0
        for part_id in order.get("required_parts", []):
            if part_id in part_ready_overrides:
                ready = max(ready, int(part_ready_overrides[part_id]))
            else:
                part = parts.get(part_id, {})
                ready = max(ready, int(part.get("ready_at", 0)))
        ready_by_order[oid] = ready
    return ready_by_order


def _determine_tick_unit(state: dict, part_ready_by_order: dict[str, int]) -> int:
    """Use configured 5-minute tick when all inputs align, else fall back to 1-minute ticks."""
    calendar = state["operating_calendar"]
    configured = int(calendar.get("tick_minutes", TICK_MINUTES))
    if configured <= 1:
        return 1
    values: list[int] = [int(calendar["open_min"]), int(calendar["close_min"])]
    if calendar.get("overtime_close_min") is not None:
        values.append(int(calendar["overtime_close_min"]))
    for tech in state.get("technicians", []):
        values.extend([int(tech["available_from"]), int(tech["available_to"])])
    for order in state.get("repair_orders", []):
        values.extend(
            [
                int(order["duration_min"]),
                int(order["start_min"]),
                int(order["promise_min"]),
                int(order.get("earliest_start_min", calendar["open_min"])),
                int(part_ready_by_order.get(order["id"], 0)),
            ]
        )
        if order.get("bay_occupied_since_min") is not None:
            values.append(int(order["bay_occupied_since_min"]))
    return configured if all(v % configured == 0 for v in values) else 1


def _fallback_plan(state: dict, part_ready_by_order: dict[str, int]) -> list[dict] | None:
    """Deterministic fail-closed fallback when OR-Tools is unavailable or cannot run."""
    calendar = state["operating_calendar"]
    overtime_approved = bool(calendar.get("overtime_approved", False))
    horizon = int(calendar.get("overtime_close_min", calendar["close_min"]) if overtime_approved else calendar["close_min"])

    orders = sorted(
        state["repair_orders"],
        key=lambda o: (
            0 if o.get("status") == "IN_PROGRESS" else 1,
            -priority_weight(o.get("priority", "NORMAL")),
            int(o["promise_min"]),
            o["id"],
        ),
    )
    tech_busy: dict[str, list[tuple[int, int]]] = {t["id"]: [] for t in state["technicians"]}
    bay_busy: dict[str, list[tuple[int, int]]] = {b["id"]: [] for b in state["bays"]}
    planned_by_ro: dict[str, dict] = {}

    for order in orders:
        if order.get("physical_state") in {None, "", "UNKNOWN"}:
            return None
        oid = order["id"]
        duration = int(order["duration_min"])
        if order.get("status") == "IN_PROGRESS":
            start = int(order["start_min"])
        else:
            start = max(
                int(calendar["open_min"]),
                int(order.get("earliest_start_min", calendar["open_min"])),
                int(part_ready_by_order.get(oid, 0)),
            )
        tech_id = order["technician_id"]
        bay_id = order["bay_id"]
        while True:
            end = start + duration
            if end > horizon:
                return None
            occ_start = (
                min(start, int(order["bay_occupied_since_min"]))
                if order.get("physical_state") == "IMMOBILISED" and order.get("bay_occupied_since_min") is not None
                else start
            )
            t_conflict = next((iv for iv in tech_busy[tech_id] if iv[0] < end and iv[1] > start), None)
            b_conflict = next((iv for iv in bay_busy[bay_id] if iv[0] < end and iv[1] > occ_start), None)
            if not t_conflict and not b_conflict:
                tech_busy[tech_id].append((start, end))
                bay_busy[bay_id].append((occ_start, end))
                break
            next_start = start + TICK_MINUTES
            if t_conflict:
                next_start = max(next_start, t_conflict[1])
            if b_conflict:
                next_start = max(next_start, b_conflict[1])
            start = next_start

        planned_by_ro[oid] = {
            "operation_id": order["operation_id"],
            "repair_order_id": oid,
            "start_min": start,
            "end_min": start + duration,
            "technician_id": tech_id,
            "bay_id": bay_id,
            "required_skills": order["required_skills"],
            "required_certifications": order.get("required_certifications", []),
            "required_parts": order["required_parts"],
            "dependencies": order.get("dependencies", []),
            "vehicle_movable": order["physical_state"] != "IMMOBILISED",
            "physical_state": order["physical_state"],
            "movement_required": False,
        }

    return [planned_by_ro[o["id"]] for o in state["repair_orders"]]


def _cp_sat_plan(
    state: dict,
    part_ready_by_order: dict[str, int],
    supplier_freight_usd: float = 0.0,
) -> dict:
    """Solve whole-shop scheduling in discrete ticks and return truthful native solver metadata."""
    try:
        from ortools.sat.python import cp_model
    except Exception:
        return {
            "actions": None,
            "engine": SolverEngine.CP_SAT.value,
            "solver_status": SolverStatus.NOT_RUN.value,
            "termination_reason": TerminationReason.DEPENDENCY_UNAVAILABLE.value,
            "fallback_reason": FallbackReason.ORTOOLS_NOT_INSTALLED.value,
        }

    def _infeasible_result() -> dict:
        return {
            "actions": None,
            "engine": SolverEngine.CP_SAT.value,
            "solver_status": SolverStatus.INFEASIBLE.value,
            "termination_reason": TerminationReason.NO_SOLUTION.value,
            "fallback_reason": FallbackReason.CP_SAT_INFEASIBLE.value,
        }

    def _map_non_solution(native_status: int) -> dict:
        if native_status == cp_model.MODEL_INVALID:
            return {
                "actions": None,
                "engine": SolverEngine.CP_SAT.value,
                "solver_status": SolverStatus.MODEL_INVALID.value,
                "termination_reason": TerminationReason.MODEL_INVALID.value,
                "fallback_reason": FallbackReason.CP_SAT_MODEL_INVALID.value,
            }
        if native_status == cp_model.INFEASIBLE:
            return _infeasible_result()
        return {
            "actions": None,
            "engine": SolverEngine.CP_SAT.value,
            "solver_status": SolverStatus.UNKNOWN.value,
            "termination_reason": TerminationReason.TIME_LIMIT.value,
            "fallback_reason": FallbackReason.CP_SAT_TIME_LIMIT.value,
        }

    calendar = state["operating_calendar"]
    tick_unit = _determine_tick_unit(state, part_ready_by_order)
    to_ticks = lambda m: int(m) // tick_unit
    to_mins = lambda t: int(t) * tick_unit

    overtime_approved = bool(calendar.get("overtime_approved", False))
    open_tick = to_ticks(calendar["open_min"])
    close_tick = to_ticks(calendar["close_min"])
    horizon_min = int(calendar.get("overtime_close_min", calendar["close_min"]) if overtime_approved else calendar["close_min"])
    horizon_tick = to_ticks(horizon_min)
    overtime_rate_cents_per_tick = int(
        round(float(calendar.get("overtime_usd_per_min", DEFAULT_OVERTIME_USD_PER_MIN)) * tick_unit * 100)
    )
    freight_cents = int(round(float(supplier_freight_usd) * 100))

    model = cp_model.CpModel()
    techs = state["technicians"]
    bays = state["bays"]
    starts: dict[str, cp_model.IntVar] = {}
    ends: dict[str, cp_model.IntVar] = {}
    chosen: dict[str, list[tuple[cp_model.IntVar, str, str]]] = {}
    tech_intervals: dict[str, list] = {t["id"]: [] for t in techs}
    bay_intervals: dict[str, list] = {b["id"]: [] for b in bays}
    baseline_start_ticks = {o["id"]: to_ticks(o["start_min"]) for o in state["repair_orders"]}

    for order in state["repair_orders"]:
        if order.get("physical_state") in {None, "", "UNKNOWN"}:
            return _infeasible_result()
        oid = order["id"]
        duration_tick = to_ticks(order["duration_min"])
        is_in_progress = order.get("status") == "IN_PROGRESS"
        is_immobilised = order.get("physical_state") == "IMMOBILISED"

        if is_in_progress:
            earliest_tick = to_ticks(order["start_min"])
            latest_start_tick = earliest_tick
        else:
            earliest_min = max(
                int(calendar["open_min"]),
                int(order.get("earliest_start_min", calendar["open_min"])),
                int(part_ready_by_order.get(oid, 0)),
            )
            earliest_tick = to_ticks(earliest_min)
            latest_start_tick = horizon_tick - duration_tick

        if earliest_tick > latest_start_tick or earliest_tick + duration_tick > horizon_tick:
            return _infeasible_result()

        start = model.new_int_var(earliest_tick, latest_start_tick, f"start_{oid}")
        end = model.new_int_var(earliest_tick + duration_tick, horizon_tick, f"end_{oid}")
        model.add(end == start + duration_tick)
        starts[oid] = start
        ends[oid] = end

        candidates: list[tuple[cp_model.IntVar, str, str]] = []
        needed_skills = set(order.get("required_skills", []))
        needed_certs = set(order.get("required_certifications", []))
        needed_equip = set(order.get("required_equipment", []))
        needed_lift = int(order.get("required_lift_capacity_kg", 0))

        for tech in techs:
            if is_in_progress and tech["id"] != order["technician_id"]:
                continue
            if not needed_skills.issubset(set(tech.get("skills", []))):
                continue
            if not needed_certs.issubset(set(tech.get("certifications", []))):
                continue
            tech_from_tick = to_ticks(tech["available_from"])
            tech_to_tick = to_ticks(tech["available_to"])

            for bay in bays:
                if is_in_progress and bay["id"] != order["bay_id"]:
                    continue
                if is_immobilised and bay["id"] != order["bay_id"]:
                    # Immobilised vehicles remain on their current bay unless explicitly authorised.
                    continue
                if not bay.get("online"):
                    continue
                if not _bay_supports_skills(bay, needed_skills):
                    continue
                if int(bay.get("lift_capacity_kg", 0)) < needed_lift:
                    continue
                if not needed_equip.issubset(set(bay.get("equipment", []))):
                    continue

                presence = model.new_bool_var(f"assign_{oid}_{tech['id']}_{bay['id']}")
                tech_iv = model.new_optional_interval_var(
                    start, duration_tick, end, presence, f"tiv_{oid}_{tech['id']}_{bay['id']}"
                )
                model.add(start >= tech_from_tick).only_enforce_if(presence)
                model.add(end <= tech_to_tick).only_enforce_if(presence)
                tech_intervals[tech["id"]].append(tech_iv)

                # Immobilised vehicles block their assigned bay from bay_occupied_since until completion.
                if is_immobilised and order.get("bay_occupied_since_min") is not None:
                    occ_tick = min(earliest_tick, to_ticks(order["bay_occupied_since_min"]))
                    occ_span = model.new_int_var(
                        duration_tick, horizon_tick - occ_tick, f"occ_span_{oid}_{bay['id']}"
                    )
                    model.add(occ_span == end - occ_tick)
                    bay_iv = model.new_optional_interval_var(
                        occ_tick, occ_span, end, presence, f"biv_{oid}_{tech['id']}_{bay['id']}"
                    )
                else:
                    bay_iv = model.new_optional_interval_var(
                        start, duration_tick, end, presence, f"biv_{oid}_{tech['id']}_{bay['id']}"
                    )
                bay_intervals[bay["id"]].append(bay_iv)
                candidates.append((presence, tech["id"], bay["id"]))

        if not candidates:
            return _infeasible_result()
        model.add(sum(x[0] for x in candidates) == 1)
        chosen[oid] = candidates

    for intervals in list(tech_intervals.values()) + list(bay_intervals.values()):
        if len(intervals) > 1:
            model.add_no_overlap(intervals)

    for order in state["repair_orders"]:
        for dep in order.get("dependencies", []):
            if dep in ends:
                model.add(ends[dep] <= starts[order["id"]])

    # Tier 1: Minimise weighted customer lateness.
    weighted_lateness = []
    for order in state["repair_orders"]:
        oid = order["id"]
        promise_tick = to_ticks(order["promise_min"])
        late = model.new_int_var(0, horizon_tick, f"late_{oid}")
        model.add(late >= ends[oid] - promise_tick)
        weighted_lateness.append(priority_weight(order.get("priority", "NORMAL")) * late)
    tier1_expr = sum(weighted_lateness)

    def _solve_stage() -> tuple[cp_model.CpSolver, int]:
        s = cp_model.CpSolver()
        s.parameters.max_time_in_seconds = 2.0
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

        # Tier 2: Minimise bay-blocked / immobilised time (and completion time tie-break).
        blocked_terms = []
        for order in state["repair_orders"]:
            if order.get("physical_state") == "IMMOBILISED" and order.get("bay_occupied_since_min") is not None:
                occ_tick = to_ticks(order["bay_occupied_since_min"])
                blocked = model.new_int_var(0, horizon_tick, f"blocked_{order['id']}")
                model.add(blocked >= starts[order["id"]] - occ_tick)
                blocked_terms.append(blocked)
        tier2_expr = sum(blocked_terms) if blocked_terms else sum(ends.values())
        model.minimize(tier2_expr)
        solver2, status2 = _solve_stage()
        if status2 in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            solver = solver2
            if status2 == cp_model.FEASIBLE:
                solver_status = SolverStatus.FEASIBLE
                termination_reason = TerminationReason.TIME_LIMIT
            else:
                best_tier2 = int(solver.value(tier2_expr))
                model.add(tier2_expr == best_tier2)

                # Tier 3: Minimise incremental sourcing and overtime cost.
                overtime_terms = []
                for order in state["repair_orders"]:
                    oid = order["id"]
                    ot = model.new_int_var(0, horizon_tick, f"ot_{oid}")
                    model.add(ot >= ends[oid] - close_tick)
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

                        # Tier 4: Minimise schedule churn.
                        churn_terms = []
                        for order in state["repair_orders"]:
                            oid = order["id"]
                            delta = model.new_int_var(0, horizon_tick, f"churn_{oid}")
                            model.add_abs_equality(delta, starts[oid] - baseline_start_ticks[oid])
                            churn_terms.append(delta)
                        model.minimize(sum(churn_terms))
                        solver4, status4 = _solve_stage()
                        if status4 in (cp_model.OPTIMAL, cp_model.FEASIBLE):
                            solver = solver4
                            if status4 == cp_model.FEASIBLE:
                                solver_status = SolverStatus.FEASIBLE
                                termination_reason = TerminationReason.TIME_LIMIT

    plan: list[dict] = []
    for order in state["repair_orders"]:
        oid = order["id"]
        selected = next((x for x in chosen[oid] if solver.value(x[0]) == 1), None)
        if not selected:
            return _infeasible_result()
        s_tick = int(solver.value(starts[oid]))
        e_tick = int(solver.value(ends[oid]))
        plan.append(
            {
                "operation_id": order["operation_id"],
                "repair_order_id": oid,
                "start_min": to_mins(s_tick),
                "end_min": to_mins(e_tick),
                "start_tick": s_tick,
                "end_tick": e_tick,
                "tick_minutes": tick_unit,
                "technician_id": selected[1],
                "bay_id": selected[2],
                "required_skills": order["required_skills"],
                "required_certifications": order.get("required_certifications", []),
                "required_parts": order["required_parts"],
                "dependencies": order.get("dependencies", []),
                "vehicle_movable": order["physical_state"] != "IMMOBILISED",
                "physical_state": order["physical_state"],
                "movement_required": False,
            }
        )
    return {
        "actions": plan,
        "engine": SolverEngine.CP_SAT.value,
        "solver_status": solver_status.value,
        "termination_reason": termination_reason.value,
        "fallback_reason": None,
    }


def _target_part_id(state: dict) -> str:
    """Discover disrupted/required part dynamically instead of hardcoding a part ID."""
    parts = state.get("parts", {})
    for order in state.get("repair_orders", []):
        if order.get("status") == "WAITING_PARTS" and order.get("required_parts"):
            return order["required_parts"][0]
    for order in state.get("repair_orders", []):
        for pid in order.get("required_parts", []):
            if parts.get(pid, {}).get("status") not in {"READY", "IN_STOCK"}:
                return pid
    for order in state.get("repair_orders", []):
        if order.get("required_parts"):
            return order["required_parts"][0]
    return next(iter(parts.keys()), "PART-SOLENOID")


def create_recovery(state: dict, *, baseline_state: dict | None = None) -> dict:
    """Generate whole-shop recovery options, Pareto supplier selection, and reconciled ledger."""
    part_id = _target_part_id(state)
    accepted, rejected = eligible_supplier_offers(state, part_id)
    if not accepted:
        return {
            "status": "INFEASIBLE",
            "outcome": "NO_RECOVERY",
            "no_recovery_reason": "NO_ELIGIBLE_SUPPLIER",
            "engine": SolverEngine.CP_SAT.value,
            "solver_status": SolverStatus.NOT_RUN.value,
            "termination_reason": TerminationReason.NO_SOLUTION.value,
            "fallback_reason": None,
            "reason": "No supplier offer passes fitment, quantity, stock, quote, freshness, receiving, and geography gates.",
            "accepted_offers": [],
            "pareto_frontier": [],
            "rejected_offers": rejected,
            "actions": [],
        }

    frontier, dominated = pareto_frontier(accepted)
    rejected.extend(dominated)

    comparator_baseline = baseline_state or state
    baseline_actions = orders_to_baseline_actions(comparator_baseline)
    feasible_candidates: list[tuple[tuple[int, int, int, int, str], dict, list[dict], dict, dict]] = []
    infeasible_offers: list[dict] = []
    last_failure: dict = {
        "engine": SolverEngine.CP_SAT.value,
        "solver_status": SolverStatus.INFEASIBLE.value,
        "termination_reason": TerminationReason.NO_SOLUTION.value,
        "fallback_reason": FallbackReason.CP_SAT_INFEASIBLE.value,
        "no_recovery_reason": "NO_FEASIBLE_SCHEDULE",
    }

    for offer in frontier:
        ready_map = _part_ready_map(state, {part_id: int(offer["eta_p50"])})
        solved = _cp_sat_plan(state, ready_map, supplier_freight_usd=float(offer["freight"]))
        if solved["actions"] is not None:
            actions = solved["actions"]
            solver_meta = {
                "engine": SolverEngine.CP_SAT.value,
                "solver_status": solved["solver_status"],
                "termination_reason": solved["termination_reason"],
                "fallback_reason": None,
            }
        else:
            fallback = _fallback_plan(state, ready_map)
            if fallback is None:
                infeasible_item = deepcopy(offer)
                infeasible_item["rejection_reasons"] = [
                    "EXCEEDS_OPERATING_HOURS_OR_HARD_CONSTRAINTS"
                ]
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
            fallback_check = verify_actions("fallback-gate", fallback, state, offer["supplier_id"])
            if fallback_check.verdict != "PASS":
                infeasible_item = deepcopy(offer)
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
            }

        ledger = reconcile_decision_ledger(
            state,
            baseline_actions,
            actions,
            selected_supplier=offer,
            baseline_state=comparator_baseline,
        )
        rec = ledger["recovered"]
        sourcing_and_overtime_cents = int(round((rec["freight_usd"] + rec["overtime_usd"]) * 100))
        rank_key = (
            int(rec["weighted_lateness_min"]),
            int(rec["heavy_bay_blocked_min"]),
            sourcing_and_overtime_cents,
            int(ledger["churn"]["churn_min"]),
            offer["supplier_id"],
        )
        feasible_candidates.append((rank_key, offer, actions, solver_meta, ledger))

    rejected.extend(infeasible_offers)

    if not feasible_candidates:
        failure_msg = (
            "Fallback schedule failed independent C1-C7 verification."
            if last_failure["no_recovery_reason"] == "FALLBACK_VERIFICATION_FAILED"
            else "No Pareto-frontier supplier offer yields a feasible schedule within operating calendar and hard constraints."
        )
        return {
            "status": "INFEASIBLE",
            "outcome": "NO_RECOVERY",
            **last_failure,
            "reason": failure_msg,
            "accepted_offers": accepted,
            "pareto_frontier": frontier,
            "rejected_offers": rejected,
            "actions": [],
        }

    feasible_candidates.sort(key=lambda item: item[0])
    best_rank, selected, actions, solver_meta, ledger = feasible_candidates[0]

    for rank_key, loser_offer, _, _, _ in feasible_candidates[1:]:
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

    return {
        "status": "FEASIBLE",
        "engine": solver_meta["engine"],
        "solver_status": solver_meta["solver_status"],
        "termination_reason": solver_meta["termination_reason"],
        "fallback_reason": solver_meta["fallback_reason"],
        "selected_supplier": selected,
        "accepted_offers": accepted,
        "pareto_frontier": frontier,
        "rejected_offers": rejected,
        "actions": actions,
        "objective_policy": ledger["objective_policy"],
        "objective": {
            "baseline_usd": base["net_objective_usd"],
            "recovered_usd": rec["net_objective_usd"],
            "delta_usd": delta["net_objective_delta_usd"],
            "baseline_gross_usd": base["gross_usd"],
            "baseline_lateness_usd": base["lateness_usd"],
            "recovered_gross_usd": rec["gross_usd"],
            "recovered_lateness_usd": rec["lateness_usd"],
            "recovered_freight_usd": rec["freight_usd"],
            "recovered_overtime_usd": rec["overtime_usd"],
            "delta_label": "synthetic objective delta — not dealer profit",
        },
        "metrics": {
            "critical_ro_id": rec["critical_ro_id"],
            "ro104_completion_min": rec["critical_completion_min"],
            "ro104_completion_tick": rec["critical_completion_tick"],
            "baseline_completion_min": base["critical_completion_min"],
            "baseline_completion_tick": base["critical_completion_tick"],
            "customer_promise_min": rec["critical_promise_min"],
            "customer_promise_tick": rec["critical_promise_tick"],
            "heavy_bay_blocked_before_min": base["heavy_bay_blocked_min"],
            "heavy_bay_blocked_after_min": rec["heavy_bay_blocked_min"],
            "heavy_bay_blocked_avoided_min": delta["heavy_bay_blocked_avoided_min"],
            "freight_usd": rec["freight_usd"],
        },
        "ledger": ledger,
        "eta_uncertainty": {
            "selected_p10": selected["eta_p10"],
            "selected_p50": selected["eta_p50"],
            "selected_p90": selected["eta_p90"],
            "eta_stats": selected.get("eta_stats"),
            "planning_basis": "P50; P90 is not a guaranteed arrival",
        },
    }
