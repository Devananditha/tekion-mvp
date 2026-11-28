from __future__ import annotations

from app.services.ledger import scenario_currency
from app.services.readiness import classify_order

S_MATH_ARCHETYPES: dict[str, str] = {
    "RO-101": "Urban Hatch (Synthetic)",
    "RO-102": "Midsize Sedan (Synthetic)",
    "RO-103": "Compact Crossover (Synthetic)",
    "RO-104": "Heavy AWD SUV (Synthetic)",
    "RO-105": "EV Sedan (Synthetic)",
    "RO-106": "HV Hybrid SUV (Synthetic)",
}


def _fmt_clock(minutes: int) -> str:
    h = int(minutes) // 60
    m = int(minutes) % 60
    return f"{h % 12 or 12}:{m:02d} {'PM' if h >= 12 else 'AM'}"


def _vehicle_archetype(order: dict) -> str:
    return str(order.get("nameplate") or S_MATH_ARCHETYPES.get(order["id"], "Synthetic Vehicle"))


def list_customer_vehicles(state: dict) -> dict:
    """Return read-only tokenised vehicle list for active scenario with zero real PII."""
    scenario_id = state.get("scenario_id", "S-MATH-01")
    currency = scenario_currency(state)
    hero_ro_id = "RO-BLR-014" if scenario_id == "BLR-HERO-01" else "RO-104"

    vehicles: list[dict] = []
    for o in state.get("repair_orders", []):
        r_info = classify_order(o, state)
        vehicles.append(
            {
                "vehicle_token": o["vehicle_token"],
                "ro_id": o["id"],
                "archetype": _vehicle_archetype(o),
                "priority": o.get("priority", "NORMAL"),
                "status": o.get("status", "SCHEDULED"),
                "readiness": r_info.get("readiness", "READY"),
                "is_hero": o["id"] == hero_ro_id,
            }
        )
    vehicles.sort(key=lambda v: (0 if v["is_hero"] else 1, v["ro_id"]))
    return {
        "scenario_id": scenario_id,
        "currency": currency,
        "state_version": int(state.get("state_version", 1)),
        "read_only": True,
        "commit_authority": False,
        "synthetic": True,
        "pii_present": False,
        "vehicles": vehicles,
    }


def _build_stage_timeline(order: dict, ro_ops: list[dict], committed_outbox_for_ro: bool) -> list[dict]:
    """Compute exact 6-stage timeline strictly from authoritative RO, operations, and outbox state."""
    status = order.get("status", "SCHEDULED")
    op_statuses = [op.get("status", "SCHEDULED") for op in ro_ops]

    if status == "COMPLETED" or (op_statuses and all(s == "COMPLETED" for s in op_statuses)):
        active_idx = 6  # all 6 stages DONE
    elif status == "WAITING_PARTS" or any(s == "WAITING_PARTS" for s in op_statuses):
        if committed_outbox_for_ro:
            active_idx = 3  # in_progress (recovery slot committed)
        else:
            active_idx = 2  # parts_awaited
    elif status == "IN_PROGRESS" or any(s == "IN_PROGRESS" for s in op_statuses):
        active_idx = 3  # in_progress
    elif committed_outbox_for_ro:
        active_idx = 3  # in_progress
    elif order.get("bay_occupied_since_min") is not None:
        active_idx = 1  # in_bay
    else:
        active_idx = 0  # checked_in

    stages_spec = [
        ("checked_in", "Checked-in", "Tokenised vehicle received at service bay intake"),
        ("in_bay", "In bay", f"Assigned to bay {order.get('bay_id', 'assigned')}"),
        ("parts_awaited", "Parts awaited", "Fitment & supplier availability check"),
        ("in_progress", "In progress", "Technician bay work & multi-op sequence"),
        ("quality_check", "Quality check", "Final bay diagnostics & safety verification"),
        ("ready", "Ready", "Cleared for 20-minute customer handover window"),
    ]
    timeline: list[dict] = []
    for idx, (stage_id, label, detail) in enumerate(stages_spec):
        if active_idx >= 6 or idx < active_idx:
            st = "DONE"
        elif idx == active_idx:
            st = "CURRENT"
        else:
            st = "PENDING"
        timeline.append({"stage_id": stage_id, "label": label, "state": st, "detail": detail})
    return timeline


