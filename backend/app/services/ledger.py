from __future__ import annotations

TICK_MINUTES = 5
PRIORITY_WEIGHTS: dict[str, int] = {
    "CRITICAL": 10,
    "HIGH": 3,
    "NORMAL": 1,
}
DEFAULT_LATENESS_USD_PER_MIN = 1.50
DEFAULT_OVERTIME_USD_PER_MIN = 2.00
DEFAULT_LATENESS_INR_PER_MIN = 12.00
DEFAULT_OVERTIME_INR_PER_MIN = 18.00


def minutes_to_ticks(minutes: int, tick_minutes: int = TICK_MINUTES) -> int:
    """Convert integer minutes since midnight to discrete solver ticks."""
    return int(round(minutes / tick_minutes))


def ticks_to_minutes(ticks: int, tick_minutes: int = TICK_MINUTES) -> int:
    """Convert discrete solver ticks to integer minutes since midnight."""
    return int(ticks * tick_minutes)


def priority_weight(priority: str) -> int:
    """Return canonical scheduling weight for a repair-order priority tier."""
    return PRIORITY_WEIGHTS.get(priority, 1)


def scenario_currency(state: dict) -> str:
    """Return explicit single currency for the scenario ('INR' or 'USD')."""
    meta_cur = state.get("metadata", {}).get("currency")
    if meta_cur in {"INR", "USD"}:
        return meta_cur
    top_cur = state.get("currency")
    if top_cur in {"INR", "USD"}:
        return top_cur
    if any("gross_inr" in o for o in state.get("repair_orders", [])):
        return "INR"
    return "USD"


def scenario_now_min(state: dict) -> int:
    """Return authoritative planning clock minute for causal lookahead gating."""
    explicit = state.get("now_min")
    if explicit is not None:
        return int(explicit)
    meta_now = state.get("metadata", {}).get("now_min")
    if meta_now is not None:
        return int(meta_now)
    return 675 if scenario_currency(state) == "INR" else 795


def is_disruption_active_at_now(item: dict, now_min: int) -> bool:
    """Return True if disruption was observed by now_min (omitted observed_at_min counts as active)."""
    obs = item.get("observed_at_min")
    if obs is None:
        return True
    return int(obs) <= int(now_min)


def active_disruptions(state: dict) -> list[dict]:
    """Return only disruptions observed at or before scenario_now_min(state)."""
    now_min = scenario_now_min(state)
    return [item for item in state.get("disruptions", []) if is_disruption_active_at_now(item, now_min)]


def future_parts_delay_overrides(state: dict) -> dict[str, int]:
    """Return pre-observation ready times for parts affected solely by future PARTS_DELAY events."""
    now_min = scenario_now_min(state)
    all_disruptions = state.get("disruptions", [])
    active_part_ids = {
        str(item.get("part_id") or (item.get("target") if str(item.get("target", "")).startswith("PART-") else None))
        for item in all_disruptions
        if (item.get("type") or item.get("event_type")) == "PARTS_DELAY"
        and is_disruption_active_at_now(item, now_min)
    }
    active_part_ids.discard(None)
    open_min = int(state.get("operating_calendar", {}).get("open_min", 480))
    overrides: dict[str, int] = {}
    for item in all_disruptions:
        dtype = item.get("type") or item.get("event_type")
        if dtype != "PARTS_DELAY":
            continue
        pid = item.get("part_id") or (item.get("target") if str(item.get("target", "")).startswith("PART-") else None)
        if not pid:
            continue
        pid = str(pid)
        if is_disruption_active_at_now(item, now_min):
            continue
        if pid in active_part_ids:
            continue
        orig_eta = item.get("original_eta_min")
        overrides[pid] = int(orig_eta) if orig_eta is not None else open_min
    return overrides


