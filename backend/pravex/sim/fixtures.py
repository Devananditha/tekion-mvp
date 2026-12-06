"""Manager Operations Hub demo fixture (blueprint s16): one synthetic metro day with named cases.

S-WHEEL-01  RO-207  front-right brake pad set, EXACT_PART, part delayed with a synthetic ETA
S-ENGINE-01 RO-318  engine noise, SUBSYSTEM_ONLY until the technician finding arrives from the DMS
All other ROs are renumbered into the RO-2xx/RO-3xx range so no fixture ID collides with
benchmark IDs (RO-001...) or the S-MATH-01 explanation case (RO-104). Everything here is synthetic.
"""

from __future__ import annotations

from typing import Any

from pravex.domain.models import OperationState, RooftopSnapshot
from pravex.sim.generator import Scenario, generate_scenario

HUB_SEED = 8
HUB_ARCHETYPE = "metro"
BRAKE_RO = "RO-207"
ENGINE_RO = "RO-318"
BRAKE_PART = "SYN-PAD-FR-0001"

ENGINE_FINDING: dict[str, Any] = {
    "finding": "Alternator bearing noise confirmed with stethoscope; accessory belt glazed",
    "description": "Replace alternator and accessory drive belt",
    "operation_code": "ELE-ALT",
    "component_ids": ("alternator", "accessory_drive_belt"),
    "mapping_state": "EXACT_PART",
    "mapping_system": "electrical",
    "mapping_evidence": "technician finding + operation ELE-ALT (DMS sync)",
}


def _walk(obj: Any, mapping: dict[str, str]) -> Any:
    if isinstance(obj, str):
        return mapping.get(obj, obj)
    if isinstance(obj, list):
        return [_walk(v, mapping) for v in obj]
    if isinstance(obj, dict):
        return {k: _walk(v, mapping) for k, v in obj.items()}
    return obj


def _choose(snap: RooftopSnapshot, sc: Scenario) -> tuple[str, str, str]:
    delayed = [d for d in sc.disruptions if d.kind == "PARTS_DELAY"]
    if not delayed:
        raise RuntimeError("hub seed must contain a parts delay")
    brake_op = str(delayed[0].detail["op_id"])
    brake_ro = next(o.ro_id for o in snap.operations if o.op_id == brake_op)
    # engine case: an RO whose work has not started, single pending job, not the brake RO
    by_ro: dict[str, list[Any]] = {}
    for o in snap.operations:
        by_ro.setdefault(o.ro_id, []).append(o)
    engine_ro = next(
        r
        for r, ops in sorted(by_ro.items(), key=lambda kv: kv[0], reverse=True)
        if r != brake_ro and len(ops) == 1 and ops[0].state == OperationState.PENDING and not ops[0].required_parts
    )
    return brake_ro, brake_op, engine_ro


def build_hub_fixture(tenant_id: str, rooftop_id: str, seed: int = HUB_SEED) -> tuple[RooftopSnapshot, list[dict[str, Any]]]:
    sc = generate_scenario(seed, HUB_ARCHETYPE, n_disruptions=2, tenant_id=tenant_id, rooftop_id=rooftop_id)
    snap = sc.snapshot
    brake_ro, brake_op, engine_ro = _choose(snap, sc)

    # 1) renumber ROs into 2xx/3xx with the two named cases pinned
    ro_ids = [r.ro_id for r in snap.repair_orders]
    pool = [f"RO-{n}" for n in range(201, 201 + len(ro_ids) + 2) if f"RO-{n}" not in (BRAKE_RO, ENGINE_RO)]
    mapping: dict[str, str] = {brake_ro: BRAKE_RO, engine_ro: ENGINE_RO}
    it = iter(pool)
    for r in ro_ids:
        if r not in mapping:
            mapping[r] = next(it)
    for o in snap.operations:
        new_ro = mapping[o.ro_id]
        mapping[o.op_id] = f"OP-{new_ro[3:]}-{o.op_id.rsplit('-', 1)[1]}"
    old_part = next(o.required_parts[0].part_id for o in snap.operations if o.op_id == brake_op)
    for p in snap.parts:
        if p.part_id == old_part:
            mapping[p.part_id] = BRAKE_PART
        elif p.part_id.startswith("P-"):
            mapping[p.part_id] = f"SYN-PRT-{p.part_id[2:]}"
    for f in snap.supplier_offers:
        mapping[f.offer_id] = f.offer_id.replace(f.part_id, mapping.get(f.part_id, f.part_id))

    data = _walk(snap.model_dump(mode="json"), mapping)

    # 2) pin the named cases' repair semantics
    new_brake_op = mapping[brake_op]
    new_engine_op = next(mapping[o.op_id] for o in snap.operations if o.ro_id == engine_ro)
    for o in data["operations"]:
        if o["op_id"] == new_brake_op:
            o.update(
                required_skill="general",
                required_cert=None,
                required_bay_capability="general",
                operation_code="BRK-PAD",
                description="Replace front-right brake pad set",
                finding="Front-right pads worn to 2 mm (limit 3 mm); inner pad uneven wear",
                component_ids=["brake_pad_inner_FR", "brake_pad_outer_FR"],
                mapping_state="EXACT_PART",
                mapping_system="brakes",
                mapping_evidence="operation BRK-PAD + part line SYN-PAD-FR-0001 (fitment confirmed)",
            )
        elif o["ro_id"] == BRAKE_RO:  # earlier jobs on the same RO: the inspection that found the wear
            o.update(
                operation_code="BRK-INS",
                description="Brake system inspection",
                finding="Front-right pad wear below limit",
                component_ids=[],
                mapping_state="SUBSYSTEM_ONLY",
                mapping_system="brakes",
                mapping_evidence="inspection job: system-level",
            )
        if o["op_id"] == new_engine_op:
            o.update(
                required_skill="diagnostics",
                required_cert=None,
                operation_code="DIAG",
                description="Diagnose engine noise concern",
                finding=None,
                component_ids=[],
                mapping_state="SUBSYSTEM_ONLY",
                mapping_system="engine",
                mapping_evidence="diagnostic job: system named, no part confirmed",
            )
    for r in data["repair_orders"]:
        if r["ro_id"] == BRAKE_RO:
            r["concern"] = "Grinding noise from the front-right wheel when braking"
        if r["ro_id"] == ENGINE_RO:
            r["concern"] = "Squeal and rattle from the engine bay at idle"
    fixed = RooftopSnapshot.model_validate(data)
    disruptions = [{"kind": d.kind, "target_id": mapping.get(d.target_id, d.target_id), **_walk(d.detail, mapping)} for d in sc.disruptions]
    return fixed, disruptions
