"""Promise Quote on real dealer days: promise by habit vs promise by probability.

Each sampled day of the public Volkswagen service history is replayed in arrival order. Vehicles are written
up between 8:00 and 10:30; each one is slotted into the plan built so far (nobody else's work moves) and
gets two promises:
  habit : today's practice, the rule in ``public_dealer_data`` (waiters: drop-off + work + a buffer;
          drop-offs: a round afternoon time);
  quote : Promise Quote at 90 % (and 80 / 95 % reported), from the rooftop's calibrated model.
The finished day is then replayed 300 times under a DIFFERENT uncertainty model (gamma durations with
6 % big overruns, exponential supplier delays with 5 % very late deliveries: ``confidence_eval``) and each
promise is scored kept / broken. Same schedule for both policies, so only the promise differs.

Usage: PYTHONPATH=backend:. python benchmarks/promise_quote_eval.py --days 40
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT))

from benchmarks.confidence_eval import K, history_model, reality_samplers  # noqa: E402
from benchmarks.stats import ci_pct  # noqa: E402

from pravex.adapters.public_dealer_data import by_day, day_snapshot, load_visits  # noqa: E402
from pravex.domain.models import Operation  # noqa: E402
from pravex.services.confidence import ConfidenceModel, simulate_plan  # noqa: E402
from pravex.services.ledger import PriceBook  # noqa: E402
from pravex.services.promise_quote import JobSpec, quote_promise  # noqa: E402

EXT = ROOT / "data" / "external"


def replay_day(morning, model: ConfidenceModel) -> dict:
    ros = list(morning.repair_orders)
    ops_by_ro: dict[str, list[Operation]] = {}
    for o in morning.operations:
        ops_by_ro.setdefault(o.ro_id, []).append(o)
    open_min = morning.calendar.open_min
    placed_ros, placed_ops = [], []
    rows = []
    for k, ro in enumerate(ros):
        arrival = open_min + int(150 * k / max(1, len(ros) - 1))
        snap = morning.model_copy(update={"now_min": arrival, "repair_orders": tuple(placed_ros), "operations": tuple(placed_ops)})
        mine = ops_by_ro[ro.ro_id]
        jobs = [JobSpec(o.duration_min, o.required_skill, o.required_bay_capability, o.required_cert, o.vehicle_weight_kg, o.required_parts) for o in mine]
        q = quote_promise(snap, jobs, arrival_min=arrival, model=model)
        work = sum(o.duration_min for o in mine)
        habit = 30 * -(-(arrival + int(1.3 * work) + 60) // 30)  # drop-off + book time x 1.3 + an hour, to the half hour
        habit_today = habit if habit <= morning.calendar.close_min else None
        if q.get("recommended") is None:
            rows.append({"ro_id": ro.ro_id, "same_day": False, "habit_promise": habit_today})
            continue
        prom = {o["confidence"]: o["promise_min"] for o in q["options"]}
        new_ops = []
        for o, p in zip(mine, q["placement"], strict=True):
            new_ops.append(o.model_copy(update={"start_min": p["start_min"], "end_min": p["end_min"], "bay_id": p["bay_id"], "tech_id": p["tech_id"]}))
        placed_ops.extend(new_ops)
        placed_ros.append(ro)
        rows.append({"ro_id": ro.ro_id, "same_day": True, "habit_promise": habit_today, "quote": prom, "planned_finish": q["planned_finish_min"]})
    day = morning.model_copy(update={"now_min": open_min, "repair_orders": tuple(placed_ros), "operations": tuple(placed_ops)})
    return {"day": day, "rows": rows}


def score(day, rows: list[dict], seed: int) -> dict:
    """Kept probability of each promise under the reality model, by case:
    both   : habit and quote both promise today (like for like);
    habit_only : habit promises today, but the job cannot be fitted today without moving promised work, so
                 the quote is next day (the habit promise is scored broken: nothing was planned for it);
    quote_only : habit gives a next-day promise, the quote finds a same-day slot (same-day service sold)."""
    dur, arr = reality_samplers(seed)
    sim = simulate_plan(day, list(day.operations), ConfidenceModel(samples=K), duration_sampler=dur, arrival_sampler=arr)
    out: dict = {"habit": [], "q90": [], "shift90": [], "q80": [], "q95": [], "habit_only": 0, "quote_only": [], "neither": 0}
    for r in rows:
        h = r["habit_promise"]
        if not r["same_day"]:
            if h is not None:
                out["habit_only"] += 1
            else:
                out["neither"] += 1
            continue
        f = sim["finish"].get(r["ro_id"])
        if f is None:
            continue
        if h is None:
            out["quote_only"].append(float(np.mean(f <= r["quote"][0.9])))
            continue
        out["habit"].append(float(np.mean(f <= h)))
        out["q90"].append(float(np.mean(f <= r["quote"][0.9])))
        out["shift90"].append(r["quote"][0.9] - h)
        for key, c in (("q80", 0.8), ("q95", 0.95)):
            if r["quote"].get(c) is not None:
                out[key].append(float(np.mean(f <= r["quote"][c])))
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=40)
    ap.add_argument("--out", type=Path, default=ROOT / "docs" / "promise_quote_results.json")
    a = ap.parse_args()
    visits = load_visits(EXT / "SampleCarServiceData" / "Sample Volkswagen Service Data English.csv")
    days = by_day(visits)
    eligible = sorted(d for d, v in days.items() if d.weekday() < 6 and 20 <= len(v) <= 160)
    sample = sorted(random.Random(11).sample(eligible, min(a.days, len(eligible))))
    model = history_model()
    agg: dict[str, list[float]] = {"habit": [], "q80": [], "q90": [], "q95": [], "shift90": [], "quote_only": []}
    habit_only = neither = total = 0
    per_day = []
    t0 = time.perf_counter()
    for i, d in enumerate(sample):
        morning = day_snapshot(d, days[d], seed=20_000 + i)
        rep = replay_day(morning, model)
        sc = score(rep["day"], rep["rows"], seed=777 + i)
        for k in agg:
            agg[k].extend(sc[k])
        habit_only += sc["habit_only"]
        neither += sc["neither"]
        total += len(rep["rows"])
        hk = round(statistics.fmean(sc["habit"]), 3) if sc["habit"] else None
        qk = round(statistics.fmean(sc["q90"]), 3) if sc["q90"] else None
        per_day.append(
            {
                "day": d.isoformat(),
                "vehicles": len(rep["rows"]),
                "habit_kept": hk,
                "quote90_kept": qk,
                "habit_only": sc["habit_only"],
                "quote_only": len(sc["quote_only"]),
                "_q90": [sum(sc["q90"]), len(sc["q90"])],
                "_habit": [sum(sc["habit"]), len(sc["habit"])],
            }
        )
        print(
            f"{d} vehicles {len(rep['rows']):3d} like-for-like kept habit {hk} quote90 {qk} | habit-only {sc['habit_only']} quote-only {len(sc['quote_only'])} ({time.perf_counter() - t0:.0f}s)",
            flush=True,
        )
    n = len(agg["habit"])
    habit, q90 = statistics.fmean(agg["habit"]), statistics.fmean(agg["q90"])
    promised_today_habit = n + habit_only
    kept_habit_all = sum(agg["habit"])  # habit-only promises: nothing planned for them today -> broken
    kept_quote_same_set = sum(agg["q90"]) + habit_only  # the quote gave those an honest next-day promise
    pb = PriceBook()
    gain_like = 100 * (q90 - habit)
    gain_all = 100 * (kept_quote_same_set - kept_habit_all) / max(1, promised_today_habit)
    summary = {
        "days": len(sample),
        "vehicles": total,
        "like_for_like_both_same_day": {
            "vehicles": n,
            "kept_habit_pct": round(100 * habit, 1),
            "kept_quote90_pct": round(100 * q90, 1),
            "kept_quote80_pct": round(100 * statistics.fmean(agg["q80"]), 1) if agg["q80"] else None,
            "kept_quote95_pct": round(100 * statistics.fmean(agg["q95"]), 1) if agg["q95"] else None,
            "quote90_minus_habit_minutes_median": statistics.median(agg["shift90"]) if agg["shift90"] else None,
            "quote90_earlier_than_habit_pct": round(100 * sum(x < 0 for x in agg["shift90"]) / max(1, len(agg["shift90"])), 1),
            # 95% bootstrap intervals, resampled by day (promises within a day are correlated)
            "kept_quote90_ci95": ci_pct(per_day, lambda ds: sum(x["_q90"][0] for x in ds) / max(1, sum(x["_q90"][1] for x in ds))),
            "kept_habit_ci95": ci_pct(per_day, lambda ds: sum(x["_habit"][0] for x in ds) / max(1, sum(x["_habit"][1] for x in ds))),
        },
        "habit_promised_today_but_no_room": habit_only,
        "quote_sold_same_day_that_habit_sent_to_tomorrow": {
            "vehicles": len(agg["quote_only"]),
            "kept_pct": round(100 * statistics.fmean(agg["quote_only"]), 1) if agg["quote_only"] else None,
        },
        "next_day_under_both": neither,
        "promises_kept_gain_per_100_habit_promises": {"like_for_like": round(gain_like, 1), "including_no_room": round(gain_all, 1)},
        "dealer_value_inr_per_100_vehicles_like_for_like": round(max(0.0, gain_like) * n / max(1, total) * pb.dealer_value_per_promise),
        "reality_model": "confidence_eval.reality_samplers (not the model that made the quote); quote model calibrated on separate history",
    }
    print(json.dumps(summary, indent=1))
    a.out.write_text(json.dumps({"summary": summary, "days": per_day}, indent=2))


if __name__ == "__main__":
    main()
