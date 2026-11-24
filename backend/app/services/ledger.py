from __future__ import annotations

TICK_MINUTES = 5
PRIORITY_WEIGHTS: dict[str, int] = {
    "CRITICAL": 10,
    "HIGH": 3,
    "NORMAL": 1,
}
DEFAULT_LATENESS_USD_PER_MIN = 1.50
DEFAULT_OVERTIME_USD_PER_MIN = 2.00


def minutes_to_ticks(minutes: int, tick_minutes: int = TICK_MINUTES) -> int:
    """Convert integer minutes since midnight to discrete solver ticks."""
    return int(round(minutes / tick_minutes))


def ticks_to_minutes(ticks: int, tick_minutes: int = TICK_MINUTES) -> int:
    """Convert discrete solver ticks to integer minutes since midnight."""
    return int(ticks * tick_minutes)


def priority_weight(priority: str) -> int:
    """Return canonical scheduling weight for a repair-order priority tier."""
    return PRIORITY_WEIGHTS.get(priority, 1)


def orders_to_baseline_actions(state: dict) -> list[dict]:
    """Build baseline schedule action records directly from state repair orders."""
    actions: list[dict] = []
    for order in state.get("repair_orders", []):
        actions.append(
            {
                "operation_id": order["operation_id"],
                "repair_order_id": order["id"],
                "start_min": order["start_min"],
                "end_min": order["end_min"],
                "technician_id": order["technician_id"],
                "bay_id": order["bay_id"],
                "required_skills": order.get("required_skills", []),
                "required_certifications": order.get("required_certifications", []),
                "required_parts": order.get("required_parts", []),
                "dependencies": order.get("dependencies", []),
                "vehicle_movable": order.get("physical_state") != "IMMOBILISED",
                "physical_state": order.get("physical_state", "STABLE"),
                "movement_required": False,
            }
        )
    return actions


