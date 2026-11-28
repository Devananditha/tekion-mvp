from __future__ import annotations
from dataclasses import dataclass, field
from typing import Any

DAY = 1440
PRIORITY_W = {"CRITICAL": 10, "HIGH": 3, "NORMAL": 1}
_LEGACY_MAPPED = {"brakes": "brake-bleeder", "tyres": "tyre-machine",
                  "electrical": "high-voltage-isolation", "diagnostics": "diagnostic"}
_LEGACY_BAY_SKILLS = {"brakes", "tyres", "electrical", "diagnostics", "heavy"}


@dataclass(slots=True)
class Tech:
    id: str
    offers: frozenset
    start: int            # shift start, minute of day
    end: int              # shift end, minute of day
    flex: int = 0
    blocks: list = field(default_factory=list)   # absolute (a, b) absences


@dataclass(slots=True)
class Bay:
    id: str
    offers: frozenset
    lift: int
    start: int = 480
    end: int = 1140
    max_dur: int = 10**6
    flex: int = 0
    blocks: list = field(default_factory=list)


@dataclass(slots=True)
class Job:
    id: str
    ready: int            # earliest start (absolute minutes)
    dur: int
    promise: int          # requested promise (absolute minutes)
    w: int = 1
    tech_req: frozenset = frozenset()
    equip_req: frozenset = frozenset()
    lift: int = 0
    day: int = 0
    blocked: bool = False           # legacy: not schedulable (part/approval/physical state)
    tags: tuple = ()                # cohort tags, e.g. ("PARTS_STALL",)
    nominal_dur: int = 0


def eligible_techs(job: Job, techs: list[Tech]) -> list[int]:
    return [i for i, t in enumerate(techs) if job.tech_req <= t.offers and job.dur <= t.end - t.start]


def eligible_bays(job: Job, bays: list[Bay]) -> list[int]:
    return [i for i, b in enumerate(bays)
            if job.equip_req <= b.offers and job.lift <= b.lift and job.dur <= b.max_dur and job.dur <= b.end - b.start]


def finalize_flex(techs: list[Tech], bays: list[Bay]) -> None:
    for t in techs:
        t.flex = len(t.offers)
    for b in bays:
        b.flex = len(b.offers) + (2 if b.max_dur < 10**6 else 0)


def from_legacy(state: dict[str, Any]) -> tuple[list[Job], list[Tech], list[Bay]]:
    """Adapt the v1 dataset (generate_rooftop) to the v3 model without changing its semantics."""
    techs = [Tech(t["id"], frozenset(t.get("skills", [])) | frozenset("cert:" + c for c in t.get("certifications", [])),
                  int(t.get("available_from", 480)), int(t.get("available_to", 1140)))
             for t in state["technicians"]]
    bays = []
    for b in state["bays"]:
        eq = set(b.get("equipment", []))
        offers = set(b.get("capabilities", [])) | eq | {k for k, v in _LEGACY_MAPPED.items() if v in eq}
        bays.append(Bay(b["id"], frozenset(offers), int(b.get("lift_capacity_kg", 0)), 480, 1140))
    finalize_flex(techs, bays)
    jobs = []
    for o in state["repair_orders"]:
        blocked = o.get("status") in {"WAITING_PART", "AWAITING_APPROVAL"} or o.get("physical_state") in {"BLOCKED", "MOVEMENT_REQUIRED"}
        req = set(o.get("required_equipment", [])) | (set(o.get("required_skills", [])) & _LEGACY_BAY_SKILLS)
        jobs.append(Job(o["id"], int(o["earliest_start_min"]), int(o["duration_min"]), int(o["promise_min"]),
                        PRIORITY_W.get(o.get("priority"), 1),
                        frozenset(o.get("required_skills", [])) | frozenset("cert:" + c for c in o.get("required_certifications", [])),
                        frozenset(req), int(o.get("required_lift_capacity_kg", 0)), int(o.get("day_index", 0)), blocked,
                        (), int(o["duration_min"])))
    return jobs, techs, bays
