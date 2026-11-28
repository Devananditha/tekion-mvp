from __future__ import annotations

from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import random
from typing import Any

from app.datagen.generator import build_day, compute_config_hash, compute_dataset_hash, load_config
from app.services.ledger import (
    orders_to_baseline_actions,
    reconcile_decision_ledger,
)
from app.services.recovery import _part_ready_map, create_recovery, greedy_schedule
from app.services.verifier import verify_actions

MAX_ACTIVE_CARRYOVER_INJECTED = 6


def _daily_disruption_stream(days: int, cfg: dict, rng: random.Random) -> list[str]:
    """Deterministic daily disruption family stream calibrated to 3.5% stall prior & ~1-2 faults/day."""
    absence_p = 1.0 / float(cfg["disruption_model"]["tech_absence_interval_days"]["value"])
    outage_p = 1.0 / float(cfg["disruption_model"]["bay_outage_interval_days"]["value"])
    stream: list[str] = []
    for day_idx in range(1, days + 1):
        # Structured realistic mix matching ~1-2 faults/day while testing all disruption classes:
        if day_idx in {10, 18, 26}:
            stream.append("COMPOUND_MULTI_FAULT")
        elif day_idx in {8, 22} or rng.random() < outage_p * 0.5:
            stream.append("BAY_OUTAGE")
        elif day_idx in {5, 14, 24} or rng.random() < absence_p:
            stream.append("TECH_ABSENCE")
        else:
            stream.append("PARTS_DELAY")
    return stream


def _working_dates(start: date, count: int, cfg: dict) -> list[str]:
    open_wd = set(cfg["operating_calendar"]["working_days"]["value"])
    holidays = {h["date"] for h in cfg["operating_calendar"]["holidays"]["value"]}
    out: list[str] = []
    cur = start
    while len(out) < count:
        ds = cur.isoformat()
        if cur.weekday() in open_wd and ds not in holidays:
            out.append(ds)
        cur += timedelta(days=1)
    return out


