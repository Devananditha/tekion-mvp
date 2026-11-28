from __future__ import annotations

from app.domain.models import Readiness
from app.services.ledger import (
    active_disruptions,
    future_parts_delay_overrides,
    resource_disruption_windows,
)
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

    future_part_ready = future_parts_delay_overrides(state)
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
        if part_id in future_part_ready:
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
        if part_id in future_part_ready:
            continue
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


def build_blast_radius_graph(state: dict) -> dict:
    """Build Disruption -> RO -> Operation -> Part -> Bay -> Technician -> Promise dependency graph."""
    readiness_by_ro = {r["repair_order_id"]: r for r in evaluate_all(state)}
    orders = state.get("repair_orders", [])
    ops = state.get("operations", [])
    disruptions = active_disruptions(state)
    parts = state.get("parts", {})
    bays = {b["id"]: b for b in state.get("bays", [])}
    techs = {t["id"]: t for t in state.get("technicians", [])}

    disrupted_targets: set[str] = set()
    disrupted_parts: set[str] = set()
    outage_bays: set[str] = set()
    blocked_bays: set[str] = set()
    absent_techs: set[str] = set()
    contended_bays: set[str] = set()
    contended_techs: set[str] = set()
    for d in disruptions:
        dtype = d.get("type")
        if d.get("target"):
            disrupted_targets.add(str(d["target"]))
        if d.get("part_id"):
            disrupted_parts.add(str(d["part_id"]))
        if dtype == "BAY_OUTAGE" and d.get("target"):
            outage_bays.add(str(d["target"]))
        if dtype == "TECH_ABSENCE" and d.get("target"):
            absent_techs.add(str(d["target"]))

    ops_by_ro: dict[str, list[dict]] = {}
    for op in ops:
        ops_by_ro.setdefault(op["repair_order_id"], []).append(op)

    # Identify directly disrupted or downstream contending ROs sharing impacted resources.
    impacted_ro_ids: set[str] = set()
    for o in orders:
        oid = o["id"]
        r_status = (readiness_by_ro.get(oid) or {}).get("readiness")
        ro_ops = ops_by_ro.get(oid, [o])
        ro_parts = set(o.get("required_parts", [])) | {
            p for op in ro_ops for p in op.get("required_parts", [])
        }
        ro_bays = {o.get("bay_id")} | {op.get("bay_id") for op in ro_ops if op.get("bay_id")}
        ro_techs = {o.get("technician_id")} | {op.get("technician_id") for op in ro_ops if op.get("technician_id")}
        directly_blocked = (
            oid in disrupted_targets
            or o.get("status") == "WAITING_PARTS"
            or o.get("physical_state") == "IMMOBILISED"
        )
        if directly_blocked:
            blocked_bays.update(str(b) for b in ro_bays if b and str(b) not in outage_bays)
        if (
            oid in disrupted_targets
            or r_status in {"BLOCKED", "AT_RISK", "UNKNOWN"}
            or (ro_parts & disrupted_parts)
            or (ro_bays & (outage_bays | blocked_bays))
            or (ro_techs & absent_techs)
        ):
            impacted_ro_ids.add(oid)
            contended_bays.update(str(b) for b in ro_bays if b)
            contended_techs.update(str(t) for t in ro_techs if t)
            disrupted_parts.update(ro_parts)

    # Fallback if everything is READY: include the highest priority ROs for topology visibility.
    if not impacted_ro_ids and orders:
        impacted_ro_ids = {o["id"] for o in orders[:3]}

    # Also include downstream ROs sharing directly impacted bays or technicians.
    for o in orders:
        oid = o["id"]
        if oid in impacted_ro_ids:
            continue
        ro_ops = ops_by_ro.get(oid, [o])
        ro_bays = {o.get("bay_id")} | {op.get("bay_id") for op in ro_ops if op.get("bay_id")}
        ro_techs = {o.get("technician_id")} | {op.get("technician_id") for op in ro_ops if op.get("technician_id")}
        if (ro_bays & (outage_bays | blocked_bays | contended_bays)) or (ro_techs & (absent_techs | contended_techs)):
            impacted_ro_ids.add(oid)
            contended_bays.update(str(b) for b in ro_bays if b)
            contended_techs.update(str(t) for t in ro_techs if t)

    nodes: dict[str, dict] = {}
    edges: dict[str, dict] = {}

    def _add_node(nid: str, kind: str, label: str, status: str, meta: dict) -> None:
        if nid not in nodes:
            nodes[nid] = {"id": nid, "kind": kind, "label": label, "status": status, "meta": meta}

    def _add_edge(src: str, dst: str, relation: str, impact: str = "DIRECT") -> None:
        eid = f"{src}->{dst}:{relation}"
        if eid not in edges:
            edges[eid] = {"id": eid, "source": src, "target": dst, "relation": relation, "impact": impact}

    for d in disruptions:
        did = f"disruption:{d['event_id']}"
        _add_node(
            did,
            "disruption",
            f"{d.get('type', 'DISRUPTION')} ({d.get('target', '')})",
            "ACTIVE",
            d,
        )
        if d.get("part_id") and d["part_id"] in parts:
            pid = f"part:{d['part_id']}"
            _add_edge(did, pid, "DELAYS_PART", "DIRECT")
        if d.get("target") in {o["id"] for o in orders}:
            _add_edge(did, f"ro:{d['target']}", "IMPACTS_RO", "DIRECT")
        if d.get("type") == "TECH_ABSENCE" and d.get("target"):
            _add_edge(did, f"tech:{d['target']}", "UNAVAILABLE_TECH", "DIRECT")
        if d.get("type") == "BAY_OUTAGE" and d.get("target"):
            _add_edge(did, f"bay:{d['target']}", "OUTAGE_BAY", "DIRECT")

    blocked_op_count = 0
    at_risk_promise_count = 0
    for o in orders:
        oid = o["id"]
        if oid not in impacted_ro_ids:
            continue
        r_info = readiness_by_ro.get(oid, {})
        r_state = r_info.get("readiness", "READY")
        ro_node_id = f"ro:{oid}"
        _add_node(
            ro_node_id,
            "repair_order",
            f"{oid} · {o.get('vehicle_nameplate') or o.get('vehicle_token', oid)}",
            r_state,
            {
                "priority": o.get("priority", "NORMAL"),
                "physical_state": o.get("physical_state"),
                "reasons": r_info.get("reasons", []),
            },
        )
        prom_id = f"promise:{oid}"
        slack_min = int(o.get("promise_min", 0)) - int(o.get("end_min", 0))
        prom_status = "AT_RISK" if slack_min < 0 or r_state in {"BLOCKED", "AT_RISK"} else "ON_TRACK"
        if prom_status == "AT_RISK":
            at_risk_promise_count += 1
        _add_node(
            prom_id,
            "promise",
            f"Promise {oid}",
            prom_status,
            {"promise_min": o.get("promise_min"), "end_min": o.get("end_min"), "slack_min": slack_min},
        )
        _add_edge(ro_node_id, prom_id, "CUSTOMER_PROMISE", "DIRECT" if prom_status == "AT_RISK" else "CONTENDED")

        ro_ops = ops_by_ro.get(oid) or [
            {
                "operation_id": o.get("operation_id") or f"OP-{oid}",
                "repair_order_id": oid,
                "name": o.get("description") or oid,
                "status": o.get("status", "SCHEDULED"),
                "start_min": o.get("start_min"),
                "end_min": o.get("end_min"),
                "bay_id": o.get("bay_id"),
                "technician_id": o.get("technician_id"),
                "required_parts": o.get("required_parts", []),
            }
        ]
        for op in ro_ops:
            opid = op["operation_id"]
            op_node_id = f"op:{opid}"
            op_status = op.get("status", "SCHEDULED")
            if op_status in {"WAITING_PARTS", "BLOCKED"} or op.get("technician_id") in absent_techs:
                blocked_op_count += 1
            _add_node(
                op_node_id,
                "operation",
                f"{opid} · {op.get('name', opid)}",
                op_status,
                {"start_min": op.get("start_min"), "end_min": op.get("end_min")},
            )
            _add_edge(ro_node_id, op_node_id, "HAS_OPERATION", "DIRECT")

            for p_id in op.get("required_parts", []):
                part = parts.get(p_id, {"part_id": p_id, "status": "UNKNOWN"})
                p_node_id = f"part:{p_id}"
                _add_node(
                    p_node_id,
                    "part",
                    f"{p_id}",
                    part.get("status", "UNKNOWN"),
                    {"ready_at": part.get("ready_at"), "quantity": part.get("quantity")},
                )
                _add_edge(op_node_id, p_node_id, "REQUIRES_PART", "DIRECT")

            bid = op.get("bay_id")
            if bid:
                bay = bays.get(bid, {"id": bid})
                b_node_id = f"bay:{bid}"
                if bid in outage_bays or not bay.get("online", True):
                    bay_status = "OUTAGE"
                elif bid in blocked_bays:
                    bay_status = "BLOCKED"
                elif bid in contended_bays:
                    bay_status = "CONTENDED"
                else:
                    bay_status = "ONLINE"
                _add_node(
                    b_node_id,
                    "bay",
                    f"{bid} · {bay.get('bay_type', 'bay')}",
                    bay_status,
                    {"capabilities": bay.get("capabilities", [])},
                )
                _add_edge(op_node_id, b_node_id, "USES_BAY", "DIRECT" if bay_status in {"OUTAGE", "BLOCKED"} else "CONTENDED")

            tid = op.get("technician_id")
            if tid:
                tech = techs.get(tid, {"id": tid})
                t_node_id = f"tech:{tid}"
                if tid in absent_techs:
                    tech_status = "ABSENT"
                elif tid in contended_techs:
                    tech_status = "CONTENDED"
                else:
                    tech_status = "AVAILABLE"
                _add_node(
                    t_node_id,
                    "technician",
                    f"{tid} · {tech.get('name', tid)}",
                    tech_status,
                    {"skills": tech.get("skills", [])},
                )
                _add_edge(op_node_id, t_node_id, "ASSIGNED_TECH", "DIRECT" if tech_status == "ABSENT" else "CONTENDED")

    node_list = list(nodes.values())
    return {
        "scenario_id": state.get("scenario_id", "S-MATH-01"),
        "state_version": state.get("state_version", 1),
        "nodes": node_list,
        "edges": list(edges.values()),
        "summary": {
            "disrupted_ro_count": len(impacted_ro_ids),
            "blocked_operation_count": blocked_op_count,
            "at_risk_promise_count": at_risk_promise_count,
            "affected_part_count": len([n for n in node_list if n["kind"] == "part"]),
            "affected_bay_count": len([n for n in node_list if n["kind"] == "bay"]),
            "affected_technician_count": len([n for n in node_list if n["kind"] == "technician"]),
        },
    }
