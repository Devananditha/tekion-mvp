from __future__ import annotations

import hashlib
import json
import random
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
CONFIG_PATH = ROOT / "data" / "bengaluru_rooftop_config.json"

def load_config(path: Path = CONFIG_PATH) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))

def generate_rooftop(config: dict[str, Any] | None = None) -> dict[str, Any]:
    """Create reproducible synthetic planning records; never reads or writes the DMS."""
    cfg = dict(config or load_config())
    seed = int(cfg["seed"])
    rng = random.Random(seed)
    locs = cfg["location"]["localities"]
    models = cfg["mix"]["vehicle_models"]
    priorities = cfg["mix"]["priorities"]
    durations = cfg["mix"]["operation_minutes"]
    technicians = []
    skill_sets = [
        (["service", "general"], ["basic"]), (["brakes", "general"], ["brake-certified"]),
        (["tyres", "general"], ["basic"]), (["electrical", "diagnostics"], ["high-voltage-safe"]),
        (["service", "electrical", "general"], ["basic"]), (["diagnostics", "brakes"], ["brake-certified"]),
    ]
    technician_count = int(cfg["rooftop"]["technician_count"])
    shift_templates = [(480, 1020), (540, 1080), (600, 1140), (480, 1140)]
    for i in range(technician_count):
        skills, certs = skill_sets[i % len(skill_sets)]
        available_from, available_to = shift_templates[i % len(shift_templates)]
        technicians.append({"id": f"BLR-T{i+1:04d}", "name": f"Technician {i+1:04d}",
            "skills": list(skills), "certifications": list(certs), "available_from": available_from,
            "available_to": available_to, "version": 1})
    bays = []
    for i in range(int(cfg["rooftop"]["bay_count"])):
        capabilities = ["standard", "service", "diagnostics"]
        equipment = ["diagnostic"]
        if i % 4 == 1: capabilities += ["brakes"]; equipment += ["brake-bleeder"]
        if i % 4 == 2: capabilities += ["tyres"]; equipment += ["tyre-machine"]
        if i % 4 == 3: capabilities += ["heavy", "electrical"]; equipment += ["high-voltage-isolation"]
        bays.append({"id":f"BLR-B{i+1:02d}","name":f"Bay {i+1:02d}","capabilities":capabilities,
            "lift_capacity_kg":5000 if "heavy" in capabilities else 3000,"equipment":equipment,"online":True,"version":1})
    orders=[]
    start_base=480
    concern_map = {
        "Periodic service": (skill_sets[0], [30, 60, 90]),
        "Brake inspection": (skill_sets[1], [45, 60, 75, 90]),
        "Tyre replacement": (skill_sets[2], [30, 45, 60]),
        "Electrical diagnosis": (skill_sets[3], [60, 75, 90, 120]),
        "Suspension check": (skill_sets[0], [45, 60, 90]),
        "Engine warning diagnosis": (skill_sets[4], [60, 90, 120]),
        "Battery and charging test": (skill_sets[3], [30, 45, 60]),
        "AC system inspection": (skill_sets[4], [45, 60, 90]),
        "Wheel alignment": (skill_sets[2], [30, 45, 60]),
        "Clutch and transmission inspection": (skill_sets[0], [75, 90, 120]),
        "Hybrid system safety check": (skill_sets[3], [60, 90, 120]),
    }
    concern_names = tuple(concern_map)
    day_minutes = 660
    priority_keys=list(priorities)
    priority_weights=list(priorities.values())
    for i in range(int(cfg["rooftop"]["repair_order_count"])):
        concern = rng.choice(concern_names)
        skills, certs = concern_map[concern][0]
        duration = int(rng.choice(concern_map[concern][1]))
        day_index = i // max(1, int(cfg["rooftop"].get("orders_per_day", 140)))
        day_offset = day_index * 1440
        earliest = start_base + day_offset + rng.randint(0, day_minutes - 1)
        start = earliest
        end = start + duration
        priority = rng.choices(priority_keys, weights=priority_weights, k=1)[0]
        promise = max(earliest, end + rng.choice([-90, -60, -30, -15, 0, 15, 30, 60, 90, 120]))
        technician = technicians[rng.randrange(len(technicians))]
        bay = bays[rng.randrange(len(bays))]
        status = rng.choices(["SCHEDULED", "IN_PROGRESS", "WAITING_PART", "AWAITING_APPROVAL"], [0.78, 0.08, 0.09, 0.05], k=1)[0]
        equipment = []
        lift = rng.choices([2000, 3000, 4500], [0.76, 0.18, 0.06], k=1)[0]
        order_id = f"BLR-RO-{i+1:06d}"
        operation_id = f"BLR-OP-{i+1:06d}"
        required_parts = []
        if status == "WAITING_PART":
            required_parts = [f"PART-{rng.randrange(1, 51):03d}"]
        orders.append({"id": order_id, "vehicle_token": f"blr-veh-{rng.randrange(10**9):09d}-{i+1:06d}",
            "vehicle_model": rng.choice(models), "locality": rng.choice(locs), "concern": concern,
            "priority": priority, "promise_min": max(480 + day_offset, promise), "status": status,
            "operation_id": operation_id, "required_skills": list(skills), "required_certifications": list(certs),
            "required_equipment": equipment, "required_lift_capacity_kg": lift,
            "required_parts": required_parts, "duration_min": duration, "earliest_start_min": earliest,
            "start_min": start, "end_min": end, "technician_id": technician["id"], "bay_id": bay["id"],
            "day_index": day_index,
            "physical_state": rng.choices(["STABLE", "BLOCKED", "MOVEMENT_REQUIRED"], [0.94, 0.04, 0.02], k=1)[0],
            "version": 1, "evidence": "SYNTHETIC",
            "evidence_reason": "Generated from BLR-ROOFTOP-SYNTH-01 seed and config",
            "synthetic_case": {
                "day_index": day_index, "has_customer_waiting": rng.random() < 0.08,
                "has_warranty_flag": rng.random() < 0.07,
                "has_repeat_visit_flag": rng.random() < 0.04,
            }})
    payload={"dataset_id":cfg["dataset_id"],"generator_version":cfg["generator_version"],"seed":seed,
      "location":cfg["location"],"evidence_label":"SYNTHETIC DATA — DEMONSTRATION ONLY",
      "assumptions":cfg["assumptions"],"technicians":technicians,"bays":bays,"repair_orders":orders}
    encoded=json.dumps(payload,sort_keys=True,separators=(",",":" )).encode()
    payload["dataset_sha256"]=hashlib.sha256(encoded).hexdigest()
    return payload