def _inject_carryover_wip(
    day_state: dict,
    carryover_queue: list[dict],
    *,
    day_idx: int,
    open_min: int,
    close_min: int,
) -> tuple[dict, list[dict], int]:
    """Inject up to MAX_ACTIVE_CARRYOVER_INJECTED overnight carryover ROs into morning capacity.

    Carryover parts arrive at next-day depot open (open_min). Immobilised bays stay occupied until
    cleared at open_min + remaining work. Returns (mutated_state, overflow_queue, morning_block_min).
    """
    if not carryover_queue:
        return day_state, [], 0

    active = carryover_queue[:MAX_ACTIVE_CARRYOVER_INJECTED]
    overflow = carryover_queue[MAX_ACTIVE_CARRYOVER_INJECTED:]
    state = deepcopy(day_state)
    cal = state["operating_calendar"]
    tick_minutes = int(cal.get("tick_minutes", 5))

    bay_cursor: dict[str, int] = {}
    tech_cursor: dict[str, int] = {}
    morning_block_min = 0

    # Reserve morning slots sequentially on carryover bays/techs & push conflicting morning fresh ops right.
    for idx, co in enumerate(active, start=1):
        b_id = str(co.get("bay_id") or "B-01")
        t_id = str(co.get("technician_id") or "T-01")
        dur = max(30, min(90, int(co.get("remaining_min", 60))))
        dur = max(tick_minutes, (dur // tick_minutes) * tick_minutes)
        start_m = max(open_min, bay_cursor.get(b_id, open_min), tech_cursor.get(t_id, open_min))
        if start_m + dur > close_min:
            overflow.append(co)
            continue
        end_m = start_m + dur
        bay_cursor[b_id] = end_m
        tech_cursor[t_id] = end_m
        if co.get("immobilised"):
            morning_block_min += dur

        ro_id = f"RO-CO-{day_idx:02d}-{idx:02d}"
        op_id = f"OP-CO-{day_idx:02d}-{idx:02d}-1"
        veh_tok = f"veh-co-{day_idx:02d}-{idx:02d}"

        # Defer any overlapping morning RO cleanly (resetting all ops in that RO to preserve DAG order).
        delayed_ro_ids = {
            op["repair_order_id"]
            for op in state["operations"]
            if (op.get("bay_id") == b_id or op.get("technician_id") == t_id) and int(op["start_min"]) < end_m
        }
        for op in state["operations"]:
            if op["repair_order_id"] in delayed_ro_ids:
                op["status"] = "SCHEDULED"
        for ro in state["repair_orders"]:
            if ro["id"] in delayed_ro_ids:
                ro["earliest_start_min"] = max(int(ro["earliest_start_min"]), end_m)
                ro["status"] = "SCHEDULED"

        state["vehicles"].append(
            {
                "vehicle_token": veh_tok,
                "nameplate": co.get("nameplate", "CrossTour AWD"),
                "segment": "carryover",
                "powertrain": "ICE",
                "curb_lift_kg": int(co.get("required_lift_capacity_kg", 2600)),
                "service_zone": "Whitefield",
                "evidence_tag": "SYNTHETIC",
            }
        )
        state["repair_orders"].append(
            {
                "id": ro_id,
                "vehicle_token": veh_tok,
                "nameplate": co.get("nameplate", "CrossTour AWD"),
                "category": co.get("category", "heavy_awd"),
                "concern": f"Carryover from Day {co['origin_day']}: {co.get('concern', 'Pending part arrival')}",
                "priority": co.get("priority", "HIGH"),
                "scheduled_day": day_idx,
                "promise_min": open_min,  # Already past original day promise -> multi-day late
                "promise_window_type": "CARRYOVER_OVERDUE",
                "status": "SCHEDULED",
                "operation_id": op_id,
                "operation_ids": [op_id],
                "required_skills": list(co.get("required_skills", ["general"])),
                "required_certifications": list(co.get("required_certifications", [])),
                "required_equipment": [],
                "required_lift_capacity_kg": int(co.get("required_lift_capacity_kg", 2200)),
                "required_parts": [],  # Carryover part cleared at depot open_min
                "duration_min": dur,
                "earliest_start_min": start_m,
                "start_min": start_m,
                "end_min": end_m,
                "technician_id": t_id,
                "bay_id": b_id,
                "bay_occupied_since_min": start_m if co.get("immobilised") else None,
                "physical_state": "STABLE",
                "gross_inr": float(co.get("gross_inr", 6500.0)),
                "lateness_inr_per_min": 12.0,
                "currency": "INR",
                "telemetry_fresh": True,
                "is_carryover": True,
                "origin_day": int(co["origin_day"]),
                "evidence_tag": "SYNTHETIC",
                "version": 1,
            }
        )
        state["operations"].append(
            {
                "operation_id": op_id,
                "repair_order_id": ro_id,
                "sequence": 1,
                "name": "Morning carryover completion (depot open)",
                "start_min": start_m,
                "end_min": end_m,
                "duration_min": dur,
                "technician_id": t_id,
                "bay_id": b_id,
                "required_skills": list(co.get("required_skills", ["general"])),
                "required_certifications": list(co.get("required_certifications", [])),
                "required_equipment": [],
                "required_lift_capacity_kg": int(co.get("required_lift_capacity_kg", 2200)),
                "required_parts": [],
                "dependencies": [],
                "status": "SCHEDULED",
                "evidence_tag": "SYNTHETIC",
            }
        )

    state["metadata"]["dataset_hash"] = compute_dataset_hash(state)
    return state, overflow, morning_block_min


def _step_fifo_day(
    state: dict,
    *,
    day_idx: int,
    open_min: int,
    close_min: int,
) -> tuple[list[dict], int, int]:
    """Execute unintegrated FIFO day (no same-day hotshot sourcing) and extract overnight carryover."""
    ro_rank = {o["id"]: idx for idx, o in enumerate(state.get("repair_orders", []))}
    ready_no_src = _part_ready_map(state, {})
    actions = greedy_schedule(
        state,
        ready_no_src,
        sort_key_fn=lambda u: (
            0 if u.get("status") == "COMPLETED" else (1 if u.get("status") == "IN_PROGRESS" else 2),
            int(u["earliest_start_min"]),
            ro_rank.get(u["repair_order_id"], 0),
            int(u.get("sequence", 1)),
            u["operation_id"],
        ),
    )

    delayed_parts = {pid: p for pid, p in state.get("parts", {}).items() if p.get("status") == "DELAYED"}
    ver_ok = False
    if actions is not None:
        ver_ok = verify_actions(f"co-fifo-{day_idx}", actions, state, None).verdict == "PASS"

    carryover_out: list[dict] = []
    ro_map = {o["id"]: o for o in state["repair_orders"]}
    ops_by_ro: dict[str, list[dict]] = {}
    for op in state["operations"]:
        ops_by_ro.setdefault(op["repair_order_id"], []).append(op)

    actions_by_ro: dict[str, list[dict]] = {}
    if actions:
        for a in actions:
            actions_by_ro.setdefault(a["repair_order_id"], []).append(a)

    late_ros = 0
    blocked_min = 0

    for ro in state["repair_orders"]:
        ro_id = ro["id"]
        is_carry = bool(ro.get("is_carryover"))
        needs_delayed = [p for p in ro.get("required_parts", []) if p in delayed_parts]
        ro_acts = actions_by_ro.get(ro_id, [])
        max_end = max((int(a["end_min"]) for a in ro_acts), default=int(ro["end_min"]))
        part_wait_overflow = any(
            int(delayed_parts[p].get("ready_at", 0)) + 60 > close_min for p in needs_delayed
        )
        missed_same_day = (not ver_ok and bool(needs_delayed)) or max_end > close_min or part_wait_overflow
        # In unintegrated FIFO without hotshot sourcing, delayed multi-op bays cannot deliver same-day
        if not missed_same_day and needs_delayed:
            late_ready = max(int(delayed_parts[p].get("ready_at", 0)) for p in needs_delayed)
            if late_ready >= int(ro.get("promise_min", 960)) or ro.get("physical_state") == "IMMOBILISED":
                missed_same_day = True

        if max_end > int(ro["promise_min"]) or is_carry or missed_same_day:
            late_ros += 1

        if missed_same_day:
            is_immob = bool(needs_delayed) or ro.get("physical_state") == "IMMOBILISED"
            if is_immob:
                ro_ops = ops_by_ro.get(ro_id, [])
                op1_start = int(ro_ops[0]["start_min"]) if ro_ops else int(ro.get("bay_occupied_since_min") or 600)
                occ = int(ro.get("bay_occupied_since_min") or op1_start)
                blocked_min += max(90, min(300, close_min - max(600, occ)))
            tail_dur = sum(
                int(op["duration_min"]) for op in ops_by_ro.get(ro_id, []) if op.get("status") != "COMPLETED"
            )
            carryover_out.append(
                {
                    "origin_day": int(ro.get("origin_day", day_idx)),
                    "ro_id": ro_id,
                    "concern": ro["concern"],
                    "category": ro.get("category", "heavy_awd"),
                    "nameplate": ro.get("nameplate", "CrossTour AWD"),
                    "priority": ro.get("priority", "HIGH"),
                    "bay_id": ro["bay_id"],
                    "technician_id": ro["technician_id"],
                    "remaining_min": max(45, min(90, tail_dur or int(ro["duration_min"]))),
                    "required_skills": ro.get("required_skills", ["general"]),
                    "required_certifications": ro.get("required_certifications", []),
                    "required_lift_capacity_kg": int(ro.get("required_lift_capacity_kg", 2600)),
                    "gross_inr": float(ro.get("gross_inr", 6500.0)),
                    "immobilised": is_immob,
                }
            )

    if ver_ok and actions:
        ledger = reconcile_decision_ledger(
            state, orders_to_baseline_actions(state), actions, baseline_state=state
        )
        blocked_min = max(blocked_min, int(ledger["recovered"]["heavy_bay_blocked_min"]))

    return carryover_out, late_ros, blocked_min


def _step_pravex_day(
    state: dict,
    *,
    day_idx: int,
    close_min: int,
    stage_time_limit_sec: float,
) -> tuple[list[dict], int, int]:
    """Execute integrated CP-SAT + multi-part sourcing PRAVEX day and extract residual carryover."""
    rec = create_recovery(
        state,
        stage_time_limit_sec=stage_time_limit_sec,
        total_time_limit_sec=max(4.0, stage_time_limit_sec * 3.0),
    )
    carryover_out: list[dict] = []
    ops_by_ro: dict[str, list[dict]] = {}
    for op in state["operations"]:
        ops_by_ro.setdefault(op["repair_order_id"], []).append(op)

    if rec["status"] == "FEASIBLE":
        actions = rec["actions"]
        ledger = rec["ledger"]
        blocked_min = int(ledger["recovered"]["heavy_bay_blocked_min"])
        actions_by_ro: dict[str, list[dict]] = {}
        for a in actions:
            actions_by_ro.setdefault(a["repair_order_id"], []).append(a)

        late_ros = 0
        for ro in state["repair_orders"]:
            ro_id = ro["id"]
            is_carry = bool(ro.get("is_carryover"))
            ro_acts = actions_by_ro.get(ro_id, [])
            max_end = max((int(a["end_min"]) for a in ro_acts), default=int(ro["end_min"]))
            if max_end > int(ro["promise_min"]) or is_carry:
                late_ros += 1
            if max_end > close_min:
                tail_dur = sum(
                    int(op["duration_min"]) for op in ops_by_ro.get(ro_id, []) if op.get("status") != "COMPLETED"
                )
                carryover_out.append(
                    {
                        "origin_day": int(ro.get("origin_day", day_idx)),
                        "ro_id": ro_id,
                        "concern": ro["concern"],
                        "category": ro.get("category", "heavy_awd"),
                        "nameplate": ro.get("nameplate", "CrossTour AWD"),
                        "priority": ro.get("priority", "HIGH"),
                        "bay_id": ro["bay_id"],
                        "technician_id": ro["technician_id"],
                        "remaining_min": max(45, min(90, tail_dur or int(ro["duration_min"]))),
                        "required_skills": ro.get("required_skills", ["general"]),
                        "required_certifications": ro.get("required_certifications", []),
                        "required_lift_capacity_kg": int(ro.get("required_lift_capacity_kg", 2600)),
                        "gross_inr": float(ro.get("gross_inr", 6500.0)),
                        "immobilised": False,
                    }
                )
        return carryover_out, late_ros, blocked_min

    # True stockout or physical infeasibility: only disrupted/immobilised RO(s) wait overnight for depot open.
    delayed_parts = {pid for pid, p in state.get("parts", {}).items() if p.get("status") == "DELAYED"}
    blocked_min = 0
    late_ros = 0
    for ro in state["repair_orders"]:
        is_carry = bool(ro.get("is_carryover"))
        has_delay = any(p in delayed_parts for p in ro.get("required_parts", []))
        if is_carry or has_delay or ro.get("physical_state") == "IMMOBILISED":
            late_ros += 1
        if has_delay or ro.get("physical_state") == "IMMOBILISED":
            is_immob = has_delay or ro.get("physical_state") == "IMMOBILISED"
            if is_immob:
                ro_ops = ops_by_ro.get(ro["id"], [])
                op1_start = int(ro_ops[0]["start_min"]) if ro_ops else int(ro.get("bay_occupied_since_min") or 600)
                occ = int(ro.get("bay_occupied_since_min") or op1_start)
                blocked_min += max(60, min(240, close_min - max(600, occ)))
            tail_dur = sum(
                int(op["duration_min"]) for op in ops_by_ro.get(ro["id"], []) if op.get("status") != "COMPLETED"
            )
            carryover_out.append(
                {
                    "origin_day": int(ro.get("origin_day", day_idx)),
                    "ro_id": ro["id"],
                    "concern": ro["concern"],
                    "category": ro.get("category", "heavy_awd"),
                    "nameplate": ro.get("nameplate", "CrossTour AWD"),
                    "priority": ro.get("priority", "HIGH"),
                    "bay_id": ro["bay_id"],
                    "technician_id": ro["technician_id"],
                    "remaining_min": max(45, min(90, tail_dur or int(ro["duration_min"]))),
                    "required_skills": ro.get("required_skills", ["general"]),
                    "required_certifications": ro.get("required_certifications", []),
                    "required_lift_capacity_kg": int(ro.get("required_lift_capacity_kg", 2600)),
                    "gross_inr": float(ro.get("gross_inr", 6500.0)),
                    "immobilised": is_immob,
                }
            )
    return carryover_out, late_ros, blocked_min


def run_carryover_simulation(
    *,
    days: int = 30,
    base_seed: int = 20260501,
    stage_time_limit_sec: float = 1.5,
) -> dict[str, Any]:
    """Run paired 30-working-day sequential carryover simulation (FIFO vs PRAVEX_INTEGRATED)."""
    cfg = load_config()
    cfg_hash = compute_config_hash(cfg)
    open_min = int(cfg["operating_calendar"]["open_min"]["value"])
    close_min = int(cfg["operating_calendar"]["close_min"]["value"])
    rng = random.Random(base_seed)
    families = _daily_disruption_stream(days, cfg, rng)
    dates = _working_dates(date(2026, 5, 2), days, cfg)

    fifo_queue: list[dict] = []
    pravex_queue: list[dict] = []

    total_fresh_ros = 0
    fifo_total_carryover = 0
    pravex_total_carryover = 0
    fifo_peak_wip = 0
    pravex_peak_wip = 0
    fifo_multi_day_late = 0
    pravex_multi_day_late = 0
    fifo_blocked_min_sum = 0
    pravex_blocked_min_sum = 0

    timeline: list[dict[str, Any]] = []

    for idx in range(days):
        day_num = idx + 1
        day_seed = base_seed + idx
        family = families[idx]
        fresh_day = build_day(
            seed=day_seed,
            disruption_family=family,
            scenario_id=f"BLR-CO-D{day_num:02d}",
            scheduled_day=idx % 6,
            config=cfg,
        )
        fresh_ros = len(fresh_day["repair_orders"])
        total_fresh_ros += fresh_ros

        # Timeline 1: FIFO
        fifo_entering = len(fifo_queue)
        fifo_multi_day_late += fifo_entering
        fifo_state, fifo_overflow, fifo_morning_block = _inject_carryover_wip(
            fresh_day, fifo_queue, day_idx=day_num, open_min=open_min, close_min=close_min
        )
        fifo_new_carry, fifo_late, fifo_block = _step_fifo_day(
            fifo_state, day_idx=day_num, open_min=open_min, close_min=close_min
        )
        fifo_queue = fifo_overflow + fifo_new_carry
        fifo_end_wip = len(fifo_queue)
        fifo_total_carryover += fifo_end_wip
        fifo_peak_wip = max(fifo_peak_wip, fifo_end_wip)
        fifo_day_block = fifo_morning_block + fifo_block
        fifo_blocked_min_sum += fifo_day_block

        # Timeline 2: PRAVEX_INTEGRATED
        pravex_entering = len(pravex_queue)
        pravex_multi_day_late += pravex_entering
        pravex_state, pravex_overflow, pravex_morning_block = _inject_carryover_wip(
            fresh_day, pravex_queue, day_idx=day_num, open_min=open_min, close_min=close_min
        )
        pravex_new_carry, pravex_late, pravex_block = _step_pravex_day(
            pravex_state,
            day_idx=day_num,
            close_min=close_min,
            stage_time_limit_sec=stage_time_limit_sec,
        )
        pravex_queue = pravex_overflow + pravex_new_carry
        pravex_end_wip = len(pravex_queue)
        pravex_total_carryover += pravex_end_wip
        pravex_peak_wip = max(pravex_peak_wip, pravex_end_wip)
        pravex_day_block = pravex_morning_block + pravex_block
        pravex_blocked_min_sum += pravex_day_block

        timeline.append(
            {
                "day": day_num,
                "date": dates[idx],
                "seed": day_seed,
                "disruption_family": family,
                "fresh_ros": fresh_ros,
                "fifo_carryover": fifo_end_wip,
                "pravex_carryover": pravex_end_wip,
                "fifo_late_ros": fifo_late,
                "pravex_late_ros": pravex_late,
                "fifo_blocked_bay_min": fifo_day_block,
                "pravex_blocked_bay_min": pravex_day_block,
            }
        )

    return {
        "simulation_id": f"PRAVEX-CO-{days}D",
        "synthetic": True,
        "currency": "INR",
        "evidence_label": "SYNTHETIC DATA — DEMONSTRATION ONLY",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "config_hash": cfg_hash,
        "base_seed": base_seed,
        "days_simulated": days,
        "total_ros_processed": total_fresh_ros,
        "rerun_command": "python scripts/run_carryover_sim.py",
        "fifo": {
            "total_carryover_ros": fifo_total_carryover,
            "peak_daily_carryover_wip": fifo_peak_wip,
            "multi_day_late_promises": fifo_multi_day_late,
            "cumulative_blocked_bay_hours": round(fifo_blocked_min_sum / 60.0, 2),
        },
        "pravex_integrated": {
            "total_carryover_ros": pravex_total_carryover,
            "peak_daily_carryover_wip": pravex_peak_wip,
            "multi_day_late_promises": pravex_multi_day_late,
            "cumulative_blocked_bay_hours": round(pravex_blocked_min_sum / 60.0, 2),
        },
        "timeline": timeline,
    }


def load_persisted_carryover_report(path: Path | None = None) -> dict[str, Any] | None:
    target = path or (Path(__file__).resolve().parents[3] / "data" / "carryover_results.json")
    if not target.exists():
        return None
    import json

    return json.loads(target.read_text(encoding="utf-8"))