def evaluate_schedule(
    state: dict,
    actions: list[dict],
    supplier: dict | None = None,
) -> dict:
    """Compute operational and financial metrics for one schedule from a single comparator."""
    calendar = state["operating_calendar"]
    tick_minutes = int(calendar.get("tick_minutes", TICK_MINUTES))
    close_min = int(calendar["close_min"])
    overtime_approved = bool(calendar.get("overtime_approved", False))
    overtime_rate = float(calendar.get("overtime_usd_per_min", DEFAULT_OVERTIME_USD_PER_MIN))
    bays = {b["id"]: b for b in state.get("bays", [])}
    orders = {o["id"]: o for o in state.get("repair_orders", [])}
    action_by_ro = {a["repair_order_id"]: a for a in actions}

    gross_usd = 0.0
    lateness_usd = 0.0
    overtime_usd = 0.0
    heavy_bay_blocked_min = 0
    weighted_lateness_min = 0
    total_late_min = 0
    on_time_orders = 0
    productive_bay_min = 0
    per_order: list[dict] = []

    for order in state.get("repair_orders", []):
        oid = order["id"]
        action = action_by_ro.get(oid)
        start_min = int(action["start_min"] if action else order["start_min"])
        end_min = int(action["end_min"] if action else order["end_min"])
        bay_id = action["bay_id"] if action else order["bay_id"]
        promise_min = int(order["promise_min"])

        start_tick = minutes_to_ticks(start_min, tick_minutes)
        end_tick = minutes_to_ticks(end_min, tick_minutes)
        promise_tick = minutes_to_ticks(promise_min, tick_minutes)

        late_min = max(0, end_min - promise_min)
        late_ticks = max(0, end_tick - promise_tick)
        if late_min == 0:
            on_time_orders += 1
        weight = priority_weight(order.get("priority", "NORMAL"))
        weighted_lateness_min += weight * late_min
        total_late_min += late_min

        in_shift = end_min <= close_min
        completed_for_day = bool(action is not None or order.get("status") != "UNSCHEDULED") and (
            in_shift or overtime_approved
        )
        if completed_for_day:
            productive_bay_min += max(0, end_min - start_min)
        gross_order = float(order.get("gross_usd", 0.0))
        realized_gross = gross_order if completed_for_day else 0.0
        gross_usd += realized_gross

        lateness_rate = float(order.get("lateness_usd_per_min", DEFAULT_LATENESS_USD_PER_MIN))
        order_lateness_cost = round(late_min * lateness_rate, 2)
        lateness_usd += order_lateness_cost

        overtime_min = max(0, end_min - close_min) if overtime_approved else 0
        order_overtime_cost = round(overtime_min * overtime_rate, 2)
        overtime_usd += order_overtime_cost

        bay = bays.get(bay_id, {})
        occupied_since = order.get("bay_occupied_since_min")
        bay_blocked = 0
        if (
            order.get("physical_state") == "IMMOBILISED"
            and occupied_since is not None
            and "heavy" in bay.get("capabilities", [])
        ):
            bay_blocked = max(0, start_min - int(occupied_since))
            heavy_bay_blocked_min += bay_blocked

        per_order.append(
            {
                "repair_order_id": oid,
                "priority": order.get("priority", "NORMAL"),
                "start_min": start_min,
                "end_min": end_min,
                "start_tick": start_tick,
                "end_tick": end_tick,
                "promise_min": promise_min,
                "promise_tick": promise_tick,
                "late_min": late_min,
                "late_ticks": late_ticks,
                "in_shift": in_shift,
                "gross_realized_usd": round(realized_gross, 2),
                "lateness_usd": order_lateness_cost,
                "overtime_usd": order_overtime_cost,
                "heavy_bay_blocked_min": bay_blocked,
            }
        )

    freight_usd = round(float(supplier.get("freight", 0.0)) if supplier else 0.0, 2)
    gross_usd = round(gross_usd, 2)
    lateness_usd = round(lateness_usd, 2)
    overtime_usd = round(overtime_usd, 2)
    net_objective_usd = round(gross_usd - lateness_usd - freight_usd - overtime_usd, 2)

    critical_order = next(
        (o for o in state.get("repair_orders", []) if o.get("priority") == "CRITICAL"),
        next(iter(state.get("repair_orders", [])), None),
    )
    crit_entry = (
        next((x for x in per_order if x["repair_order_id"] == critical_order["id"]), None)
        if critical_order
        else None
    )
    crit_end = crit_entry["end_min"] if crit_entry else 0
    crit_tick = crit_entry["end_tick"] if crit_entry else 0
    crit_promise = crit_entry["promise_min"] if crit_entry else 0
    crit_promise_tick = crit_entry["promise_tick"] if crit_entry else 0

    total_orders = len(state.get("repair_orders", []))
    online_bays = [b for b in state.get("bays", []) if b.get("online", True)]
    shift_min = max(1, close_min - int(calendar["open_min"]))
    available_bay_min = max(1, len(online_bays) * shift_min)

    return {
        "tick_minutes": tick_minutes,
        "total_orders": total_orders,
        "on_time_orders": on_time_orders,
        "on_time_promise_pct": round((on_time_orders / total_orders) * 100.0, 1) if total_orders else 0.0,
        "productive_bay_min": productive_bay_min,
        "available_bay_min": available_bay_min,
        "bay_utilization_pct": round((productive_bay_min / available_bay_min) * 100.0, 1),
        "critical_ro_id": critical_order["id"] if critical_order else None,
        "critical_completion_min": crit_end,
        "critical_completion_tick": crit_tick,
        "critical_promise_min": crit_promise,
        "critical_promise_tick": crit_promise_tick,
        "critical_promise_met": crit_end <= crit_promise if crit_entry else False,
        "minutes_early_vs_promise": crit_promise - crit_end if crit_entry else 0,
        "heavy_bay_blocked_min": heavy_bay_blocked_min,
        "heavy_bay_blocked_ticks": minutes_to_ticks(heavy_bay_blocked_min, tick_minutes),
        "weighted_lateness_min": weighted_lateness_min,
        "total_late_min": total_late_min,
        "gross_usd": gross_usd,
        "lateness_usd": lateness_usd,
        "freight_usd": freight_usd,
        "overtime_usd": overtime_usd,
        "net_objective_usd": net_objective_usd,
        "per_order": per_order,
    }


def compute_schedule_churn(
    baseline_actions: list[dict],
    recovered_actions: list[dict],
    tick_minutes: int = TICK_MINUTES,
) -> dict:
    """Compute absolute schedule start-time churn between baseline and recovered actions."""
    base_map = {a["repair_order_id"]: a for a in baseline_actions}
    churn_min = 0
    moved_orders = 0
    for action in recovered_actions:
        oid = action["repair_order_id"]
        base = base_map.get(oid)
        if not base:
            continue
        delta = abs(int(action["start_min"]) - int(base["start_min"]))
        if delta > 0 or action["technician_id"] != base["technician_id"] or action["bay_id"] != base["bay_id"]:
            moved_orders += 1
        churn_min += delta
    return {
        "churn_min": churn_min,
        "churn_ticks": minutes_to_ticks(churn_min, tick_minutes),
        "moved_orders": moved_orders,
    }


