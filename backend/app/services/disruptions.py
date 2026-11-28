from __future__ import annotations

from dataclasses import dataclass
from typing import Any


SUPPORTED_DISRUPTION_TYPES = {
    "TECH_ABSENCE",
    "BAY_OUTAGE",
    "PARTS_DELAY",
    "WORKLOAD_SURGE",
    "RO_CANCELLED",
    "CUSTOMER_DELAY",
}


@dataclass(frozen=True)
class NormalizedDisruption:
    event_id: str
    disruption_type: str
    target_id: str
    start_min: int | None
    end_min: int | None
    new_ready_at: int | None
    observed_at_min: int | None
    active: bool
    raw: dict[str, Any]


def normalize_disruption(item: dict[str, Any], *, fail_on_malformed: bool = True) -> NormalizedDisruption:
    """Normalize a single disruption event from either legacy or advanced schema."""
    if not isinstance(item, dict):
        raise ValueError(f"MALFORMED_DISRUPTION: expected dict, got {type(item).__name__}")

    raw_type = item.get("type") or item.get("event_type")
    if not raw_type or not isinstance(raw_type, str):
        if fail_on_malformed:
            raise ValueError(f"MALFORMED_DISRUPTION: missing or invalid disruption type in {item}")
        return None

    dtype = raw_type.strip().upper()
    if dtype not in SUPPORTED_DISRUPTION_TYPES:
        if fail_on_malformed:
            raise ValueError(f"MALFORMED_DISRUPTION: unsupported disruption type {dtype!r}")
        return None

    event_id = str(item.get("event_id") or item.get("id") or f"EVT-{dtype}-{id(item)}")

    # Target resolution across legacy and synthetic schemas
    target = (
        item.get("target")
        or (item.get("technician_id") if dtype == "TECH_ABSENCE" else None)
        or (item.get("bay_id") if dtype == "BAY_OUTAGE" else None)
        or (item.get("part_id") if dtype == "PARTS_DELAY" else None)
        or (item.get("repair_order_id") if dtype in {"RO_CANCELLED", "CUSTOMER_DELAY"} else None)
        or item.get("resource_id")
    )
    if not target and dtype in {"TECH_ABSENCE", "BAY_OUTAGE", "PARTS_DELAY"}:
        if fail_on_malformed:
            raise ValueError(f"MALFORMED_DISRUPTION: missing target for {dtype} in {item}")
        return None

    target_id = str(target) if target is not None else ""

    # Time intervals resolution
    start_val = item.get("absent_from_min") if dtype == "TECH_ABSENCE" else (
        item.get("offline_from_min") if dtype == "BAY_OUTAGE" else item.get("start_min")
    )
    if start_val is None:
        start_val = item.get("from_min") or item.get("start_min")

    end_val = item.get("absent_to_min") if dtype == "TECH_ABSENCE" else (
        item.get("offline_to_min") if dtype == "BAY_OUTAGE" else item.get("end_min")
    )
    if end_val is None:
        end_val = item.get("to_min") or item.get("end_min")

    start_min = int(start_val) if start_val is not None else None
    end_min = int(end_val) if end_val is not None else None

    # Validate interval consistency if interval specified
    if start_min is not None and end_min is not None and end_min < start_min:
        if fail_on_malformed:
            raise ValueError(f"MALFORMED_DISRUPTION: negative interval [{start_min}, {end_min}) in {item}")
        return None

    # Parts delay specifics
    new_ready_val = item.get("new_ready_at") if dtype == "PARTS_DELAY" else None
    if new_ready_val is None and dtype == "PARTS_DELAY":
        new_ready_val = item.get("ready_at") or item.get("expected_delivery_min")
    new_ready_at = int(new_ready_val) if new_ready_val is not None else None

    # Observation and active flag
    obs_val = item.get("observed_at_min")
    observed_at_min = int(obs_val) if obs_val is not None else None
    active = bool(item.get("active", True))

    return NormalizedDisruption(
        event_id=event_id,
        disruption_type=dtype,
        target_id=target_id,
        start_min=start_min,
        end_min=end_min,
        new_ready_at=new_ready_at,
        observed_at_min=observed_at_min,
        active=active,
        raw=item,
    )


def normalize_disruptions(
    items: list[dict[str, Any]],
    *,
    fail_on_malformed: bool = False,
) -> list[NormalizedDisruption]:
    """Normalize a list of disruption records, rejecting or filtering malformed ones."""
    res: list[NormalizedDisruption] = []
    for it in items:
        norm = normalize_disruption(it, fail_on_malformed=fail_on_malformed)
        if norm is not None:
            res.append(norm)
    return res


def extract_resource_outage_windows(
    disruptions: list[dict[str, Any]],
    now_min: int | None = None,
) -> tuple[dict[str, list[tuple[int, int]]], dict[str, list[tuple[int, int]]]]:
    """Return tech_outages and bay_outages as dict of sorted (start, end) intervals."""
    tech_outages: dict[str, list[tuple[int, int]]] = {}
    bay_outages: dict[str, list[tuple[int, int]]] = {}

    for norm in normalize_disruptions(disruptions, fail_on_malformed=False):
        if not norm.active:
            continue
        if now_min is not None and norm.observed_at_min is not None and norm.observed_at_min > now_min:
            continue
        if norm.start_min is None or norm.end_min is None:
            continue

        interval = (norm.start_min, norm.end_min)
        if norm.disruption_type == "TECH_ABSENCE":
            tech_outages.setdefault(norm.target_id, []).append(interval)
        elif norm.disruption_type == "BAY_OUTAGE":
            bay_outages.setdefault(norm.target_id, []).append(interval)

    # Sort intervals for each resource
    for t in tech_outages:
        tech_outages[t].sort()
    for b in bay_outages:
        bay_outages[b].sort()

    return tech_outages, bay_outages
