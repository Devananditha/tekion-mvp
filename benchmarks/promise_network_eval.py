"""Promise Network on real dealer days: what a dealer group gains when stores share capacity at write-up.

A group is four stores. Each store's day is a different real day of the public VW dealer history (so the
four stores have independent, real demand). Vehicles arrive between 8:00 and 10:30 at every store, in
time order across the group. Each vehicle is quoted at its home store (Promise Quote, 90 %). When home has
no same-day 90 % promise, Promise Network asks the sister stores (modelled drive times of 10-40 min); the
vehicle goes to the store that gives it back earliest, if that store's existing promises are not weakened.

The finished days are replayed 300 times under the different reality model of ``confidence_eval``.
Measured: vehicles served today with and without the network, promises kept for transferred vehicles,
harm to the sister stores' own promises, labour hours sold today, and the money.

Usage: PYTHONPATH=backend:. python benchmarks/promise_network_eval.py --groups 15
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
from pravex.domain.models import Operation, RepairOrder  # noqa: E402
from pravex.services.confidence import ConfidenceModel, simulate_plan  # noqa: E402
from pravex.services.ledger import PriceBook  # noqa: E402
from pravex.services.promise_network import Store, network_quote  # noqa: E402
from pravex.services.promise_quote import JobSpec  # noqa: E402

EXT = ROOT / "data" / "external"
# four stores of one modelled metro group (coordinates are illustrative; drive times 10-40 min)
SITES = [("Central", 12.972, 77.594), ("East", 12.958, 77.648), ("North", 13.035, 77.597), ("South", 12.905, 77.585)]


class StoreDay:
    def __init__(self, store: Store, morning) -> None:
        self.store, self.morning = store, morning
        self.ros: list[RepairOrder] = []
        self.ops: list[Operation] = []
        self.own: set[str] = set()

    def snap(self, now: int):
        return self.morning.model_copy(update={"now_min": now, "repair_orders": tuple(self.ros), "operations": tuple(self.ops)})

    def place(self, ro: RepairOrder, mine: list[Operation], placement: list[dict], promise: int, own: bool) -> None:
        self.ros.append(ro.model_copy(update={"promise_min": promise}))
        for o, p in zip(mine, placement, strict=True):
            self.ops.append(o.model_copy(update={"start_min": p["start_min"], "end_min": p["end_min"], "bay_id": p["bay_id"], "tech_id": p["tech_id"]}))
        if own:
            self.own.add(ro.ro_id)


def run_group(days_map, dates, gi: int, model: ConfidenceModel, use_network: bool) -> dict:
    stores = [Store(f"g{gi}-{n.lower()}", n, la, lo) for n, la, lo in SITES]
    sd = [StoreDay(s, day_snapshot(d, days_map[d], seed=30_000 + 10 * gi + k)) for k, (s, d) in enumerate(zip(stores, dates, strict=True))]
    arrivals = []
    for k, x in enumerate(sd):
        ros = list(x.morning.repair_orders)
        ops_by: dict[str, list[Operation]] = {}
        for o in x.morning.operations:
            ops_by.setdefault(o.ro_id, []).append(o)
        for j, ro in enumerate(ros):
            arrivals.append((x.morning.calendar.open_min + int(150 * j / max(1, len(ros) - 1)), k, ro, ops_by[ro.ro_id]))
    arrivals.sort(key=lambda a: (a[0], a[1]))
    out = {"vehicles": len(arrivals), "home": 0, "transferred": 0, "tomorrow": 0, "transfer_drive": [], "transfer_minutes": 0, "transferred_ids": []}
    for t, k, ro, mine in arrivals:
        home = sd[k]
        jobs = [JobSpec(o.duration_min, o.required_skill, o.required_bay_capability, o.required_cert, o.vehicle_weight_kg, o.required_parts) for o in mine]
        sisters = [(x.store, x.snap(t)) for x in sd] if use_network else []
        q = network_quote(home.store, home.snap(t), sisters, jobs, model=model, arrival_min=t)
        hq = q["home"]
        if hq.get("recommended"):
            home.place(ro, mine, _placement(home, t, jobs, model), hq["recommended"]["promise_min"], own=True)
            out["home"] += 1
        elif use_network and q["sisters"]:
            o = q["sisters"][0]
            x = next(s for s in sd if s.store.rooftop_id == o["rooftop_id"])
            rid = f"{ro.ro_id}-from-{home.store.display_name}"
            ro2 = ro.model_copy(update={"ro_id": rid})
            mine2 = [m.model_copy(update={"ro_id": rid, "op_id": f"{m.op_id}-x{k}", "depends_on": tuple(f"{d}-x{k}" for d in m.depends_on)}) for m in mine]
            x.place(ro2, mine2, _placement(x, t + o["drive_min"], jobs, model), o["promise_min"], own=False)
            out["transferred"] += 1
            out["transfer_drive"].append(o["drive_min"])
            out["transfer_minutes"] += sum(m.duration_min for m in mine)
            out["transferred_ids"].append((x.store.rooftop_id, rid))
        else:
            out["tomorrow"] += 1
    # score: every store's finished day under the reality model
    kept_own, kept_tr = [], []
    for k, x in enumerate(sd):
        day = x.snap(x.morning.calendar.open_min)
        dur, arr = reality_samplers(900 + 10 * gi + k)
        sim = simulate_plan(day, list(day.operations), ConfidenceModel(samples=K), duration_sampler=dur, arrival_sampler=arr)
        for r in day.repair_orders:
            f = sim["finish"].get(r.ro_id)
            if f is None:
                continue
            p = float(np.mean(f <= r.promise_min))
            (kept_own if r.ro_id in x.own else kept_tr).append(p)
    out["kept_own"] = kept_own
    out["kept_transferred"] = kept_tr
    return out


def _placement(x: StoreDay, t: int, jobs: list[JobSpec], model: ConfidenceModel) -> list[dict]:
    from pravex.services.promise_quote import insert_jobs, working_plan

    snap, _ = working_plan(x.snap(t))
    placed = insert_jobs(snap, jobs, arrival_min=t)
    assert placed is not None
    return [{"start_min": o.start_min, "end_min": o.end_min, "bay_id": o.bay_id, "tech_id": o.tech_id} for o in placed]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--groups", type=int, default=15)
    ap.add_argument("--out", type=Path, default=ROOT / "docs" / "promise_network_results.json")
    a = ap.parse_args()
    days_map = by_day(load_visits(EXT / "SampleCarServiceData" / "Sample Volkswagen Service Data English.csv"))
    eligible = sorted(d for d, v in days_map.items() if d.weekday() < 6 and 20 <= len(v) <= 160)
    rng = random.Random(23)
    model = history_model()
    rows = []
    t0 = time.perf_counter()
    for gi in range(a.groups):
        dates = rng.sample(eligible, 4)
        solo = run_group(days_map, dates, gi, model, use_network=False)
        net = run_group(days_map, dates, gi, model, use_network=True)
        rows.append(
            {
                "group": gi,
                "dates": [d.isoformat() for d in dates],
                "solo": {k: v for k, v in solo.items() if k != "transferred_ids"},
                "network": {k: v for k, v in net.items() if k != "transferred_ids"},
            }
        )
        print(
            f"group {gi:2d} vehicles {net['vehicles']:3d} today solo {solo['home']:3d} network {net['home'] + net['transferred']:3d} (+{net['transferred']}) "
            f"kept own {statistics.fmean(solo['kept_own']):.3f}->{statistics.fmean(net['kept_own']):.3f} transferred {statistics.fmean(net['kept_transferred']) if net['kept_transferred'] else float('nan'):.3f} ({time.perf_counter() - t0:.0f}s)",
            flush=True,
        )
    veh = sum(r["network"]["vehicles"] for r in rows)
    solo_today = sum(r["solo"]["home"] for r in rows)
    tr = sum(r["network"]["transferred"] for r in rows)
    net_today = sum(r["network"]["home"] + r["network"]["transferred"] for r in rows)
    own_solo = [p for r in rows for p in r["solo"]["kept_own"]]
    own_net = [p for r in rows for p in r["network"]["kept_own"]]
    kept_tr = [p for r in rows for p in r["network"]["kept_transferred"]]
    hours = sum(r["network"]["transfer_minutes"] for r in rows) / 60
    pb = PriceBook()
    store_days = 4 * len(rows)
    per_store_day = {"transfers": tr / store_days, "labour_hours": hours / store_days}
    annual_days = 306  # Mon-Sat working days
    summary = {
        "groups": len(rows),
        "store_days": store_days,
        "vehicles": veh,
        "served_today_solo_pct": round(100 * solo_today / veh, 1),
        "served_today_network_pct": round(100 * net_today / veh, 1),
        "transferred": tr,
        "transferred_pct_of_vehicles": round(100 * tr / veh, 1),
        "transferred_kept_pct": round(100 * statistics.fmean(kept_tr), 1) if kept_tr else None,
        "home_promises_kept_solo_pct": round(100 * statistics.fmean(own_solo), 1),
        "home_promises_kept_with_network_pct": round(100 * statistics.fmean(own_net), 1),
        # 95% bootstrap intervals, resampled by dealer group
        "served_today_gain_pts_ci95": ci_pct(
            rows,
            lambda rs: (
                (sum(r["network"]["home"] + r["network"]["transferred"] - r["solo"]["home"] for r in rs)) / max(1, sum(r["network"]["vehicles"] for r in rs))
            ),
        ),
        "transferred_kept_ci95": ci_pct(
            [r for r in rows if r["network"]["kept_transferred"]],
            lambda rs: sum(sum(r["network"]["kept_transferred"]) for r in rs) / max(1, sum(len(r["network"]["kept_transferred"]) for r in rs)),
        )
        if kept_tr
        else None,
        "median_drive_min": statistics.median([d for r in rows for d in r["network"]["transfer_drive"]]) if tr else None,
        "labour_hours_sold_today_per_store_day": round(per_store_day["labour_hours"], 2),
        "per_store_per_year": {
            "transfers": round(per_store_day["transfers"] * annual_days),
            "labour_hours_sold_today": round(per_store_day["labour_hours"] * annual_days),
            "dealer_value_inr": round(per_store_day["labour_hours"] * annual_days * pb.dealer_value_per_bay_hour),
            "pravex_fee_inr": round(per_store_day["transfers"] * annual_days * pb.fee_per_network_transfer),
        },
        "reality_model": "confidence_eval.reality_samplers; drive times and store locations modelled",
    }
    print(json.dumps(summary, indent=1))
    a.out.write_text(json.dumps({"summary": summary, "groups": rows}, indent=2))


if __name__ == "__main__":
    main()