def _compute_eta_window(
    forecast_min: int,
    supplier: dict | None,
    readiness_state: str,
) -> dict:
    if supplier:
        p10 = int(supplier.get("eta_p10", supplier.get("eta_p50", forecast_min)))
        p50 = int(supplier.get("eta_p50", forecast_min))
        p90 = int(supplier.get("eta_p90", p50))
        lead_down = max(5, p50 - p10)
        lead_up = max(10, p90 - p50)
        return {
            "p10": max(480, forecast_min - lead_down),
            "p50": forecast_min,
            "p90": forecast_min + lead_up,
            "source": supplier.get("eta_stats", {}).get("estimation_method", "P2_WELFORD_STREAMING"),
            "supplier_id": supplier.get("supplier_id"),
        }
    spread_up = 30 if readiness_state in {"BLOCKED", "AT_RISK"} else 15
    return {
        "p10": max(480, forecast_min - 10),
        "p50": forecast_min,
        "p90": forecast_min + spread_up,
        "source": "schedule_projection",
        "supplier_id": None,
    }


def build_customer_tracker(projection_inputs: dict, vehicle_token: str) -> dict:
    """Build 3-screen read-only Customer Promise Tracker projection from ledger & SQLite state."""
    state: dict = projection_inputs["state"]
    baseline: dict = projection_inputs["baseline"]
    proposals: list[dict] = projection_inputs["proposals"]
    outbox: list[dict] = projection_inputs["outbox"]

    order = next((o for o in state.get("repair_orders", []) if o.get("vehicle_token") == vehicle_token), None)
    if not order:
        raise KeyError(f"Unknown vehicle token: {vehicle_token}")

    ro_id = order["id"]
    orig_order = next((o for o in baseline.get("repair_orders", []) if o.get("id") == ro_id), order)
    ro_ops = [op for op in state.get("operations", []) if op.get("repair_order_id") == ro_id]
    readiness = classify_order(order, state)
    scenario_id = state.get("scenario_id", "S-MATH-01")
    currency = scenario_currency(state)
    state_version = int(state.get("state_version", 1))

    original_promise_min = int(orig_order["promise_min"])
    baseline_forecast_min = int(orig_order["end_min"])
    live_end_min = max((int(op["end_min"]) for op in ro_ops), default=int(order["end_min"]))

    # Locate committed outbox draft & latest uncommitted verified proposal.
    committed_draft = next(
        (
            ob
            for ob in outbox
            if ob.get("action_type") == "UPDATE_PROMISE_DRAFT"
            and ob.get("payload", {}).get("repair_order_id") == ro_id
        ),
        None,
    )
    committed_prop = next(
        (p for p in proposals if p.get("status") == "COMMITTED"),
        None,
    )
    pending_prop = next(
        (
            p
            for p in proposals
            if p.get("status") in {"PROPOSED", "VERIFIED", "APPROVED"}
            and (p.get("verification") or {}).get("verdict") == "PASS"
        ),
        None,
    )

    committed_prop_ro_end = (
        max(
            (
                int(a["end_min"])
                for a in committed_prop.get("actions", [])
                if a.get("repair_order_id") == ro_id
            ),
            default=None,
        )
        if committed_prop
        else None
    )
    committed_for_ro = bool(committed_draft) or (
        committed_prop_ro_end is not None
        and committed_prop_ro_end != baseline_forecast_min
        and order.get("status") != "COMPLETED"
    )

    pending_ro_actions = (
        [a for a in pending_prop.get("actions", []) if a.get("repair_order_id") == ro_id]
        if pending_prop
        else []
    )
    pending_draft_end = (
        max(int(a["end_min"]) for a in pending_ro_actions)
        if pending_ro_actions
        else None
    )

    # Determine Promise Card status cleanly.
    if committed_for_ro:
        current_forecast_min = (
            int(committed_draft["payload"]["revised_forecast_min"])
            if committed_draft and committed_draft.get("payload", {}).get("revised_forecast_min") is not None
            else live_end_min
        )
        supplier = (committed_prop or {}).get("recovery", {}).get("selected_supplier") if committed_prop else None
        revised_promise_status = "APPROVED_SIMULATED"
        status_label = "Approved (simulated — no live message sent)"
        movement_reason = (
            f"Manager approved verified recovery plan at state v{state_version}: forecast updated to "
            f"{_fmt_clock(current_forecast_min)} (original customer promise {_fmt_clock(original_promise_min)} "
            f"{'protected' if current_forecast_min <= original_promise_min else 'revised'}). "
            "Simulated promise notification logged locally; no live message sent."
        )
    elif pending_prop is not None and pending_draft_end is not None and (
        pending_draft_end != baseline_forecast_min or readiness["readiness"] in {"BLOCKED", "AT_RISK"}
    ):
        current_forecast_min = pending_draft_end
        supplier = (pending_prop.get("recovery") or {}).get("selected_supplier")
        revised_promise_status = "PENDING_ADVISOR_APPROVAL"
        status_label = "Pending advisor approval"
        movement_reason = (
            f"A verified recovery plan targets {_fmt_clock(current_forecast_min)} instead of the "
            f"unmitigated {_fmt_clock(baseline_forecast_min)} delay forecast. Draft update awaits manager approval."
        )
    elif readiness["readiness"] in {"BLOCKED", "AT_RISK"} or live_end_min > original_promise_min:
        current_forecast_min = live_end_min
        supplier = None
        revised_promise_status = "DELAY_ALERT"
        status_label = "Delay detected — recovery options available"
        reasons = readiness.get("reasons") or ["Workshop disruption affects scheduled completion"]
        movement_reason = f"{reasons[0]}. Forecast currently {_fmt_clock(current_forecast_min)} vs {_fmt_clock(original_promise_min)} promise."
    else:
        current_forecast_min = live_end_min
        supplier = None
        revised_promise_status = "ON_ORIGINAL_PROMISE"
        status_label = "On original promise"
        movement_reason = f"Workshop operations remain on track for {_fmt_clock(original_promise_min)} original promise."

    timeline = _build_stage_timeline(order, ro_ops, committed_for_ro)
    eta_window = _compute_eta_window(current_forecast_min, supplier, readiness["readiness"])
    if committed_for_ro:
        handover_readiness = (
            "ON SCHEDULE (EXPEDITED)"
            if current_forecast_min <= original_promise_min
            else "REVISED SCHEDULE COMMITTED"
        )
    elif revised_promise_status == "PENDING_ADVISOR_APPROVAL":
        handover_readiness = "PENDING ADVISOR APPROVAL"
    else:
        handover_readiness = readiness["readiness"]

    return {
        "scenario_id": scenario_id,
        "currency": currency,
        "state_version": state_version,
        "read_only": True,
        "commit_authority": False,
        "synthetic": True,
        "pii_present": False,
        "vehicle_token": vehicle_token,
        "ro_id": ro_id,
        "archetype": _vehicle_archetype(order),
        "concern": order.get("concern"),
        "stage_timeline": timeline,
        "promise_card": {
            "original_promise_min": original_promise_min,
            "unmitigated_forecast_min": baseline_forecast_min,
            "current_forecast_min": current_forecast_min,
            "eta_window": eta_window,
            "revised_promise_status": revised_promise_status,
            "status_label": status_label,
            "movement_reason": movement_reason,
            "simulated_only": True,
        },
        "handover": {
            "pickup_window_start_min": current_forecast_min,
            "pickup_window_end_min": current_forecast_min + 20,
            "bay_id": order.get("bay_id"),
            "readiness_summary": handover_readiness,
            "handover_target": {
                "target_handover_min": 20,
                "csi_inflection_note": "20-minute handover satisfaction inflection; -21 CSI points beyond 30 minutes",
                "source_id": "jdp_india_csi_2023",
                "source_title": "J.D. Power 2023 India Customer Service Index (CSI) Study",
                "classification": "design_target_not_measured_result",
            },
        },
    }
