"""Public dealer service history -> PRAVEX workshop days.

Source: "Sample Volkswagen Car Service Data" (github.com/selmandikici/SampleCarServiceData), 255,500 service
transactions of a Volkswagen dealer, 2005-2013. It has no licence file, so it is read from a local clone for
evaluation and never redistributed (``scripts/fetch_public_data.sh``).

Only three fields are read: transaction date, model and invoice amount. Customer id, date of birth, marital
status, plate and chassis number are dropped at read time and never stored.

What is real and what is modelled, per day:
  real      : how many vehicles came in that day, the model of each, and each invoice amount;
  derived   : labour time from the invoice (labour share x amount / labour rate, clipped to one working day),
              heavy-bay need from the model (vans), staffing sized to the day's labour the way a manager would;
  modelled  : drop-off and promise times, part ETAs, technician skills, disruptions (same rules as the
              synthetic generator, so results are comparable).
"""

from __future__ import annotations

import csv
import math
import random
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from pravex.domain.models import Bay, OperatingCalendar, Operation, PartInventory, PartRequirement, RepairOrder, RooftopSnapshot, Technician
from pravex.sim.generator import _JOB_WEIGHTS, _JOBS, CLOSE_MIN, OPEN_MIN
from pravex.sim.repair_semantics import ASSET_ID, VEHICLE_LABEL, for_job

VAN_MODELS = ("transporter", "caddy", "crafter", "amarok", "lt ")


@dataclass(frozen=True)
class Visit:
    day: date
    model: str
    invoice_usd: float


@dataclass(frozen=True)
class LabourModel:
    labour_share: float = 0.45  # share of a service invoice that is labour (fixed-ops norm, assumption)
    labour_rate_usd_h: float = 85.0
    max_invoice_usd: float = 20000.0  # larger invoices are vehicle sales or body shop, not one day of service
    min_minutes: int = 25
    max_minutes: int = 450


def _amount(raw: str) -> float | None:
    s = raw.replace("$", "").replace(".", "").replace(",", ".").strip()
    try:
        return float(s)
    except ValueError:
        return None


def load_visits(csv_path: Path) -> list[Visit]:
    """Read date, model and invoice only; every other column (personal data) is skipped."""
    out: list[Visit] = []
    with csv_path.open(encoding="utf-8-sig", newline="") as f:
        rows = csv.reader(f, delimiter=";")
        header = next(rows)
        idx = {h.strip(): i for i, h in enumerate(header)}
        i_date, i_model, i_cost = idx["Transaction Date"], idx["Model"], idx["Cost (USD)"]
        for row in rows:
            if len(row) <= max(i_date, i_model, i_cost):
                continue
            try:
                d = datetime.strptime(row[i_date].strip(), "%d.%m.%Y").date()
            except ValueError:
                continue
            amt = _amount(row[i_cost])
            if amt is None:
                continue
            out.append(Visit(d, row[i_model].strip().lower(), amt))
    return out


def by_day(visits: list[Visit], lm: LabourModel | None = None) -> dict[date, list[Visit]]:
    m = lm or LabourModel()
    days: dict[date, list[Visit]] = defaultdict(list)
    for v in visits:
        if 0 < v.invoice_usd <= m.max_invoice_usd:
            days[v.day].append(v)
    return dict(days)


def labour_minutes(v: Visit, lm: LabourModel | None = None) -> int:
    m = lm or LabourModel()
    mins = 60.0 * m.labour_share * v.invoice_usd / m.labour_rate_usd_h
    return int(min(m.max_minutes, max(m.min_minutes, round(mins / 5) * 5)))


