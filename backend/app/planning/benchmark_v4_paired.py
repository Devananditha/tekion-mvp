from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
import time
from typing import Any

from app.datagen.generator import build_day, compute_config_hash, load_config
from app.planning.contracts import PlannerOptions, PlannerStrategy
from app.planning.service import RecoveryApplicationService
from app.services.ledger import orders_to_baseline_actions

DISRUPTION_FAMILIES: tuple[str, ...] = ("PARTS_DELAY", "TECH_ABSENCE", "BAY_OUTAGE")


def _build_snapshot_metrics(state: dict[str, Any], actions: list[dict[str, Any]]) -> dict[str, Any]:
    orders = {o["id"]: o for o in state.get("repair_orders", [])}
    by_ro: dict[str, list[dict[str, Any]]] = {}
    for a in actions:
        by_ro.setdefault(a["repair_order_id"], []).append(a)

    assigned_ros = len(by_ro)
    total_ros = len(orders)
    unassigned = total_ros - assigned_ros
    promises_met = 0
    eligible_promises = 0
    weighted_lateness = 0.0
    max_lateness = 0
    total_wait = 0
    makespan = 0

    for ro_id, ro in orders.items():
        ro_acts = by_ro.get(ro_id, [])
        if not ro_acts:
            continue
        eligible_promises += 1
        start_min = min(int(a["start_min"]) for a in ro_acts)
        end_min = max(int(a["end_min"]) for a in ro_acts)
        makespan = max(makespan, end_min)
        total_wait += max(0, start_min - int(ro.get("earliest_start_min", 480)))
        late = max(0, end_min - int(ro["promise_min"]))
        if late == 0:
            promises_met += 1
        weight = {"CRITICAL": 10.0, "HIGH": 3.0}.get(ro.get("priority"), 1.0)
        weighted_lateness += late * weight
        max_lateness = max(max_lateness, late)

    return {
        "recovered_jobs": assigned_ros,
        "unassigned_jobs": unassigned,
        "eligible_promises": eligible_promises,
        "promises_met": promises_met,
        "all_promises_met": unassigned == 0 and promises_met == eligible_promises and eligible_promises > 0,
        "weighted_lateness": round(weighted_lateness, 2),
        "max_lateness": max_lateness,
        "total_wait": total_wait,
        "makespan": makespan,
    }


def run_v4_paired_benchmark(
    *,
    seeds_per_family: int = 5,
    base_seed: int = 20261201,
    time_limit_sec: float = 2.0,
    jsonl_path: Path | None = None,
) -> dict[str, Any]:
    """Run baseline vs v4_ensemble through RecoveryApplicationService on identical snapshots."""
    t0 = time.perf_counter()
    cfg = load_config()
    service = RecoveryApplicationService()
    runs: list[dict[str, Any]] = []

    for fam_idx, family in enumerate(DISRUPTION_FAMILIES):
        fam_base = base_seed + fam_idx * 1000
        for offset in range(seeds_per_family):
            seed = fam_base + offset
            disrupted = build_day(
                seed=seed,
                disruption_family=family,
                scenario_id=f"BLR-V4-{family[:4]}-{offset + 1:02d}",
                config=cfg,
            )
            disrupted.setdefault("state_version", 1)
            snap = service.build_snapshot(
                tenant_id="tenant-demo",
                rooftop_id="roof-demo",
                state=disrupted,
                baseline_state=disrupted,
            )

            # Alternate execution order to reduce warm-cache bias
            strategies = (
                [PlannerStrategy.BASELINE, PlannerStrategy.V4_ENSEMBLE]
                if offset % 2 == 0
                else [PlannerStrategy.V4_ENSEMBLE, PlannerStrategy.BASELINE]
            )
            for strat in strategies:
                ev = service.evaluate(
                    deepcopy(snap),
                    PlannerOptions(
                        strategy=strat,
                        time_limit_sec=time_limit_sec,
                        total_time_limit_sec=max(time_limit_sec * 2.0, 2.0),
                        seed=seed,
                        allow_fallback=(strat != PlannerStrategy.BASELINE),
                    ),
                )
                cand = ev.candidate
                val = ev.validation
                m = _build_snapshot_metrics(disrupted, cand.assignments)
                is_fallback = cand.fallback_reason is not None
                runs.append(
                    {
                        "scenario_id": f"{family}-{seed}",
                        "disruption_family": family,
                        "seed": seed,
                        "planner": strat.value,
                        "actual_planner_id": cand.planner_id,
                        "planner_version": cand.planner_version,
                        "feasible": cand.feasible,
                        "verifier_valid": val.valid,
                        "all_promises_met": m["all_promises_met"],
                        "promises_met": m["promises_met"],
                        "eligible_promises": m["eligible_promises"],
                        "recovered_jobs": m["recovered_jobs"],
                        "unassigned_jobs": m["unassigned_jobs"],
                        "weighted_lateness": m["weighted_lateness"],
                        "max_lateness": m["max_lateness"],
                        "total_wait": m["total_wait"],
                        "makespan": m["makespan"],
                        "objective_breakdown": cand.objective_components,
                        "runtime_ms": cand.runtime_ms,
                        "timeout": cand.termination_reason == "TIME_LIMIT",
                        "fallback_used": is_fallback,
                        "fallback_reason": cand.fallback_reason,
                        "violations": val.violations,
                        "snapshot_hash": snap.snapshot_hash,
                        "validation_hash": val.validation_hash,
                    }
                )

    if jsonl_path is not None:
        jsonl_path.parent.mkdir(parents=True, exist_ok=True)
        with jsonl_path.open("w", encoding="utf-8") as fh:
            for row in runs:
                fh.write(json.dumps(row, sort_keys=True) + "\n")

    summary: dict[str, Any] = {}
    for strat in (PlannerStrategy.BASELINE.value, PlannerStrategy.V4_ENSEMBLE.value):
        s_rows = [r for r in runs if r["planner"] == strat]
        denom = len(s_rows)
        feasible_rows = [r for r in s_rows if r["feasible"] and r["verifier_valid"]]
        total_promises = sum(r["eligible_promises"] for r in s_rows)
        met_promises = sum(r["promises_met"] for r in s_rows)
        fallback_count = sum(1 for r in s_rows if r["fallback_used"])
        summary[strat] = {
            "denominator": denom,
            "verified_feasible_count": len(feasible_rows),
            "feasible_rate_pct": round((len(feasible_rows) / denom) * 100.0, 2) if denom else 0.0,
            "promise_adherence_pct": round((met_promises / total_promises) * 100.0, 2) if total_promises else 0.0,
            "fallback_count": fallback_count,
            "fallback_rate_pct": round((fallback_count / denom) * 100.0, 2) if denom else 0.0,
            "mean_runtime_ms": round(sum(r["runtime_ms"] for r in s_rows) / max(1, denom), 2),
        }

    return {
        "benchmark_id": "PRAVEX-V4-PAIRED-THROUGH-PORT",
        "evidence_label": "SYNTHETIC DATA — DEMONSTRATION ONLY",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "config_hash": compute_config_hash(cfg),
        "seeds_per_family": seeds_per_family,
        "total_scenarios": seeds_per_family * len(DISRUPTION_FAMILIES),
        "runtime_sec": round(time.perf_counter() - t0, 2),
        "summary": summary,
        "runs": runs,
    }