def resource_disruption_windows(
    state: dict,
) -> tuple[dict[str, list[tuple[int, int]]], dict[str, list[tuple[int, int]]]]:
    """Extract active technician absence and bay outage [from_min, to_min) intervals from disruptions."""
    tech_outages: dict[str, list[tuple[int, int]]] = {}
    bay_outages: dict[str, list[tuple[int, int]]] = {}
    for item in active_disruptions(state):
        if not isinstance(item, dict):
            continue
        dtype = (item.get("type") or item.get("event_type") or "").strip().upper()
        if dtype == "TECH_ABSENCE":
            target = item.get("target") or item.get("technician_id") or item.get("resource_id")
            s_val = item.get("absent_from_min") if item.get("absent_from_min") is not None else item.get("start_min")
            if s_val is None:
                s_val = item.get("from_min")
            e_val = item.get("absent_to_min") if item.get("absent_to_min") is not None else item.get("end_min")
            if e_val is None:
                e_val = item.get("to_min")
            if target and s_val is not None and e_val is not None:
                tech_outages.setdefault(str(target), []).append((int(s_val), int(e_val)))
        elif dtype == "BAY_OUTAGE":
            target = item.get("target") or item.get("bay_id") or item.get("resource_id")
            s_val = item.get("offline_from_min") if item.get("offline_from_min") is not None else item.get("start_min")
            if s_val is None:
                s_val = item.get("from_min")
            e_val = item.get("offline_to_min") if item.get("offline_to_min") is not None else item.get("end_min")
            if e_val is None:
                e_val = item.get("to_min")
            if target and s_val is not None and e_val is not None:
                bay_outages.setdefault(str(target), []).append((int(s_val), int(e_val)))
    for t in tech_outages:
        tech_outages[t].sort()
    for b in bay_outages:
        bay_outages[b].sort()
    return tech_outages, bay_outages


def iter_schedulable_units(state: dict) -> list[dict]:
    """Return unified operation-level scheduling units joined with parent RO safety metadata."""
    calendar_open = int(state["operating_calendar"]["open_min"])
    orders_by_id = {o["id"]: o for o in state.get("repair_orders", [])}
    raw_ops = state.get("operations") or []
    if raw_ops:
        units: list[dict] = []
        for op in raw_ops:
            order = orders_by_id.get(op["repair_order_id"], {})
            phys_state = order.get("physical_state", "STABLE")
            units.append(
                {
                    "operation_id": op["operation_id"],
                    "repair_order_id": op["repair_order_id"],
                    "sequence": int(op.get("sequence", 1)),
                    "priority": order.get("priority", "NORMAL"),
                    "promise_min": int(order.get("promise_min", 1080)),
                    "scheduled_day": order.get("scheduled_day"),
                    "duration_min": int(op["duration_min"]),
                    "earliest_start_min": int(op.get("earliest_start_min", calendar_open)),
                    "start_min": int(op["start_min"]),
                    "end_min": int(op["end_min"]),
                    "technician_id": op["technician_id"],
                    "bay_id": op["bay_id"],
                    "order_bay_id": order.get("bay_id", op["bay_id"]),
                    "required_skills": list(op.get("required_skills", [])),
                    "required_certifications": list(op.get("required_certifications", [])),
                    "required_equipment": list(op.get("required_equipment", [])),
                    "required_lift_capacity_kg": int(
                        op.get("required_lift_capacity_kg", order.get("required_lift_capacity_kg", 0))
                    ),
                    "required_parts": list(op.get("required_parts", [])),
                    "required_part_quantities": dict(order.get("required_part_quantities", {})),
                    "dependencies": list(op.get("dependencies", [])),
                    "status": op.get("status", order.get("status", "SCHEDULED")),
                    "physical_state": phys_state,
                    "vehicle_movable": phys_state != "IMMOBILISED",
                    "bay_occupied_since_min": order.get("bay_occupied_since_min"),
                    "movement_required": False,
                }
            )
        return units

    units = []
    for order in state.get("repair_orders", []):
        phys_state = order.get("physical_state", "STABLE")
        units.append(
            {
                "operation_id": order["operation_id"],
                "repair_order_id": order["id"],
                "sequence": 1,
                "priority": order.get("priority", "NORMAL"),
                "promise_min": int(order.get("promise_min", 1080)),
                "scheduled_day": order.get("scheduled_day"),
                "duration_min": int(order["duration_min"]),
                "earliest_start_min": int(order.get("earliest_start_min", calendar_open)),
                "start_min": int(order["start_min"]),
                "end_min": int(order["end_min"]),
                "technician_id": order["technician_id"],
                "bay_id": order["bay_id"],
                "order_bay_id": order["bay_id"],
                "required_skills": list(order.get("required_skills", [])),
                "required_certifications": list(order.get("required_certifications", [])),
                "required_equipment": list(order.get("required_equipment", [])),
                "required_lift_capacity_kg": int(order.get("required_lift_capacity_kg", 0)),
                "required_parts": list(order.get("required_parts", [])),
                "required_part_quantities": dict(order.get("required_part_quantities", {})),
                "dependencies": list(order.get("dependencies", [])),
                "status": order.get("status", "SCHEDULED"),
                "physical_state": phys_state,
                "vehicle_movable": phys_state != "IMMOBILISED",
                "bay_occupied_since_min": order.get("bay_occupied_since_min"),
                "movement_required": False,
            }
        )
    return units


