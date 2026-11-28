from __future__ import annotations

import hashlib
import json
import random
import statistics
from typing import Any

from app.services.dataset import generate_rooftop, load_config


def _bay_capable(bay: dict[str, Any], required: set[str]) -> bool:
    capabilities = set(bay.get("capabilities", []))
    equipment = set(bay.get("equipment", []))
    mapped_equipment = {
        "brakes": "brake-bleeder",
        "tyres": "tyre-machine",
        "electrical": "high-voltage-isolation",
        "diagnostics": "diagnostic",
    }
    for skill in required:
        equipment_name = mapped_equipment.get(skill)
        if equipment_name and skill not in capabilities and equipment_name not in equipment:
            return False
        if skill == "heavy" and skill not in capabilities:
            return False
    return True


def _schedule(state: dict[str, Any], policy: str) -> list[dict[str, Any]]:
    """Schedule jobs greedily using FIFO or earliest-due-date job ordering."""
    orders = [dict(order) for order in state["repair_orders"]]
    if policy == "FIFO":
        orders.sort(key=lambda order: (order["earliest_start_min"], order["id"]))
    elif policy == "EDD":
        orders.sort(key=lambda order: (order["promise_min"], order["id"]))
    else:
        raise ValueError("Unsupported baseline policy")

    technicians = state["technicians"]
    bays = state["bays"]
    technician_free = {tech["id"]: int(tech.get("available_from", 480)) for tech in technicians}
    bay_free = {bay["id"]: 480 for bay in bays}

    # Static resource attributes and eligibility are reused across orders.
    technician_profiles = [
        (tech, set(tech.get("skills", [])), set(tech.get("certifications", [])))
        for tech in technicians
    ]
    bay_profiles = [
        (bay, set(bay.get("capabilities", [])), set(bay.get("equipment", [])))
        for bay in bays
    ]
    technician_cache: dict[tuple[frozenset[str], frozenset[str]], list[dict[str, Any]]] = {}
    bay_cache: dict[tuple[frozenset[str], int], list[dict[str, Any]]] = {}
    mapped_equipment = {
        "brakes": "brake-bleeder",
        "tyres": "tyre-machine",
        "electrical": "high-voltage-isolation",
        "diagnostics": "diagnostic",
    }
    actions: list[dict[str, Any]] = []

    for order in orders:
        if order.get("status") in {"WAITING_PART", "AWAITING_APPROVAL"}:
            continue
        if order.get("physical_state") in {"BLOCKED", "MOVEMENT_REQUIRED"}:
            continue

        required_skills = frozenset(order.get("required_skills", []))
        required_certifications = frozenset(order.get("required_certifications", []))
        tech_key = (required_skills, required_certifications)
        eligible_techs = technician_cache.get(tech_key)
        if eligible_techs is None:
            eligible_techs = [
                tech
                for tech, skills, certifications in technician_profiles
                if required_skills.issubset(skills)
                and required_certifications.issubset(certifications)
                and int(tech.get("available_to", 1140)) > 480
            ]
            technician_cache[tech_key] = eligible_techs

        required_bay_capabilities = set(order.get("required_equipment", []))
        required_bay_capabilities |= required_skills.intersection(
            {"brakes", "tyres", "electrical", "diagnostics", "heavy"}
        )
        lift_capacity = int(order.get("required_lift_capacity_kg", 0))
        bay_key = (frozenset(required_bay_capabilities), lift_capacity)
        eligible_bays = bay_cache.get(bay_key)
        if eligible_bays is None:
            eligible_bays = []
            for bay, capabilities, equipment in bay_profiles:
                if not bay.get("online", True):
                    continue
                if lift_capacity > int(bay.get("lift_capacity_kg", 0)):
                    continue
                capable = True
                for skill in required_bay_capabilities:
                    equipment_name = mapped_equipment.get(skill)
                    if equipment_name and skill not in capabilities and equipment_name not in equipment:
                        capable = False
                        break
                    if skill == "heavy" and skill not in capabilities:
                        capable = False
                        break
                if capable:
                    eligible_bays.append(bay)
            bay_cache[bay_key] = eligible_bays

        if not eligible_techs or not eligible_bays:
            continue

        duration = int(order["duration_min"])
        order_day = int(order.get("day_index", 0))
        earliest_start = int(order["earliest_start_min"])
        best_candidate: tuple[int, str, str] | None = None
        for tech in eligible_techs:
            technician_id = tech["id"]
            technician_base = max(
                earliest_start,
                technician_free[technician_id],
                int(tech.get("available_from", 480)) + order_day * 1440,
            )
            day_end = int(tech.get("available_to", 1140)) + order_day * 1440
            if technician_base + duration > day_end:
                continue
            for bay in eligible_bays:
                bay_id = bay["id"]
                start = max(technician_base, bay_free[bay_id])
                if start + duration > day_end:
                    continue
                candidate = (start, technician_id, bay_id)
                if best_candidate is None or candidate < best_candidate:
                    best_candidate = candidate

        if best_candidate is None:
            continue
        start, technician_id, bay_id = best_candidate
        end = start + duration
        technician_free[technician_id] = end
        bay_free[bay_id] = end
        actions.append(
            {
                "repair_order_id": order["id"],
                "start_min": start,
                "end_min": end,
                "technician_id": technician_id,
                "bay_id": bay_id,
            }
        )
    return actions


