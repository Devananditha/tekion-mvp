from __future__ import annotations

from app.domain.models import Readiness
from app.services.ledger import resource_disruption_windows
from app.services.recovery import eligible_supplier_offers


def _bay_supports_skills(bay: dict, needed_skills: set[str]) -> bool:
    caps = set(bay.get("capabilities", []))
    if needed_skills.issubset(caps):
        return True
    return needed_skills == {"general"} and "standard" in caps


def classify_order(order: dict, state: dict) -> dict:
    """Classify readiness with strict precedence: UNKNOWN > BLOCKED > AT_RISK > READY."""
    # Phase 1: UNKNOWN gates (must precede all BLOCKED/AT_RISK/READY checks — fail closed).
    if not order.get("vehicle_token") or order.get("physical_state") in {None, "", "UNKNOWN"}:
        return {
            "repair_order_id": order["id"],
            "readiness": Readiness.UNKNOWN.value,
            "reasons": ["Physical vehicle state is unknown"],
            "slack_min": None,
            "freshness": "UNKNOWN",
            "confidence": "ABSTAIN",
        }
    if order.get("telemetry_stale") is True or order.get("telemetry_fresh") is False:
        return {
            "repair_order_id": order["id"],
            "readiness": Readiness.UNKNOWN.value,
            "reasons": ["Order telemetry is stale or missing"],
            "slack_min": None,
            "freshness": "STALE",
            "confidence": "ABSTAIN",
        }
    if order.get("required_skills") is None or order.get("duration_min") is None or order.get("promise_min") is None:
        return {
            "repair_order_id": order["id"],
            "readiness": Readiness.UNKNOWN.value,
            "reasons": ["Required operation specifications are incomplete"],
            "slack_min": None,
            "freshness": "UNKNOWN",
            "confidence": "ABSTAIN",
        }

    parts_map = state.get("parts", {})
    req_quantities = order.get("required_part_quantities", {})
    unknown_part_reasons: list[str] = []
    blocked_reasons: list[str] = []

    ro_ops = [
        op for op in state.get("operations", []) if op.get("repair_order_id") == order.get("id")
    ]
    checked_parts: list[str] = list(order.get("required_parts", []))
    for op in ro_ops:
        if op.get("status") != "COMPLETED":
            for part_id in op.get("required_parts", []):
                if part_id not in checked_parts:
                    checked_parts.append(part_id)

    for part_id in checked_parts:
        part = parts_map.get(part_id)
        if (
            not part
            or part.get("fitment") in {None, "", "UNKNOWN", "UNVERIFIED"}
            or part.get("fitment_verified") is False
            or part.get("status") in {None, "", "UNKNOWN"}
            or part.get("telemetry_stale") is True
            or part.get("telemetry_fresh") is False
        ):
            unknown_part_reasons.append(f"Fitment or source state for {part_id} is unknown or unverified")
            continue
        needed_qty = int(req_quantities.get(part_id, 1))
        if part.get("status") not in {"READY", "IN_STOCK"} or int(part.get("quantity", 0)) < needed_qty:
            blocked_reasons.append(f"Required part {part_id} is not ready")

    orders_by_op = {o.get("operation_id"): o for o in state.get("repair_orders", []) if o.get("operation_id")}
    for op in state.get("operations", []):
        if op.get("operation_id"):
            orders_by_op.setdefault(op["operation_id"], op)
    for dep in order.get("dependencies", []):
        if dep not in orders_by_op:
            return {
                "repair_order_id": order["id"],
                "readiness": Readiness.UNKNOWN.value,
                "reasons": [f"Upstream dependency {dep} is unknown"],
                "slack_min": None,
                "freshness": "UNKNOWN",
                "confidence": "ABSTAIN",
            }
        if int(orders_by_op[dep].get("end_min", 0)) > int(order.get("start_min", 0)):
            blocked_reasons.append(f"Dependency {dep} finishes after scheduled start")

    if unknown_part_reasons:
        return {
            "repair_order_id": order["id"],
            "readiness": Readiness.UNKNOWN.value,
            "reasons": unknown_part_reasons,
            "slack_min": None,
            "freshness": "UNKNOWN",
            "confidence": "ABSTAIN",
        }

    # Phase 2: BLOCKED gates (parts, technician skills/certs, bay online/capability/lift/equipment).
    techs = {t["id"]: t for t in state.get("technicians", [])}
    tech = techs.get(order.get("technician_id"))
    if not tech:
        blocked_reasons.append("Assigned technician is unavailable or unknown")
    else:
        if not set(order.get("required_skills", [])).issubset(set(tech.get("skills", []))):
            blocked_reasons.append("Required technician skill is unavailable")
        if not set(order.get("required_certifications", [])).issubset(set(tech.get("certifications", []))):
            blocked_reasons.append("Required technician certification is unavailable")

    bays = {b["id"]: b for b in state.get("bays", [])}
    bay = bays.get(order.get("bay_id"))
    if not bay or not bay.get("online"):
        blocked_reasons.append("Assigned bay is offline or unknown")
    else:
        needed_skills = set(order.get("required_skills", []))
        if not _bay_supports_skills(bay, needed_skills):
            blocked_reasons.append("Assigned bay lacks required capability")
        if int(bay.get("lift_capacity_kg", 0)) < int(order.get("required_lift_capacity_kg", 0)):
            blocked_reasons.append("Assigned bay lift capacity is insufficient")
        if not set(order.get("required_equipment", [])).issubset(set(bay.get("equipment", []))):
            blocked_reasons.append("Assigned bay lacks required equipment")

    slack_min = int(order["promise_min"]) - int(order["end_min"])

    tech_absences, bay_outages = resource_disruption_windows(state)
    ops_to_check = (
        [op for op in ro_ops if op.get("status") != "COMPLETED"]
        if ro_ops
        else ([order] if order.get("status") != "COMPLETED" else [])
    )
    for unit in ops_to_check:
        u_start = int(unit.get("start_min", 0))
        u_end = int(unit.get("end_min", 0))
        tid = unit.get("technician_id")
        bid = unit.get("bay_id")
        if tid and any(u_start < w_end and w_start < u_end for w_start, w_end in tech_absences.get(tid, [])):
            msg = f"Assigned technician {tid} unavailable during scheduled window"
            if msg not in blocked_reasons:
                blocked_reasons.append(msg)
        if bid and any(u_start < w_end and w_start < u_end for w_start, w_end in bay_outages.get(bid, [])):
            msg = f"Assigned bay {bid} out of service during scheduled window"
            if msg not in blocked_reasons:
                blocked_reasons.append(msg)

    if blocked_reasons:
        return {
            "repair_order_id": order["id"],
            "readiness": Readiness.BLOCKED.value,
            "reasons": blocked_reasons,
            "slack_min": slack_min,
            "freshness": "FRESH",
            "confidence": "RULE_VERIFIED",
        }

    # Phase 3: AT_RISK gates (low/negative slack, ETA P90 overlap, policy delay threshold).
    risk_reasons: list[str] = []
    if slack_min < 0:
        risk_reasons.append(f"Customer promise missed by {-slack_min} min (negative slack)")
    elif slack_min < 60:
        risk_reasons.append("Promise slack is below the 60-minute policy threshold")

    duration_min = int(order["duration_min"])
    for part_id in order.get("required_parts", []):
        accepted, _ = eligible_supplier_offers(state, part_id)
        if accepted:
            p90_eta = int(accepted[0].get("eta_p90", accepted[0].get("eta_p50", 0)))
            if p90_eta + duration_min > int(order["promise_min"]):
                risk_reasons.append(f"P90 supplier ETA uncertainty for {part_id} overlaps customer promise")

    if float(order.get("delay_probability", 0.0)) > 0.25:
        risk_reasons.append("Predicted delay probability exceeds policy threshold")

    if order.get("priority") == "CRITICAL" and not risk_reasons and slack_min < 120:
        risk_reasons.append("Critical order has limited schedule margin")

    if risk_reasons:
        return {
            "repair_order_id": order["id"],
            "readiness": Readiness.AT_RISK.value,
            "reasons": risk_reasons,
            "slack_min": slack_min,
            "freshness": "FRESH",
            "confidence": "RULE_VERIFIED",
        }

    # Phase 4: READY.
    return {
        "repair_order_id": order["id"],
        "readiness": Readiness.READY.value,
        "reasons": ["Hard eligibility gates satisfied"],
        "slack_min": slack_min,
        "freshness": "FRESH",
        "confidence": "RULE_VERIFIED",
    }


def evaluate_all(state: dict) -> list[dict]:
    return [classify_order(o, state) for o in state.get("repair_orders", [])]