def orders_to_baseline_actions(state: dict) -> list[dict]:
    """Build baseline schedule action records across single-op or multi-op scenarios."""
    return [
        {
            "operation_id": u["operation_id"],
            "repair_order_id": u["repair_order_id"],
            "start_min": u["start_min"],
            "end_min": u["end_min"],
            "technician_id": u["technician_id"],
            "bay_id": u["bay_id"],
            "required_skills": u["required_skills"],
            "required_certifications": u["required_certifications"],
            "required_parts": u["required_parts"],
            "dependencies": u["dependencies"],
            "vehicle_movable": u["vehicle_movable"],
            "physical_state": u["physical_state"],
            "movement_required": False,
        }
        for u in iter_schedulable_units(state)
    ]


def _offer_freight_cost(supplier: dict | None, currency: str) -> float:
    if not supplier:
        return 0.0
    if currency == "INR":
        return float(supplier.get("freight_inr", supplier.get("freight", 0.0)))
    return float(supplier.get("freight", 0.0))


def evaluate_schedule(
    state: dict,
    actions: list[dict],
    supplier: dict | None = None,
) -> dict:
    """Compute operational and single-currency financial metrics for one schedule."""
    currency = scenario_currency(state)
    calendar = state["operating_calendar"]
    tick_minutes = int(calendar.get("tick_minutes", TICK_MINUTES))
    close_min = int(calendar["close_min"])
    overtime_approved = bool(calendar.get("overtime_approved", False))
    default_overtime = DEFAULT_OVERTIME_INR_PER_MIN if currency == "INR" else DEFAULT_OVERTIME_USD_PER_MIN
    default_lateness = DEFAULT_LATENESS_INR_PER_MIN if currency == "INR" else DEFAULT_LATENESS_USD_PER_MIN
    overtime_rate = float(
        calendar.get("overtime_inr_per_min" if currency == "INR" else "overtime_usd_per_min", default_overtime)
    )
    bays = {b["id"]: b for b in state.get("bays", [])}

    actions_by_ro: dict[str, list[dict]] = {}
    for a in actions:
        actions_by_ro.setdefault(a["repair_order_id"], []).append(a)

    gross_amount = 0.0
    lateness_cost = 0.0
    overtime_cost = 0.0
    heavy_bay_blocked_min = 0
    weighted_lateness_min = 0
    total_late_min = 0
    on_time_orders = 0
    productive_bay_min = 0
    per_order: list[dict] = []

    for order in state.get("repair_orders", []):
        oid = order["id"]
        ro_ops = actions_by_ro.get(oid, [])
        if ro_ops:
            start_min = min(int(x["start_min"]) for x in ro_ops)
            end_min = max(int(x["end_min"]) for x in ro_ops)
            active_dur = sum(max(0, int(x["end_min"]) - int(x["start_min"])) for x in ro_ops)
            bay_id = order["bay_id"] if any(x["bay_id"] == order["bay_id"] for x in ro_ops) else ro_ops[-1]["bay_id"]
        else:
            start_min = int(order["start_min"])
            end_min = int(order["end_min"])
            active_dur = max(0, end_min - start_min)
            bay_id = order["bay_id"]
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
        completed_for_day = bool(ro_ops or order.get("status") != "UNSCHEDULED") and (
            in_shift or overtime_approved
        )
        if completed_for_day:
            productive_bay_min += active_dur
        gross_order = float(order.get("gross_inr" if currency == "INR" else "gross_usd", 0.0))
        realized_gross = gross_order if completed_for_day else 0.0
        gross_amount += realized_gross

        lateness_rate = float(
            order.get("lateness_inr_per_min" if currency == "INR" else "lateness_usd_per_min", default_lateness)
        )
        order_lateness_cost = round(late_min * lateness_rate, 2)
        lateness_cost += order_lateness_cost

        overtime_min = max(0, end_min - close_min) if overtime_approved else 0
        order_overtime_cost = round(overtime_min * overtime_rate, 2)
        overtime_cost += order_overtime_cost

        bay = bays.get(bay_id, {})
        occupied_since = order.get("bay_occupied_since_min")
        bay_blocked = 0
        if (
            order.get("physical_state") == "IMMOBILISED"
            and occupied_since is not None
            and "heavy" in bay.get("capabilities", [])
        ):
            bay_blocked = max(0, (end_min - int(occupied_since)) - active_dur)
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
                "gross_realized": round(realized_gross, 2),
                "lateness_cost": order_lateness_cost,
                "overtime_cost": order_overtime_cost,
                "heavy_bay_blocked_min": bay_blocked,
            }
        )

    freight_cost = round(_offer_freight_cost(supplier, currency), 2)
    gross_amount = round(gross_amount, 2)
    lateness_cost = round(lateness_cost, 2)
    overtime_cost = round(overtime_cost, 2)
    net_objective = round(gross_amount - lateness_cost - freight_cost - overtime_cost, 2)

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

    result = {
        "currency": currency,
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
        "gross": gross_amount,
        "lateness_cost": lateness_cost,
        "freight_cost": freight_cost,
        "overtime_cost": overtime_cost,
        "net_objective": net_objective,
        "per_order": per_order,
    }
    if currency == "USD":
        result.update(
            {
                "gross_usd": gross_amount,
                "lateness_usd": lateness_cost,
                "freight_usd": freight_cost,
                "overtime_usd": overtime_cost,
                "net_objective_usd": net_objective,
            }
        )
    else:
        result.update(
            {
                "gross_inr": gross_amount,
                "lateness_inr": lateness_cost,
                "freight_inr": freight_cost,
                "overtime_inr": overtime_cost,
                "net_objective_inr": net_objective,
            }
        )
    return result