def _metrics(state: dict[str, Any], actions: list[dict[str, Any]]) -> dict[str, float]:
    scheduled = {action["repair_order_id"]: action for action in actions}
    orders = state["repair_orders"]
    lateness = [
        max(0, int(scheduled[order["id"]]["end_min"]) - int(order["promise_min"]))
        for order in orders
        if order["id"] in scheduled
    ]
    priority_weights = {"CRITICAL": 10, "HIGH": 3, "NORMAL": 1}
    weighted_lateness = sum(
        max(
            0,
            int(scheduled[order["id"]]["end_min"]) - int(order["promise_min"]),
        )
        * priority_weights.get(order["priority"], 1)
        for order in orders
        if order["id"] in scheduled
    )
    scheduled_count = len(scheduled)
    unassigned_count = len(orders) - scheduled_count
    on_time_count = sum(
        1
        for order in orders
        if order["id"] in scheduled
        and scheduled[order["id"]]["end_min"] <= order["promise_min"]
    )
    day_count = max((int(order.get("day_index", 0)) for order in orders), default=0) + 1
    bay_utilisation = sum(
        action["end_min"] - action["start_min"] for action in actions
    ) / max(1, len(state["bays"]) * 660 * day_count) * 100
    original_start = {
        order["id"]: int(order["start_min"]) for order in orders
    }
    schedule_churn = sum(
        abs(action["start_min"] - original_start[action["repair_order_id"]])
        for action in actions
    )
    return {
        # These lateness metrics are deliberately for scheduled orders only.
        # Read alongside unassigned_orders and feasibility_pct to prevent gaming.
        "weighted_late_minutes": float(weighted_lateness),
        "total_late_minutes": float(sum(lateness)),
        "on_time_pct": round(on_time_count / max(1, len(orders)) * 100, 2),
        "scheduled_orders": float(scheduled_count),
        "unassigned_orders": float(unassigned_count),
        "feasibility_pct": round(scheduled_count / max(1, len(orders)) * 100, 2),
        "bay_utilization_pct": round(bay_utilisation, 2),
        "schedule_churn_minutes": float(schedule_churn),
    }


def _synthetic_seed_state(seed: int, base_config: dict[str, Any]) -> dict[str, Any]:
    config = {**base_config, "seed": seed}
    state = generate_rooftop(config)
    rng = random.Random(seed ^ 0x5A17)

    state["technicians"] = [dict(technician) for technician in state["technicians"]]
    state["bays"] = [dict(bay) for bay in state["bays"]]
    state["repair_orders"] = [dict(order) for order in state["repair_orders"]]

    for order in state["repair_orders"]:
        shift = rng.randint(-20, 40)
        order["earliest_start_min"] = max(
            480, int(order["earliest_start_min"]) + shift
        )
        order["start_min"] = order["earliest_start_min"]
        order["end_min"] = order["start_min"] + int(order["duration_min"])
        order["promise_min"] = max(
            480,
            int(order["promise_min"]) + rng.choice([-30, 0, 15, 45, 75]),
        )

    if seed % 3 == 0 and len(state["technicians"]) > 2:
        unavailable = rng.choice(state["technicians"])
        unavailable["available_to"] = 480
        disruption = {
            "type": "TECHNICIAN_ABSENCE",
            "resource_id": unavailable["id"],
        }
    elif seed % 3 == 1 and len(state["bays"]) > 2:
        offline = rng.choice(state["bays"])
        offline["online"] = False
        disruption = {"type": "BAY_OFFLINE", "resource_id": offline["id"]}
    else:
        disruption = {"type": "PROMISE_PRESSURE", "resource_id": None}
    state["disruption"] = disruption
    return state


