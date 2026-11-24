from __future__ import annotations

from collections import defaultdict

from app.domain.models import CONSTRAINT_NAMES, ConstraintResult, VerificationResult
from app.domain.scenario import snapshot_hash


def _overlaps(items: list[dict]) -> list[str]:
    """Sweep-line interval overlap detector in O(N log N) time per resource."""
    violations: list[str] = []
    grouped: dict[str, list[dict]] = defaultdict(list)
    for item in items:
        grouped[item["resource_id"]].append(item)

    for resource, rows in grouped.items():
        # Event-based sweep-line: END (0) precedes START (1) at identical timestamps
        # so back-to-back intervals [480, 540) and [540, 600) do not conflict.
        events: list[tuple[int, int, str]] = []
        for row in rows:
            events.append((int(row["start_min"]), 1, row["operation_id"]))
            events.append((int(row["end_min"]), 0, row["operation_id"]))
        events.sort()

        active_ops: set[str] = set()
        for _, kind, op_id in events:
            if kind == 0:
                active_ops.discard(op_id)
            else:
                for prior_op in sorted(active_ops):
                    violations.append(f"{resource}: {prior_op} overlaps {op_id}")
                active_ops.add(op_id)
    return violations


def verify_actions(
    proposal_id: str,
    actions: list[dict],
    state: dict,
    supplier_id: str | None = None,
) -> VerificationResult:
    """Independently verify C1-C7 hard constraints by rebuilding context from snapshot state."""
    techs = {x["id"]: x for x in state["technicians"]}
    bays = {x["id"]: x for x in state["bays"]}
    orders = {x["id"]: x for x in state["repair_orders"]}
    offers = {x["supplier_id"]: x for x in state["supplier_offers"]}
    errors: dict[str, list[str]] = {f"C{i}": [] for i in range(1, 8)}

    if not actions:
        errors["C3"].append("Proposal contains no scheduled operations")

    seen_ros: set[str] = set()
    seen_ops: set[str] = set()
    by_op: dict[str, dict] = {}
    for a in actions:
        op_id = a["operation_id"]
        ro_id = a["repair_order_id"]
        if op_id in seen_ops:
            errors["C3"].append(f"Duplicate operation {op_id}")
        seen_ops.add(op_id)
        if ro_id in seen_ros:
            errors["C3"].append(f"Duplicate repair order {ro_id}")
        seen_ros.add(ro_id)
        by_op[op_id] = a

        order = orders.get(ro_id)
        if not order:
            errors["C3"].append(f"Unknown repair order {ro_id} in snapshot")
            continue
        if int(a["start_min"]) < 0 or int(a["end_min"]) <= int(a["start_min"]):
            errors["C5"].append(f"{op_id}: invalid interval [{a['start_min']}, {a['end_min']})")
        if int(a["end_min"]) - int(a["start_min"]) != int(order["duration_min"]):
            errors["C3"].append(
                f"{op_id}: duration {int(a['end_min']) - int(a['start_min'])} != expected {order['duration_min']}"
            )

    missing_ros = set(orders.keys()) - seen_ros
    for missing_ro in sorted(missing_ros):
        errors["C3"].append(f"Missing scheduled operation for {missing_ro}")

    # C1: skill and certification (rebuilt from authoritative order snapshot, never trusted from action).
    for a in actions:
        order = orders.get(a["repair_order_id"])
        if not order:
            continue
        tech = techs.get(a["technician_id"])
        if not tech:
            errors["C1"].append(f"Unknown technician {a['technician_id']}")
            continue
        needed_skills = set(order.get("required_skills", []))
        if not needed_skills.issubset(set(tech.get("skills", []))):
            errors["C1"].append(f"{a['operation_id']}: technician lacks required skill")
        required_certs = set(order.get("required_certifications", []))
        if not required_certs.issubset(set(tech.get("certifications", []))):
            errors["C1"].append(f"{a['operation_id']}: technician lacks required certification")

    # C2: parts readiness (rebuilt from authoritative order & part state).
    chosen = offers.get(supplier_id) if supplier_id else None
    for a in actions:
        order = orders.get(a["repair_order_id"])
        if not order:
            continue
        req_quantities = order.get("required_part_quantities", {})
        for part_id in order.get("required_parts", []):
            part = state.get("parts", {}).get(part_id)
            if (
                not part
                or part.get("fitment") in {None, "", "UNKNOWN", "UNVERIFIED"}
                or part.get("fitment_verified") is False
            ):
                errors["C2"].append(f"{a['operation_id']}: unknown or unverified part {part_id}")
                continue
            needed_qty = int(req_quantities.get(part_id, part.get("quantity", 1)))
            ready_at = int(part.get("ready_at", 0))
            if chosen and chosen.get("part_id") == part_id:
                if (
                    chosen.get("fitment") != part.get("fitment")
                    or chosen.get("stock_status") != "IN_STOCK"
                    or not chosen.get("fresh")
                    or not chosen.get("quote_valid")
                    or chosen.get("geographically_feasible") is False
                    or chosen.get("receiving_feasible") is False
                    or int(chosen.get("quantity", 0)) < needed_qty
                ):
                    errors["C2"].append(f"{a['operation_id']}: selected supplier offer is ineligible")
                else:
                    ready_at = int(chosen.get("eta_p50", chosen.get("eta_p90", ready_at)))
            elif part.get("status") not in {"READY", "IN_STOCK", "DELAYED"}:
                errors["C2"].append(f"{a['operation_id']}: part {part_id} status {part.get('status')} is unavailable")
            if int(a["start_min"]) < ready_at:
                errors["C2"].append(
                    f"{a['operation_id']}: part {part_id} ready at {ready_at}, operation starts at {a['start_min']}"
                )

    # C3: precedence (rebuilt from authoritative order dependencies).
    for a in actions:
        order = orders.get(a["repair_order_id"])
        if not order:
            continue
        for dep in order.get("dependencies", []):
            prior = by_op.get(dep)
            if not prior or int(prior["end_min"]) > int(a["start_min"]):
                errors["C3"].append(f"{a['operation_id']}: dependency {dep} is missing or unfinished")

    # C4: bay capabilities, lift capacity, and equipment (rebuilt from authoritative order).
    for a in actions:
        order = orders.get(a["repair_order_id"])
        if not order:
            continue
        bay = bays.get(a["bay_id"])
        if not bay or not bay.get("online"):
            errors["C4"].append(f"{a['operation_id']}: bay unavailable")
            continue
        needed = set(order.get("required_skills", []))
        if not needed.issubset(set(bay.get("capabilities", []))):
            if not (needed == {"general"} and "standard" in bay.get("capabilities", [])):
                errors["C4"].append(f"{a['operation_id']}: bay lacks capability {sorted(needed)}")
        if int(bay.get("lift_capacity_kg", 0)) < int(order.get("required_lift_capacity_kg", 0)):
            errors["C4"].append(f"{a['operation_id']}: bay lift capacity is insufficient")
        missing_equipment = set(order.get("required_equipment", [])) - set(bay.get("equipment", []))
        if missing_equipment:
            errors["C4"].append(f"{a['operation_id']}: bay equipment missing {sorted(missing_equipment)}")

    # C5: operating calendar (including approved overtime & working days) and technician shift.
    calendar = state["operating_calendar"]
    effective_close = int(
        calendar.get("overtime_close_min", calendar["close_min"])
        if calendar.get("overtime_approved")
        else calendar["close_min"]
    )
    working_days = set(calendar.get("working_days", [0, 1, 2, 3, 4, 5]))
    for a in actions:
        order = orders.get(a["repair_order_id"], {})
        if order.get("scheduled_day") is not None and order["scheduled_day"] not in working_days:
            errors["C5"].append(f"{a['operation_id']}: outside operating working days")
        tech = techs.get(a["technician_id"])
        if not tech:
            continue
        if int(a["start_min"]) < int(calendar["open_min"]) or int(a["end_min"]) > effective_close:
            errors["C5"].append(f"{a['operation_id']}: outside operating calendar")
        if int(a["start_min"]) < int(tech["available_from"]) or int(a["end_min"]) > int(tech["available_to"]):
            errors["C5"].append(f"{a['operation_id']}: outside technician shift")

    # C6/C7: independent O(N log N) sweep-line checks for technician and bay exclusivity.
    tech_rows = [
        {
            "resource_id": a["technician_id"],
            "start_min": a["start_min"],
            "end_min": a["end_min"],
            "operation_id": a["operation_id"],
        }
        for a in actions
    ]
    bay_rows = []
    for a in actions:
        order = orders.get(a["repair_order_id"], {})
        phys_state = order.get("physical_state", a.get("physical_state"))
        occ_start = int(a["start_min"])
        if phys_state == "IMMOBILISED" and order.get("bay_occupied_since_min") is not None:
            occ_start = min(occ_start, int(order["bay_occupied_since_min"]))
        bay_rows.append(
            {
                "resource_id": a["bay_id"],
                "start_min": occ_start,
                "end_min": a["end_min"],
                "operation_id": a["operation_id"],
            }
        )
    errors["C6"].extend(_overlaps(tech_rows))
    errors["C7"].extend(_overlaps(bay_rows))

    for a in actions:
        order = orders.get(a["repair_order_id"], {})
        auth_state = order.get("physical_state")
        action_state = a.get("physical_state")
        if auth_state in {None, "", "UNKNOWN"} or action_state in {None, "", "UNKNOWN"}:
            errors["C7"].append(f"{a['operation_id']}: physical state unknown; fail closed")
            continue
        if auth_state == "IMMOBILISED":
            moved_bay = order.get("bay_id") is not None and a["bay_id"] != order.get("bay_id")
            if (a.get("movement_required") or moved_bay) and not a.get("movement_authorised"):
                errors["C7"].append(f"{a['operation_id']}: immobilised vehicle movement is not authorised")

    results = [
        ConstraintResult(constraint_id=k, name=CONSTRAINT_NAMES[k], passed=not v, violations=v)
        for k, v in errors.items()
    ]
    violations = [f"{k}: {v}" for k, vals in errors.items() for v in vals]
    return VerificationResult(
        proposal_id=proposal_id,
        verdict="PASS" if not violations else "FAIL",
        checked_state_version=state["state_version"],
        snapshot_hash=snapshot_hash(state),
        constraints=results,
        violations=violations,
    )
