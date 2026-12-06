"""PRAVEX Cabin: the vehicle owner's view of the same workshop truth.

Customer-safe by construction: a customer principal only ever sees repair orders whose vehicle_token
equals its own vehicle scope, and nothing here returns costs, other customers, technicians, bays or
plan internals. Free-text reports are classified deterministically into a *system and region*; they
never name a part (that needs a technician finding), and they never change state except by booking
an appointment the DMS then owns.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Any

from pravex.domain.errors import EntityNotFoundError
from pravex.domain.models import Operation, OperationState, RepairOrder, RooftopSnapshot
from pravex.services.dashboard import load_manifest, ro_statuses

CORNERS = {("front", "left"): "FL", ("front", "right"): "FR", ("rear", "left"): "RL", ("rear", "right"): "RR"}
CORNER_WORDS = {"FL": "front-left", "FR": "front-right", "RL": "rear-left", "RR": "rear-right"}

# system -> (keywords, skill for the inspection, inspection duration in minutes, label)
SYSTEMS: dict[str, tuple[tuple[str, ...], str, int, str]] = {
    "brakes": (("brake", "braking", "pedal", "grind", "squeal", "squeak", "stopping"), "general", 45, "Brakes"),
    "wheels": (("tyre", "tire", "puncture", "flat", "pressure", "wheel wobble", "vibration at speed"), "general", 30, "Wheels and tyres"),
    "suspension": (("clunk", "bump", "pulls to", "pulling", "steering", "alignment", "knock over"), "alignment", 60, "Steering and suspension"),
    "engine": (("engine", "idle", "rattle", "misfire", "smoke", "overheat", "check engine", "belt", "under the hood", "bonnet"), "diagnostics", 60, "Engine"),
    "electrical": (
        ("battery", "warning light", "won't start", "wont start", "no start", "flicker", "charging", "dashboard light"),
        "electrical",
        60,
        "Electrical",
    ),
    "lighting": (("headlight", "head light", "tail light", "taillight", "bulb", "lamp", "indicator"), "electrical", 30, "Lights"),
    "body": (("door", "window", "mirror", "lock", "boot", "trunk", "leak", "seal"), "general", 45, "Body and doors"),
}
EXAMPLES = (
    "Grinding noise from the front right wheel when I brake",
    "Squeal and rattle from the engine at idle",
    "Left window won't close all the way",
    "Battery warning light came on this morning",
)
_FLOOR = 15


def _clean(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = "".join(ch for ch in text if ch.isprintable())
    return re.sub(r"\s+", " ", text).strip()[:240]


@dataclass(frozen=True)
class Analysis:
    text: str
    system: str | None
    system_label: str | None
    corner: str | None
    side: str | None
    focus_assembly: str | None
    matched: tuple[str, ...]
    needs: str | None

    def as_dict(self) -> dict[str, Any]:
        where = CORNER_WORDS.get(self.corner or "") or ({"L": "left side", "R": "right side"}.get(self.side or "") if self.side else None)
        heard = " · ".join(x for x in (self.system_label, where) if x) or None
        return {
            "text": self.text,
            "system": self.system,
            "system_label": self.system_label,
            "corner": self.corner,
            "side": self.side,
            "focus_assembly": self.focus_assembly,
            "matched_phrases": list(self.matched),
            "heard": heard,
            "mapping_state": "SUBSYSTEM_ONLY" if self.system else "UNRESOLVED",
            "needs": self.needs,
            "note": "A technician confirms the exact part at inspection. Nothing is ordered until then.",
        }


def analyse_report(text: str) -> Analysis:
    t = _clean(text)
    low = t.lower().replace("-", " ")
    scores: dict[str, list[str]] = {}
    for sysname, (words, *_rest) in SYSTEMS.items():
        hits = [w for w in words if w in low]
        if hits:
            scores[sysname] = hits
    system = max(scores, key=lambda k: (len(scores[k]), -list(SYSTEMS).index(k))) if scores else None
    fb = "front" if re.search(r"\bfront\b", low) else "rear" if re.search(r"\b(rear|back)\b", low) else None
    lr = "left" if re.search(r"\b(left|driver'?s? side)\b", low) else "right" if re.search(r"\b(right|passenger'?s? side)\b", low) else None
    corner = CORNERS.get((fb, lr)) if fb and lr else None
    side = {"left": "L", "right": "R"}.get(lr or "")
    focus: str | None = None
    needs: str | None = None
    if system in ("brakes", "wheels", "suspension"):
        if corner:
            focus = f"corner_{corner}"
        else:
            needs = "Which wheel is it? For example: front right."
    elif system in ("engine", "electrical"):
        focus = "engine_bay"
    elif system == "lighting":
        focus = "lighting"
    elif system == "body":
        if side:
            focus = (
                f"door_{side}"
                if any(w in low for w in ("door", "window", "mirror", "lock"))
                else ("boot" if any(w in low for w in ("boot", "trunk")) else None)
            )
        elif any(w in low for w in ("boot", "trunk")):
            focus = "boot"
        else:
            needs = "Which side of the car? For example: driver side."
    if system is None:
        needs = "Tell us what you notice and where, for example 'grinding from the front right when braking'."
    matched = tuple(scores.get(system, [])) if system else ()
    return Analysis(t, system, SYSTEMS[system][3] if system else None, corner, side, focus, matched, needs)


# ------------------------------------------------------------------ slots
def _busy(snap: RooftopSnapshot) -> tuple[dict[str, list[tuple[int, int]]], dict[str, list[tuple[int, int]]]]:
    bays: dict[str, list[tuple[int, int]]] = {}
    techs: dict[str, list[tuple[int, int]]] = {}
    for o in snap.operations:
        if o.state == OperationState.COMPLETED or o.start_min is None or o.end_min is None:
            continue
        if o.bay_id:
            bays.setdefault(o.bay_id, []).append((o.start_min, o.end_min))
        if o.tech_id:
            techs.setdefault(o.tech_id, []).append((o.start_min, o.end_min))
    return bays, techs


def _free(iv: list[tuple[int, int]], s: int, e: int) -> bool:
    return all(e <= a or s >= b for a, b in iv)


def find_slots(snap: RooftopSnapshot, system: str, limit: int = 2) -> list[dict[str, Any]]:
    """Earliest same-day inspection windows (free general bay + a specialist, else any general technician
    for a first inspection). If today is full, offer tomorrow's drop-off, left unscheduled for the planner."""
    _, skill, dur, _ = SYSTEMS[system]
    bays_busy, techs_busy = _busy(snap)
    close = snap.calendar.close_min
    start = ((snap.now_min + 30 + _FLOOR - 1) // _FLOOR) * _FLOOR
    out: list[dict[str, Any]] = []
    t = start
    while t + dur <= close and len(out) < limit:
        bay = next((b for b in snap.bays if b.online and "general" in b.capabilities and _free(bays_busy.get(b.bay_id, []), t, t + dur)), None)
        tech = None
        for need in (skill, "general"):
            tech = next(
                (
                    x
                    for x in snap.technicians
                    if need in x.skills and x.available_from <= t and t + dur <= x.available_to and _free(techs_busy.get(x.tech_id, []), t, t + dur)
                ),
                None,
            )
            if tech:
                break
        if bay and tech and (not out or t >= out[-1]["start_min"] + 60):
            out.append({"start_min": t, "end_min": t + dur, "_bay": bay.bay_id, "_tech": tech.tech_id, "_skill": need, "label": "today"})
        t += _FLOOR
    if len(out) < limit:
        tomorrow = 1440 + snap.calendar.open_min
        out.append({"start_min": tomorrow, "end_min": tomorrow + dur, "_bay": None, "_tech": None, "_skill": skill, "label": "tomorrow"})
    return out


def public_slots(slots: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{k: v for k, v in s.items() if not k.startswith("_")} for s in slots]


def build_appointment(snap: RooftopSnapshot, vehicle_token: str, analysis: Analysis, slot: dict[str, Any]) -> tuple[RepairOrder, list[Operation]]:
    if analysis.system is None:
        raise ValueError("report does not name a system yet")
    taken = {r.ro_id for r in snap.repair_orders}
    n = 401
    while f"RO-{n}" in taken:
        n += 1
    ro_id = f"RO-{n}"
    _, _skill, dur, label = SYSTEMS[analysis.system]
    tomorrow = slot["label"] == "tomorrow"
    promise = 1440 + snap.calendar.close_min if tomorrow else min(snap.calendar.close_min, int(slot["end_min"]) + 120)
    ro = RepairOrder(
        ro_id=ro_id,
        vehicle_token=vehicle_token,
        promise_min=promise,
        priority=2,
        gross_contribution_usd=180.0,
        lateness_penalty_usd_per_min=1.5,
        concern=analysis.text,
        vehicle_asset_id="supra_a80",
        vehicle_label="Toyota Supra A80 (representative asset)",
    )
    op = Operation(
        op_id=f"OP-{n}-1",
        ro_id=ro_id,
        duration_min=dur,
        required_skill=str(slot["_skill"]),
        start_min=None if tomorrow else int(slot["start_min"]),
        end_min=None if tomorrow else int(slot["end_min"]),
        bay_id=None if tomorrow else str(slot["_bay"]),
        tech_id=None if tomorrow else str(slot["_tech"]),
        operation_code="DIAG",
        description=f"Inspect {label.lower()} concern",
        mapping_state="SUBSYSTEM_ONLY",
        mapping_system=analysis.focus_assembly or analysis.system,  # keep the region the driver named (e.g. corner_FR)
        mapping_evidence="customer report: system and region named, no part",
    )
    return ro, [op]


# ------------------------------------------------------------------ customer-safe views
_FRIENDLY = {
    "BLOCKED": "Waiting on something before work can continue",
    "DISRUPTED": "Re-planning after a delay",
    "AT_RISK": "Running close to your promised time",
    "UNKNOWN": "Waiting for an update from the workshop",
    "ON_TRACK": "On schedule",
    "COMPLETED": "Ready for pickup",
}


def _owned(snap: RooftopSnapshot, ro_id: str, scope: str | None) -> RepairOrder:
    ro = next((r for r in snap.repair_orders if r.ro_id == ro_id), None)
    if ro is None or scope is None or ro.vehicle_token != scope:
        raise EntityNotFoundError(f"Repair order {ro_id} not found for this vehicle.")  # same answer for "not yours" and "missing"
    return ro


def _hhmm(m: int | None) -> str:
    return "--:--" if m is None else f"{(m // 60) % 24:02d}:{m % 60:02d}"


def vehicle_summary(snap: RooftopSnapshot, scope: str | None) -> dict[str, Any]:
    st = ro_statuses(snap)
    mine = [r for r in snap.repair_orders if scope is not None and r.vehicle_token == scope]
    return {
        "vehicle_label": mine[0].vehicle_label if mine else "Toyota Supra A80 (representative asset)",
        "asset_id": "supra_a80",
        "now_min": snap.now_min,
        "repair_orders": [{"ro_id": r.ro_id, "concern": r.concern, "status": st[r.ro_id].status, "status_text": _FRIENDLY[st[r.ro_id].status]} for r in mine],
        "examples": list(EXAMPLES),
    }


def customer_ro(snap: RooftopSnapshot, ro_id: str, scope: str | None) -> dict[str, Any]:
    ro = _owned(snap, ro_id, scope)
    st = ro_statuses(snap)[ro_id]
    comps = {c["component_id"]: c for c in load_manifest()["components"]}
    ops = [o for o in snap.operations if o.ro_id == ro_id]
    parts_ready = {p.part_id: p.ready_at_min for p in snap.parts}
    replanning = st.status in ("DISRUPTED", "BLOCKED")  # the current schedule is broken: never show its times to the driver
    finish = None if replanning else (max((o.end_min for o in ops if o.end_min is not None), default=None) if all(o.end_min is not None for o in ops) else None)
    steps: list[dict[str, Any]] = [{"key": "in", "title": "Checked in", "state": "done", "time_min": None}]
    parts: list[dict[str, Any]] = []
    focus: dict[str, Any] = {"assembly_id": None, "component_ids": [], "mapping_state": "UNRESOLVED"}
    for o in ops:
        for r in o.required_parts:
            ready = parts_ready.get(r.part_id, r.eta_p90_min)
            desc = (o.description or "").removeprefix("Replace ").strip()
            name = desc[:1].upper() + desc[1:] if desc else "Replacement part"
            parts.append({"name": name, "ready_at_min": ready, "ready": ready is not None and ready <= snap.now_min})
            steps.append(
                {
                    "key": f"p-{o.op_id}",
                    "title": "Part arrives" if not (ready is not None and ready <= snap.now_min) else "Part ready",
                    "state": "done" if ready is not None and ready <= snap.now_min else "waiting",
                    "time_min": ready,
                }
            )
        state = {"COMPLETED": "done", "IN_PROGRESS": "now"}.get(o.state.value, "todo")
        shown = None if (replanning and o.state == OperationState.PENDING) else o.start_min
        steps.append({"key": o.op_id, "title": o.description or "Workshop job", "state": state, "time_min": shown, "finding": o.finding})
    # hologram focus: the open job with an exact part first, then any located open job, then the last exact part
    located = [o for o in ops if o.mapping_state != "UNRESOLVED"]
    open_loc = [o for o in located if o.state != OperationState.COMPLETED]
    pick = next((o for o in open_loc if o.mapping_state == "EXACT_PART"), None) or (open_loc[-1] if open_loc else None)
    pick = pick or next((o for o in reversed(located) if o.mapping_state == "EXACT_PART"), None)
    if pick is not None:
        known = [c for c in pick.component_ids if c in comps]
        asm = (
            comps[known[0]]["assembly_id"]
            if known
            else {"engine": "engine_bay", "electrical": "engine_bay"}.get(pick.mapping_system or "", pick.mapping_system)
        )
        focus = {"assembly_id": asm, "component_ids": known if pick.mapping_state == "EXACT_PART" else [], "mapping_state": pick.mapping_state}
    done = st.status == "COMPLETED"
    steps.append({"key": "out", "title": "Ready for pickup", "state": "done" if done else "todo", "time_min": finish})
    late_part = next((p for p in parts if not p["ready"]), None)
    if done:
        message = "Your car is ready. Here's what we did."
    elif replanning:
        cause = (
            f"Parts for '{late_part['name'].lower()}' now arrive at {_hhmm(late_part['ready_at_min'])}. "
            if late_part
            else "Something changed in the workshop. "
        )
        message = f"{cause}Your service team is re-planning; your new time appears here once it's confirmed. Your promised time is {_hhmm(ro.promise_min)}."
    elif finish is None:
        message = f"We're still planning the rest of your visit. Your promised time is {_hhmm(ro.promise_min)}; we'll update you here."
    elif finish <= ro.promise_min:
        lead = f"Parts for '{late_part['name'].lower()}' arrive at {_hhmm(late_part['ready_at_min'])}. " if late_part else ""
        message = f"{lead}We expect to finish by {_hhmm(finish)}, before your promised {_hhmm(ro.promise_min)}."
    else:
        message = f"We now expect to finish at {_hhmm(finish)}, after your promised {_hhmm(ro.promise_min)}. Your advisor will contact you about options."
    return {
        "ro_id": ro.ro_id,
        "concern": ro.concern,
        "vehicle_label": ro.vehicle_label,
        "status": st.status,
        "status_text": _FRIENDLY[st.status],
        "message": message,
        "promise_min": ro.promise_min,
        "expected_finish_min": finish,
        "steps": steps,
        "parts": parts,
        "focus": focus,
        "now_min": snap.now_min,
    }


def handover(snap: RooftopSnapshot, ro_id: str, scope: str | None, *, committed_proposals: list[dict[str, Any]], audit_head: str | None) -> dict[str, Any]:
    ro = _owned(snap, ro_id, scope)
    ops = [o for o in snap.operations if o.ro_id == ro_id]
    if not ops or any(o.state != OperationState.COMPLETED for o in ops):
        return {"ro_id": ro_id, "ready": False, "message": "Your car is still being worked on. The handover summary appears when every job is closed."}
    comps = {c["component_id"]: c for c in load_manifest()["components"]}
    op_ids = {o.op_id for o in ops}
    touched = [p for p in committed_proposals if any((a.get("ro_id") == ro_id) or (a.get("op_id") in op_ids) for a in p.get("actions") or [])]
    replaced = [c for o in ops if o.mapping_state == "EXACT_PART" for c in o.component_ids if c in comps]
    asm = comps[replaced[0]]["assembly_id"] if replaced else None
    return {
        "ro_id": ro.ro_id,
        "ready": True,
        "concern": ro.concern,
        "work": [{"description": o.description, "finding": o.finding, "components": [comps[c]["label"] for c in o.component_ids if c in comps]} for o in ops],
        "replaced_component_ids": replaced,
        "assembly_id": asm,
        "finished_min": max(o.end_min or 0 for o in ops),
        "promise_min": ro.promise_min,
        "on_time": max(o.end_min or 0 for o in ops) <= ro.promise_min,
        "verification": (
            {"replanned": True, "checks": "C1–C7 passed", "proposal_hash": str(touched[-1]["proposal_hash"])[:16], "approved_by_role": "service manager"}
            if touched
            else {"replanned": False, "checks": "Closed by your technician in the dealership system"}
        ),
        "audit_head": (audit_head or "")[:16] or None,
    }