def day_snapshot(day: date, visits: list[Visit], *, seed: int, tenant_id: str = "tenant-public", lm: LabourModel | None = None) -> RooftopSnapshot:
    """A morning snapshot for one real day: the real vehicles and work content, modelled times and staffing."""
    m = lm or LabourModel()
    rng = random.Random(seed)
    sem_rng = random.Random(seed * 104729 + 5)
    work = [(v, labour_minutes(v, m)) for v in visits]
    ros, ops, parts = [], [], {}
    for r, (v, minutes) in enumerate(work):
        ro_id = f"RO-{r + 1:03d}"
        van = any(k in v.model for k in VAN_MODELS)
        n_ops = 1 if minutes <= 120 else (2 if minutes <= 240 else 3)
        jobs = rng.choices(_JOBS, weights=_JOB_WEIGHTS, k=n_ops)
        if n_ops >= 2:
            jobs[0] = _JOBS[2]  # diagnose first, then repair
        share = [0.25, 0.75] if n_ops == 2 else ([0.2, 0.4, 0.4] if n_ops == 3 else [1.0])
        prev = None
        for j, (job_name, skill, cert, cap, _med) in enumerate(jobs):
            if van and cap in ("general", "alignment"):
                cap = "heavy"
            dur = max(15, int(round(minutes * share[j] / 5) * 5))
            reqs: tuple[PartRequirement, ...] = ()
            if j == len(jobs) - 1 and skill != "diagnostics" and rng.random() < 0.40:
                pid = f"P-{r + 1:03d}"
                on_order = rng.random() < 0.25
                eta = rng.randint(OPEN_MIN + 60, OPEN_MIN + 240) if on_order else OPEN_MIN
                parts[pid] = PartInventory(part_id=pid, qty_on_hand=1, ready_at_min=eta)
                reqs = (PartRequirement(part_id=pid, qty=1, eta_p50_min=max(OPEN_MIN, eta - 20), eta_p90_min=eta),)
            sem = for_job(job_name, sem_rng, has_part=bool(reqs))
            op_id = f"OP-{r + 1:03d}-{j + 1}"
            ops.append(
                Operation(
                    op_id=op_id,
                    ro_id=ro_id,
                    duration_min=dur,
                    required_skill=skill,
                    required_cert=cert,
                    required_bay_capability=cap,
                    vehicle_weight_kg=rng.randint(2600, 3600) if van else rng.randint(1300, 2500),
                    depends_on=(prev,) if prev else (),
                    required_parts=reqs,
                    operation_code=sem.operation_code,
                    description=sem.description,
                    component_ids=sem.components,
                    mapping_state=sem.mapping_state,
                    mapping_system=sem.mapping_system,
                    mapping_evidence=sem.evidence,
                )
            )
            prev = op_id
        waiter = minutes <= 90 and rng.random() < 0.4
        if waiter:
            promise = min(CLOSE_MIN, OPEN_MIN + rng.randint(30, 150) + minutes + rng.randint(30, 90))
            rate, prio = 1.5, 3
        else:
            promise = rng.choice([900, 960, 1020, 1050, 1080]) if minutes < 360 else CLOSE_MIN
            rate, prio = 0.4, rng.choice([1, 1, 2])
        ros.append(
            RepairOrder(
                ro_id=ro_id,
                vehicle_token=f"tok_pub_{seed:05d}_{r:03d}",
                promise_min=promise,
                priority=prio,
                gross_contribution_usd=round(minutes / 60 * 110.0, 2),
                lateness_penalty_usd_per_min=rate,
                concern=f"{v.model.title()} service",
                vehicle_asset_id=ASSET_ID,
                vehicle_label=VEHICLE_LABEL,
            )
        )
    # Staffing and bays sized to the day's demand, the way a service manager rosters: enough technicians
    # for ~85 % utilisation, specialists per skill for ~75 %, special bays per capability for ~80 %.
    total = sum(op.duration_min for op in ops)
    n_techs = int(min(200, max(4, math.ceil(total / (570 * 0.85)))))
    demand: dict[str, int] = defaultdict(int)
    cap_demand: dict[str, int] = defaultdict(int)
    for op in ops:
        demand[op.required_skill] += op.duration_min
        cap_demand[op.required_bay_capability] += op.duration_min
    need = {
        sk: max(1, math.ceil(demand[sk] / (570 * 0.75))) for sk in ("ev", "diagnostics", "electrical", "transmission", "alignment") if demand[sk] or sk == "ev"
    }
    skills: list[set[str]] = [{"general"} for _ in range(n_techs)]
    certs: list[set[str]] = [{"basic"} for _ in range(n_techs)]
    k = 0
    for sk, cnt in need.items():
        for _ in range(min(cnt, n_techs)):
            # next technician with fewer than two specialisms
            for _try in range(n_techs):
                i = k % n_techs
                k += 1
                if len(skills[i]) < 3:
                    skills[i].add(sk)
                    if sk == "ev":
                        skills[i].add("electrical")
                        certs[i] = {"ev_hv"}
                    break
    techs = []
    for i in range(n_techs):
        start = rng.choice([OPEN_MIN, OPEN_MIN, OPEN_MIN + 30])
        techs.append(
            Technician(
                tech_id=f"T-{i + 1:02d}",
                name=f"Tech {i + 1}",
                skills=tuple(sorted(skills[i])),
                certifications=tuple(sorted(certs[i])),
                available_from=start,
                available_to=min(CLOSE_MIN, start + 570),
            )
        )
    n_heavy = max(1, math.ceil(cap_demand["heavy"] / (600 * 0.8)))
    n_align = max(1, math.ceil(cap_demand["alignment"] / (600 * 0.8)))
    n_ev = max(1, math.ceil(cap_demand["ev"] / (600 * 0.8)))
    n_bays = int(min(200, max(4, math.ceil(n_techs * 1.2), n_heavy + n_align + n_ev + 2)))
    bays = []
    for i in range(n_bays):
        caps = {"general", "standard"}
        lift = 3000
        if i < n_heavy:
            caps.add("heavy")
            lift = 4500
        elif i < n_heavy + n_align:
            caps.add("alignment")
        elif i < n_heavy + n_align + n_ev:
            caps.add("ev")
        bays.append(Bay(bay_id=f"B-{i + 1:02d}", bay_type="heavy" if i < n_heavy else "standard", capabilities=tuple(sorted(caps)), max_lift_kg=lift))

    cal = OperatingCalendar(open_min=OPEN_MIN, close_min=CLOSE_MIN, overtime_approved=False, overtime_close_min=1140, overtime_usd_per_min=1.2)
    return RooftopSnapshot(
        tenant_id=tenant_id,
        rooftop_id=f"roof-vw-{day.isoformat()}",
        state_version=1,
        now_min=OPEN_MIN,
        timezone="Europe/Istanbul",
        calendar=cal,
        bays=tuple(bays),
        technicians=tuple(techs),
        parts=tuple(parts.values()),
        repair_orders=tuple(ros),
        operations=tuple(ops),
    )