def compute_schedule_churn(
    baseline_actions: list[dict],
    recovered_actions: list[dict],
    tick_minutes: int = TICK_MINUTES,
) -> dict:
    """Compute absolute schedule start-time churn across single-op or multi-op actions."""
    base_map = {a["operation_id"]: a for a in baseline_actions}
    churn_min = 0
    moved_ops = 0
    moved_ro_ids: set[str] = set()
    for action in recovered_actions:
        op_id = action["operation_id"]
        base = base_map.get(op_id)
        if not base:
            continue
        delta = abs(int(action["start_min"]) - int(base["start_min"]))
        if delta > 0 or action["technician_id"] != base["technician_id"] or action["bay_id"] != base["bay_id"]:
            moved_ops += 1
            moved_ro_ids.add(action["repair_order_id"])
        churn_min += delta
    return {
        "churn_min": churn_min,
        "churn_ticks": minutes_to_ticks(churn_min, tick_minutes),
        "moved_operations": moved_ops,
        "moved_orders": len(moved_ro_ids),
    }


def objective_components_summary(ledger: dict) -> list[dict]:
    """Return explicit 4-tier lexicographic objective components with exact units."""
    rec = ledger["recovered"]
    churn = ledger["churn"]
    cur = ledger["currency"]
    return [
        {
            "tier": 1,
            "name": "weighted_customer_lateness",
            "value": rec["weighted_lateness_min"],
            "unit": "weighted_minutes",
            "unweighted_late_min": rec["total_late_min"],
        },
        {
            "tier": 2,
            "name": "bay_blocked_immobilised_time",
            "value": rec["heavy_bay_blocked_min"],
            "unit": "minutes",
        },
        {
            "tier": 3,
            "name": "incremental_sourcing_and_overtime_cost",
            "value": round(rec["freight_cost"] + rec["overtime_cost"], 2),
            "freight_cost": rec["freight_cost"],
            "overtime_cost": rec["overtime_cost"],
            "unit": cur,
        },
        {
            "tier": 4,
            "name": "schedule_churn",
            "value": churn["churn_min"],
            "moved_operations": churn["moved_operations"],
            "unit": "minutes",
        },
    ]