def reconcile_decision_ledger(
    state: dict,
    baseline_actions: list[dict],
    recovered_actions: list[dict],
    selected_supplier: dict | None = None,
    *,
    baseline_state: dict | None = None,
) -> dict:
    """Reconcile baseline and recovered schedules under one comparator."""
    base_state = baseline_state or state
    tick_minutes = int(base_state.get("operating_calendar", {}).get("tick_minutes", TICK_MINUTES))
    baseline = evaluate_schedule(base_state, baseline_actions, supplier=None)
    recovered = evaluate_schedule(state, recovered_actions, supplier=selected_supplier)
    churn = compute_schedule_churn(baseline_actions, recovered_actions, tick_minutes=tick_minutes)

    delta = {
        "completion_earlier_min": baseline["critical_completion_min"] - recovered["critical_completion_min"],
        "completion_earlier_ticks": baseline["critical_completion_tick"] - recovered["critical_completion_tick"],
        "heavy_bay_blocked_avoided_min": baseline["heavy_bay_blocked_min"] - recovered["heavy_bay_blocked_min"],
        "heavy_bay_blocked_avoided_ticks": baseline["heavy_bay_blocked_ticks"] - recovered["heavy_bay_blocked_ticks"],
        "gross_delta_usd": round(recovered["gross_usd"] - baseline["gross_usd"], 2),
        "lateness_delta_usd": round(recovered["lateness_usd"] - baseline["lateness_usd"], 2),
        "freight_delta_usd": round(recovered["freight_usd"] - baseline["freight_usd"], 2),
        "overtime_delta_usd": round(recovered["overtime_usd"] - baseline["overtime_usd"], 2),
        "net_objective_delta_usd": round(recovered["net_objective_usd"] - baseline["net_objective_usd"], 2),
    }

    return {
        "currency": "USD",
        "evidence_label": state.get("evidence_label", "SYNTHETIC DATA — DEMONSTRATION ONLY"),
        "tick_minutes": tick_minutes,
        "baseline": baseline,
        "recovered": recovered,
        "delta": delta,
        "churn": churn,
        "objective_policy": {
            "priority_order": [
                "1. weighted_customer_lateness",
                "2. bay_blocked_immobilised_time",
                "3. incremental_sourcing_and_overtime_cost",
                "4. schedule_churn",
            ],
            "priority_weights": PRIORITY_WEIGHTS,
            "lateness_usd_per_min": DEFAULT_LATENESS_USD_PER_MIN,
            "overtime_usd_per_min": float(
                state.get("operating_calendar", {}).get("overtime_usd_per_min", DEFAULT_OVERTIME_USD_PER_MIN)
            ),
            "tick_minutes": tick_minutes,
        },
    }


def compute_india_rooftop_model(
    *,
    ro_per_year: int = 15000,
    stall_rate: float = 0.05,
    bay_hour_contribution_inr: float = 800.0,
    handling_cost_per_stall_inr: float = 1500.0,
    recovered_hours_per_stall: float = 2.3683333333333334,
    technician_absence_annual_inr: float = 95000.0,
    other_non_overlapping_levers_inr: float = 233000.0,
) -> dict:
    """Compute illustrative unvalidated India rooftop value model from explicit assumptions."""
    stall_events = int(round(ro_per_year * stall_rate))
    gross_bay_recovery = stall_events * recovered_hours_per_stall * bay_hour_contribution_inr
    stall_handling_cost = stall_events * handling_cost_per_stall_inr
    recovery_only_inr = int(round((gross_bay_recovery - stall_handling_cost) / 1000.0) * 1000)
    plus_tech_absence_inr = int(round(recovery_only_inr + technician_absence_annual_inr))
    all_levers_inr = int(round(plus_tech_absence_inr + other_non_overlapping_levers_inr))
    return {
        "currency": "INR",
        "financial_model_label": "Illustrative unvalidated planning assumptions; not realised ROI",
        "assumptions": {
            "ro_per_year": ro_per_year,
            "stall_rate": stall_rate,
            "stall_events_per_year": stall_events,
            "bay_hour_contribution_inr": bay_hour_contribution_inr,
            "handling_cost_per_stall_inr": handling_cost_per_stall_inr,
            "technicians": 10,
            "working_days_per_year": 300,
        },
        "annual_recovery_only_inr": recovery_only_inr,
        "annual_plus_technician_absence_inr": plus_tech_absence_inr,
        "annual_rooftop_value_inr": all_levers_inr,
    }
