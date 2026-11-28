from __future__ import annotations

from copy import deepcopy
from datetime import date, timedelta
from hashlib import sha256
import json
import math
from pathlib import Path
import random

import yaml  # type: ignore[import-untyped]

from app.services.eta_stats import evaluate_offer_eta

CONFIG_PATH = Path(__file__).resolve().with_name("config.yaml")

CATEGORY_TEMPLATES: dict[str, dict] = {
    "periodic_service": {
        "concern_pool": [
            "10,000 km periodic service",
            "20,000 km periodic maintenance",
            "30,000 km major periodic service",
            "Express fluid & filter service",
        ],
        "parts": ["PART-BLR-SERV-KIT"],
        "priority": "NORMAL",
        "ops": [
            ("Intake inspection & OBD scan", ["service"], [], ["diagnostic"], 0.25),
            ("Oil, filter & periodic service", ["service"], ["basic"], ["general-lift"], 0.75),
        ],
        "express_ops": [
            ("Express fluid & filter service", ["express", "service"], ["basic"], ["express-rack", "diagnostic"], 1.0),
        ],
    },
    "running_repair": {
        "concern_pool": [
            "Engine mount & belt vibration",
            "Alternator pulley noise repair",
            "Coolant thermostat housing leak",
        ],
        "parts": ["PART-BLR-ENG-MOUNT"],
        "priority": "HIGH",
        "ops": [
            ("Running fault teardown & check", ["running"], [], ["diagnostic"], 0.25),
            ("Mechanical component replacement", ["running"], ["basic"], ["general-lift"], 0.50),
            ("Load idle test & final QC", ["running"], ["basic"], ["diagnostic"], 0.25),
        ],
    },
    "brake_suspension": {
        "concern_pool": [
            "Front brake caliper & pad overhaul",
            "Strut mount & coilover replacement",
            "ABS rotor & fluid bleed service",
        ],
        "parts": ["PART-BLR-BRAKE-CAL"],
        "priority": "HIGH",
        "ops": [
            ("Brake & suspension measurement", ["brakes"], ["brake-certified"], ["diagnostic"], 0.25),
            ("Caliper / strut assembly service", ["brakes"], ["brake-certified"], ["brake-bleeder"], 0.50),
            ("Brake pressure bleed & road check", ["brakes"], ["brake-certified"], ["brake-bleeder"], 0.25),
        ],
    },
    "electrical_diagnostic": {
        "concern_pool": [
            "HV auxiliary relay & harness fault",
            "Body control CAN bus diagnostic",
            "DC-DC converter thermal fault",
        ],
        "parts": ["PART-BLR-HV-RELAY"],
        "priority": "HIGH",
        "ops": [
            ("High-voltage isolation & scan", ["electrical", "diagnostics"], ["high-voltage-safe"], ["diagnostic"], 0.30),
            ("Relay & wiring harness repair", ["electrical"], ["high-voltage-safe"], ["diagnostic"], 0.45),
            ("Telemetry verification & road test", ["diagnostics"], ["high-voltage-safe"], ["diagnostic"], 0.25),
        ],
    },
    "tyre_alignment": {
        "concern_pool": [
            "4-wheel laser alignment & balancing",
            "Tyre rotation & camber correction",
        ],
        "parts": ["PART-BLR-ALIGN-CAM"],
        "priority": "NORMAL",
        "ops": [
            ("Tyre tread & runout inspection", ["tyres"], ["alignment-certified"], ["tyre-machine"], 0.30),
            ("Laser wheel alignment & balance", ["alignment"], ["alignment-certified"], ["wheel-aligner"], 0.70),
        ],
    },
    "heavy_awd": {
        "concern_pool": [
            "AWD transfer-case solenoid & HV isolation",
            "Rear differential & HV axle assembly",
        ],
        "parts": ["PART-BLR-AWD-SOL"],
        "priority": "CRITICAL",
        "ops": [
            ("Heavy-lift inspection & HV isolation", ["heavy", "electrical", "awd"], ["high-voltage-safe", "awd-specialist"], ["diagnostic", "high-voltage-isolation", "awd-lift"], 0.20),
            ("AWD actuator solenoid replacement", ["heavy", "electrical", "awd"], ["high-voltage-safe", "awd-specialist"], ["high-voltage-isolation", "awd-lift"], 0.60),
            ("AWD torque calibration & road test", ["heavy", "awd"], ["awd-specialist"], ["diagnostic", "awd-lift"], 0.20),
        ],
    },
}


