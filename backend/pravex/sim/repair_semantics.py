"""Synthetic repair semantics: concern / finding / correction, operation codes and component bindings.

Bindings follow the blueprint's resolution states (s11):
  EXACT_PART      confirmed operation code (+ part line when parts are needed) bound to component node(s)
  EXACT_ASSEMBLY  the operation names an assembly but not a replaceable sub-component
  SUBSYSTEM_ONLY  diagnosis / system-level work: no exact physical location
  UNRESOLVED      evidence missing or the vehicle asset cannot represent it
Variant choices use their own RNG stream, so the scheduling scenario is unchanged by this module.
"""

from __future__ import annotations

import random
from dataclasses import dataclass

from pravex.domain.models import MappingState

ASSET_ID = "supra_a80"
VEHICLE_LABEL = "Toyota Supra A80 (representative asset)"
CORNER_WORD = {"FL": "front-left", "FR": "front-right", "RL": "rear-left", "RR": "rear-right"}
SIDE_WORD = {"L": "left", "R": "right"}


@dataclass(frozen=True)
class Semantics:
    operation_code: str
    description: str
    finding: str | None
    components: tuple[str, ...]
    mapping_state: MappingState
    mapping_system: str | None
    evidence: str
    concern: str
    part_description: str | None = None


def _corner(rng: random.Random) -> str:
    return rng.choices(["FL", "FR", "RL", "RR"], weights=[0.32, 0.36, 0.16, 0.16])[0]


def for_job(job: str, rng: random.Random, *, has_part: bool) -> Semantics:
    part_ev = " + part line (fitment confirmed)" if has_part else ""
    if job == "brakes":
        c = _corner(rng)
        w = CORNER_WORD[c]
        v = rng.choices(["pads", "disc_pads", "caliper"], weights=[0.6, 0.3, 0.1])[0]
        if v == "pads":
            return Semantics(
                "BRK-PAD",
                f"Replace {w} brake pad set",
                f"{w.capitalize()} pads worn to 2 mm (limit 3 mm)",
                (f"brake_pad_inner_{c}", f"brake_pad_outer_{c}"),
                "EXACT_PART",
                "brakes",
                "operation BRK-PAD" + part_ev,
                f"Grinding noise from the {w} wheel when braking",
                "Brake pad set (pair)",
            )
        if v == "disc_pads":
            return Semantics(
                "BRK-ROT",
                f"Replace {w} brake disc and pads",
                f"{w.capitalize()} disc scored, below minimum thickness",
                (f"brake_disc_{c}", f"brake_pad_inner_{c}", f"brake_pad_outer_{c}"),
                "EXACT_PART",
                "brakes",
                "operation BRK-ROT" + part_ev,
                "Vibration through the pedal when braking",
                "Brake disc + pad set",
            )
        return Semantics(
            "BRK-CAL",
            f"Replace {w} brake caliper",
            f"{w.capitalize()} caliper piston seized",
            (f"brake_caliper_{c}",),
            "EXACT_PART",
            "brakes",
            "operation BRK-CAL" + part_ev,
            f"Vehicle pulls to the {w.split('-')[1]} when braking",
            "Brake caliper",
        )
    if job == "maintenance":
        v = rng.choices(["oil", "tyre", "lamp"], weights=[0.55, 0.32, 0.13])[0]
        if v == "tyre":
            c = _corner(rng)
            w = CORNER_WORD[c]
            return Semantics(
                "TYR-RPL",
                f"Replace {w} tyre",
                f"{w.capitalize()} tyre sidewall damage",
                (f"tyre_{c}",),
                "EXACT_PART",
                "wheels",
                "operation TYR-RPL" + part_ev,
                "Slow puncture warning",
                "Tyre 235/45 R17",
            )
        if v == "lamp":
            s = rng.choice(["L", "R"])
            return Semantics(
                "ELE-LMP",
                f"Replace {SIDE_WORD[s]} headlight unit",
                f"{SIDE_WORD[s].capitalize()} headlight lens cracked, moisture inside",
                (f"headlight_{s}",),
                "EXACT_PART",
                "electrical",
                "operation ELE-LMP" + part_ev,
                "Headlight fogging",
                "Headlight assembly",
            )
        return Semantics(
            "ENG-SVC",
            "Engine oil and filter service",
            None,
            (),
            "EXACT_ASSEMBLY",
            "engine_bay",
            "operation ENG-SVC names the engine assembly only",
            "Scheduled maintenance",
            "Oil filter + 5W-30 oil",
        )
    if job == "electrical":
        v = rng.choices(["alt", "window", "lamp"], weights=[0.4, 0.4, 0.2])[0]
        if v == "alt":
            return Semantics(
                "ELE-ALT",
                "Replace alternator",
                "Alternator output 12.1 V at idle",
                ("alternator",),
                "EXACT_PART",
                "electrical",
                "operation ELE-ALT" + part_ev,
                "Battery warning light",
                "Alternator (reman)",
            )
        if v == "window":
            s = rng.choice(["L", "R"])
            return Semantics(
                "BDY-REG",
                f"Replace {SIDE_WORD[s]} window regulator",
                f"{SIDE_WORD[s].capitalize()} regulator cable snapped",
                (f"door_glass_{s}", f"door_trim_panel_{s}"),
                "EXACT_PART",
                "body",
                "operation BDY-REG" + part_ev,
                f"{SIDE_WORD[s].capitalize()} window will not close",
                "Window regulator",
            )
        s = rng.choice(["L", "R"])
        return Semantics(
            "ELE-LMP",
            f"Replace {SIDE_WORD[s]} tail light",
            f"{SIDE_WORD[s].capitalize()} tail light circuit open",
            (f"taillight_{s}",),
            "EXACT_PART",
            "electrical",
            "operation ELE-LMP" + part_ev,
            "Tail light out",
            "Tail light assembly",
        )
    if job == "diagnosis":
        system = rng.choice(["engine", "brakes", "electrical"])
        concern = {"engine": "Engine noise at idle", "brakes": "Brake warning light", "electrical": "Intermittent no-start"}[system]
        return Semantics("DIAG", f"Diagnose {system} concern", None, (), "SUBSYSTEM_ONLY", system, "diagnostic job: system named, no part", concern)
    if job == "alignment":
        return Semantics("SUS-ALN", "Four-wheel alignment", None, (), "SUBSYSTEM_ONLY", "suspension", "alignment is axle/system level", "Pulling to one side")
    if job == "transmission":
        return Semantics(
            "DRV-TRN",
            "Transmission fluid service and inspection",
            None,
            (),
            "SUBSYSTEM_ONLY",
            "drivetrain",
            "drivetrain work: this asset has no separable gearbox",
            "Harsh gear changes",
        )
    # ev_service and anything the asset cannot represent
    return Semantics(
        "EV-SVC",
        "High-voltage battery service",
        None,
        (),
        "UNRESOLVED",
        "ev_energy",
        "vehicle asset has no EV traction module: location not confirmed",
        "EV range warning",
    )
