from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
from functools import lru_cache
import json
import math
import os
from pathlib import Path
import platform
import random
import statistics
import sys
import time
from typing import Any

import ortools

from app.datagen.generator import build_day, build_year, compute_config_hash, load_config
from app.services.baselines import run_baseline_comparison

DISRUPTION_FAMILIES: tuple[str, ...] = (
    "PARTS_DELAY",
    "TECH_ABSENCE",
    "BAY_OUTAGE",
    "COMPOUND_MULTI_FAULT",
)
PLANNER_NAMES: tuple[str, ...] = ("FIFO", "EDD", "CP_SAT_NO_SOURCING", "PRAVEX_INTEGRATED")


def _quantile_pct(values: list[float], q: float) -> float | None:
    if not values:
        return None
    s = sorted(values)
    idx = min(len(s) - 1, max(0, math.ceil(q * len(s)) - 1))
    return round(float(s[idx]), 2)


def _quantile_p90(values: list[float]) -> float | None:
    return _quantile_pct(values, 0.90)


def _metric_summary(values: list[float]) -> dict[str, float | int | None]:
    if not values:
        return {"mean": None, "median": None, "p90": None, "min": None, "max": None, "n": 0}
    return {
        "mean": round(float(statistics.mean(values)), 2),
        "median": round(float(statistics.median(values)), 2),
        "p90": _quantile_p90(values),
        "min": round(float(min(values)), 2),
        "max": round(float(max(values)), 2),
        "n": len(values),
    }


def _aggregate_family_planner(rows: list[dict], planner_name: str, denominator: int) -> dict[str, Any]:
    feasible_metrics: list[dict] = []
    infeasible_count = 0
    error_count = 0
    fallback_count = 0
    infeasible_seeds: list[int] = []

    for row in rows:
        p = row["planners"].get(planner_name, {})
        status = p.get("status")
        if status == "ERROR":
            error_count += 1
        elif status == "FEASIBLE" and p.get("metrics") is not None:
            feasible_metrics.append(p)
        else:
            infeasible_count += 1
            infeasible_seeds.append(row["seed"])
        if p.get("engine") == "DETERMINISTIC_FALLBACK":
            fallback_count += 1

    def _vals(key: str) -> list[float]:
        return [float(m["metrics"][key]) for m in feasible_metrics if m["metrics"].get(key) is not None]

    solve_times = [float(m["solve_time_ms"]) for m in feasible_metrics if m.get("solve_time_ms") is not None]

    return {
        "denominator_scenarios": denominator,
        "feasible_count": len(feasible_metrics),
        "infeasible_count": infeasible_count,
        "fallback_count": fallback_count,
        "error_count": error_count,
        "feasibility_rate_pct": round((len(feasible_metrics) / denominator) * 100.0, 1) if denominator else 0.0,
        "infeasible_seeds": infeasible_seeds,
        "weighted_lateness_min": _metric_summary(_vals("weighted_lateness_min")),
        "on_time_promise_pct": _metric_summary(_vals("on_time_promise_pct")),
        "heavy_bay_blocked_min": _metric_summary(_vals("heavy_bay_blocked_min")),
        "overtime_cost": _metric_summary(_vals("overtime_cost")),
        "freight_cost": _metric_summary(_vals("freight_cost")),
        "churn_min": _metric_summary(_vals("churn_min")),
        "solve_time_ms": _metric_summary(solve_times),
    }


def _eval_single_seed_worker(args: tuple[str, int, int, float]) -> dict[str, Any]:
    family, s_idx, seed, stage_time_limit_sec = args
    cfg = load_config()
    day_state = build_day(
        seed=seed,
        disruption_family=family,
        scenario_id=f"BLR-BM-{family[:4]}-{s_idx + 1:02d}",
        config=cfg,
    )
    try:
        comp = run_baseline_comparison(
            day_state,
            stage_time_limit_sec=stage_time_limit_sec,
            total_time_limit_sec=float(stage_time_limit_sec) * 4.0,
        )
        planners_compact: dict[str, Any] = {}
        for pname in PLANNER_NAMES:
            p = comp["planners"][pname]
            pm = p.get("metrics") or {}
            planners_compact[pname] = {
                "status": p["status"],
                "engine": p["engine"],
                "solver_status": p["solver_status"],
                "termination_reason": p["termination_reason"],
                "fallback_reason": p.get("fallback_reason"),
                "verification_verdict": p["verification_verdict"],
                "solve_time_ms": p.get("solve_time_ms"),
                "metrics": pm if p["status"] == "FEASIBLE" else None,
                "weighted_lateness_min": pm.get("weighted_lateness_min"),
                "heavy_bay_blocked_min": pm.get("heavy_bay_blocked_min"),
                "freight_cost": pm.get("freight_cost"),
            }
    except Exception as exc:  # pragma: no cover - explicit accounting if solver throws
        planners_compact = {
            pname: {
                "status": "ERROR",
                "engine": "UNKNOWN",
                "solver_status": "UNKNOWN",
                "termination_reason": f"ERROR:{type(exc).__name__}",
                "fallback_reason": None,
                "verification_verdict": "NOT_RUN",
                "solve_time_ms": None,
                "metrics": None,
            }
            for pname in PLANNER_NAMES
        }

    return {
        "seed": seed,
        "scenario_id": day_state.get("scenario_id") or day_state["metadata"]["scenario_id"],
        "dataset_hash": day_state["metadata"]["dataset_hash"],
        "ro_count": len(day_state["repair_orders"]),
        "operation_count": len(day_state.get("operations", [])),
        "planners": planners_compact,
    }