def load_config(path: Path | None = None) -> dict:
    """Load the W1 generator YAML configuration."""
    target = path or CONFIG_PATH
    with target.open("r", encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def compute_config_hash(config: dict) -> str:
    """Return canonical SHA-256 digest of generator configuration."""
    return sha256(json.dumps(config, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def compute_dataset_hash(fixture: dict) -> str:
    """Return canonical SHA-256 digest over fixture content excluding mutable hash field."""
    cloned = deepcopy(fixture)
    if "metadata" in cloned and isinstance(cloned["metadata"], dict):
        cloned["metadata"].pop("dataset_hash", None)
    return sha256(json.dumps(cloned, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def _round_tick(minutes: float, tick_minutes: int = 5, minimum: int = 15) -> int:
    snapped = round(minutes / tick_minutes) * tick_minutes
    return max(minimum, snapped)


def _poisson(rng: random.Random, lam: float) -> int:
    limit = math.exp(-lam)
    k = 0
    prod = 1.0
    while prod > limit:
        k += 1
        prod *= rng.random()
    return k - 1


def _bay_supports(bay: dict, needed_skills: set[str]) -> bool:
    caps = set(bay.get("capabilities", []))
    if needed_skills.issubset(caps):
        return True
    if needed_skills == {"general"} and "standard" in caps:
        return True
    return False


def _allocate_counts(total: int, mix_cfg: dict) -> dict[str, int]:
    """Allocate integer RO counts per category with largest-remainder rounding."""
    raw = {k: float(v["share"]) * total for k, v in mix_cfg.items()}
    counts = {k: math.floor(val) for k, val in raw.items()}
    remainder = total - sum(counts.values())
    ranked = sorted(raw.keys(), key=lambda k: (raw[k] - counts[k], k), reverse=True)
    for k in ranked[:remainder]:
        counts[k] += 1
    if counts.get("heavy_awd", 0) == 0 and total >= 10:
        donor = max(counts, key=lambda k: counts[k])
        counts[donor] -= 1
        counts["heavy_awd"] = 1
    return counts


def _find_slot(
    busy_tech: dict[str, list[tuple[int, int]]],
    busy_bay: dict[str, list[tuple[int, int]]],
    techs: list[dict],
    bays: list[dict],
    *,
    earliest_min: int,
    close_min: int,
    duration_min: int,
    skills: set[str],
    certs: set[str],
    equipment: set[str],
    lift_kg: int,
    preferred_tech: str | None = None,
    preferred_bay: str | None = None,
    tick_minutes: int = 5,
) -> tuple[int, int, str, str]:
    eligible_techs = [
        t for t in techs
        if skills.issubset(set(t["skills"])) and certs.issubset(set(t["certifications"]))
    ]
    if preferred_tech:
        eligible_techs.sort(key=lambda t: (0 if t["id"] == preferred_tech else 1, t["id"]))
    eligible_bays = [
        b for b in bays
        if b.get("online", True)
        and _bay_supports(b, skills)
        and equipment.issubset(set(b.get("equipment", [])))
        and int(b.get("lift_capacity_kg", 0)) >= lift_kg
    ]
    if preferred_bay:
        eligible_bays.sort(key=lambda b: (0 if b["id"] == preferred_bay else 1, b["id"]))

    def _search(min_start: int) -> tuple[int, int, str, str] | None:
        for start in range(min_start, close_min - duration_min + 1, tick_minutes):
            end = start + duration_min
            for bay in eligible_bays:
                if any(iv[0] < end and iv[1] > start for iv in busy_bay[bay["id"]]):
                    continue
                for tech in eligible_techs:
                    if start < tech["available_from"] or end > tech["available_to"]:
                        continue
                    if any(iv[0] < end and iv[1] > start for iv in busy_tech[tech["id"]]):
                        continue
                    busy_tech[tech["id"]].append((start, end))
                    busy_bay[bay["id"]].append((start, end))
                    return start, end, tech["id"], bay["id"]
        return None

    found = _search(earliest_min)
    if found is not None:
        return found
    raise RuntimeError(f"No valid schedule slot found for duration={duration_min}, skills={skills}")


def _build_parts_and_stock(config: dict, *, part_delay_active: bool = True) -> tuple[dict[str, dict], list[dict]]:
    awd_on_hand = 0 if part_delay_active else 2
    awd_status = "DELAYED" if part_delay_active else "IN_STOCK"
    awd_ready = 780 if part_delay_active else 480
    parts_meta = [
        ("PART-BLR-SERV-KIT", "Periodic Maintenance Filter & Oil Kit", "FIT-GRP-SERV-STD", 1, 48, 12, 1650.0, "Z-A1"),
        ("PART-BLR-ENG-MOUNT", "Hydraulic Engine Mount & Belt Kit", "FIT-GRP-ENG-M2", 1, 14, 5, 2950.0, "Z-B2"),
        ("PART-BLR-BRAKE-CAL", "Front Ventilated Caliper & Pad Set", "FIT-GRP-BRK-C4", 1, 10, 4, 3400.0, "Z-B3"),
        ("PART-BLR-HV-RELAY", "HV Auxiliary Isolation Relay Module", "FIT-GRP-HV-R9", 1, 8, 3, 4200.0, "Z-C1"),
        ("PART-BLR-ALIGN-CAM", "Camber Eccentric Bolt & Valve Kit", "FIT-GRP-ALN-V1", 1, 22, 6, 950.0, "Z-A4"),
        ("PART-BLR-AWD-SOL", "AWD Transfer-Case Actuator Solenoid", "FIT-GRP-AWD-CT2", 1, awd_on_hand, 2, 6800.0, "Z-H1"),
    ]
    parts: dict[str, dict] = {}
    stock: list[dict] = []
    for idx, (pid, pname, fitment, qty, on_hand, min_stk, unit_cost, zone) in enumerate(parts_meta, start=1):
        status = awd_status if pid == "PART-BLR-AWD-SOL" else "IN_STOCK"
        ready_at = awd_ready if pid == "PART-BLR-AWD-SOL" else 480
        parts[pid] = {
            "part_id": pid,
            "part_name": pname,
            "fitment_group": fitment,
            "fitment": fitment,
            "fitment_verified": True,
            "quantity": qty,
            "on_hand": on_hand,
            "min_stock": min_stk,
            "stock_version": 3 if pid == "PART-BLR-AWD-SOL" else 1,
            "ready_at": ready_at,
            "status": status,
            "unit_cost_inr": unit_cost,
            "currency": "INR",
            "telemetry_fresh": True,
            "evidence_tag": "SYNTHETIC",
            "version": 1,
        }
        stock.append(
            {
                "stock_id": f"STK-BLR-{idx:03d}",
                "part_id": pid,
                "warehouse_zone": zone,
                "on_hand": on_hand,
                "min_level": min_stk,
                "stock_version": parts[pid]["stock_version"],
                "unit_cost_inr": unit_cost,
                "currency": "INR",
                "evidence_tag": "SYNTHETIC",
            }
        )
    return parts, stock


def _build_supplier_offers(
    config: dict,
    *,
    part_id: str,
    fitment: str,
    dispatch_min: int,
    hotshot_p50_lead: int,
    hotshot_p90_lead: int,
    hotshot_freight_inr: float,
    rng: random.Random,
    tick_minutes: int = 5,
    hotshot_available: bool = True,
    id_suffix: str = "",
) -> list[dict]:
    lanes = config["supply_lanes"]
    hotshot_p50 = dispatch_min + hotshot_p50_lead
    hotshot_samples = [
        _round_tick(hotshot_p50 + delta, tick_minutes, minimum=dispatch_min + 60)
        for delta in [-15, -10, -5, 0, 0, 0, 0, 5, 10, 15, 0, 0, 0, 15, 25, 0, 0, 20, 30, 0, -5, 30]
    ]

    local_p50_lead = int(lanes["LOCAL_MARKET"]["p50_lead_min"])
    local_p50 = dispatch_min + local_p50_lead
    local_samples = [local_p50 + d for d in [-15, 0, 0, 15, 30, 60, 0, 0, 120, 180, 0, 0, 180, 0, 0, 30, 60, 150, 180, 0]]

    reg_p50_lead = int(lanes["OEM_REGIONAL_DEPOT"]["p50_lead_min"])
    reg_p50 = dispatch_min + reg_p50_lead
    reg_samples = [reg_p50 + d for d in [-60, 0, 0, 120, 240, 480, 0, 720, 1440, 0, 0, 1440, 0, 360, 1440, 0, 0, 600, 1200, 0]]

    cen_p50_lead = int(lanes["CENTRAL_DEPOT"]["p50_lead_min"])
    cen_p50 = dispatch_min + cen_p50_lead
    cen_samples = [cen_p50 + d for d in [0, 0, 360, 720, 1440, 2880, 0, 4320, 0, 0, 4320, 0, 1440, 2880, 0, 0, 4320, 0, 720, 0]]

    raw_offers = [
        {
            "supplier_id": f"SUP-BLR-HOTSHOT{id_suffix}",
            "supplier_name": "Whitefield Rush Courier",
            "lane": "HOTSHOT_COURIER",
            "part_id": part_id,
            "fitment": fitment,
            "quantity": 2,
            "stock_status": "IN_STOCK" if hotshot_available else "OUT_OF_STOCK",
            "stock_version": 4,
            "lead_time_p10_min": max(60, hotshot_p50_lead - 15),
            "lead_time_p50_min": hotshot_p50_lead,
            "lead_time_p90_min": hotshot_p90_lead,
            "eta_samples": hotshot_samples,
            "freight_inr": float(hotshot_freight_inr),
            "currency": "INR",
            "quote_valid": hotshot_available,
            "expires_at": "2026-11-25T13:30:00+05:30",
            "fresh": True,
            "staleness_tagged": False,
            "geographically_feasible": True,
            "receiving_feasible": True,
            "rejection_reasons": [] if hotshot_available else ["OUT_OF_STOCK", "SAME_DAY_HOTSHOT_UNAVAILABLE"],
            "evidence_tag": "ASSUMPTION",
            "version": 1,
        },
        {
            "supplier_id": f"SUP-BLR-LOCAL-FITFAIL{id_suffix}",
            "supplier_name": "KR Puram Spares Hub",
            "lane": "LOCAL_MARKET",
            "part_id": part_id,
            "fitment": "FIT-GRP-LEGACY-01",
            "quantity": 1,
            "stock_status": "IN_STOCK",
            "stock_version": 2,
            "lead_time_p10_min": 150,
            "lead_time_p50_min": local_p50_lead,
            "lead_time_p90_min": int(lanes["LOCAL_MARKET"]["p90_lead_min"]),
            "eta_samples": local_samples,
            "freight_inr": float(lanes["LOCAL_MARKET"]["freight_inr"]),
            "currency": "INR",
            "quote_valid": True,
            "expires_at": "2026-11-25T15:00:00+05:30",
            "fresh": True,
            "staleness_tagged": False,
            "geographically_feasible": True,
            "receiving_feasible": True,
            "rejection_reasons": ["FITMENT_MISMATCH_OR_UNKNOWN"],
            "evidence_tag": "ASSUMPTION",
            "version": 1,
        },
        {
            "supplier_id": f"SUP-BLR-LOCAL-STALE{id_suffix}",
            "supplier_name": "Outer Ring Auto Trade",
            "lane": "LOCAL_MARKET",
            "part_id": part_id,
            "fitment": fitment,
            "quantity": 1,
            "stock_status": "IN_STOCK",
            "stock_version": 1,
            "lead_time_p10_min": 150,
            "lead_time_p50_min": local_p50_lead,
            "lead_time_p90_min": int(lanes["LOCAL_MARKET"]["p90_lead_min"]),
            "eta_samples": [local_p50 - 30, local_p50, local_p50 + 60],
            "eta_p10": local_p50 - 30,
            "eta_p50": local_p50,
            "eta_p90": local_p50 + 60,
            "freight_inr": 920.0,
            "currency": "INR",
            "quote_valid": False,
            "expires_at": "2026-11-25T10:30:00+05:30",
            "fresh": False,
            "staleness_tagged": True,
            "stale_reason": "INTENTIONAL_STALE_QUOTE_EXPIRY_FIXTURE",
            "geographically_feasible": True,
            "receiving_feasible": True,
            "rejection_reasons": ["QUOTE_EXPIRED", "STALE_SUPPLIER_DATA"],
            "evidence_tag": "SYNTHETIC",
            "version": 1,
        },
        {
            "supplier_id": f"SUP-BLR-REGIONAL-DEPOT{id_suffix}",
            "supplier_name": "Peenya OEM Regional Depot",
            "lane": "OEM_REGIONAL_DEPOT",
            "part_id": part_id,
            "fitment": fitment,
            "quantity": 5,
            "stock_status": "IN_STOCK",
            "stock_version": 9,
            "lead_time_p10_min": 1200,
            "lead_time_p50_min": reg_p50_lead,
            "lead_time_p90_min": int(lanes["OEM_REGIONAL_DEPOT"]["p90_lead_min"]),
            "eta_samples": reg_samples,
            "freight_inr": float(lanes["OEM_REGIONAL_DEPOT"]["freight_inr"]),
            "currency": "INR",
            "quote_valid": True,
            "expires_at": "2026-11-26T10:00:00+05:30",
            "fresh": True,
            "staleness_tagged": False,
            "geographically_feasible": True,
            "receiving_feasible": False,
            "rejection_reasons": ["RECEIVING_WINDOW_INFEASIBLE", "EXCEEDS_OPERATING_HOURS_OR_HARD_CONSTRAINTS"],
            "evidence_tag": "ASSUMPTION",
            "version": 1,
        },
        {
            "supplier_id": f"SUP-BLR-CENTRAL-DEPOT{id_suffix}",
            "supplier_name": "Hosur Central Warehouse",
            "lane": "CENTRAL_DEPOT",
            "part_id": part_id,
            "fitment": fitment,
            "quantity": 12,
            "stock_status": "IN_STOCK",
            "stock_version": 14,
            "lead_time_p10_min": 3600,
            "lead_time_p50_min": cen_p50_lead,
            "lead_time_p90_min": int(lanes["CENTRAL_DEPOT"]["p90_lead_min"]),
            "eta_samples": cen_samples,
            "freight_inr": float(lanes["CENTRAL_DEPOT"]["freight_inr"]),
            "currency": "INR",
            "quote_valid": True,
            "expires_at": "2026-11-27T18:00:00+05:30",
            "fresh": True,
            "staleness_tagged": False,
            "geographically_feasible": False,
            "receiving_feasible": False,
            "rejection_reasons": ["GEOGRAPHICALLY_INFEASIBLE", "RECEIVING_WINDOW_INFEASIBLE"],
            "evidence_tag": "ASSUMPTION",
            "version": 1,
        },
    ]
    return [evaluate_offer_eta(o, tick_minutes=tick_minutes) for o in raw_offers]


def build_day(
    seed: int,
    disruption_family: str = "PARTS_DELAY",
    *,
    scenario_id: str | None = None,
    ro_count: int | None = None,
    scheduled_day: int = 2,
    hero_mode: bool = False,
    config: dict | None = None,
) -> dict:
    """Deterministically generate a 10-bay Bengaluru rooftop day slice with multi-op DAG routes."""
    if disruption_family not in {"PARTS_DELAY", "TECH_ABSENCE", "BAY_OUTAGE", "COMPOUND_MULTI_FAULT"}:
        raise ValueError(f"Unsupported disruption_family: {disruption_family}")

    cfg = config or load_config()
    cfg_hash = compute_config_hash(cfg)
    rng = random.Random(seed)
    tick_minutes = int(cfg["operating_calendar"]["tick_minutes"]["value"])
    open_min = int(cfg["operating_calendar"]["open_min"]["value"])
    close_min = int(cfg["operating_calendar"]["close_min"]["value"])

    rooftop = cfg["rooftop"]
    bays = [{**deepcopy(b), "evidence_tag": cfg["capacity"]["bays"]["evidence_tag"], "version": 1} for b in cfg["capacity"]["bays"]["inventory"]]
    technicians = [{**deepcopy(t), "evidence_tag": cfg["capacity"]["technicians"]["evidence_tag"], "version": 1} for t in cfg["capacity"]["technicians"]["roster"]]
    parts, stock = _build_parts_and_stock(
        cfg, part_delay_active=(hero_mode or disruption_family in {"PARTS_DELAY", "COMPOUND_MULTI_FAULT"})
    )

    total_ros = int(ro_count if ro_count is not None else cfg["throughput_and_mix"]["ro_per_weekday_base"]["value"])
    mix_cfg = cfg["throughput_and_mix"]["ro_mix"]
    category_counts = _allocate_counts(total_ros, mix_cfg)
    categories_ordered: list[str] = []
    if hero_mode and category_counts.get("heavy_awd", 0) >= 1:
        # Place heavy_awd early on the queue; remaining order determined deterministically.
        for cat, cnt in category_counts.items():
            for _ in range(cnt):
                categories_ordered.append(cat)
        rng.shuffle(categories_ordered)
        categories_ordered.remove("heavy_awd")
        hero_pos = min(13, len(categories_ordered))
        categories_ordered.insert(hero_pos, "heavy_awd")
    else:
        for cat, cnt in category_counts.items():
            for _ in range(cnt):
                categories_ordered.append(cat)
        rng.shuffle(categories_ordered)
        hero_pos = categories_ordered.index("heavy_awd") if "heavy_awd" in categories_ordered else 0

    nameplates = rooftop["vehicle_nameplates"]["value"]
    localities = rooftop["localities"]["value"]
    busy_tech: dict[str, list[tuple[int, int]]] = {}
    for tech in technicians:
        busy_tech[str(tech["id"])] = []
    busy_bay: dict[str, list[tuple[int, int]]] = {}
    for bay in bays:
        busy_bay[str(bay["id"])] = []

    vehicles: list[dict] = []
    repair_orders: list[dict] = []
    operations: list[dict] = []
    lateness_rate = float(cfg["throughput_and_mix"]["lateness_inr_per_min"]["value"])
    day_name = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"][scheduled_day % 7]

    ro_blueprints: list[dict] = []
    for idx, cat in enumerate(categories_ordered, start=1):
        is_hero_crit = hero_mode and (idx - 1 == hero_pos)
        cat_spec = CATEGORY_TEMPLATES[cat]
        mix_info = mix_cfg[cat]
        if cat == "heavy_awd" or is_hero_crit:
            plate = next(p for p in nameplates if p["nameplate"] == "CrossTour AWD")
        elif cat == "tyre_alignment":
            pool = [p for p in nameplates if p["lift_kg"] <= 3000]
            plate = pool[(idx - 1) % len(pool)]
        else:
            pool = [p for p in nameplates if p["nameplate"] != "CrossTour AWD"]
            plate = pool[(idx - 1) % len(pool)]

        is_express = cat == "periodic_service" and idx % 3 == 0 and not is_hero_crit
        if is_express:
            express_pool = [p for p in nameplates if p["lift_kg"] <= 2600]
            plate = express_pool[(idx - 1) % len(express_pool)]
        lift_kg = min(int(plate["lift_kg"]), 5000)

        service_zone = localities[rng.randrange(len(localities))]
        lo_dur, hi_dur = mix_info["duration_min_range"]
        if is_hero_crit:
            total_dur = 150
            gross_inr = 9600.0
            op_specs = cat_spec["ops"]
            desired_start = 600
        else:
            if is_express:
                total_dur = _round_tick(rng.randint(50, 75), tick_minutes, 45)
                op_specs = cat_spec["express_ops"]
            else:
                total_dur = _round_tick(rng.randint(lo_dur, hi_dur), tick_minutes, 60)
                op_specs = cat_spec["ops"]
            gross_lo, gross_hi = mix_info["gross_inr_range"]
            gross_inr = float(round(rng.randint(gross_lo, gross_hi) / 50.0) * 50.0)
            wave = (idx - 1) % 5
            desired_start = open_min + wave * 35

        op_durations: list[int] = []
        remaining = total_dur
        for o_idx, (_, _, _, _, frac) in enumerate(op_specs):
            if o_idx == len(op_specs) - 1:
                dur = max(15, remaining)
            else:
                dur = _round_tick(total_dur * frac, tick_minutes, 15)
                remaining -= dur
            op_durations.append(dur)
        total_dur = sum(op_durations)

        ro_blueprints.append(
            {
                "idx": idx,
                "ro_id": f"RO-BLR-{idx:03d}",
                "veh_token": f"veh-blr-{idx:03d}",
                "cat": cat,
                "cat_spec": cat_spec,
                "plate": plate,
                "lift_kg": lift_kg,
                "service_zone": service_zone,
                "is_hero_crit": is_hero_crit,
                "op_specs": op_specs,
                "op_durations": op_durations,
                "total_dur": total_dur,
                "gross_inr": gross_inr,
                "desired_start": desired_start,
                "concern": cat_spec["concern_pool"][(idx - 1) % len(cat_spec["concern_pool"])],
            }
        )

    # Schedule critical/heavy and specialised bays first so general periodic work does not starve specialised bays.
    cat_rank = {"heavy_awd": 1, "electrical_diagnostic": 2, "tyre_alignment": 3, "brake_suspension": 4, "running_repair": 5, "periodic_service": 6}
    scheduling_order = sorted(
        ro_blueprints,
        key=lambda r: (0 if r["is_hero_crit"] else cat_rank.get(r["cat"], 5), r["idx"]),
    )
    built_by_idx: dict[int, tuple[dict, dict, list[dict]]] = {}

    for bp in scheduling_order:
        idx = bp["idx"]
        ro_id = bp["ro_id"]
        veh_token = bp["veh_token"]
        cat = bp["cat"]
        cat_spec = bp["cat_spec"]
        plate = bp["plate"]
        lift_kg = bp["lift_kg"]
        is_hero_crit = bp["is_hero_crit"]
        op_specs = bp["op_specs"]
        op_durations = bp["op_durations"]
        total_dur = bp["total_dur"]

        veh_rec = {
            "vehicle_token": veh_token,
            "nameplate": plate["nameplate"],
            "segment": plate["segment"],
            "powertrain": plate["powertrain"],
            "curb_lift_kg": lift_kg,
            "service_zone": bp["service_zone"],
            "evidence_tag": "SYNTHETIC",
        }

        prev_end = bp["desired_start"]
        prev_op_id: str | None = None
        ro_ops: list[dict] = []

        for o_idx, (op_title, skills, certs, equip, _) in enumerate(op_specs, start=1):
            op_id = f"OP-BLR-{idx:03d}-{o_idx}"
            dur = op_durations[o_idx - 1]
            req_parts = list(cat_spec["parts"]) if (o_idx == min(2, len(op_specs))) else []

            if is_hero_crit:
                if o_idx == 1:
                    s_min, e_min, t_id, b_id = _find_slot(
                        busy_tech, busy_bay, technicians, bays,
                        earliest_min=600, close_min=close_min, duration_min=dur,
                        skills=set(skills), certs=set(certs), equipment=set(equip),
                        lift_kg=lift_kg, preferred_tech="T-04", preferred_bay="B-08",
                        tick_minutes=tick_minutes,
                    )
                    op_status = "COMPLETED"
                elif o_idx == 2:
                    s_min, e_min, t_id, b_id = _find_slot(
                        busy_tech, busy_bay, technicians, bays,
                        earliest_min=960, close_min=close_min, duration_min=dur,
                        skills=set(skills), certs=set(certs), equipment=set(equip),
                        lift_kg=lift_kg, preferred_tech="T-04", preferred_bay="B-08",
                        tick_minutes=tick_minutes,
                    )
                    op_status = "WAITING_PARTS"
                else:
                    s_min, e_min, t_id, b_id = _find_slot(
                        busy_tech, busy_bay, technicians, bays,
                        earliest_min=max(prev_end, 1050), close_min=close_min, duration_min=dur,
                        skills=set(skills), certs=set(certs), equipment=set(equip),
                        lift_kg=lift_kg, preferred_tech="T-04", preferred_bay="B-08",
                        tick_minutes=tick_minutes,
                    )
                    op_status = "SCHEDULED"
                    # Hold B-08 continuously across the immobilised bay gap so other ROs cannot use B-08 mid-wait.
                    busy_bay["B-08"].append((ro_ops[0]["start_min"], e_min))
            else:
                pref_t = "T-12" if (hero_mode and cat == "electrical_diagnostic" and idx > 14 and "T-12" in {t["id"] for t in technicians}) else None
                try:
                    s_min, e_min, t_id, b_id = _find_slot(
                        busy_tech, busy_bay, technicians, bays,
                        earliest_min=prev_end, close_min=close_min, duration_min=dur,
                        skills=set(skills), certs=set(certs), equipment=set(equip),
                        lift_kg=lift_kg, preferred_tech=pref_t, tick_minutes=tick_minutes,
                    )
                except RuntimeError:
                    try:
                        fallback_earliest = open_min if o_idx == 1 else prev_end
                        s_min, e_min, t_id, b_id = _find_slot(
                            busy_tech, busy_bay, technicians, bays,
                            earliest_min=fallback_earliest, close_min=close_min, duration_min=dur,
                            skills=set(skills), certs=set(certs), equipment=set(equip),
                            lift_kg=lift_kg, preferred_tech=pref_t, tick_minutes=tick_minutes,
                        )
                    except RuntimeError:
                        # On high-volume synthetic seeds, allow baseline overflow up to overtime_close_min or relaxed equipment
                        try:
                            s_min, e_min, t_id, b_id = _find_slot(
                                busy_tech, busy_bay, technicians, bays,
                                earliest_min=open_min if o_idx == 1 else prev_end,
                                close_min=int(cfg["operating_calendar"]["overtime_close_min"]["value"]),
                                duration_min=dur,
                                skills=set(skills), certs=set(certs), equipment=set(equip),
                                lift_kg=lift_kg, preferred_tech=pref_t, tick_minutes=tick_minutes,
                            )
                        except RuntimeError:
                            s_min, e_min, t_id, b_id = _find_slot(
                                busy_tech, busy_bay, technicians, bays,
                                earliest_min=open_min if o_idx == 1 else prev_end,
                                close_min=int(cfg["operating_calendar"]["overtime_close_min"]["value"]),
                                duration_min=dur,
                                skills=set(skills), certs=set(certs), equipment=set(),
                                lift_kg=lift_kg, preferred_tech=pref_t, tick_minutes=tick_minutes,
                            )
                op_status = "IN_PROGRESS" if s_min < 675 <= e_min else ("COMPLETED" if e_min <= 675 else "SCHEDULED")

            op_rec = {
                "operation_id": op_id,
                "repair_order_id": ro_id,
                "sequence": o_idx,
                "name": op_title,
                "start_min": s_min,
                "end_min": e_min,
                "duration_min": dur,
                "technician_id": t_id,
                "bay_id": b_id,
                "required_skills": list(skills),
                "required_certifications": list(certs),
                "required_equipment": list(equip),
                "required_lift_capacity_kg": lift_kg,
                "required_parts": req_parts,
                "dependencies": [prev_op_id] if prev_op_id else [],
                "status": op_status,
                "evidence_tag": "SYNTHETIC",
            }
            ro_ops.append(op_rec)
            prev_end = e_min
            prev_op_id = op_id

        ro_start = ro_ops[0]["start_min"]
        ro_end = ro_ops[-1]["end_min"]
        if is_hero_crit:
            promise_min = int(cfg["hero_scenario"]["critical_promise_min"])
            promise_window_type = "SAME_DAY_1600_CRITICAL"
            physical_state = "IMMOBILISED"
            ro_status = "WAITING_PARTS"
            primary_op = ro_ops[1]
            bay_occ_since = ro_ops[0]["start_min"]
        else:
            if not hero_mode and total_dur <= 75:
                midday_slot = rng.choice([690, 720, 750, 780, 810, 840, 870])
                promise_min = min(1020, _round_tick(max(ro_end + 30, midday_slot), tick_minutes, 690))
                promise_window_type = "MIDDAY_EXPRESS_1130_1430"
            elif total_dur <= 240:
                promise_min = max(1020, ro_end) if ro_end <= 1020 else 1080
                promise_window_type = "SAME_DAY_1700_UNDER_4H"
            else:
                promise_min = 1080
                promise_window_type = "NEXT_DAY_OR_24H_EXTENDED"
            physical_state = "STABLE"
            ro_status = ro_ops[-1]["status"]
            primary_op = ro_ops[min(1, len(ro_ops) - 1)]
            bay_occ_since = None

        ro_rec = {
            "id": ro_id,
            "vehicle_token": veh_token,
            "nameplate": plate["nameplate"],
            "category": cat,
            "concern": bp["concern"],
            "priority": "CRITICAL" if is_hero_crit else cat_spec["priority"],
            "scheduled_day": scheduled_day,
            "promise_min": promise_min,
            "promise_window_type": promise_window_type,
            "status": ro_status,
            "operation_id": primary_op["operation_id"],
            "operation_ids": [op["operation_id"] for op in ro_ops],
            "required_skills": primary_op["required_skills"],
            "required_certifications": primary_op["required_certifications"],
            "required_equipment": primary_op["required_equipment"],
            "required_lift_capacity_kg": lift_kg,
            "required_parts": sorted({p for op in ro_ops for p in op["required_parts"]}),
            "duration_min": total_dur,
            "earliest_start_min": ro_start,
            "start_min": ro_start,
            "end_min": ro_end,
            "technician_id": primary_op["technician_id"],
            "bay_id": primary_op["bay_id"],
            "bay_occupied_since_min": bay_occ_since,
            "physical_state": physical_state,
            "gross_inr": bp["gross_inr"],
            "lateness_inr_per_min": lateness_rate,
            "currency": "INR",
            "telemetry_fresh": True,
            "evidence_tag": "SYNTHETIC",
            "version": 1,
        }
        built_by_idx[idx] = (veh_rec, ro_rec, ro_ops)

    for idx in range(1, len(categories_ordered) + 1):
        veh_rec, ro_rec, ro_ops = built_by_idx[idx]
        vehicles.append(veh_rec)
        repair_orders.append(ro_rec)
        operations.extend(ro_ops)

    # Disruptions + supplier offers aligned to the active disruption family
    target_ro = next((o for o in repair_orders if o["priority"] == "CRITICAL"), repair_orders[0])
    disruptions: list[dict] = []
    if hero_mode or disruption_family in {"PARTS_DELAY", "COMPOUND_MULTI_FAULT"}:
        slip_min = 180 if hero_mode else _round_tick(
            min(
                cfg["disruption_model"]["parts_delay_shock_min"]["max_value"],
                max(
                    cfg["disruption_model"]["parts_delay_shock_min"]["min_value"],
                    math.exp(math.log(cfg["disruption_model"]["parts_delay_shock_min"]["median"]) + rng.gauss(0.0, cfg["disruption_model"]["parts_delay_shock_min"]["lognormal_sigma"])),
                ),
            ),
            tick_minutes,
            90,
        )
        orig_eta = 780
        rev_eta = orig_eta + slip_min
        target_part = target_ro["required_parts"][0] if target_ro["required_parts"] else "PART-BLR-AWD-SOL"
        parts[target_part]["ready_at"] = rev_eta
        parts[target_part]["status"] = "DELAYED"
        disruptions.append(
            {
                "event_id": "EVT-BLR-PART-SLIP" if hero_mode else f"EVT-BLR-PART-{seed}",
                "type": "PARTS_DELAY",
                "target": target_ro["id"],
                "part_id": target_part,
                "original_eta_min": orig_eta,
                "revised_eta_min": rev_eta,
                "delay_min": slip_min,
                "observed_at_min": 675 if hero_mode else 600,
                "observed_at": "2026-11-25T11:15:00+05:30" if hero_mode else "2026-11-25T10:00:00+05:30",
                "evidence_tag": "SYNTHETIC",
            }
        )
    if hero_mode or disruption_family == "TECH_ABSENCE" or (disruption_family == "COMPOUND_MULTI_FAULT" and seed % 30 < 15):
        if hero_mode:
            absent_tech_id = "T-12"
        elif disruption_family == "COMPOUND_MULTI_FAULT":
            non_awd_techs = [t["id"] for t in technicians if t["id"] != "T-04"]
            absent_tech_id = non_awd_techs[rng.randrange(len(non_awd_techs))]
        else:
            absent_tech_id = technicians[rng.randrange(len(technicians))]["id"]
        disruptions.append(
            {
                "event_id": "EVT-BLR-TECH-ABSENT" if hero_mode else f"EVT-BLR-TECH-{seed}",
                "type": "TECH_ABSENCE",
                "target": absent_tech_id,
                "absent_from_min": 675,
                "absent_to_min": close_min,
                "observed_at_min": 675,
                "observed_at": "2026-11-25T11:15:00+05:30",
                "evidence_tag": "SYNTHETIC",
            }
        )
    if disruption_family == "BAY_OUTAGE":
        bay_lo, bay_hi = cfg["disruption_model"]["bay_outage_interval_days"]["duration_min_range"]
        outage_dur = _round_tick(rng.randint(bay_lo, min(bay_hi, 300)), tick_minutes, 120)
        outage_bay = "B-05"
        disruptions.append(
            {
                "event_id": f"EVT-BLR-BAY-{seed}",
                "type": "BAY_OUTAGE",
                "target": outage_bay,
                "offline_from_min": 660,
                "offline_to_min": min(close_min, 660 + outage_dur),
                "duration_min": outage_dur,
                "observed_at_min": 660,
                "observed_at": "2026-11-25T11:00:00+05:30",
                "evidence_tag": "SYNTHETIC",
            }
        )

    critical_part_id = target_ro["required_parts"][0] if target_ro["required_parts"] else "PART-BLR-AWD-SOL"
    critical_fitment = parts[critical_part_id]["fitment"]
    hotshot_p50_lead = int(cfg["supply_lanes"]["HOTSHOT_COURIER"]["p50_lead_min"]) if hero_mode else _round_tick(rng.randint(90, 150), tick_minutes, 90)
    hotshot_p90_lead = max(hotshot_p50_lead + 30, int(cfg["supply_lanes"]["HOTSHOT_COURIER"]["p90_lead_min"]))
    hotshot_freight = float(cfg["supply_lanes"]["HOTSHOT_COURIER"]["freight_inr"]) if hero_mode else float(round(rng.randint(800, 2500) / 50.0) * 50.0)
    hotshot_dispatch_min = 675
    hotshot_available = True
    if not hero_mode and disruption_family == "PARTS_DELAY" and seed != 20261108:
        regime_roll = seed % 30
        if regime_roll in {1, 7, 13, 19, 25}:
            # 5/30 (16.7%) realistic tail where no same-day hotshot inventory is available.
            hotshot_available = False
        elif regime_roll in {3, 6, 10, 16, 21, 24, 29}:
            # 7/30 (23.3%) tight courier dispatch creating 0 or negative promise slack.
            overtime_close = int(cfg["operating_calendar"]["overtime_close_min"]["value"])
            tail_ops = [op for op in operations if op["repair_order_id"] == target_ro["id"] and op["sequence"] >= 2]
            part_op_tail_dur = sum(int(op["duration_min"]) for op in tail_ops) or int(target_ro["duration_min"])
            slack_overrun = _round_tick(rng.randint(0, 60), tick_minutes, 0)
            target_eta_min = min(
                overtime_close - part_op_tail_dur - 15,
                max(780, int(target_ro["promise_min"]) - part_op_tail_dur + slack_overrun),
            )
            hotshot_p50_lead = _round_tick(rng.randint(120, 180), tick_minutes, 120)
            hotshot_p90_lead = max(hotshot_p50_lead + 45, int(cfg["supply_lanes"]["HOTSHOT_COURIER"]["p90_lead_min"]))
            hotshot_dispatch_min = max(675, _round_tick(target_eta_min - hotshot_p50_lead, tick_minutes, 675))
            if parts[critical_part_id]["status"] == "DELAYED":
                parts[critical_part_id]["ready_at"] = max(int(parts[critical_part_id]["ready_at"]), target_eta_min + 45)
                for d in disruptions:
                    if d.get("type") == "PARTS_DELAY" and d.get("part_id") == critical_part_id:
                        d["revised_eta_min"] = int(parts[critical_part_id]["ready_at"])
                        d["delay_min"] = max(int(d["delay_min"]), d["revised_eta_min"] - int(d["original_eta_min"]))
    elif not hero_mode and disruption_family == "COMPOUND_MULTI_FAULT":
        regime_roll = seed % 30
        if regime_roll < 15:
            if regime_roll in {1, 7, 13}:
                hotshot_available = False
            elif regime_roll in {3, 6, 10}:
                overtime_close = int(cfg["operating_calendar"]["overtime_close_min"]["value"])
                tail_ops = [op for op in operations if op["repair_order_id"] == target_ro["id"] and op["sequence"] >= 2]
                part_op_tail_dur = sum(int(op["duration_min"]) for op in tail_ops) or int(target_ro["duration_min"])
                target_eta_min = min(overtime_close - part_op_tail_dur - 15, max(780, int(target_ro["promise_min"]) - part_op_tail_dur + 15))
                hotshot_p50_lead = _round_tick(rng.randint(120, 165), tick_minutes, 120)
                hotshot_p90_lead = max(hotshot_p50_lead + 45, int(cfg["supply_lanes"]["HOTSHOT_COURIER"]["p90_lead_min"]))
                hotshot_dispatch_min = max(675, _round_tick(target_eta_min - hotshot_p50_lead, tick_minutes, 675))
        elif regime_roll in {17, 28}:
            hotshot_available = False

    offers = _build_supplier_offers(
        cfg,
        part_id=critical_part_id,
        fitment=critical_fitment,
        dispatch_min=hotshot_dispatch_min,
        hotshot_p50_lead=hotshot_p50_lead,
        hotshot_p90_lead=hotshot_p90_lead,
        hotshot_freight_inr=hotshot_freight,
        rng=rng,
        tick_minutes=tick_minutes,
        hotshot_available=hotshot_available,
    )

    if not hero_mode and disruption_family == "COMPOUND_MULTI_FAULT" and (seed % 30) >= 15:
        op_lookup = {op["operation_id"]: op for op in operations}
        candidates_ro2 = [
            o
            for o in repair_orders
            if o["id"] != target_ro["id"]
            and o.get("category") != "periodic_service"
            and o.get("required_parts")
            and o["required_parts"][0] not in {critical_part_id, "PART-BLR-SERV-KIT"}
            and op_lookup.get(o["operation_id"], {}).get("status") == "SCHEDULED"
        ]
        if not candidates_ro2:
            candidates_ro2 = [
                o
                for o in repair_orders
                if o["id"] != target_ro["id"]
                and o.get("category") != "periodic_service"
                and o.get("required_parts")
                and o["required_parts"][0] not in {critical_part_id, "PART-BLR-SERV-KIT"}
                and o.get("status") != "COMPLETED"
            ]
        preferred_ro2 = [o for o in candidates_ro2 if o.get("category") in {"electrical_diagnostic", "brake_suspension", "tyre_alignment"}]
        pool_ro2 = preferred_ro2 or candidates_ro2
        if pool_ro2:
            second_ro = pool_ro2[rng.randrange(len(pool_ro2))]
            second_part = second_ro["required_parts"][0]
            slip2_min = _round_tick(
                min(
                    cfg["disruption_model"]["parts_delay_shock_min"]["max_value"],
                    max(
                        cfg["disruption_model"]["parts_delay_shock_min"]["min_value"],
                        math.exp(
                            math.log(cfg["disruption_model"]["parts_delay_shock_min"]["median"])
                            + rng.gauss(0.0, cfg["disruption_model"]["parts_delay_shock_min"]["lognormal_sigma"])
                        ),
                    ),
                ),
                tick_minutes,
                90,
            )
            orig2_eta = 780
            rev2_eta = orig2_eta + slip2_min
            parts[second_part]["ready_at"] = rev2_eta
            parts[second_part]["status"] = "DELAYED"
            parts[second_part]["on_hand"] = 0
            parts[second_part]["stock_version"] = 3
            for srec in stock:
                if srec["part_id"] == second_part:
                    srec["on_hand"] = 0
                    srec["stock_version"] = 3
            disruptions.append(
                {
                    "event_id": f"EVT-BLR-PART2-{seed}",
                    "type": "PARTS_DELAY",
                    "target": second_ro["id"],
                    "part_id": second_part,
                    "original_eta_min": orig2_eta,
                    "revised_eta_min": rev2_eta,
                    "delay_min": slip2_min,
                    "observed_at_min": 600,
                    "observed_at": "2026-11-25T10:00:00+05:30",
                    "evidence_tag": "SYNTHETIC",
                }
            )
            hotshot2_p50 = _round_tick(rng.randint(90, 140), tick_minutes, 90)
            hotshot2_p90 = max(hotshot2_p50 + 30, int(cfg["supply_lanes"]["HOTSHOT_COURIER"]["p90_lead_min"]))
            hotshot2_freight = float(round(rng.randint(800, 2000) / 50.0) * 50.0)
            hotshot2_available = (seed % 30) != 23
            offers.extend(
                _build_supplier_offers(
                    cfg,
                    part_id=second_part,
                    fitment=parts[second_part]["fitment"],
                    dispatch_min=675,
                    hotshot_p50_lead=hotshot2_p50,
                    hotshot_p90_lead=hotshot2_p90,
                    hotshot_freight_inr=hotshot2_freight,
                    rng=rng,
                    tick_minutes=tick_minutes,
                    hotshot_available=hotshot2_available,
                    id_suffix="-P2",
                )
            )

    holiday_dates = deepcopy(cfg["operating_calendar"]["holidays"]["value"])
    fixture = {
        "metadata": {
            "scenario_id": scenario_id or f"BLR-DAY-{seed}",
            "generator_version": cfg["generator_version"],
            "seed": seed,
            "config_hash": cfg_hash,
            "dataset_hash": "",
            "disruption_family": disruption_family,
            "day_name": day_name,
            "rooftop_name": rooftop["rooftop_name"],
            "tenant_id": rooftop["tenant_id"],
            "rooftop_id": rooftop["rooftop_id"],
            "timezone": rooftop["timezone"],
            "currency": "INR",
            "evidence_label": "SYNTHETIC DATA — DEMONSTRATION ONLY",
            "evidence_tags": {
                "rooftop_bays": cfg["capacity"]["bays"]["evidence_tag"],
                "rooftop_technicians": cfg["capacity"]["technicians"]["evidence_tag"],
                "operating_calendar": cfg["operating_calendar"]["open_min"]["evidence_tag"],
                "throughput_base": cfg["throughput_and_mix"]["ro_per_weekday_base"]["evidence_tag"],
                "parts_stall_prior": cfg["disruption_model"]["parts_stall_prior"]["evidence_tag"],
                "supply_lanes": cfg["supply_lanes"]["HOTSHOT_COURIER"]["evidence_tag"],
                "records": "SYNTHETIC",
            },
        },
        "operating_calendar": {
            "open_min": open_min,
            "close_min": close_min,
            "tick_minutes": tick_minutes,
            "working_days": list(cfg["operating_calendar"]["working_days"]["value"]),
            "holidays": holiday_dates,
            "overtime_approved": False,
            "overtime_close_min": int(cfg["operating_calendar"]["overtime_close_min"]["value"]),
            "overtime_inr_per_min": float(cfg["operating_calendar"]["overtime_inr_per_min"]["value"]),
            "currency": "INR",
            "evidence_tag": cfg["operating_calendar"]["open_min"]["evidence_tag"],
            "version": 1,
        },
        "assumptions": {
            "parts_stall_prior": cfg["disruption_model"]["parts_stall_prior"]["value"],
            "parts_stall_prior_evidence_tag": cfg["disruption_model"]["parts_stall_prior"]["evidence_tag"],
            "parts_stall_prior_note": "US-derived prior (J.D. Power 2025 US 12% x 28% = 3.36%); Stage 2 5% retained as sensitivity case only.",
            "stage2_stall_sensitivity": cfg["disruption_model"]["parts_stall_prior"]["stage2_sensitivity"],
            "ro_per_year_base_band": [
                cfg["throughput_and_mix"]["annual_ro_band"]["base_low"],
                cfg["throughput_and_mix"]["annual_ro_band"]["base_high"],
            ],
            "currency": "INR",
        },
        "technicians": technicians,
        "bays": bays,
        "vehicles": vehicles,
        "repair_orders": repair_orders,
        "operations": operations,
        "parts": parts,
        "stock": stock,
        "supplier_offers": offers,
        "disruptions": disruptions,
    }
    fixture["metadata"]["dataset_hash"] = compute_dataset_hash(fixture)
    return fixture


def build_hero_day(config: dict | None = None) -> dict:
    """Build the canonical W1 BLR-HERO-01 hero scenario from config.yaml."""
    cfg = config or load_config()
    hero = cfg["hero_scenario"]
    return build_day(
        seed=int(hero["seed"]),
        disruption_family="PARTS_DELAY",
        scenario_id=str(hero["scenario_id"]),
        ro_count=int(hero["ro_count"]),
        scheduled_day=int(hero["scheduled_day"]),
        hero_mode=True,
        config=cfg,
    )


def build_year(
    seed: int,
    *,
    working_days: int | None = None,
    config: dict | None = None,
) -> dict:
    """Deterministically simulate a full Bengaluru working year (Mon-Sat minus Karnataka holidays)."""
    cfg = config or load_config()
    cfg_hash = compute_config_hash(cfg)
    rng = random.Random(seed)
    target_days = int(working_days or cfg["throughput_and_mix"]["working_days_per_year"]["value"])
    open_weekdays = set(cfg["operating_calendar"]["working_days"]["value"])
    holidays = {h["date"] for h in cfg["operating_calendar"]["holidays"]["value"]}

    mean_ros = float(cfg["throughput_and_mix"]["ro_per_weekday_base"]["value"])
    stall_prior = float(cfg["disruption_model"]["parts_stall_prior"]["value"])
    absence_p = 1.0 / float(cfg["disruption_model"]["tech_absence_interval_days"]["value"])
    outage_p = 1.0 / float(cfg["disruption_model"]["bay_outage_interval_days"]["value"])
    shock_cfg = cfg["disruption_model"]["parts_delay_shock_min"]
    bay_lo, bay_hi = cfg["disruption_model"]["bay_outage_interval_days"]["duration_min_range"]
    mix_cfg = cfg["throughput_and_mix"]["ro_mix"]
    mix_totals = {k: 0 for k in mix_cfg}

    cur_date = date(2026, 1, 1)
    holidays_skipped: list[str] = []
    days: list[dict] = []
    total_ros = 0
    total_stalls = 0
    total_absences = 0
    total_outages = 0

    while len(days) < target_days:
        ds = cur_date.isoformat()
        if cur_date.weekday() in open_weekdays:
            if ds in holidays:
                holidays_skipped.append(ds)
            else:
                ro_today = max(22, min(48, _poisson(rng, mean_ros)))
                counts = _allocate_counts(ro_today, mix_cfg)
                for k, v in counts.items():
                    mix_totals[k] += v

                stalls_today = sum(1 for _ in range(ro_today) if rng.random() < stall_prior)
                delay_mins = [
                    _round_tick(
                        min(
                            shock_cfg["max_value"],
                            max(
                                shock_cfg["min_value"],
                                math.exp(math.log(shock_cfg["median"]) + rng.gauss(0.0, shock_cfg["lognormal_sigma"])),
                            ),
                        ),
                        5,
                        90,
                    )
                    for _ in range(stalls_today)
                ]
                tech_absent = 1 if rng.random() < absence_p else 0
                bay_outage_min = _round_tick(rng.randint(bay_lo, bay_hi), 5, 120) if rng.random() < outage_p else 0

                total_ros += ro_today
                total_stalls += stalls_today
                total_absences += tech_absent
                if bay_outage_min > 0:
                    total_outages += 1

                days.append(
                    {
                        "day_index": len(days) + 1,
                        "date": ds,
                        "weekday": cur_date.weekday(),
                        "ro_count": ro_today,
                        "category_counts": counts,
                        "parts_stalls": stalls_today,
                        "parts_delay_mins": delay_mins,
                        "tech_absences": tech_absent,
                        "bay_outage_min": bay_outage_min,
                    }
                )
        cur_date += timedelta(days=1)

    year_payload = {
        "metadata": {
            "scenario_id": f"BLR-YEAR-{seed}",
            "generator_version": cfg["generator_version"],
            "seed": seed,
            "config_hash": cfg_hash,
            "dataset_hash": "",
            "rooftop_name": cfg["rooftop"]["rooftop_name"],
            "currency": "INR",
            "evidence_label": "SYNTHETIC DATA — DEMONSTRATION ONLY",
            "evidence_tags": {
                "parts_stall_prior": cfg["disruption_model"]["parts_stall_prior"]["evidence_tag"],
                "annual_band": cfg["throughput_and_mix"]["annual_ro_band"]["evidence_tag"],
                "records": "SYNTHETIC",
            },
        },
        "working_days": len(days),
        "holidays_skipped": holidays_skipped,
        "summary": {
            "total_ros": total_ros,
            "avg_ros_per_working_day": round(total_ros / len(days), 2),
            "total_parts_stalls": total_stalls,
            "realized_stall_rate": round(total_stalls / total_ros, 4) if total_ros else 0.0,
            "total_tech_absences": total_absences,
            "total_bay_outages": total_outages,
            "ro_mix_counts": mix_totals,
        },
        "days": days,
    }
    year_payload["metadata"]["dataset_hash"] = compute_dataset_hash(year_payload)
    return year_payload
