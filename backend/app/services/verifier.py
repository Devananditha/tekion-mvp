from __future__ import annotations

from collections import defaultdict

from app.domain.models import CONSTRAINT_NAMES, ConstraintResult, VerificationResult
from app.domain.scenario import snapshot_hash
from app.services.eta_stats import evaluate_offer_eta
from app.services.ledger import (
    TICK_MINUTES,
    future_parts_delay_overrides,
    iter_schedulable_units,
    resource_disruption_windows,
)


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


def _windows_overlap(a_start: int, a_end: int, b_start: int, b_end: int) -> bool:
    return a_start < b_end and b_start < a_end


def verify_actions(
    proposal_id: str,
    actions: list[dict],
    state: dict,
    supplier_id: str | None = None,
    *,
    supplier_ids: dict[str, str] | None = None,
) -> VerificationResult:
    """Independently verify C1-C7 hard constraints by rebuilding context from snapshot state."""
    techs = {x["id"]: x for x in state["technicians"]}
    bays = {x["id"]: x for x in state["bays"]}
    orders = {x["id"]: x for x in state["repair_orders"]}
    offers = {x["supplier_id"]: x for x in state["supplier_offers"]}
    units = {u["operation_id"]: u for u in iter_schedulable_units(state)}
    multi_op_mode = bool(state.get("operations"))
    tech_outages, bay_outages = resource_disruption_windows(state)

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
        if not multi_op_mode and ro_id in seen_ros:
            errors["C3"].append(f"Duplicate repair order {ro_id}")
        seen_ros.add(ro_id)
        by_op[op_id] = a

        unit = units.get(op_id)
        order = orders.get(ro_id)
        if not order or not unit or unit["repair_order_id"] != ro_id:
            errors["C3"].append(f"Unknown repair order/operation {ro_id}/{op_id} in snapshot")
            continue
        if int(a["start_min"]) < 0 or int(a["end_min"]) <= int(a["start_min"]):
            errors["C5"].append(f"{op_id}: invalid interval [{a['start_min']}, {a['end_min']})")
        if int(a["end_min"]) - int(a["start_min"]) != int(unit["duration_min"]):
            errors["C3"].append(
                f"{op_id}: duration {int(a['end_min']) - int(a['start_min'])} != expected {unit['duration_min']}"
            )

    missing_ops = set(units.keys()) - seen_ops
    for missing_op in sorted(missing_ops):
        errors["C3"].append(f"Missing scheduled operation {missing_op}")

    missing_ros = set(orders.keys()) - seen_ros
    for missing_ro in sorted(missing_ros):
        errors["C3"].append(f"Missing scheduled operations for {missing_ro}")

    # C1: skill and certification (rebuilt from authoritative unit snapshot).
    for a in actions:
        unit = units.get(a["operation_id"])
        if not unit:
            continue
        # DEF-04: Validate completed operations against their historical state;
        # do not penalize historical assignments for current catalog skill changes.
        is_completed = unit.get("status") == "COMPLETED" or orders.get(a["repair_order_id"], {}).get("status") == "COMPLETED"
        if is_completed:
            continue

        tech = techs.get(a["technician_id"])
        if not tech:
            errors["C1"].append(f"Unknown technician {a['technician_id']}")
            continue
        needed_skills = set(unit.get("required_skills", []))
        if not needed_skills.issubset(set(tech.get("skills", []))):
            errors["C1"].append(f"{a['operation_id']}: technician lacks required skill")
        required_certs = set(unit.get("required_certifications", []))
        if not required_certs.issubset(set(tech.get("certifications", []))):
            errors["C1"].append(f"{a['operation_id']}: technician lacks required certification")

    # C2: parts readiness (rebuilt from authoritative unit & part state + P^2 ETA stats + causal lookahead).
    tick_minutes = int(state.get("operating_calendar", {}).get("tick_minutes", TICK_MINUTES))
    future_overrides = future_parts_delay_overrides(state)
    chosen_raw = offers.get(supplier_id) if supplier_id else None
    if supplier_id and not chosen_raw:
        errors["C2"].append(f"Unknown or unverified supplier_id {supplier_id}")
    if supplier_ids:
        for map_part_id, map_sup_id in supplier_ids.items():
            mapped_offer = offers.get(map_sup_id)
            if not mapped_offer or mapped_offer.get("part_id") != map_part_id:
                errors["C2"].append(f"Invalid supplier mapping {map_part_id} -> {map_sup_id}")
        if supplier_id and len(supplier_ids) == 1 and supplier_id not in supplier_ids.values():
            errors["C2"].append(
                f"Primary supplier_id {supplier_id} mismatches supplier_ids {list(supplier_ids.values())}"
            )
    chosen = evaluate_offer_eta(chosen_raw, tick_minutes=tick_minutes) if chosen_raw else None
    part_ready_by_op: dict[str, int] = {}
    for a in actions:
        unit = units.get(a["operation_id"])
        if not unit:
            continue
        req_quantities = unit.get("required_part_quantities", {})
        op_ready = 0
        for part_id in unit.get("required_parts", []):
            part = state.get("parts", {}).get(part_id)
            if (
                not part
                or part.get("fitment") in {None, "", "UNKNOWN", "UNVERIFIED"}
                or part.get("fitment_verified") is False
            ):
                errors["C2"].append(f"{a['operation_id']}: unknown or unverified part {part_id}")
                continue
            needed_qty = int(req_quantities.get(part_id, part.get("quantity", 1)))
            part_sup_id = supplier_ids.get(part_id) if supplier_ids else None
            part_offer = (
                evaluate_offer_eta(offers[part_sup_id], tick_minutes=tick_minutes)
                if part_sup_id and part_sup_id in offers
                else chosen
            )
            if part_id in future_overrides:
                ready_at = int(future_overrides[part_id])
                if int(part.get("quantity", 0)) < needed_qty:
                    errors["C2"].append(f"{a['operation_id']}: insufficient quantity for part {part_id}")
            elif part_offer and part_offer.get("part_id") == part_id:
                if (
                    part_offer.get("fitment") != part.get("fitment")
                    or part_offer.get("stock_status") != "IN_STOCK"
                    or not part_offer.get("fresh")
                    or not part_offer.get("quote_valid")
                    or part_offer.get("geographically_feasible") is False
                    or part_offer.get("receiving_feasible") is False
                    or int(part_offer.get("quantity", 0)) < needed_qty
                ):
                    errors["C2"].append(f"{a['operation_id']}: selected supplier offer is ineligible")
                    ready_at = int(part.get("ready_at", 0) or 0)
                else:
                    ready_at = int(part_offer.get("eta_p50", part_offer.get("eta_p90", part.get("ready_at", 0) or 0)))
            else:
                if int(part.get("quantity", 0)) < needed_qty:
                    errors["C2"].append(f"{a['operation_id']}: insufficient stock quantity for part {part_id}")
                p_status = part.get("status")
                if p_status in {"READY", "IN_STOCK", "LOW_STOCK"}:
                    ready_at = int(part.get("ready_at", 0) or 0)
                elif p_status == "DELAYED":
                    if part.get("ready_at") is None:
                        errors["C2"].append(f"{a['operation_id']}: part {part_id} status DELAYED lacks ready_at")
                        continue
                    ready_at = int(part["ready_at"])
                else:
                    errors["C2"].append(f"{a['operation_id']}: part {part_id} status {p_status} is unavailable")
                    continue
            op_ready = max(op_ready, ready_at)
            if unit.get("status") != "COMPLETED" and int(a["start_min"]) < ready_at:
                errors["C2"].append(
                    f"{a['operation_id']}: part {part_id} ready at {ready_at}, operation starts at {a['start_min']}"
                )
        part_ready_by_op[a["operation_id"]] = op_ready

    # C3: precedence (rebuilt from authoritative operation dependencies).
    for a in actions:
        unit = units.get(a["operation_id"])
        if not unit:
            continue
        for dep in unit.get("dependencies", []):
            prior = by_op.get(dep)
            if not prior or int(prior["end_min"]) > int(a["start_min"]):
                errors["C3"].append(f"{a['operation_id']}: dependency {dep} is missing or unfinished")

    # C4: bay capabilities, lift capacity, equipment, and bay outage windows.
    for a in actions:
        unit = units.get(a["operation_id"])
        if not unit:
            continue
        bay = bays.get(a["bay_id"])
        if not bay or not bay.get("online"):
            errors["C4"].append(f"{a['operation_id']}: bay unavailable")
            continue
        needed = set(unit.get("required_skills", []))
        if not needed.issubset(set(bay.get("capabilities", []))):
            if not (needed == {"general"} and "standard" in bay.get("capabilities", [])):
                errors["C4"].append(f"{a['operation_id']}: bay lacks capability {sorted(needed)}")
        if int(bay.get("lift_capacity_kg", 0)) < int(unit.get("required_lift_capacity_kg", 0)):
            errors["C4"].append(f"{a['operation_id']}: bay lift capacity is insufficient")
        missing_equipment = set(unit.get("required_equipment", [])) - set(bay.get("equipment", []))
        if missing_equipment:
            errors["C4"].append(f"{a['operation_id']}: bay equipment missing {sorted(missing_equipment)}")
        if unit.get("status") != "COMPLETED":
            for out_start, out_end in bay_outages.get(a["bay_id"], []):
                if _windows_overlap(int(a["start_min"]), int(a["end_min"]), out_start, out_end):
                    errors["C4"].append(
                        f"{a['operation_id']}: overlaps bay {a['bay_id']} outage [{out_start}, {out_end})"
                    )

    # C5: operating calendar, working days, technician shift, and technician absence windows.
    calendar = state["operating_calendar"]
    effective_close = int(
        calendar.get("overtime_close_min", calendar["close_min"])
        if calendar.get("overtime_approved")
        else calendar["close_min"]
    )
    working_days = set(calendar.get("working_days", [0, 1, 2, 3, 4, 5]))
    explicit_now = state.get("now_min")
    # Pre-compute direct and causal disruptions for C5 immutability checks
    direct_disrupted_op_ids: set[str] = set()
    for op_id, unit_obj in units.items():
        u_s = int(unit_obj.get("start_min", 0))
        u_e = int(unit_obj.get("end_min", u_s + int(unit_obj.get("duration_min", 0))))
        t_id = unit_obj.get("technician_id")
        b_id = unit_obj.get("bay_id")
        if (
            part_ready_by_op.get(op_id, 0) > u_s
            or (t_id and any(_windows_overlap(u_s, u_e, w_s, w_e) for w_s, w_e in tech_outages.get(t_id, [])))
            or (b_id and any(_windows_overlap(u_s, u_e, w_s, w_e) for w_s, w_e in bay_outages.get(b_id, [])))
        ):
            direct_disrupted_op_ids.add(op_id)

    def _is_causally_disrupted(op_id: str, visited: set[str] | None = None) -> bool:
        if visited is None:
            visited = set()
        if op_id in visited:
            return False
        visited.add(op_id)
        if op_id in direct_disrupted_op_ids:
            return True
        unit_obj = units.get(op_id)
        if not unit_obj:
            return False
        u_orig_start = int(unit_obj.get("start_min", 0))
        for dep_id in unit_obj.get("dependencies", []):
            dep_act = by_op.get(dep_id)
            if dep_act and int(dep_act.get("end_min", 0)) > u_orig_start:
                return True
            if _is_causally_disrupted(dep_id, visited):
                return True
        return False

    for a in actions:
        unit = units.get(a["operation_id"], {})
        if unit.get("scheduled_day") is not None and unit["scheduled_day"] not in working_days:
            errors["C5"].append(f"{a['operation_id']}: outside operating working days")
        tech = techs.get(a["technician_id"])
        if not tech:
            continue
        if int(a["start_min"]) < int(calendar["open_min"]) or int(a["end_min"]) > effective_close:
            errors["C5"].append(f"{a['operation_id']}: outside operating calendar")
        if int(a["start_min"]) < int(tech["available_from"]) or int(a["end_min"]) > int(tech["available_to"]):
            errors["C5"].append(f"{a['operation_id']}: outside technician shift")
        if explicit_now is not None and unit.get("status") not in {"COMPLETED", "IN_PROGRESS"}:
            now_m = int(explicit_now)
            if int(unit.get("start_min", 0)) >= now_m or unit.get("status") == "WAITING_PARTS":
                if int(a["start_min"]) < now_m:
                    errors["C5"].append(
                        f"{a['operation_id']}: unstarted op scheduled at {a['start_min']} before causal now_min {now_m}"
                    )
        if unit.get("status") == "COMPLETED":
            if (
                int(a["start_min"]) != int(unit["start_min"])
                or int(a["end_min"]) != int(unit["end_min"])
                or a["technician_id"] != unit["technician_id"]
                or a["bay_id"] != unit["bay_id"]
            ):
                errors["C5"].append(f"{a['operation_id']}: COMPLETED operation is immutable")
        elif unit.get("status") == "IN_PROGRESS":
            u_s, u_e = int(unit["start_min"]), int(unit["end_min"])
            disrupted_ip = _is_causally_disrupted(unit["operation_id"])
            if not disrupted_ip and (
                int(a["start_min"]) != u_s
                or int(a["end_min"]) != u_e
                or a["technician_id"] != unit["technician_id"]
                or a["bay_id"] != unit["bay_id"]
            ):
                errors["C5"].append(f"{a['operation_id']}: undisrupted IN_PROGRESS operation is immutable")
        else:
            for abs_start, abs_end in tech_outages.get(a["technician_id"], []):
                if _windows_overlap(int(a["start_min"]), int(a["end_min"]), abs_start, abs_end):
                    errors["C5"].append(
                        f"{a['operation_id']}: overlaps technician {a['technician_id']} absence [{abs_start}, {abs_end})"
                    )

    # C6/C7: independent O(N log N) sweep-line checks for technician, bay, and intra-RO exclusivity.
    tech_rows = [
        {
            "resource_id": a["technician_id"],
            "start_min": a["start_min"],
            "end_min": a["end_min"],
            "operation_id": a["operation_id"],
        }
        for a in actions
    ]
    bay_rows: list[dict] = []
    ro_rows: list[dict] = []
    actions_by_ro: dict[str, list[dict]] = defaultdict(list)
    for a in actions:
        actions_by_ro[a["repair_order_id"]].append(a)
        bay_rows.append(
            {
                "resource_id": a["bay_id"],
                "start_min": int(a["start_min"]),
                "end_min": int(a["end_min"]),
                "operation_id": a["operation_id"],
            }
        )
        ro_rows.append(
            {
                "resource_id": a["repair_order_id"],
                "start_min": int(a["start_min"]),
                "end_min": int(a["end_min"]),
                "operation_id": a["operation_id"],
            }
        )
    errors["C6"].extend(_overlaps(tech_rows))
    errors["C7"].extend(_overlaps(bay_rows))
    errors["C3"].extend(f"intra-RO cross-bay overlap ({v})" for v in _overlaps(ro_rows))

    # C7 immobilised hold: immobilised RO blocks its occupied bay across its entire span against OTHER ROs.
    for ro_id, order in orders.items():
        if order.get("physical_state") != "IMMOBILISED":
            continue
        ro_acts = actions_by_ro.get(ro_id, [])
        if not ro_acts:
            continue
        ro_min_s = min(int(x["start_min"]) for x in ro_acts)
        ro_max_e = max(int(x["end_min"]) for x in ro_acts)
        occ_start = min(ro_min_s, int(order["bay_occupied_since_min"])) if order.get("bay_occupied_since_min") is not None else ro_min_s
        first_unit = units.get(ro_acts[0]["operation_id"], {})
        auth_bay = order.get("bay_id") or first_unit.get("order_bay_id")
        for other in actions:
            if other["repair_order_id"] == ro_id:
                continue
            if auth_bay and other["bay_id"] == auth_bay and _windows_overlap(occ_start, ro_max_e, int(other["start_min"]), int(other["end_min"])):
                errors["C7"].append(
                    f"{auth_bay}: {ro_id}:IMMOBILISED_HOLD [{occ_start}, {ro_max_e}) overlaps {other['operation_id']}"
                )

    for a in actions:
        order = orders.get(a["repair_order_id"], {})
        unit = units.get(a["operation_id"], {})
        auth_state = order.get("physical_state")
        action_state = a.get("physical_state")
        if auth_state in {None, "", "UNKNOWN"} or action_state in {None, "", "UNKNOWN"}:
            errors["C7"].append(f"{a['operation_id']}: physical state unknown; fail closed")
            continue
        if auth_state == "IMMOBILISED":
            auth_bay = order.get("bay_id") or unit.get("order_bay_id")
            moved_bay = auth_bay is not None and a["bay_id"] != auth_bay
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
        checked_state_version=int(state.get("state_version", 1)),
        snapshot_hash=snapshot_hash(state),
        constraints=results,
        violations=violations,
    )
