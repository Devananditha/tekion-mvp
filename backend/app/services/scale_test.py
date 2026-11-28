from __future__ import annotations

import time
from typing import Any

from app.services.dataset import generate_scale_rooftop, validate_rooftop
from app.services.benchmark import _metrics, _schedule


def run_scale_test(order_count: int = 5000, seed: int = 20261128) -> dict[str, Any]:
    """Generate and evaluate a deterministic multi-day workload using bounded heuristics."""
    started = time.perf_counter()
    dataset = generate_scale_rooftop(order_count, seed)
    generation_seconds = time.perf_counter() - started
    validation_started = time.perf_counter()
    quality = validate_rooftop(dataset)
    validation_seconds = time.perf_counter() - validation_started
    if not quality["valid"]:
        raise ValueError(f"Generated dataset failed validation: {quality['errors'][:10]}")

    state = {
        "repair_orders": dataset["repair_orders"],
        "technicians": dataset["technicians"],
        "bays": dataset["bays"],
    }
    policy_results: dict[str, Any] = {}
    for policy in ("FIFO", "EDD"):
        run_started = time.perf_counter()
        actions = _schedule(state, policy)
        elapsed = time.perf_counter() - run_started
        metrics = _metrics(state, actions)
        policy_results[policy] = {
            "runtime_seconds": round(elapsed, 4),
            "scheduled_orders": int(metrics["scheduled_orders"]),
            "unassigned_orders": int(metrics["unassigned_orders"]),
            "feasibility_pct": metrics["feasibility_pct"],
            "weighted_late_minutes": int(metrics["weighted_late_minutes"]),
            "on_time_pct": metrics["on_time_pct"],
            "bay_utilization_pct": metrics["bay_utilization_pct"],
        }

    scheduled_ids = {
        action["repair_order_id"]
        for policy in ("FIFO", "EDD")
        for action in _schedule(state, policy)
    }
    blocked_status = sum(1 for row in dataset["repair_orders"] if row.get("status") in {"WAITING_PART", "AWAITING_APPROVAL"})
    blocked_physical = sum(1 for row in dataset["repair_orders"] if row.get("physical_state") in {"BLOCKED", "MOVEMENT_REQUIRED"})
    quality_unique = {
        "repair_order_ids": len({row["id"] for row in dataset["repair_orders"]}),
        "operation_ids": len({row["operation_id"] for row in dataset["repair_orders"]}),
        "vehicle_tokens": len({row["vehicle_token"] for row in dataset["repair_orders"]}),
    }
    all_days = [row["synthetic_case"]["day_index"] for row in dataset["repair_orders"]]
    concern_counts: dict[str, int] = {}
    status_counts: dict[str, int] = {}
    priority_counts: dict[str, int] = {}
    locality_counts: dict[str, int] = {}
    for row in dataset["repair_orders"]:
        concern_counts[row["concern"]] = concern_counts.get(row["concern"], 0) + 1
        status_counts[row["status"]] = status_counts.get(row["status"], 0) + 1
        priority_counts[row["priority"]] = priority_counts.get(row["priority"], 0) + 1
        locality_counts[row["locality"]] = locality_counts.get(row["locality"], 0) + 1

    return {
        "dataset_id": dataset["dataset_id"],
        "evidence": "SYNTHETIC — NOT DEALER OBSERVATIONS",
        "seed": seed,
        "generator_version": dataset["generator_version"],
        "dataset_sha256": dataset["dataset_sha256"],
        "counts": {
            "repair_orders": len(dataset["repair_orders"]),
            "technicians": len(dataset["technicians"]),
            "bays": len(dataset["bays"]),
            "unique_repair_order_ids": quality_unique["repair_order_ids"],
            "unique_operation_ids": quality_unique["operation_ids"],
            "unique_vehicle_tokens": quality_unique["vehicle_tokens"],
            "operating_days": max(all_days, default=0) + 1,
        },
        "variation": {
            "concerns": concern_counts,
            "statuses": status_counts,
            "priorities": priority_counts,
            "localities": locality_counts,
        },
        "quality": quality,
        "timings": {
            "generation_seconds": round(generation_seconds, 4),
            "validation_seconds": round(validation_seconds, 4),
            "total_seconds": round(time.perf_counter() - started, 4),
        },
        "heuristic_evaluation": policy_results,
        "unassigned_reason_counts": {
            "waiting_part_or_approval": blocked_status,
            "physical_state_blocked_or_movement_required": blocked_physical,
            "remaining_capacity_or_resource_eligibility": max(0, order_count - len(scheduled_ids) - blocked_status - blocked_physical),
            "note": "Reason buckets are overlapping where one order has multiple blockers; the last bucket is an estimate based on the FIFO/EDD assigned union.",
        },
        "limitations": [
            "This tests data generation, uniqueness, validation, and FIFO/EDD heuristic scheduling; it does not prove CP-SAT handles 10,000 orders.",
            "The API's guarded commit path remains a compact canonical scenario and does not write 10,000-order datasets into operational state.",
            "The dataset is synthetic and designed to exercise different case mixes, statuses, priorities, shifts, and disruption pressure; dealer distributions require field validation.",
            "FIFO/EDD use deterministic greedy assignment and are not production scheduling recommendations.",
        ],
    }
