"""Promise Quote calibration on real dealer days.

Uncalibrated 90 % quotes were kept 96.7 % of the time under the reality model: honest, but padded, so customers were
promised later than needed. Here the rooftop calibrates on its own history, as it would in production:

  calibration days : quotes are made with the uncalibrated model; each vehicle's actual finish is ONE draw of
                     the reality model (a day happens once). ``fit_calibration`` picks, per target confidence,
                     the lowest model quantile whose promises were actually kept that often.
  test days        : different real days. Every vehicle gets the uncalibrated and the calibrated promise from
                     the same simulated finish times; both are scored over 300 reality replays.

Same schedule for both, so only the promise differs. Days alternate between the two sets.
Usage: PYTHONPATH=backend:. python benchmarks/quote_calibration_eval.py --days 40
"""

from __future__ import annotations

import argparse
import json
import math
import random
import statistics
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT))

from benchmarks.confidence_eval import K, history_model, reality_samplers  # noqa: E402
from benchmarks.stats import bootstrap  # noqa: E402

from pravex.adapters.public_dealer_data import by_day, day_snapshot, load_visits  # noqa: E402
from pravex.domain.models import Operation  # noqa: E402
from pravex.services.confidence import ConfidenceModel, simulate_plan  # noqa: E402
from pravex.services.promise_quote import (  # noqa: E402
    JobSpec,  # noqa: E402
    _round_up,
    fit_calibration,
    quote_promise,
)

TARGETS = (0.8, 0.9, 0.95)
EXT = ROOT / "data" / "external" / "SampleCarServiceData" / "Sample Volkswagen Service Data English.csv"


def promise_at(f: np.ndarray, level: float, planned: int, close: int) -> int | None:
    fs = np.sort(f)
    v = float(fs[max(0, math.ceil(level * fs.size) - 1)])
    if not math.isfinite(v):
        return None
    t = _round_up(max(v, planned))
    return t if t <= close else None


def replay(morning, model: ConfidenceModel) -> tuple[object, list[dict]]:
    ros = list(morning.repair_orders)
    by_ro: dict[str, list[Operation]] = {}
    for o in morning.operations:
        by_ro.setdefault(o.ro_id, []).append(o)
    placed_ros, placed_ops, rows = [], [], []
    for k, ro in enumerate(ros):
        arrival = morning.calendar.open_min + int(150 * k / max(1, len(ros) - 1))
        snap = morning.model_copy(update={"now_min": arrival, "repair_orders": tuple(placed_ros), "operations": tuple(placed_ops)})
        mine = by_ro[ro.ro_id]
        jobs = [JobSpec(o.duration_min, o.required_skill, o.required_bay_capability, o.required_cert, o.vehicle_weight_kg, o.required_parts) for o in mine]
        q = quote_promise(snap, jobs, arrival_min=arrival, model=model, return_samples=True)
        if q.get("recommended") is None:
            continue
        for o, p in zip(mine, q["placement"], strict=True):
            placed_ops.append(o.model_copy(update={"start_min": p["start_min"], "end_min": p["end_min"], "bay_id": p["bay_id"], "tech_id": p["tech_id"]}))
        placed_ros.append(ro)
        rows.append({"ro_id": ro.ro_id, "f": q["finish_samples"], "planned": q["planned_finish_min"]})
    day = morning.model_copy(update={"now_min": morning.calendar.open_min, "repair_orders": tuple(placed_ros), "operations": tuple(placed_ops)})
    return day, rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=40)
    ap.add_argument("--out", type=Path, default=ROOT / "docs" / "quote_calibration_results.json")
    a = ap.parse_args()
    days = by_day(load_visits(EXT))
    eligible = sorted(d for d, v in days.items() if d.weekday() < 6 and 20 <= len(v) <= 160)
    sample = sorted(random.Random(11).sample(eligible, min(a.days, len(eligible))))
    model = history_model()
    history: list[tuple[np.ndarray, float]] = []
    planned: list[int] = []
    test: list[tuple[object, list[dict], dict]] = []
    for i, d in enumerate(sample):
        day, rows = replay(day_snapshot(d, days[d], seed=20_000 + i), model)
        dur, arr = reality_samplers(777 + i)
        sim = simulate_plan(day, list(day.operations), ConfidenceModel(samples=K), duration_sampler=dur, arrival_sampler=arr)
        if i % 2 == 0:  # calibration day: the day happens once, so take one reality draw per vehicle
            draw = random.Random(i).randrange(K)
            for r in rows:
                fin = sim["finish"].get(r["ro_id"])
                if fin is not None:
                    history.append((r["f"], float(fin[draw])))
                    planned.append(r["planned"])
        else:
            test.append((day, rows, sim))
        print(f"{d} {'calibration' if i % 2 == 0 else 'test':11s} vehicles {len(rows)}", flush=True)
    cal = fit_calibration(history, TARGETS, planned)
    per_target = {}
    for q in TARGETS:
        kept_u, kept_c, shift, day_rows = [], [], [], []
        for day, rows, sim in test:
            close = day.calendar.close_min
            ku, kc = [], []
            for r in rows:
                fin = sim["finish"].get(r["ro_id"])
                pu, pc = promise_at(r["f"], q, r["planned"], close), promise_at(r["f"], cal[q], r["planned"], close)
                if fin is None or pu is None or pc is None:
                    continue
                ku.append(float(np.mean(fin <= pu)))
                kc.append(float(np.mean(fin <= pc)))
                shift.append(pc - pu)
            kept_u += ku
            kept_c += kc
            if kc:
                day_rows.append({"u": statistics.fmean(ku), "c": statistics.fmean(kc), "n": len(kc)})
        lo, hi = bootstrap(day_rows, lambda rs: sum(x["c"] * x["n"] for x in rs) / sum(x["n"] for x in rs))
        per_target[str(q)] = {
            "model_quantile": cal[q],
            "kept_uncalibrated_pct": round(100 * statistics.fmean(kept_u), 1),
            "kept_calibrated_pct": round(100 * statistics.fmean(kept_c), 1),
            "kept_calibrated_ci95": [round(100 * lo, 1), round(100 * hi, 1)],
            "calibration_error_pts": round(100 * statistics.fmean(kept_c) - 100 * q, 1),
            "promise_earlier_min_median": -statistics.median(shift) if shift else None,
            "promises_earlier_pct": round(100 * sum(x < 0 for x in shift) / max(1, len(shift)), 1),
            "promises_scored": len(kept_c),
        }
    out = {
        "calibration_days": (len(sample) + 1) // 2,
        "test_days": len(test),
        "history_quotes": len(history),
        "mapping": {str(k): v for k, v in cal.items()},
        "targets": per_target,
    }
    print(json.dumps(out, indent=1))
    a.out.write_text(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