def _aggregate(values: list[float]) -> dict[str, float | int]:
    ordered = sorted(values)
    return {
        "mean": round(statistics.mean(values), 2),
        "median": round(statistics.median(values), 2),
        "p90": round(
            ordered[min(len(ordered) - 1, int(0.9 * (len(ordered) - 1)))], 2
        ),
        "n": len(values),
    }


def run_benchmark(seeds: int = 30, seed_start: int = 20261127) -> dict[str, Any]:
    """Run paired deterministic FIFO/EDD baselines over reproducible synthetic seeds."""
    if seeds < 1 or seeds > 500:
        raise ValueError("seeds must be between 1 and 500")

    base_config = load_config()
    config_digest = hashlib.sha256(
        json.dumps(base_config, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    rows: list[dict[str, Any]] = []

    for offset in range(seeds):
        seed = seed_start + offset
        state = _synthetic_seed_state(seed, base_config)
        results: dict[str, Any] = {}
        for policy in ("FIFO", "EDD"):
            try:
                results[policy] = {
                    "status": "COMPLETE",
                    "metrics": _metrics(state, _schedule(state, policy)),
                }
            except Exception as exc:  # keep a failed run visible; do not hide its denominator
                results[policy] = {
                    "status": "ERROR",
                    "error": f"{type(exc).__name__}: {exc}",
                    "metrics": None,
                }
        rows.append(
            {"seed": seed, "disruption": state["disruption"], "results": results}
        )

    summary: dict[str, Any] = {}
    for policy in ("FIFO", "EDD"):
        valid_rows = [
            row for row in rows if row["results"][policy]["status"] == "COMPLETE"
        ]
        metric_names = (
            list(valid_rows[0]["results"][policy]["metrics"])
            if valid_rows
            else []
        )
        summary[policy] = {
            metric: _aggregate(
                [row["results"][policy]["metrics"][metric] for row in valid_rows]
            )
            for metric in metric_names
        }

    paired_rows = [
        row
        for row in rows
        if all(
            row["results"][policy]["status"] == "COMPLETE"
            for policy in ("FIFO", "EDD")
        )
    ]
    paired_differences: dict[str, Any] = {}
    paired_metric_names = (
        list(paired_rows[0]["results"]["FIFO"]["metrics"])
        if paired_rows
        else []
    )
    for metric in paired_metric_names:
        differences = [
            row["results"]["EDD"]["metrics"][metric]
            - row["results"]["FIFO"]["metrics"][metric]
            for row in paired_rows
        ]
        paired_differences[metric] = {
            "edd_minus_fifo_mean": round(statistics.mean(differences), 2),
            "median": round(statistics.median(differences), 2),
            "n": len(differences),
        }

    return {
        "benchmark_id": f"BLR-PAIRED-{seed_start}-{seeds}",
        "evidence": "SYNTHETIC — heuristic baselines only; not a solver-vs-solver claim",
        "seed_start": seed_start,
        "seed_count": seeds,
        "paired": True,
        "paired_completed_seed_count": len(paired_rows),
        "policies": ["FIFO", "EDD"],
        "metrics": summary,
        "config_sha256": config_digest,
        "engine_versions": {
            "benchmark": "pravex-fifo-edd/1.1.0",
            "python": "stdlib-random/statistics",
        },
        "solver_settings": {
            "heuristics": "deterministic earliest available qualified technician and capability-compatible bay",
            "tick_minutes": 5,
            "external_solver": False,
        },
        "paired_differences": paired_differences,
        "runs": rows,
        "limitations": [
            "Does not include CP-SAT results in this baseline comparison.",
            "Synthetic resource/repair-order mix is not a dealer sample.",
            "P90 is an empirical order statistic over generated seeds, not a population confidence interval.",
            "Weighted lateness is calculated for scheduled jobs only; interpret it with unassigned_orders and feasibility_pct.",
        ],
        "infeasible_or_partial_runs": {
            policy: sum(
                1
                for row in rows
                if row["results"][policy]["status"] == "COMPLETE"
                and row["results"][policy]["metrics"]["feasibility_pct"] < 100.0
            )
            for policy in ("FIFO", "EDD")
        },
        "error_runs": {
            policy: sum(
                1 for row in rows if row["results"][policy]["status"] == "ERROR"
            )
            for policy in ("FIFO", "EDD")
        },
    }