def run_paired_benchmark(
    *,
    seeds_per_family: int = 30,
    base_seed: int = 20261201,
    time_limit_sec: float = 5.0,
    max_workers: int | None = None,
) -> dict[str, Any]:
    """Execute paired 4-planner benchmark across seeds for PARTS_DELAY, TECH_ABSENCE, and BAY_OUTAGE."""
    t0 = time.perf_counter()
    cfg = load_config()
    cfg_hash = compute_config_hash(cfg)
    gen_version = str(cfg.get("generator_version", "1.0.0"))
    stage_limit = max(0.5, float(time_limit_sec) / 4.0)
    workers = max_workers if max_workers is not None else min(4, max(1, (os.cpu_count() or 2)))

    families_out: dict[str, Any] = {}
    for f_idx, family in enumerate(DISRUPTION_FAMILIES):
        seeds = [base_seed + f_idx * 1000 + i for i in range(seeds_per_family)]
        tasks = [(family, s_idx, seed, stage_limit) for s_idx, seed in enumerate(seeds)]
        if workers > 1 and seeds_per_family >= 6:
            with ProcessPoolExecutor(max_workers=workers) as pool:
                per_seed_rows = list(pool.map(_eval_single_seed_worker, tasks))
        else:
            per_seed_rows = [_eval_single_seed_worker(t) for t in tasks]
        per_seed_rows.sort(key=lambda r: r["seed"])

        families_out[family] = {
            "disruption_family": family,
            "denominator_scenarios": seeds_per_family,
            "seeds": seeds,
            "planners": {
                pname: _aggregate_family_planner(per_seed_rows, pname, seeds_per_family)
                for pname in PLANNER_NAMES
            },
            "per_seed_rows": per_seed_rows,
        }

    runtime_sec = round(time.perf_counter() - t0, 2)
    total_scenarios = seeds_per_family * len(DISRUPTION_FAMILIES)
    return {
        "benchmark_id": f"PRAVEX-W7-{total_scenarios}-SEED-PAIRED",
        "synthetic": True,
        "currency": "INR",
        "evidence_label": "SYNTHETIC DATA — DEMONSTRATION ONLY",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "runtime_sec": runtime_sec,
        "seeds_per_family": seeds_per_family,
        "total_scenarios": total_scenarios,
        "config_hash": cfg_hash,
        "generator_version": gen_version,
        "python_version": sys.version.split()[0],
        "platform": platform.platform(),
        "ortools_version": ortools.__version__,
        "solver_time_limit_sec": time_limit_sec,
        "rerun_command": "python scripts/run_benchmark.py",
        "statistical_disclaimer": (
            "Synthetic paired-seed simulation benchmark only. No confidence intervals are computed and "
            "no statistical inference to live dealership populations is claimed."
        ),
        "families": families_out,
    }


def _sample_duration_bucket_counts(year_payload: dict, cfg: dict, rng: random.Random) -> dict[str, int]:
    """Deterministically tally RO duration buckets matching year_payload's realized category mix."""
    mix_cfg = cfg["throughput_and_mix"]["ro_mix"]
    duration_buckets = {"<=60 min": 0, "61-120 min": 0, "121-180 min": 0, ">180 min": 0}
    tick_minutes = int(cfg["operating_calendar"]["tick_minutes"]["value"])
    for day in year_payload.get("days", []):
        idx = 0
        for cat, cnt in day.get("category_counts", {}).items():
            lo_dur, hi_dur = mix_cfg[cat]["duration_min_range"]
            for _ in range(int(cnt)):
                idx += 1
                if cat == "periodic_service" and idx % 3 == 0:
                    dur = round(rng.randint(50, 75) / tick_minutes) * tick_minutes
                else:
                    dur = round(rng.randint(lo_dur, hi_dur) / tick_minutes) * tick_minutes
                dur = max(45, dur)
                if dur <= 60:
                    duration_buckets["<=60 min"] += 1
                elif dur <= 120:
                    duration_buckets["61-120 min"] += 1
                elif dur <= 180:
                    duration_buckets["121-180 min"] += 1
                else:
                    duration_buckets[">180 min"] += 1
    return duration_buckets


