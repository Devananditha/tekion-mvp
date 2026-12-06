"""Synthetic dealership-day generator for benchmarks and the simulated shadow pilot.

Every parameter is explicit and labelled. Public anchors (US franchised dealers):
  * ~15,900 repair orders per dealer-year (NADA via KeyTrak) -> ~53 ROs per working day.
  * ~$5M parts and service gross per dealer-year (CBT News, 2025).
Everything else (stall rates, ETA slips, freight) is an ASSUMPTION to be replaced with partner data.

A scenario is generated in three steps:
  1. a morning plan (EDD list schedule at shop open), which becomes the "current schedule";
  2. the clock advances to the disruption time: finished work is COMPLETED, running work IN_PROGRESS;
  3. one to three disruptions are applied (late part, technician leaves, bay lift fails),
     together with supplier offers that could recover a late part.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

from pravex.domain.models import (
    Bay,
    OperatingCalendar,
    Operation,
    OperationState,
    PartInventory,
    PartRequirement,
    RepairOrder,
    RooftopSnapshot,
    SupplierOffer,
    Technician,
    VehiclePhysicalState,
)
from pravex.sim.repair_semantics import ASSET_ID, VEHICLE_LABEL, for_job

OPEN_MIN, CLOSE_MIN = 480, 1080  # 08:00-18:00


@dataclass(frozen=True)
class Archetype:
    name: str
    bays: int
    techs: int
    ros: int
    heavy_bay_share: float = 0.25
    ev_tech_share: float = 0.2


ARCHETYPES: dict[str, Archetype] = {
    "small": Archetype("small", bays=6, techs=5, ros=20),
    "metro": Archetype("metro", bays=12, techs=10, ros=42),
    "high_volume": Archetype("high_volume", bays=20, techs=17, ros=72),
    # test archetypes: tiny days for exhaustive cross-checks, and stress sizes for the scale curve
    "micro": Archetype("micro", bays=2, techs=2, ros=3),
    "mini": Archetype("mini", bays=3, techs=3, ros=6),
    "scale_250": Archetype("scale_250", bays=45, techs=38, ros=160),
    "scale_500": Archetype("scale_500", bays=90, techs=76, ros=320),
    "scale_1000": Archetype("scale_1000", bays=180, techs=152, ros=640),
    "scale_2000": Archetype("scale_2000", bays=200, techs=200, ros=1280),  # the domain caps a rooftop at 200 bays
}


@dataclass(frozen=True)
class DisruptionSpec:
    kind: str  # PARTS_DELAY | TECH_ABSENCE | BAY_OUTAGE
    target_id: str
    detail: dict[str, int | str] = field(default_factory=dict)


@dataclass(frozen=True)
class Scenario:
    seed: int
    archetype: str
    snapshot: RooftopSnapshot
    disruptions: tuple[DisruptionSpec, ...]


# --- job catalogue: (name, skill, cert, bay capability, median minutes) -----------------------------
_JOBS = [
    ("maintenance", "general", None, "general", 45),
    ("brakes", "general", None, "general", 90),
    ("diagnosis", "diagnostics", None, "general", 60),
    ("electrical", "electrical", None, "general", 120),
    ("alignment", "alignment", None, "alignment", 60),
    ("ev_service", "ev", "ev_hv", "ev", 120),
    ("transmission", "transmission", None, "heavy", 180),
]
_JOB_WEIGHTS = [0.30, 0.18, 0.15, 0.12, 0.10, 0.07, 0.08]


def _lognormal_minutes(rng: random.Random, median: int, sigma: float = 0.35) -> int:
    v = median * math.exp(rng.gauss(0.0, sigma))
    return int(max(20, min(300, round(v / 5) * 5)))


def generate_day(seed: int, archetype: str = "metro", *, tenant_id: str = "tenant-sim", rooftop_id: str | None = None) -> RooftopSnapshot:
    """Return the *morning* snapshot: all ROs on the lot, nothing scheduled yet."""
    a = ARCHETYPES[archetype]
    rng = random.Random(seed)
    roof = rooftop_id or f"roof-{archetype}"

    bays: list[Bay] = []
    n_heavy = max(1, round(a.bays * a.heavy_bay_share))
    for i in range(a.bays):
        caps = {"general", "standard"}
        lift = 3000
        if i < n_heavy:
            caps.add("heavy")
            lift = 4500
        if i == n_heavy:
            caps.add("alignment")
        if i == n_heavy + 1 or (a.bays >= 12 and i == n_heavy + 2):
            caps.add("ev")
        bays.append(Bay(bay_id=f"B-{i + 1:02d}", bay_type="heavy" if i < n_heavy else "standard", capabilities=tuple(sorted(caps)), max_lift_kg=lift))

    techs: list[Technician] = []
    for i in range(a.techs):
        skills = {"general"}
        certs: set[str] = set()
        r = rng.random()
        if r < 0.45:
            skills.add("diagnostics")
        if rng.random() < 0.45:
            skills.add("electrical")
        if rng.random() < 0.30:
            skills.add("alignment")
        if rng.random() < 0.25:
            skills.add("transmission")
        if i < max(1, round(a.techs * a.ev_tech_share)):
            skills.update({"ev", "electrical"})
            certs.add("ev_hv")
        start = rng.choice([OPEN_MIN, OPEN_MIN, OPEN_MIN + 30])
        techs.append(
            Technician(
                tech_id=f"T-{i + 1:02d}",
                name=f"Tech {i + 1}",
                skills=tuple(sorted(skills)),
                certifications=tuple(sorted(certs)) or ("basic",),
                cert_valid_until_min=1440,
                available_from=start,
                available_to=min(CLOSE_MIN, start + 570),
            )
        )
    # guarantee every job type has at least one qualified technician
    need = {"diagnostics", "electrical", "alignment", "transmission", "ev"}
    have = set().union(*[set(t.skills) for t in techs])
    for k, sk in enumerate(sorted(need - have)):
        t = techs[k % len(techs)]
        techs[k % len(techs)] = t.model_copy(update={"skills": tuple(sorted(set(t.skills) | {sk}))})

    ros: list[RepairOrder] = []
    ops: list[Operation] = []
    parts: dict[str, PartInventory] = {}
    sem_rng = random.Random(seed * 104729 + 5)  # separate stream: semantics never perturb the scheduling scenario
    for r in range(a.ros):
        ro_id = f"RO-{r + 1:03d}"
        waiter = rng.random() < 0.3
        heavy_vehicle = rng.random() < 0.12
        n_ops = rng.choices([1, 2, 3], weights=[0.55, 0.33, 0.12])[0]
        jobs = rng.choices(_JOBS, weights=_JOB_WEIGHTS, k=n_ops)
        if n_ops >= 2 and rng.random() < 0.6:
            jobs[0] = _JOBS[2]  # diagnose first, then repair
        prev: str | None = None
        total = 0
        concern: str | None = None
        for j, (job_name, skill, cert, cap, med) in enumerate(jobs):
            op_id = f"OP-{r + 1:03d}-{j + 1}"
            dur = _lognormal_minutes(rng, med)
            total += dur
            weight = rng.randint(2600, 3800) if heavy_vehicle or cap == "heavy" else rng.randint(1300, 2500)
            if cap == "heavy":
                weight = max(weight, 3100)
            reqs: tuple[PartRequirement, ...] = ()
            if j == len(jobs) - 1 and skill != "diagnostics" and rng.random() < 0.40:
                pid = f"P-{r + 1:03d}"
                on_order = rng.random() < 0.25
                eta = rng.randint(OPEN_MIN + 60, OPEN_MIN + 240) if on_order else OPEN_MIN
                parts[pid] = PartInventory(part_id=pid, qty_on_hand=1, qty_reserved=0, ready_at_min=eta)
                reqs = (PartRequirement(part_id=pid, qty=1, eta_p50_min=max(OPEN_MIN, eta - 20), eta_p90_min=eta),)
            sem = for_job(job_name, sem_rng, has_part=bool(reqs))
            concern = sem.concern if concern is None or job_name != "diagnosis" else concern
            ops.append(
                Operation(
                    op_id=op_id,
                    ro_id=ro_id,
                    duration_min=dur,
                    required_skill=skill,
                    required_cert=cert,
                    required_bay_capability=cap,
                    vehicle_weight_kg=weight,
                    depends_on=(prev,) if prev else (),
                    required_parts=reqs,
                    operation_code=sem.operation_code,
                    description=sem.description,
                    finding=sem.finding,
                    component_ids=sem.components,
                    mapping_state=sem.mapping_state,
                    mapping_system=sem.mapping_system,
                    mapping_evidence=sem.evidence,
                )
            )
            prev = op_id
        if waiter:
            promise = min(CLOSE_MIN, OPEN_MIN + rng.randint(30, 150) + total + rng.randint(30, 90))
            rate, prio = 1.5, 3
        else:
            promise = rng.choice([900, 960, 1020, 1050, 1080])
            rate, prio = 0.4, rng.choice([1, 1, 2])
        ros.append(
            RepairOrder(
                ro_id=ro_id,
                vehicle_token=f"tok_{seed:05d}_{r:03d}",
                promise_min=promise,
                priority=prio,
                gross_contribution_usd=round(total / 60 * 110.0, 2),
                lateness_penalty_usd_per_min=rate,
                concern=concern,
                vehicle_asset_id=ASSET_ID,
                vehicle_label=VEHICLE_LABEL,
            )
        )

    cal = OperatingCalendar(open_min=OPEN_MIN, close_min=CLOSE_MIN, overtime_approved=False, overtime_close_min=1140, overtime_usd_per_min=1.2)
    return RooftopSnapshot(
        tenant_id=tenant_id,
        rooftop_id=roof,
        state_version=1,
        now_min=OPEN_MIN,
        timezone="America/Chicago",
        calendar=cal,
        bays=tuple(bays),
        technicians=tuple(techs),
        parts=tuple(parts.values()),
        repair_orders=tuple(ros),
        operations=tuple(ops),
    )


def _advance_clock(snap: RooftopSnapshot, planned: list[Operation], now: int) -> RooftopSnapshot:
    ops: list[Operation] = []
    for planned_op in planned:
        st, en = planned_op.start_min, planned_op.end_min
        if st is not None and en is not None and en <= now:
            ops.append(planned_op.model_copy(update={"state": OperationState.COMPLETED}))
        elif st is not None and en is not None and st < now:
            ops.append(planned_op.model_copy(update={"state": OperationState.IN_PROGRESS}))
        else:
            ops.append(planned_op)
    return snap.model_copy(update={"operations": tuple(ops), "now_min": now, "state_version": snap.state_version + 1})


def generate_scenario(
    seed: int,
    archetype: str = "metro",
    *,
    n_disruptions: int | None = None,
    tenant_id: str = "tenant-sim",
    rooftop_id: str | None = None,
    morning: RooftopSnapshot | None = None,
) -> Scenario:
    """A disrupted day. ``morning`` replaces the synthetic morning (e.g. a day built from public dealer data)."""
    from pravex.sim.morning_plan import plan_heuristic  # frozen: scenarios never change with the product dispatcher

    rng = random.Random(seed * 7919 + 17)
    if morning is None:
        morning = generate_day(seed, archetype, tenant_id=tenant_id, rooftop_id=rooftop_id)
    _, planned = plan_heuristic(morning, strategy="edd", allow_spill=True)
    now = rng.choice([570, 600, 630, 660, 690])
    snap = _advance_clock(morning, planned, now)

    ops = {o.op_id: o for o in snap.operations}
    parts = {p.part_id: p for p in snap.parts}
    techs = {t.tech_id: t for t in snap.technicians}
    bays = {b.bay_id: b for b in snap.bays}
    ros = {r.ro_id: r for r in snap.repair_orders}
    offers: list[SupplierOffer] = []
    specs: list[DisruptionSpec] = []

    k = n_disruptions if n_disruptions is not None else rng.choices([1, 2, 3], weights=[0.45, 0.35, 0.20])[0]
    kinds = rng.choices(["PARTS_DELAY", "TECH_ABSENCE", "BAY_OUTAGE"], weights=[0.6, 0.25, 0.15], k=k)
    if kinds and "PARTS_DELAY" not in kinds:
        kinds[0] = "PARTS_DELAY"

    for kind in kinds:
        if kind == "PARTS_DELAY":
            cands = [
                o
                for o in ops.values()
                if o.state == OperationState.PENDING and o.required_parts and o.required_parts[0].part_id not in {s.target_id for s in specs}
            ]
            if not cands:
                continue
            op = rng.choice(cands)
            pid = op.required_parts[0].part_id
            slip = rng.randint(150, 420)
            new_eta = max(parts[pid].ready_at_min, now) + slip
            parts[pid] = parts[pid].model_copy(update={"ready_at_min": new_eta, "version": parts[pid].version + 1})
            req = op.required_parts[0].model_copy(update={"eta_p50_min": new_eta - 30, "eta_p90_min": new_eta})
            ops[op.op_id] = op.model_copy(update={"required_parts": (req,)})
            # A vehicle already torn down on a lift is immobilised there while it waits.
            ro = ros[op.ro_id]
            started = [o for o in ops.values() if o.ro_id == op.ro_id and o.state != OperationState.PENDING and o.bay_id]
            if started and rng.random() < 0.5:
                ros[op.ro_id] = ro.model_copy(update={"vehicle_state": VehiclePhysicalState.IMMOBILISED, "immobilised_bay_id": started[-1].bay_id})
            hot_eta = now + rng.randint(45, 120)
            hot_freight = float(rng.choice([35, 45, 60, 75, 95, 140]))
            fit_ok = rng.random() > 0.12
            offers.append(
                SupplierOffer(
                    offer_id=f"OFF-{pid}-HOT",
                    supplier_id="SUP-HOTSHOT",
                    part_id=pid,
                    qty_available=2,
                    fitment_verified=fit_ok,
                    unit_price_usd=120.0,
                    freight_usd=hot_freight,
                    eta_p50_min=hot_eta - 15,
                    eta_p90_min=hot_eta,
                )
            )
            xfer_eta = now + rng.randint(120, 240)
            offers.append(
                SupplierOffer(
                    offer_id=f"OFF-{pid}-XFER",
                    supplier_id="SUP-DEALER-XFER",
                    part_id=pid,
                    qty_available=1,
                    unit_price_usd=120.0,
                    freight_usd=float(rng.choice([15, 20, 30])),
                    eta_p50_min=xfer_eta - 30,
                    eta_p90_min=xfer_eta,
                )
            )
            specs.append(DisruptionSpec("PARTS_DELAY", pid, {"op_id": op.op_id, "slip_min": slip, "new_eta_min": new_eta}))
        elif kind == "TECH_ABSENCE":
            busy_now = {o.tech_id for o in ops.values() if o.state == OperationState.IN_PROGRESS}
            tech_cands = [t for t in techs.values() if t.tech_id not in busy_now and t.available_to > now and t.tech_id not in {s.target_id for s in specs}]
            if len(tech_cands) <= 1:
                continue
            absent = rng.choice(tech_cands)
            techs[absent.tech_id] = absent.model_copy(update={"available_to": max(absent.available_from + 1, now), "version": absent.version + 1})
            specs.append(DisruptionSpec("TECH_ABSENCE", absent.tech_id, {"from_min": now}))
        else:
            busy_now = {o.bay_id for o in ops.values() if o.state == OperationState.IN_PROGRESS}
            immob = {r.immobilised_bay_id for r in ros.values() if r.immobilised_bay_id}
            bay_cands = [
                b
                for b in bays.values()
                if b.online and b.bay_id not in busy_now and b.bay_id not in immob and "ev" not in b.capabilities and "alignment" not in b.capabilities
            ]
            if len(bay_cands) <= 1:
                continue
            down = rng.choice(bay_cands)
            bays[down.bay_id] = down.model_copy(update={"online": False, "version": down.version + 1})
            specs.append(DisruptionSpec("BAY_OUTAGE", down.bay_id, {"from_min": now}))

    final = snap.model_copy(
        update={
            "operations": tuple(ops[o.op_id] for o in snap.operations),
            "parts": tuple(parts.values()),
            "technicians": tuple(techs[t.tech_id] for t in snap.technicians),
            "bays": tuple(bays[b.bay_id] for b in snap.bays),
            "repair_orders": tuple(ros[r.ro_id] for r in snap.repair_orders),
            "supplier_offers": tuple(offers),
            "state_version": snap.state_version + 1,
        }
    )
    return Scenario(seed=seed, archetype=archetype, snapshot=final, disruptions=tuple(specs))
