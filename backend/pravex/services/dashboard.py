"""Read models for the Manager Operations Hub (blueprint s8-s15).

Every number the dashboard shows is computed here from the authoritative snapshot, the audit
log, the outbox and stored recovery runs. Where a value has no source it is returned as None and
the UI renders "Not supplied" / "Not connected"; nothing is estimated to fill a gap.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from pravex.domain.models import Operation, OperationState, ReadinessState, RooftopSnapshot
from pravex.planning.readiness import classify_readiness
from pravex.services.recovery import blast_radius

MANIFEST_DIR = Path(__file__).resolve().parents[2] / "data" / "vehicle_assets"
CONSTRAINTS = {
    "C1": "Technician skill, certification and shift",
    "C2": "Parts availability, fitment and supplier offer",
    "C3": "Job dependencies and started-work immutability",
    "C4": "Bay capability, lift rating and online state",
    "C5": "Operating calendar and job duration",
    "C6": "No technician double-booking",
    "C7": "No bay double-booking; immobilised vehicles stay put",
}
SEVERITY = {"BLOCKED": 4, "DISRUPTED": 3, "AT_RISK": 2, "UNKNOWN": 1, "ON_TRACK": 0, "COMPLETED": -1}
SUBSYSTEM_REGION = {"engine": "engine_bay", "electrical": "engine_bay"}


_ASSET_ID = re.compile(r"^[a-z0-9_]{1,48}$")


@lru_cache(maxsize=4)
def load_manifest(asset_id: str = "supra_a80") -> dict[str, Any]:
    # strict id: no path separators, no traversal, no over-long file names (security matrix S6)
    if not _ASSET_ID.match(asset_id):
        raise FileNotFoundError("no manifest for that vehicle asset")
    path = MANIFEST_DIR / f"{asset_id}_v1.manifest.json"
    if not path.exists():
        raise FileNotFoundError(f"no manifest for vehicle asset {asset_id}")
    data: dict[str, Any] = json.loads(path.read_text())
    return data


def _components(manifest: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {c["component_id"]: c for c in manifest["components"]}


def _assemblies(manifest: dict[str, Any]) -> dict[str, dict[str, Any]]:
    a = manifest["assemblies"]
    return {x["assembly_id"]: x for x in a} if isinstance(a, list) else dict(a)


# ------------------------------------------------------------------ RO status
@dataclass(frozen=True)
class RoStatus:
    ro_id: str
    status: str
    reasons: tuple[str, ...]
    slack_min: int
    open_ops: int


def ro_statuses(snap: RooftopSnapshot) -> dict[str, RoStatus]:
    br = blast_radius(snap)
    broken_by_ro: dict[str, list[str]] = defaultdict(list)
    for b in br["broken_jobs"]:
        broken_by_ro[b["ro_id"]].extend(f"{b['op_id']}: {r}" for r in b["reasons"])
    out: dict[str, RoStatus] = {}
    ops_by_ro: dict[str, list[Operation]] = defaultdict(list)
    for o in snap.operations:
        ops_by_ro[o.ro_id].append(o)
    for ro in snap.repair_orders:
        ops = ops_by_ro[ro.ro_id]
        open_ops = [o for o in ops if o.state != OperationState.COMPLETED]
        a = classify_readiness(ro, snap)
        if not open_ops:
            out[ro.ro_id] = RoStatus(ro.ro_id, "COMPLETED", (), a.slack_min, 0)
            continue
        if a.state == ReadinessState.BLOCKED:
            status, reasons = "BLOCKED", a.reasons
        elif ro.ro_id in broken_by_ro:
            status, reasons = "DISRUPTED", tuple(broken_by_ro[ro.ro_id])
        elif a.state == ReadinessState.AT_RISK:
            status, reasons = "AT_RISK", a.reasons
        elif ro.promise_min <= snap.calendar.close_min and any(o.start_min is None or (o.end_min or 0) > snap.calendar.close_min for o in open_ops):
            status, reasons = "AT_RISK", (f"promised today ({ro.promise_min}) but a job is not scheduled before close; carried to the next day",)
        elif a.state == ReadinessState.UNKNOWN:
            status, reasons = "UNKNOWN", a.reasons
        else:
            status, reasons = "ON_TRACK", ()
        out[ro.ro_id] = RoStatus(ro.ro_id, status, tuple(reasons), a.slack_min, len(open_ops))
    return out


def _completion(ops: list[Operation] | tuple[Operation, ...]) -> dict[str, int | None]:
    fin: dict[str, int | None] = {}
    for o in ops:
        prev = fin.get(o.ro_id, 0)
        if o.end_min is None or prev is None:
            fin[o.ro_id] = None
        else:
            fin[o.ro_id] = max(prev, o.end_min)
    return fin


# ------------------------------------------------------------------ overview
def overview(snap: RooftopSnapshot, statuses: dict[str, RoStatus] | None = None) -> dict[str, Any]:
    st = statuses or ro_statuses(snap)
    now, close = snap.now_min, snap.calendar.close_min
    open_ros = [s for s in st.values() if s.status != "COMPLETED"]
    counts: dict[str, int] = defaultdict(int)
    for s in open_ros:
        counts[s.status] += 1
    online = [b for b in snap.bays if b.online]
    window = max(1, close - now)
    booked = 0
    for o in snap.operations:
        if o.state == OperationState.COMPLETED or o.start_min is None or o.end_min is None:
            continue
        booked += max(0, min(o.end_min, close) - max(o.start_min, now))
    techs_avail = [t for t in snap.technicians if t.available_from <= now < t.available_to]
    part_lines = [(o, r) for o in snap.operations if o.state != OperationState.COMPLETED for r in o.required_parts]
    parts = {p.part_id: p for p in snap.parts}
    ready = sum(1 for _, r in part_lines if r.part_id in parts and parts[r.part_id].ready_at_min <= now)
    fin = _completion(snap.operations)
    completed = [r for r in snap.repair_orders if st[r.ro_id].status == "COMPLETED"]
    on_time = [r for r in completed if (fin.get(r.ro_id) or 10**6) <= r.promise_min]
    n_open = len(open_ros)
    healthy = counts["ON_TRACK"]
    return {
        "state_version": snap.state_version,
        "now_min": now,
        "calendar": {"open_min": snap.calendar.open_min, "close_min": close},
        "open_ros": n_open,
        "status_counts": dict(counts),
        "on_track_pct": round(100.0 * healthy / n_open, 1) if n_open else None,
        "bay_utilization_pct": round(100.0 * booked / (len(online) * window), 1) if online else None,
        "bays": {"online": len(online), "total": len(snap.bays), "offline_ids": [b.bay_id for b in snap.bays if not b.online]},
        "technicians": {"available": len(techs_avail), "total": len(snap.technicians)},
        "parts_ready_pct": round(100.0 * ready / len(part_lines), 1) if part_lines else None,
        "part_lines": len(part_lines),
        "completed_ros": len(completed),
        "on_time_promise_pct": round(100.0 * len(on_time) / len(completed), 1) if completed else None,
        "tools": None,  # no tool-crib integration: rendered as "Not connected"
        "definitions": {
            "on_track_pct": "open ROs with status ON_TRACK / open ROs",
            "bay_utilization_pct": "scheduled job minutes from now to close / (online bays x minutes to close)",
            "parts_ready_pct": "part lines on open jobs whose part is ready now / all such part lines",
            "on_time_promise_pct": "completed ROs finished by their promise / completed ROs (None until an RO completes)",
        },
    }


# ------------------------------------------------------------------ repair orders
def _op_view(o: Operation, comps: dict[str, dict[str, Any]], parts_ready: dict[str, int]) -> dict[str, Any]:
    return {
        "op_id": o.op_id,
        "state": o.state.value,
        "operation_code": o.operation_code,
        "description": o.description,
        "finding": o.finding,
        "duration_min": o.duration_min,
        "start_min": o.start_min,
        "end_min": o.end_min,
        "bay_id": o.bay_id,
        "tech_id": o.tech_id,
        "required_skill": o.required_skill,
        "mapping_state": o.mapping_state,
        "mapping_system": o.mapping_system,
        "mapping_evidence": o.mapping_evidence,
        "components": [
            {"component_id": c, "label": comps.get(c, {}).get("label"), "assembly_id": comps.get(c, {}).get("assembly_id")} for c in o.component_ids
        ],
        "parts": [
            {"part_id": r.part_id, "qty": r.qty, "eta_p50_min": r.eta_p50_min, "eta_p90_min": r.eta_p90_min, "ready_at_min": parts_ready.get(r.part_id)}
            for r in o.required_parts
        ],
    }


def repair_orders(snap: RooftopSnapshot, statuses: dict[str, RoStatus] | None = None, *, include_completed: bool = False) -> list[dict[str, Any]]:
    st = statuses or ro_statuses(snap)
    fin = _completion(snap.operations)
    rows: list[dict[str, Any]] = []
    ops_by_ro: dict[str, list[Operation]] = defaultdict(list)
    for o in snap.operations:
        ops_by_ro[o.ro_id].append(o)
    for ro in snap.repair_orders:
        s = st[ro.ro_id]
        if s.status == "COMPLETED" and not include_completed:
            continue
        ops = ops_by_ro[ro.ro_id]
        mapped = [o for o in ops if o.mapping_state in ("EXACT_PART", "EXACT_ASSEMBLY")]
        rows.append(
            {
                "ro_id": ro.ro_id,
                "status": s.status,
                "reasons": list(s.reasons)[:4],
                "concern": ro.concern,
                "vehicle_label": ro.vehicle_label,
                "promise_min": ro.promise_min,
                "scheduled_finish_min": fin.get(ro.ro_id),
                "slack_min": s.slack_min,
                "priority": ro.priority,
                "waiter": ro.lateness_penalty_usd_per_min >= 1.0,
                "vehicle_state": ro.vehicle_state.value,
                "jobs": len(ops),
                "open_jobs": s.open_ops,
                "headline_job": (mapped[-1] if mapped else ops[-1]).description if ops else None,
                "mapping_state": (mapped[-1] if mapped else ops[-1]).mapping_state if ops else "UNRESOLVED",
            }
        )
    rows.sort(key=lambda r: (-SEVERITY[str(r["status"])], int(r["slack_min"]), str(r["ro_id"])))
    return rows


def repair_order_detail(snap: RooftopSnapshot, ro_id: str, manifest: dict[str, Any]) -> dict[str, Any] | None:
    ro = next((r for r in snap.repair_orders if r.ro_id == ro_id), None)
    if ro is None:
        return None
    st = ro_statuses(snap)[ro_id]
    comps = _components(manifest)
    parts_ready = {p.part_id: p.ready_at_min for p in snap.parts}
    ops = [o for o in snap.operations if o.ro_id == ro_id]
    pids = {r.part_id for o in ops for r in o.required_parts}
    offers = [
        {
            "offer_id": f.offer_id,
            "supplier_id": f.supplier_id,
            "part_id": f.part_id,
            "qty_available": f.qty_available,
            "fitment_verified": f.fitment_verified,
            "quote_fresh": f.quote_fresh,
            "freight_usd": f.freight_usd,
            "eta_p50_min": f.eta_p50_min,
            "eta_p90_min": f.eta_p90_min,
        }
        for f in snap.supplier_offers
        if f.part_id in pids
    ]
    return {
        "ro_id": ro.ro_id,
        "status": st.status,
        "reasons": list(st.reasons),
        "slack_min": st.slack_min,
        "concern": ro.concern,
        "vehicle_label": ro.vehicle_label,
        "vehicle_asset_id": ro.vehicle_asset_id,
        "vehicle_state": ro.vehicle_state.value,
        "immobilised_bay_id": ro.immobilised_bay_id,
        "promise_min": ro.promise_min,
        "priority": ro.priority,
        "telemetry_fresh": ro.telemetry_fresh,
        "scheduled_finish_min": _completion(ops).get(ro_id),
        "operations": [_op_view(o, comps, parts_ready) for o in ops],
        "supplier_offers": offers,
        "procedure": None,  # no OEM procedure feed: rendered as "Procedure not connected"
        "now_min": snap.now_min,
        "state_version": snap.state_version,
    }


def component_bindings(snap: RooftopSnapshot, ro_id: str, manifest: dict[str, Any]) -> dict[str, Any] | None:
    ops = [o for o in snap.operations if o.ro_id == ro_id]
    if not ops and not any(r.ro_id == ro_id for r in snap.repair_orders):
        return None
    comps, asms = _components(manifest), _assemblies(manifest)
    out = []
    for o in ops:
        if o.state == OperationState.COMPLETED:
            continue
        known = [c for c in o.component_ids if c in comps]
        state = o.mapping_state
        if state == "EXACT_PART" and len(known) != len(o.component_ids):
            state = "UNRESOLVED"  # a binding to a node the asset does not have is not a location
        asm = comps[known[0]]["assembly_id"] if known else (o.mapping_system if o.mapping_system in asms else SUBSYSTEM_REGION.get(o.mapping_system or ""))
        out.append(
            {
                "op_id": o.op_id,
                "operation_code": o.operation_code,
                "description": o.description,
                "mapping_state": state,
                "mapping_system": o.mapping_system,
                "evidence": o.mapping_evidence,
                "component_ids": known,
                "assembly_id": asm,
                "explodable": state == "EXACT_PART",
                "gltf_nodes": [comps[c]["gltf_node_name"] for c in known],
            }
        )
    return {"ro_id": ro_id, "asset_id": manifest["asset_id"], "mapping_version": manifest["mapping_version"], "bindings": out}


_KIND_RANK = {"part": 2, "assembly": 1, "subsystem": 0}


def _placement(o: Operation, comps: dict[str, dict[str, Any]], asms: dict[str, dict[str, Any]]) -> tuple[str, str, list[float]] | None:
    """(assembly, kind, anchor) for a job, or None when it has no location the asset can show."""
    known = [c for c in o.component_ids if c in comps]
    if o.mapping_state == "EXACT_PART" and known:
        return comps[known[0]]["assembly_id"], "part", list(comps[known[0]]["anchor"])
    region = o.mapping_system if o.mapping_system in asms else SUBSYSTEM_REGION.get(o.mapping_system or "")
    if o.mapping_state in ("EXACT_ASSEMBLY", "SUBSYSTEM_ONLY") and region in asms:
        return str(region), "assembly" if o.mapping_state == "EXACT_ASSEMBLY" else "subsystem", list(asms[str(region)]["anchor"])
    return None


def hotspots(snap: RooftopSnapshot, manifest: dict[str, Any], statuses: dict[str, RoStatus] | None = None) -> dict[str, Any]:
    """One marker per assembly. Several ROs there become a count; exact-part work is listed (and opened) first.
    UNRESOLVED work gets no marker (blueprint s11)."""
    st = statuses or ro_statuses(snap)
    comps, asms = _components(manifest), _assemblies(manifest)
    clusters: dict[str, dict[str, Any]] = {}
    unplaced: list[dict[str, Any]] = []
    for o in snap.operations:
        s = st[o.ro_id]
        if o.state == OperationState.COMPLETED or s.status == "COMPLETED":
            continue
        known = [c for c in o.component_ids if c in comps]
        item = {"ro_id": o.ro_id, "op_id": o.op_id, "status": s.status, "mapping_state": o.mapping_state, "description": o.description, "component_ids": known}
        place = _placement(o, comps, asms)
        if place is None:
            unplaced.append(item)
            continue
        asm_id, kind, anchor = place
        c = clusters.setdefault(
            asm_id,
            {
                "hotspot_id": asm_id,
                "assembly_id": asm_id,
                "assembly_label": asms[asm_id]["label"],
                "kind": kind,
                "anchor": anchor,
                "items": [],
                "severity": "ON_TRACK",
            },
        )
        c["items"].append({**item, "kind": kind})
        if _KIND_RANK[kind] > _KIND_RANK[c["kind"]]:
            c["kind"], c["anchor"] = kind, anchor  # the marker sits on the most precise location in the assembly
        if SEVERITY[s.status] > SEVERITY[c["severity"]]:
            c["severity"] = s.status
    out = []
    for c in clusters.values():
        c["items"].sort(key=lambda i: (-_KIND_RANK[i["kind"]], -SEVERITY[i["status"]], i["ro_id"]))
        c["count"] = len({i["ro_id"] for i in c["items"]})
        c["critical"] = c["severity"] in ("BLOCKED", "DISRUPTED", "AT_RISK")
        c["explodable"] = c["kind"] == "part"
        out.append(c)
    out.sort(key=lambda c: (-SEVERITY[c["severity"]], c["hotspot_id"]))
    return {"asset_id": manifest["asset_id"], "state_version": snap.state_version, "hotspots": out, "unplaced": unplaced}


# ------------------------------------------------------------------ disruptions & impact
def completion_curve(snap: RooftopSnapshot, ops: list[Operation] | tuple[Operation, ...]) -> list[dict[str, Any]]:
    fin = _completion(ops)
    ros = [r for r in snap.repair_orders]
    total = len(ros) or 1
    pts = []
    for h in range(snap.calendar.open_min, snap.calendar.close_min + 1, 60):
        done = sum(1 for r in ros if fin.get(r.ro_id) is not None and (fin[r.ro_id] or 0) <= h)
        pts.append({"t_min": h, "pct": round(100.0 * done / total, 1)})
    return pts


def promise_outcomes(snap: RooftopSnapshot, ops: list[Operation] | tuple[Operation, ...]) -> dict[str, Any]:
    """Late = finishes after its promise. Carried = not finished by close today (counted late, minutes excluded)."""
    fin = _completion(ops)
    close = snap.calendar.close_min
    late_ros = carried = late_min = 0
    for r in snap.repair_orders:
        f = fin.get(r.ro_id)
        if f is None or f > close:
            carried += 1
            if r.promise_min <= close:
                late_ros += 1
        elif f > r.promise_min:
            late_ros += 1
            late_min += f - r.promise_min
    return {"late_ros": late_ros, "carried_ros": carried, "late_minutes": int(late_min)}


def disruptions(snap: RooftopSnapshot, events: list[dict[str, Any]], statuses: dict[str, RoStatus] | None = None) -> dict[str, Any]:
    st = statuses or ro_statuses(snap)
    br = blast_radius(snap)
    cards: list[dict[str, Any]] = []
    now = snap.now_min
    for b in snap.bays:
        if not b.online:
            hit = sorted({j["ro_id"] for j in br["broken_jobs"] if any(b.bay_id in r for r in j["reasons"])})
            cards.append({"kind": "BAY_OUTAGE", "target_id": b.bay_id, "title": f"Bay {b.bay_id} offline", "affected_ros": hit})
    scheduled_techs = {o.tech_id for o in snap.operations if o.state == OperationState.PENDING and o.tech_id}
    for t in snap.technicians:
        if t.tech_id in scheduled_techs and t.available_to <= now:
            hit = sorted({j["ro_id"] for j in br["broken_jobs"] if any(t.tech_id in r for r in j["reasons"])})
            cards.append({"kind": "TECH_ABSENCE", "target_id": t.tech_id, "title": f"Technician {t.tech_id} unavailable", "affected_ros": hit})
    for p in snap.parts:
        hit = sorted({j["ro_id"] for j in br["broken_jobs"] if any(f"part {p.part_id} " in r for r in j["reasons"])})
        if hit:
            cards.append(
                {
                    "kind": "PARTS_DELAY",
                    "target_id": p.part_id,
                    "title": f"Part {p.part_id} late (ready {p.ready_at_min})",
                    "ready_at_min": p.ready_at_min,
                    "affected_ros": hit,
                }
            )
    by_target = defaultdict(list)
    for e in events:
        by_target[e["payload"].get("target_id")].append(
            {"event_id": e["event_id"], "source": e["payload"].get("source"), "observed_at": e["payload"].get("observed_at")}
        )
    for c in cards:
        c["events"] = by_target.get(c["target_id"], [])
        c["cascade_ros"] = sorted({j["ro_id"] for j in br["broken_jobs"] if any("waits for broken job" in r for r in j["reasons"])} - set(c["affected_ros"]))
    bay_of = {o.op_id: o.bay_id for o in snap.operations}
    bays_hit = sorted({b for j in br["broken_jobs"] for b in [bay_of.get(j["op_id"])] if b})
    return {
        "state_version": snap.state_version,
        "now_min": now,
        "cards": cards,
        "blast_radius": br["summary"],
        "broken_jobs": br["broken_jobs"],
        "promises_at_risk": br["promises_at_risk"],
        "bays_impacted": bays_hit,
        "status_counts": {k: sum(1 for s in st.values() if s.status == k) for k in SEVERITY},
    }


def impact_series(snap: RooftopSnapshot, planned_ops: tuple[Operation, ...], b0_ops: list[Operation], recovered_ops: list[Operation] | None) -> dict[str, Any]:
    return {
        "planned": completion_curve(snap, planned_ops),
        "after_disruption_no_action": completion_curve(snap, b0_ops),
        "recovered": completion_curve(snap, recovered_ops) if recovered_ops is not None else None,
        "definition": "cumulative % of the day's ROs whose last job finishes by each hour",
    }


# ------------------------------------------------------------------ activity
_KIND_TEXT = {
    "SEED": "Workshop day loaded",
    "EVENT_INGESTED": "Disruption reported",
    "PROPOSAL_VERIFIED": "Recovery plan passed checks C1-C7",
    "PROPOSAL_REJECTED": "Recovery plan failed a check",
    "COMMITTED": "Plan approved and committed",
    "RECOVERY_RUN": "Recovery run recorded",
    "SOURCE_SYNC": "DMS update synced",
    "OUTBOX_SENT": "Write-back sent to the DMS (shadow mode)",
    "GROUP_MEMBERSHIP": "Dealer group settings changed",
    "QUOTE_CALIBRATION": "Promise Quote calibrated",
    "APPOINTMENT_BOOKED": "Customer booked an appointment",
    "RO_IMPORT": "Repair orders imported from a DMS export",
    "POLICY_DENY": "Request refused by policy",
    "STALE": "Plan expired: workshop changed",
    "EXPIRED": "Plan expired",
}
_DISRUPTION_TEXT = {
    "PARTS_DELAY": "Part late",
    "TECH_ABSENCE": "Technician out",
    "BAY_OUTAGE": "Bay out of service",
    "QUOTE_UPDATE": "Supplier quote changed",
}


def activity(audit_rows: list[dict[str, Any]], limit: int = 30) -> list[dict[str, Any]]:
    items = []
    for a in audit_rows[-limit:][::-1]:
        payload = a["payload"]
        if isinstance(payload, str):
            try:
                payload = json.loads(payload)
            except ValueError:
                payload = {}
        kind = str(a["kind"])
        detail = ""
        if kind == "EVENT_INGESTED":
            dt = str(payload.get("disruption_type"))
            detail = f"{_DISRUPTION_TEXT.get(dt, dt.replace('_', ' ').capitalize())}: {payload.get('target_id')}"
        elif kind.startswith("PROPOSAL"):
            detail = f"proposal {str(payload.get('proposal_id', ''))[:8]}, {payload.get('violations', 0)} violations"
        elif kind == "RO_IMPORT":
            detail = f"{len(payload.get('ro_ids', []))} repair orders, {payload.get('jobs', 0)} jobs from {payload.get('source', 'a file')}"
        elif kind == "SOURCE_SYNC":
            detail = f"{payload.get('op_id')}: {', '.join(payload.get('fields', []))}"
        elif "proposal_id" in payload:
            detail = f"proposal {str(payload['proposal_id'])[:8]}"
        items.append(
            {
                "seq": a["seq"],
                "kind": kind,
                "text": _KIND_TEXT.get(kind, kind.replace("_", " ").capitalize()),
                "detail": detail,
                "at": str(a["at"]),
                "row_hash": str(a["row_hash"])[:12],
            }
        )
    return items


# ------------------------------------------------------------------ assurance
def assurance(row: dict[str, Any], snap: RooftopSnapshot) -> dict[str, Any]:
    ver = row.get("verification") or {}
    violations = ver.get("violations", []) if isinstance(ver, dict) else []
    by_c: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for v in violations:
        by_c[v["constraint_id"]].append(v)
    checks = []
    verified = isinstance(ver, dict) and "ok" in ver
    for cid, label in CONSTRAINTS.items():
        if not verified:
            result = "UNKNOWN"
        elif by_c.get(cid):
            result = "FAIL"
        else:
            result = "PASS"
        checks.append({"constraint_id": cid, "label": label, "result": result, "violations": by_c.get(cid, [])[:5]})
    current = snap.entity_versions()
    stale = [e for e in row.get("read_set") or [] if current.get(e["entity_key"]) != e["version"]]
    return {
        "proposal_id": row["proposal_id"],
        "status": row["status"],
        "proposal_hash": row["proposal_hash"],
        "verifier_version": ver.get("verifier_version") if isinstance(ver, dict) else None,
        "checked_snapshot_hash": ver.get("checked_snapshot_hash") if isinstance(ver, dict) else None,
        "verify_ms": ver.get("duration_ms") if isinstance(ver, dict) else None,
        "checks": checks,
        "freshness": {
            "read_set_entities": len(row.get("read_set") or []),
            "stale_entities": [e["entity_key"] for e in stale][:20],
            "fresh": not stale,
            "current_state_version": snap.state_version,
        },
        "expires_at": row.get("expires_at"),
        "commit_result": row.get("commit_result"),
    }


# ------------------------------------------------------------------ explain (deterministic, grounded)
def explain(snap: RooftopSnapshot, run: dict[str, Any] | None, statuses: dict[str, RoStatus], ro_id: str | None = None) -> dict[str, Any]:
    lines: list[str] = []
    facts: list[dict[str, Any]] = []
    if ro_id:
        s = statuses.get(ro_id)
        ro = next((r for r in snap.repair_orders if r.ro_id == ro_id), None)
        if s is None or ro is None:
            return {"source": "deterministic", "lines": [f"{ro_id} is not in this workshop's current state."], "facts": []}
        ops = [o for o in snap.operations if o.ro_id == ro_id and o.state != OperationState.COMPLETED]
        lines.append(f"{ro_id} is {s.status.replace('_', ' ').lower()} with {s.slack_min} min of slack to its promise.")
        for o in ops:
            loc = {
                "EXACT_PART": "located on the vehicle",
                "EXACT_ASSEMBLY": "assembly-level only",
                "SUBSYSTEM_ONLY": "system-level only",
                "UNRESOLVED": "location not confirmed",
            }[o.mapping_state]
            lines.append(f"{o.op_id}: {o.description or o.required_skill} ({loc}; evidence: {o.mapping_evidence or 'none'}).")
        for r in s.reasons[:3]:
            lines.append(f"Why: {r}")
        facts.append({"ro_id": ro_id, "status": s.status, "slack_min": s.slack_min})
    if run is not None:
        ev = run["payload"]
        b2 = ev["baseline_costs"].get("B2_advisor_rule", {}).get("total_usd")
        best = ev["pravex_cost"]["total_usd"]
        lines.append(
            f"Latest recovery ({ev['planner']}): modelled cost ${best:,.0f} vs ${b2:,.0f} for the advisor rule"
            + (f", saving ${b2 - best:,.0f}." if b2 is not None else ".")
        )
        if ev.get("sourcing"):
            lines.append("Sourcing: " + "; ".join(f"{p} via {o['offer_id']} (ETA p90 {o['eta_p90_min']})" for p, o in ev["sourcing"].items()) + ".")
        facts.append({"run_id": ev["run_id"], "pravex_usd": best, "advisor_usd": b2})
    if not lines:
        lines.append("No disruption has been recovered yet. Run recovery to get a verified plan to explain.")
    return {
        "source": "deterministic",
        "grounding": "computed from the current snapshot and stored recovery run; no free-text generation",
        "lines": lines,
        "facts": facts,
    }
