"""Promise Network: a dealer group's spare capacity, offered at the moment a promise is made.

A single store can only promise what its own bays and technicians can do. A dealer group (Tekion's
largest customers run dozens of rooftops on one platform) often has a sister store a few kilometres away
with a free bay this afternoon. Only the DMS sees every store's live plan, so only the platform can offer it.

When the home store cannot promise the work today at 90 % (or only late in the day), Promise Network asks
every sister store that shares capacity the same question Promise Quote asks at home, with the drive time
added, and returns the options ranked by when the customer gets the car back.

Rules that make it safe to switch on:
  - read-only: nothing is booked; the advisor offers the option and the DMS creates the RO at the sister store;
  - no harm: a sister store is offered only if the job weakens none of its existing promises;
  - data-minimal: sister stores contribute a promise time and a drive time, never their customers or ROs;
  - opt-in: a store shares capacity only if its membership says so.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from pravex.domain.models import RooftopSnapshot
from pravex.services.confidence import ConfidenceModel
from pravex.services.promise_quote import JobSpec, quote_promise

ROAD_FACTOR = 1.3  # road distance / straight-line distance in a city
CITY_KMH = 30.0
HANDOVER_MIN = 10  # keys, paperwork, driver back
MAX_DRIVE_MIN = 40
_HOME_KEYS = ("same_day", "options", "recommended", "planned_finish_min", "existing_promises_affected", "reason", "based_on", "calibrated")
MAX_SISTERS = 6  # only the nearest stores are quoted (and loaded), so a 300-rooftop group stays fast
PREFER_HOME_WITHIN_MIN = 45  # a sister option must give the car back this much earlier than the home promise
HOME_KEYS = (
    "same_day",
    "options",
    "recommended",
    "planned_finish_min",
    "existing_promises_affected",
    "reason",
    "based_on",
)


@dataclass(frozen=True)
class Store:
    rooftop_id: str
    display_name: str
    lat: float
    lon: float
    shares_capacity: bool = True


def drive_minutes(a: Store, b: Store) -> int:
    """Modelled city drive time between two stores (haversine x road factor at city speed + handover)."""
    r = 6371.0
    p1, p2 = math.radians(a.lat), math.radians(b.lat)
    dp, dl = p2 - p1, math.radians(b.lon - a.lon)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    km = 2 * r * math.asin(min(1.0, math.sqrt(h))) * ROAD_FACTOR
    return int(round(km / CITY_KMH * 60)) + HANDOVER_MIN


def _ninety(q: dict[str, Any]) -> int | None:
    rec = q.get("recommended")
    return None if not rec else rec.get("promise_min")


def network_quote(
    home: Store,
    home_snap: RooftopSnapshot,
    sisters: list[tuple[Store, RooftopSnapshot]],
    jobs: list[JobSpec],
    *,
    model: ConfidenceModel | None = None,
    arrival_min: int | None = None,
    max_drive_min: int = MAX_DRIVE_MIN,
    calibrations: dict[str, dict[float, float]] | None = None,
    max_sisters: int = MAX_SISTERS,
) -> dict[str, Any]:
    cals = calibrations or {}
    home_q = quote_promise(home_snap, jobs, model=model, arrival_min=arrival_min, calibration=cals.get(home.rooftop_id))
    home_promise = _ninety(home_q)
    options: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    nearest = sorted((x for x in sisters if x[0].rooftop_id != home.rooftop_id), key=lambda x: drive_minutes(home, x[0]))
    for k, (store, snap) in enumerate(nearest):
        if k >= max_sisters:
            skipped.append({"store": store.display_name, "why": "not among the nearest stores"})
            continue
        if not store.shares_capacity:
            skipped.append({"store": store.display_name, "why": "does not share capacity"})
            continue
        d = drive_minutes(home, store)
        if d > max_drive_min:
            skipped.append({"store": store.display_name, "why": f"{d} min away"})
            continue
        start = max(snap.now_min, home_snap.now_min, arrival_min or 0) + d
        q = quote_promise(snap, jobs, model=model, arrival_min=start, calibration=cals.get(store.rooftop_id))
        p = _ninety(q)
        if p is None:
            skipped.append({"store": store.display_name, "why": "no room today"})
            continue
        if q.get("existing_promises_affected"):
            skipped.append({"store": store.display_name, "why": "would weaken its own promises"})
            continue
        rec = q["recommended"]
        options.append(
            {
                "rooftop_id": store.rooftop_id,
                "store": store.display_name,
                "drive_min": d,
                "promise_min": p,
                "back_at_home_min": p + d,
                "p_on_time": rec.get("p_on_time"),
                "options": [{"confidence": o["confidence"], "promise_min": o["promise_min"]} for o in q["options"]],
            }
        )
    options.sort(key=lambda o: (o["back_at_home_min"], o["drive_min"]))
    if home_promise is not None and (not options or home_promise <= options[0]["back_at_home_min"] + PREFER_HOME_WITHIN_MIN):
        rec_out: dict[str, Any] = {"where": "home", "store": home.display_name, "promise_min": home_promise}
    elif options:
        o = options[0]
        rec_out = {
            "where": "sister",
            "store": o["store"],
            "rooftop_id": o["rooftop_id"],
            "promise_min": o["promise_min"],
            "back_at_home_min": o["back_at_home_min"],
            "drive_min": o["drive_min"],
        }
    else:
        rec_out = {"where": "tomorrow", "store": home.display_name, "promise_min": None}
    return {
        "home": {
            "store": home.display_name,
            **{k: home_q.get(k) for k in _HOME_KEYS},
        },
        "sisters": options,
        "not_offered": skipped,
        "recommendation": rec_out,
    }
