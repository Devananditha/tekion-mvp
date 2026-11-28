from __future__ import annotations

from collections import defaultdict, deque
import json
from pathlib import Path
import re
import statistics

import yaml

from app.datagen.generator import _bay_supports, compute_dataset_hash

ALLOWED_EVIDENCE_TAGS = frozenset({"OBSERVED", "DERIVED", "ASSUMPTION", "SYNTHETIC"})

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_PHONE_RE = re.compile(r"(?<!\w)(?:\+91[- ]?)?[6-9]\d{9}(?!\w)")
_PLATE_RE = re.compile(r"\b(?:KA|MH|DL|TN|AP|TS)\s?\d{2}\s?[A-Z]{1,2}\s?\d{4}\b")
_VIN_RE = re.compile(r"\b[A-HJ-NPR-Z0-9]{17}\b")


def _walk_evidence_tags(node, path: str = "") -> list[str]:
    missing: list[str] = []
    if isinstance(node, dict):
        if "value" in node or "base_low" in node or "median" in node or "share" in node or "p50_lead_min" in node:
            tag = node.get("evidence_tag")
            if tag not in ALLOWED_EVIDENCE_TAGS:
                missing.append(f"{path}: invalid or missing evidence_tag ({tag!r})")
        for k, v in node.items():
            if k in {"rooftop", "generator_version", "hero_scenario"} and k != "hero_scenario":
                continue
            missing.extend(_walk_evidence_tags(v, f"{path}.{k}" if path else k))
    return missing


def _iter_strings(node, path: str = ""):
    if isinstance(node, dict):
        for k, v in node.items():
            if k in {"dataset_hash", "config_hash", "snapshot_hash"}:
                continue
            yield from _iter_strings(v, f"{path}.{k}" if path else k)
    elif isinstance(node, list):
        for idx, v in enumerate(node):
            yield from _iter_strings(v, f"{path}[{idx}]")
    elif isinstance(node, str):
        yield path, node


def validate_config_evidence_tags(config: dict) -> list[str]:
    """Ensure every parameter section in config.yaml declares a valid evidence tag."""
    errors = _walk_evidence_tags(config)
    for required_section in ("operating_calendar", "throughput_and_mix", "disruption_model", "supply_lanes", "hero_scenario"):
        if required_section not in config:
            errors.append(f"Missing config section: {required_section}")
    return errors


def validate_sources_registry(path: Path) -> list[str]:
    """Validate data/sources.yaml required schema and offline honesty constraints."""
    errors: list[str] = []
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    sources = data.get("sources") or []
    if not sources:
        return ["sources.yaml has no sources"]

    required_keys = {
        "source_id",
        "title",
        "publisher",
        "url",
        "accessed",
        "period",
        "geography",
        "grain",
        "unit",
        "variables_used",
        "transformation",
        "licence_terms",
        "tier",
        "limitations",
    }
    seen_ids: set[str] = set()
    for src in sources:
        missing = required_keys - set(src.keys())
        if missing:
            errors.append(f"{src.get('source_id', '?')}: missing keys {sorted(missing)}")
        sid = src.get("source_id")
        if sid in seen_ids:
            errors.append(f"Duplicate source_id: {sid}")
        seen_ids.add(str(sid))
        if src.get("tier") not in {"A", "B", "C"}:
            errors.append(f"{sid}: invalid tier {src.get('tier')!r}")
        if "hyundai" in str(src.get("url", "")).lower():
            errors.append(f"{sid}: forbidden 404 hyundai URL referenced")
    return errors