def reconcile_decision_ledger(
    state: dict,
    baseline_actions: list[dict],
    recovered_actions: list[dict],
    selected_supplier: dict | None = None,
    *,
    baseline_state: dict | None = None,
) -> dict:
    """Reconcile baseline and recovered schedules under one single-currency comparator."""
    base_state = baseline_state or state
    currency = scenario_currency(base_state)
    tick_minutes = int(base_state.get("operating_calendar", {}).get("tick_minutes", TICK_MINUTES))
    baseline = evaluate_schedule(base_state, baseline_actions, supplier=None)
    recovered = evaluate_schedule(state, recovered_actions, supplier=selected_supplier)
    churn = compute_schedule_churn(baseline_actions, recovered_actions, tick_minutes=tick_minutes)

    delta: dict[str, float | int] = {
        "completion_earlier_min": baseline["critical_completion_min"] - recovered["critical_completion_min"],
        "completion_earlier_ticks": baseline["critical_completion_tick"] - recovered["critical_completion_tick"],
        "heavy_bay_blocked_avoided_min": baseline["heavy_bay_blocked_min"] - recovered["heavy_bay_blocked_min"],
        "heavy_bay_blocked_avoided_ticks": baseline["heavy_bay_blocked_ticks"] - recovered["heavy_bay_blocked_ticks"],
        "gross_delta": round(recovered["gross"] - baseline["gross"], 2),
        "lateness_delta": round(recovered["lateness_cost"] - baseline["lateness_cost"], 2),
        "freight_delta": round(recovered["freight_cost"] - baseline["freight_cost"], 2),
        "overtime_delta": round(recovered["overtime_cost"] - baseline["overtime_cost"], 2),
        "net_objective_delta": round(recovered["net_objective"] - baseline["net_objective"], 2),
    }
    if currency == "USD":
        delta.update(
            {
                "gross_delta_usd": delta["gross_delta"],
                "lateness_delta_usd": delta["lateness_delta"],
                "freight_delta_usd": delta["freight_delta"],
                "overtime_delta_usd": delta["overtime_delta"],
                "net_objective_delta_usd": delta["net_objective_delta"],
            }
        )
    else:
        delta.update(
            {
                "gross_delta_inr": delta["gross_delta"],
                "lateness_delta_inr": delta["lateness_delta"],
                "freight_delta_inr": delta["freight_delta"],
                "overtime_delta_inr": delta["overtime_delta"],
                "net_objective_delta_inr": delta["net_objective_delta"],
            }
        )

    evidence = base_state.get("metadata", {}).get("evidence_label") or base_state.get(
        "evidence_label", "SYNTHETIC DATA — DEMONSTRATION ONLY"
    )
    lateness_key = "lateness_inr_per_min" if currency == "INR" else "lateness_usd_per_min"
    overtime_key = "overtime_inr_per_min" if currency == "INR" else "overtime_usd_per_min"
    default_late = DEFAULT_LATENESS_INR_PER_MIN if currency == "INR" else DEFAULT_LATENESS_USD_PER_MIN
    default_ot = DEFAULT_OVERTIME_INR_PER_MIN if currency == "INR" else DEFAULT_OVERTIME_USD_PER_MIN

    ledger = {
        "currency": currency,
        "evidence_label": evidence,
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
            lateness_key: default_late,
            overtime_key: float(base_state.get("operating_calendar", {}).get(overtime_key, default_ot)),
            "tick_minutes": tick_minutes,
            "currency": currency,
        },
    }
    ledger["objective_components"] = objective_components_summary(ledger)
    return ledger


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