def validate_rooftop(dataset: dict[str, Any]) -> dict[str, Any]:
    orders=dataset.get("repair_orders",[]); bays=dataset.get("bays",[]); techs=dataset.get("technicians",[])
    errors=[]
    if not orders: errors.append("NO_REPAIR_ORDERS")
    if len({o["id"] for o in orders}) != len(orders): errors.append("DUPLICATE_REPAIR_ORDER_ID")
    if len({o.get("operation_id") for o in orders}) != len(orders): errors.append("DUPLICATE_OPERATION_ID")
    if len({o.get("vehicle_token") for o in orders}) != len(orders): errors.append("DUPLICATE_VEHICLE_TOKEN")
    if len({b["id"] for b in bays}) != len(bays): errors.append("DUPLICATE_BAY_ID")
    if len({t["id"] for t in techs}) != len(techs): errors.append("DUPLICATE_TECHNICIAN_ID")
    tech_ids={t["id"] for t in techs}; bay_ids={b["id"] for b in bays}
    for o in orders:
        if int(o["duration_min"])<=0 or int(o["end_min"])<=int(o["start_min"]): errors.append(f"INVALID_DURATION:{o['id']}")
        if o["technician_id"] not in tech_ids: errors.append(f"UNKNOWN_TECHNICIAN:{o['id']}")
        if o["bay_id"] not in bay_ids: errors.append(f"UNKNOWN_BAY:{o['id']}")
        if o.get("evidence") != "SYNTHETIC": errors.append(f"MISSING_SYNTHETIC_LABEL:{o['id']}")
        if int(o.get("promise_min", 0)) < int(o.get("earliest_start_min", 0)):
            errors.append(f"PROMISE_BEFORE_START:{o['id']}")
    return {"valid":not errors,"errors":errors,"repair_orders":len(orders),"bays":len(bays),"technicians":len(techs),
      "evidence":"SYNTHETIC","dataset_sha256":dataset.get("dataset_sha256")}


def generate_scale_rooftop(order_count: int = 5000, seed: int = 20261128) -> dict[str, Any]:
    """Generate a multi-day synthetic service workload with unique IDs and varied cases."""
    if not 1 <= order_count <= 10000:
        raise ValueError("order_count must be between 1 and 10000")
    base = load_config()
    cfg = json.loads(json.dumps(base))
    cfg["dataset_id"] = f"BLR-ROOFTOP-SCALE-{order_count}"
    cfg["seed"] = int(seed)
    cfg["generator_version"] = "2.0.0"
    cfg["rooftop"]["repair_order_count"] = int(order_count)
    cfg["rooftop"]["technician_count"] = max(13, min(120, order_count // 45 + 1))
    cfg["rooftop"]["bay_count"] = max(8, min(60, order_count // 85 + 1))
    cfg["rooftop"]["orders_per_day"] = 140
    cfg["rooftop"]["workdays"] = 6
    return generate_rooftop(cfg)