def validate_fixture(fixture: dict) -> dict:
    """Run all W1 §7.6 data-quality checks on a Bengaluru generated day fixture."""
    errors: list[str] = []
    meta = fixture.get("metadata", {})
    currency = meta.get("currency")
    if currency != "INR":
        errors.append(f"Expected INR scenario currency, got {currency!r}")

    # Recompute dataset_hash for tamper-free reproducibility proof.
    expected_hash = compute_dataset_hash(fixture)
    if meta.get("dataset_hash") != expected_hash:
        errors.append("metadata.dataset_hash does not match recomputed canonical digest")

    if not meta.get("evidence_tags"):
        errors.append("metadata.evidence_tags missing")
    else:
        for k, tag in meta["evidence_tags"].items():
            if tag not in ALLOWED_EVIDENCE_TAGS:
                errors.append(f"Invalid metadata evidence tag {k}={tag!r}")

    # Single-currency scan: reject any USD money field in INR fixtures.
    for path, _ in _iter_strings(fixture):
        pass
    raw_dump = json.dumps(fixture)
    for bad_usd_field in ("gross_usd", "lateness_usd_per_min", "overtime_usd_per_min", '"USD"'):
        if bad_usd_field in raw_dump:
            errors.append(f"Mixed USD currency marker {bad_usd_field} inside INR fixture")

    # Zero PII scan.
    for path, text in _iter_strings(fixture):
        for pat_name, pat in (("email", _EMAIL_RE), ("phone", _PHONE_RE), ("plate", _PLATE_RE), ("vin", _VIN_RE)):
            if pat.search(text):
                errors.append(f"Potential PII ({pat_name}) at {path}: {text!r}")

    # Primary key uniqueness.
    techs = fixture.get("technicians", [])
    bays = fixture.get("bays", [])
    vehicles = fixture.get("vehicles", [])
    orders = fixture.get("repair_orders", [])
    operations = fixture.get("operations", [])
    parts = fixture.get("parts", {})
    stock = fixture.get("stock", [])
    offers = fixture.get("supplier_offers", [])
    disruptions = fixture.get("disruptions", [])

    def _check_unique(items: list[dict], key: str, label: str) -> dict[str, dict]:
        seen: dict[str, dict] = {}
        for row in items:
            pk = row.get(key)
            if not pk or pk in seen:
                errors.append(f"Duplicate or missing PK in {label}: {pk!r}")
            else:
                seen[pk] = row
        return seen

    tech_map = _check_unique(techs, "id", "technicians")
    bay_map = _check_unique(bays, "id", "bays")
    veh_map = _check_unique(vehicles, "vehicle_token", "vehicles")
    ro_map = _check_unique(orders, "id", "repair_orders")
    op_map = _check_unique(operations, "operation_id", "operations")
    _check_unique(stock, "stock_id", "stock")
    offer_map = _check_unique(offers, "supplier_id", "supplier_offers")
    _check_unique(disruptions, "event_id", "disruptions")

    # Calendar checks.
    cal = fixture.get("operating_calendar", {})
    open_min = int(cal.get("open_min", -1))
    close_min = int(cal.get("close_min", -1))
    if open_min < 0 or close_min <= open_min:
        errors.append(f"Invalid calendar window [{open_min}, {close_min})")
    if not cal.get("holidays"):
        errors.append("operating_calendar.holidays must be non-empty data")
    if cal.get("currency") != "INR":
        errors.append("operating_calendar must declare INR currency")

    # Stock & parts checks.
    stock_by_part = {s["part_id"]: s for s in stock}
    for pid, part in parts.items():
        if part.get("on_hand", -1) < 0 or part.get("min_stock", -1) < 0:
            errors.append(f"Negative stock on {pid}")
        if part.get("unit_cost_inr", -1) < 0:
            errors.append(f"Negative unit_cost_inr on {pid}")
        if pid not in stock_by_part:
            errors.append(f"Part {pid} missing stock record")
        if part.get("currency") != "INR":
            errors.append(f"Part {pid} currency is not INR")

    # RO FK, non-negative cost, and multi-op existence.
    ops_by_ro: dict[str, list[dict]] = defaultdict(list)
    for op in operations:
        ops_by_ro[op["repair_order_id"]].append(op)

    for ro_id, ro in ro_map.items():
        if ro["vehicle_token"] not in veh_map:
            errors.append(f"{ro_id}: missing vehicle FK {ro['vehicle_token']}")
        if ro["gross_inr"] < 0 or ro["lateness_inr_per_min"] < 0 or ro["duration_min"] <= 0:
            errors.append(f"{ro_id}: invalid cost or duration")
        if ro["currency"] != "INR":
            errors.append(f"{ro_id}: non-INR currency {ro.get('currency')!r}")
        if ro["start_min"] < ro["earliest_start_min"] or ro["end_min"] <= ro["start_min"]:
            errors.append(f"{ro_id}: invalid RO interval [{ro['start_min']}, {ro['end_min']})")
        if not ops_by_ro.get(ro_id):
            errors.append(f"{ro_id}: missing operations")
        if ro.get("category") != "periodic_service" and len(ops_by_ro.get(ro_id, [])) < 2:
            errors.append(f"{ro_id}: non-periodic repair order must have >= 2 chained operations")

    # Operation FK, capability/calendar checks, & acyclic DAG check (Kahn's algorithm).
    in_degree: dict[str, int] = {op_id: 0 for op_id in op_map}
    dependents: dict[str, list[str]] = defaultdict(list)

    for op_id, op in op_map.items():
        ro = ro_map.get(op["repair_order_id"])
        if not ro:
            errors.append(f"{op_id}: unknown repair_order_id {op['repair_order_id']}")
            continue
        tech = tech_map.get(op["technician_id"])
        bay = bay_map.get(op["bay_id"])
        if not tech:
            errors.append(f"{op_id}: unknown technician_id {op['technician_id']}")
        if not bay:
            errors.append(f"{op_id}: unknown bay_id {op['bay_id']}")
        if op["duration_min"] <= 0 or op["end_min"] - op["start_min"] != op["duration_min"]:
            errors.append(f"{op_id}: inconsistent duration_min")
        if op["start_min"] < open_min or op["end_min"] > close_min:
            errors.append(f"{op_id}: outside operating calendar [{open_min}, {close_min}]")
        if tech:
            if op["start_min"] < tech["available_from"] or op["end_min"] > tech["available_to"]:
                errors.append(f"{op_id}: outside tech {tech['id']} shift")
            if not set(op["required_skills"]).issubset(set(tech["skills"])):
                errors.append(f"{op_id}: tech {tech['id']} lacks skills {op['required_skills']}")
            if not set(op["required_certifications"]).issubset(set(tech["certifications"])):
                errors.append(f"{op_id}: tech {tech['id']} lacks certs {op['required_certifications']}")
        if bay:
            if not _bay_supports(bay, set(op["required_skills"])):
                errors.append(f"{op_id}: bay {bay['id']} lacks skill caps {op['required_skills']}")
            if int(bay["lift_capacity_kg"]) < int(op["required_lift_capacity_kg"]):
                errors.append(f"{op_id}: bay {bay['id']} lift < {op['required_lift_capacity_kg']}")
            if not set(op["required_equipment"]).issubset(set(bay["equipment"])):
                errors.append(f"{op_id}: bay {bay['id']} lacks equipment {op['required_equipment']}")
        for part_id in op.get("required_parts", []):
            if part_id not in parts:
                errors.append(f"{op_id}: unknown part {part_id}")
        for dep in op.get("dependencies", []):
            if dep == op_id or dep not in op_map:
                errors.append(f"{op_id}: invalid dependency {dep}")
            else:
                in_degree[op_id] += 1
                dependents[dep].append(op_id)
                if op["start_min"] < op_map[dep]["end_min"]:
                    errors.append(f"{op_id}: starts at {op['start_min']} before dependency {dep} ends at {op_map[dep]['end_min']}")

    q = deque([k for k, deg in in_degree.items() if deg == 0])
    visited = 0
    while q:
        cur = q.popleft()
        visited += 1
        for nxt in dependents[cur]:
            in_degree[nxt] -= 1
            if in_degree[nxt] == 0:
                q.append(nxt)
    if visited != len(op_map):
        errors.append("Operation dependency graph contains a cycle")

    # Verify zero baseline technician or bay double-booking (including immobilised bay holds).
    for resource_field, label in (("technician_id", "tech"), ("bay_id", "bay")):
        grouped_ivs: dict[str, list[tuple[int, int, str, str]]] = defaultdict(list)
        for op in operations:
            grouped_ivs[op[resource_field]].append(
                (int(op["start_min"]), int(op["end_min"]), op["operation_id"], op["repair_order_id"])
            )
        if label == "bay":
            for ro in orders:
                if ro.get("physical_state") == "IMMOBILISED" and ro.get("bay_occupied_since_min") is not None:
                    grouped_ivs[ro["bay_id"]].append(
                        (int(ro["bay_occupied_since_min"]), int(ro["end_min"]), f"{ro['id']}:LOCK", ro["id"])
                    )
        for res_id, ivs in grouped_ivs.items():
            ivs.sort()
            for a, b in zip(ivs, ivs[1:]):
                if b[0] < a[1] and not (a[3] == b[3] and (":LOCK" in a[2] or ":LOCK" in b[2])):
                    errors.append(f"Baseline {label} overlap on {res_id}: {a[2]} [{a[0]},{a[1]}) vs {b[2]} [{b[0]},{b[1]})")

    # Supplier offers & tagged staleness checks.
    stale_tagged_count = 0
    for sid, offer in offer_map.items():
        if offer.get("part_id") not in parts:
            errors.append(f"{sid}: unknown part FK {offer.get('part_id')}")
        if offer.get("freight_inr", -1) < 0 or offer.get("quantity", 0) <= 0:
            errors.append(f"{sid}: invalid freight or quantity")
        if offer.get("currency") != "INR":
            errors.append(f"{sid}: non-INR currency")
        if not (offer["eta_p10"] <= offer["eta_p50"] <= offer["eta_p90"]):
            errors.append(f"{sid}: invalid ETA quantiles {offer['eta_p10']}/{offer['eta_p50']}/{offer['eta_p90']}")
        if offer.get("staleness_tagged"):
            stale_tagged_count += 1
            if offer.get("fresh") is not False:
                errors.append(f"{sid}: staleness_tagged offer must have fresh=False")

    if stale_tagged_count < 1:
        errors.append("Controlled staleness check failed: zero staleness_tagged supplier offers found")

    # Distribution summary metrics for DATA_QUALITY_REPORT.md.
    mix_counts: dict[str, int] = defaultdict(int)
    for ro in orders:
        mix_counts[ro["category"]] += 1
    ro_durations = sorted(int(ro["duration_min"]) for ro in orders)
    chained_ros = sum(1 for ro_id in ro_map if len(ops_by_ro[ro_id]) >= 2)

    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "counts": {
            "technicians": len(techs),
            "bays": len(bays),
            "vehicles": len(vehicles),
            "repair_orders": len(orders),
            "operations": len(operations),
            "chained_multi_op_ros": chained_ros,
            "parts": len(parts),
            "stock_rows": len(stock),
            "supplier_offers": len(offers),
            "staleness_tagged_offers": stale_tagged_count,
            "disruptions": len(disruptions),
        },
        "distributions": {
            "ro_mix_counts": dict(mix_counts),
            "ro_duration_min": {
                "min": ro_durations[0] if ro_durations else 0,
                "median": statistics.median(ro_durations) if ro_durations else 0,
                "p90": ro_durations[int(0.9 * (len(ro_durations) - 1))] if ro_durations else 0,
                "max": ro_durations[-1] if ro_durations else 0,
            },
            "lane_etas": [
                {
                    "supplier_id": o["supplier_id"],
                    "lane": o["lane"],
                    "freight_inr": o["freight_inr"],
                    "lead_p10_min": o["lead_time_p10_min"],
                    "lead_p50_min": o["lead_time_p50_min"],
                    "lead_p90_min": o["lead_time_p90_min"],
                    "staleness_tagged": bool(o.get("staleness_tagged")),
                    "rejection_reasons": o.get("rejection_reasons", []),
                }
                for o in offers
            ],
        },
        "config_hash": meta.get("config_hash"),
        "dataset_hash": meta.get("dataset_hash"),
    }