def build_datagen_distributions(*, sample_days: int = 300, base_seed: int = 20260101) -> dict[str, Any]:
    """Aggregate empirical distributions across build_year (300 working days / ~9,900 ROs) & config."""
    cfg = load_config()
    year_payload = build_year(base_seed, working_days=sample_days, config=cfg)
    summary = year_payload["summary"]
    total_ros = int(summary["total_ros"])
    total_stalls = int(summary["total_parts_stalls"])
    category_counts = summary["ro_mix_counts"]
    mix_cfg = cfg["throughput_and_mix"]["ro_mix"]
    duration_buckets = _sample_duration_bucket_counts(year_payload, cfg, random.Random(base_seed))

    all_delay_shocks = [
        float(m)
        for day in year_payload.get("days", [])
        for m in day.get("parts_delay_mins", [])
    ]
    shock_quantiles = {
        "min": round(float(min(all_delay_shocks)), 2) if all_delay_shocks else None,
        "p10": _quantile_pct(all_delay_shocks, 0.10),
        "p50": round(float(statistics.median(all_delay_shocks)), 2) if all_delay_shocks else None,
        "p90": _quantile_pct(all_delay_shocks, 0.90),
        "max": round(float(max(all_delay_shocks)), 2) if all_delay_shocks else None,
        "n": len(all_delay_shocks),
    }

    ro_mix_out = [
        {
            "category": cat,
            "target_share_pct": round(float(meta["share"]) * 100.0, 1),
            "observed_count": int(category_counts.get(cat, 0)),
            "observed_share_pct": round((int(category_counts.get(cat, 0)) / max(1, total_ros)) * 100.0, 1),
            "evidence_tag": meta.get("evidence_tag", "ASSUMPTION"),
        }
        for cat, meta in mix_cfg.items()
    ]

    lanes_cfg = cfg["supply_lanes"]
    supply_lanes_out = [
        {
            "lane": lane_name,
            "p50_lead_min": int(lane_meta["p50_lead_min"]),
            "p90_lead_min": int(lane_meta["p90_lead_min"]),
            "freight_inr": int(lane_meta["freight_inr"]),
            "evidence_tag": lane_meta.get("evidence_tag", "ASSUMPTION"),
        }
        for lane_name, lane_meta in lanes_cfg.items()
    ]

    return {
        "synthetic": True,
        "currency": "INR",
        "evidence_label": "SYNTHETIC DATA — DEMONSTRATION ONLY",
        "config_hash": compute_config_hash(cfg),
        "days_sampled": year_payload["working_days"],
        "sample_days": year_payload["working_days"],
        "total_ros": total_ros,
        "total_sample_ros": total_ros,
        "total_stalls": total_stalls,
        "realized_stall_rate_pct": round(float(summary["realized_stall_rate"]) * 100.0, 2),
        "delay_shock_quantiles": shock_quantiles,
        "ro_mix": ro_mix_out,
        "duration_buckets": [
            {"bucket": b, "count": c, "share_pct": round((c / max(1, total_ros)) * 100.0, 1)}
            for b, c in duration_buckets.items()
        ],
        "supply_lanes": supply_lanes_out,
        "disruption_priors": {
            "parts_stall_prior_pct": round(float(cfg["disruption_model"]["parts_stall_prior"]["value"]) * 100.0, 2),
            "parts_stall_source": cfg["disruption_model"]["parts_stall_prior"]["source_id"],
            "parts_stall_evidence_tag": cfg["disruption_model"]["parts_stall_prior"]["evidence_tag"],
            "tech_absence_interval_days": int(cfg["disruption_model"]["tech_absence_interval_days"]["value"]),
            "bay_outage_interval_days": int(cfg["disruption_model"]["bay_outage_interval_days"]["value"]),
        },
    }


@lru_cache(maxsize=2)
def get_cached_datagen_distributions() -> dict[str, Any]:
    """Return persisted 300-day distribution summary or compute & cache in memory (<15ms reads)."""
    dist_path = Path(__file__).resolve().parents[3] / "data" / "distributions_300d.json"
    if dist_path.exists():
        return json.loads(dist_path.read_text(encoding="utf-8"))
    return build_datagen_distributions(sample_days=300, base_seed=20260101)
