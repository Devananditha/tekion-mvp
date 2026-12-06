"""Realistic dealership dataset loader (Bengaluru 31-RO fixture & CSV export ingestion) with HMAC PII tokenization."""

from __future__ import annotations

import json
from pathlib import Path

from pravex.domain.models import (
    Bay,
    OperatingCalendar,
    Operation,
    PartInventory,
    PartRequirement,
    RepairOrder,
    RooftopSnapshot,
    Technician,
    VehiclePhysicalState,
)
from pravex.logging import tokenize_pii

_PRIORITY_MAP = {"CRITICAL": 5, "HIGH": 4, "MEDIUM": 2, "LOW": 1}


def load_bengaluru_rooftop(
    json_path: Path,
    *,
    tenant_id: str = "tenant-blr",
    rooftop_id: str = "roof-blr-01",
    hmac_key: str = "dev-only-tenant-hmac-key",
) -> RooftopSnapshot:
    """Load the 31-RO, 8-bay, 13-technician Bengaluru rooftop fixture into a canonical RooftopSnapshot."""
    raw = json.loads(json_path.read_text(encoding="utf-8"))
    bays = tuple(
        Bay(
            bay_id=b["id"],
            bay_type=b["capabilities"][0] if b.get("capabilities") else "general",
            capabilities=tuple(set(b.get("capabilities", [])) | {"general", "standard"}),
            max_lift_kg=int(b.get("lift_capacity_kg", 3000)),
            online=bool(b.get("online", True)),
            version=int(b.get("version", 1)),
        )
        for b in raw["bays"]
    )
    techs = tuple(
        Technician(
            tech_id=t["id"],
            name=t["name"],
            skills=tuple(t.get("skills", ["general"])),
            certifications=tuple(t.get("certifications", ["basic"])),
            available_from=int(t.get("available_from", 480)),
            available_to=int(t.get("available_to", 1140)),
            version=int(t.get("version", 1)),
        )
        for t in raw["technicians"]
    )

    ros: list[RepairOrder] = []
    ops: list[Operation] = []
    part_ids_seen: set[str] = set()

    for r in raw["repair_orders"]:
        phys_raw = str(r.get("physical_state", "MOBILE")).upper()
        phys = VehiclePhysicalState.IMMOBILISED if phys_raw == "IMMOBILISED" else VehiclePhysicalState.MOBILE
        prio_raw = r.get("priority", 2)
        prio = _PRIORITY_MAP.get(str(prio_raw).upper(), 2) if isinstance(prio_raw, str) else int(prio_raw)
        tok = tokenize_pii(tenant_id, str(r.get("vehicle_token", r["id"])), hmac_key)

        ros.append(
            RepairOrder(
                ro_id=r["id"],
                vehicle_token=tok,
                promise_min=int(r["promise_min"]),
                status=str(r.get("status", "OPEN")),
                priority=prio,
                gross_contribution_usd=250.0,
                lateness_penalty_usd_per_min=2.5,
                vehicle_state=phys,
                immobilised_bay_id=r.get("bay_id") if phys == VehiclePhysicalState.IMMOBILISED else None,
                version=int(r.get("version", 1)),
            )
        )

        req_parts: list[PartRequirement] = []
        for rp in r.get("required_parts", []):
            pid = rp["part_id"] if isinstance(rp, dict) else str(rp)
            qty = int(rp.get("qty", 1)) if isinstance(rp, dict) else 1
            part_ids_seen.add(pid)
            req_parts.append(PartRequirement(part_id=pid, qty=qty))

        req_skills = r.get("required_skills", ["general"])
        req_certs = r.get("required_certifications", [])
        ops.append(
            Operation(
                op_id=r["operation_id"],
                ro_id=r["id"],
                duration_min=int(r["duration_min"]),
                required_skill=req_skills[0] if req_skills else "general",
                required_cert=req_certs[0] if req_certs else None,
                required_bay_capability="standard",
                vehicle_weight_kg=int(r.get("required_lift_capacity_kg", 2000)),
                start_min=int(r["start_min"]) if r.get("start_min") is not None else None,
                end_min=int(r["end_min"]) if r.get("end_min") is not None else None,
                bay_id=r.get("bay_id"),
                tech_id=r.get("technician_id"),
                required_parts=tuple(req_parts),
                version=int(r.get("version", 1)),
            )
        )

    parts = tuple(PartInventory(part_id=pid, qty_on_hand=10, qty_reserved=0, ready_at_min=480) for pid in sorted(part_ids_seen))
    return RooftopSnapshot(
        tenant_id=tenant_id,
        rooftop_id=rooftop_id,
        state_version=1,
        now_min=480,
        calendar=OperatingCalendar(open_min=480, close_min=1140, tick_minutes=5, overtime_approved=True, overtime_close_min=1260),
        bays=bays,
        technicians=techs,
        parts=parts,
        repair_orders=tuple(ros),
        operations=tuple(ops),
    )


def load_dealership_csv(
    csv_text: str,
    *,
    tenant_id: str = "tenant-pilot",
    rooftop_id: str = "roof-pilot-01",
    hmac_key: str = "dev-only-tenant-hmac-key",
) -> RooftopSnapshot:
    """A two-bay pilot rooftop holding the repair orders read from a dealer export.

    The file goes through the same tolerant importer as the API, so any layout it accepts works here;
    rows it sets aside are left out of the snapshot."""
    from pravex.adapters.dealer_import import parse_dealer_export

    report = parse_dealer_export(
        csv_text.encode("utf-8"),
        "export.csv",
        tenant_id=tenant_id,
        hmac_key=hmac_key,
        known_skills={"general", "brakes", "electrical"},
        close_min=1140,
        now_min=480,
    )
    ros, ops = list(report.repair_orders), list(report.operations)
    bays = (
        Bay(bay_id="B-01", bay_type="general", capabilities=("general",), max_lift_kg=4000),
        Bay(bay_id="B-02", bay_type="general", capabilities=("general",), max_lift_kg=4000),
    )
    techs = (
        Technician(tech_id="T-01", name="Tech 1", skills=("general", "brakes", "electrical"), certifications=("basic",), available_from=480, available_to=1140),
        Technician(tech_id="T-02", name="Tech 2", skills=("general", "brakes", "electrical"), certifications=("basic",), available_from=480, available_to=1140),
    )
    return RooftopSnapshot(
        tenant_id=tenant_id,
        rooftop_id=rooftop_id,
        state_version=1,
        now_min=480,
        calendar=OperatingCalendar(open_min=480, close_min=1140, tick_minutes=5),
        bays=bays,
        technicians=techs,
        repair_orders=tuple(ros),
        operations=tuple(ops),
    )
