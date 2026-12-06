"""PRAVEX on public data.

jsplib : scheduling accuracy on the standard job-shop benchmark library (JSPLIB, github.com/tamy0612/JSPLIB),
         instances with a proven optimum that fits in one working day (<= 1,440 min). Each machine becomes a bay
         with its own technician, each job a repair order whose jobs run in the instance's order, and every
         promise is set to the proven optimal makespan: a perfect scheduler breaks zero promises. Reported: share
         of instances with zero broken promises, and the makespan gap to the proven optimum.
vw     : real dealer days from a public Volkswagen service history (255k visits, 2005-2013): real arrivals,
         models and invoice-derived work content; modelled times, staffing and disruptions. PRAVEX vs the advisor
         rule on promises, bay-hours, Promise Confidence, and the business impact at that dealer's real volume.

Usage: PYTHONPATH=backend:. python benchmarks/public_benchmarks.py --part all --out docs/public_data_results.json
Data: bash scripts/fetch_public_data.sh  (clones both sources into data/external, never committed)
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT))

from benchmarks.stats import ci_pct, ratio_of_sums  # noqa: E402
from tests.production.oracle import check_plan  # noqa: E402

from pravex.adapters.public_dealer_data import by_day, day_snapshot, load_visits  # noqa: E402
from pravex.agents.reference_agents import build_recovery_proposal  # noqa: E402
from pravex.domain.models import Bay, OperatingCalendar, Operation, OperationState, RepairOrder, RooftopSnapshot, Technician  # noqa: E402
from pravex.planning.baselines import baseline_plans  # noqa: E402
from pravex.planning.economics import EconomicWeights  # noqa: E402
from pravex.planning.hybrid import plan_hybrid  # noqa: E402
from pravex.services.confidence import promise_confidence  # noqa: E402
from pravex.services.ledger import PriceBook  # noqa: E402
from pravex.services.recovery import blast_radius  # noqa: E402
from pravex.sim.generator import generate_scenario  # noqa: E402
from pravex.verify.constraints import IndependentVerifier  # noqa: E402

W = EconomicWeights()
EXT = ROOT / "data" / "external"


# ------------------------------------------------------------------ JSPLIB
def jssp_snapshot(name: str, text: str, optimum: int, slack: float = 1.0) -> RooftopSnapshot:
    nums = [int(x) for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#") for x in line.split()]
    n, m = nums[0], nums[1]
    vals = nums[2:]
    bays = tuple(Bay(bay_id=f"M{k:02d}", bay_type="machine", capabilities=(f"m{k}",), max_lift_kg=4000) for k in range(m))
    techs = tuple(Technician(tech_id=f"T{k:02d}", name=f"T{k}", skills=(f"m{k}",), available_from=0, available_to=1440) for k in range(m))
    ros, ops = [], []
    for j in range(n):
        row = vals[j * 2 * m : (j + 1) * 2 * m]
        prev = None
        for k in range(m):
            mach, dur = row[2 * k], row[2 * k + 1]
            oid = f"J{j:02d}-{k:02d}"
            ops.append(
                Operation(
                    op_id=oid,
                    ro_id=f"J{j:02d}",
                    duration_min=max(1, dur),
                    required_skill=f"m{mach}",
                    required_bay_capability=f"m{mach}",
                    depends_on=(prev,) if prev else (),
                    state=OperationState.PENDING,
                )
            )
            prev = oid
        ros.append(RepairOrder(ro_id=f"J{j:02d}", vehicle_token=f"tok-{name}-{j}", promise_min=int(optimum * slack), lateness_penalty_usd_per_min=1.0))
    return RooftopSnapshot(
        tenant_id="t-jsplib",
        rooftop_id=name,
        state_version=1,
        now_min=0,
        calendar=OperatingCalendar(open_min=0, close_min=1440),
        bays=bays,
        technicians=techs,
        repair_orders=tuple(ros),
        operations=tuple(ops),
    )


def run_jsplib(budgets: tuple[float, ...], slacks: tuple[float, ...] = (1.0,)) -> dict:
    lib = EXT / "jsplib"
    meta = json.loads((lib / "instances.json").read_text())
    picked = [x for x in meta if x.get("optimum") and x["optimum"] <= 1440 and x["jobs"] * x["machines"] <= 400]
    rows = []
    for x, sl, b in [(x, sl, b) for sl in slacks for b in budgets for x in picked]:
        snap = jssp_snapshot(x["name"], (lib / x["path"]).read_text(), int(x["optimum"]), sl)
        if True:
            t = time.perf_counter()
            res = plan_hybrid(snap, weights=W, budget_s=b)
            dt = time.perf_counter() - t
            ends = [o.end_min for o in res.best.ops if o.end_min is not None]
            carried = sum(1 for o in res.best.ops if o.end_min is None)
            mk = max(ends) if ends and not carried else None
            ok = check_plan(snap, res.best.ops).ok
            rows.append(
                {
                    "instance": x["name"],
                    "promise_x_optimum": sl,
                    "tardiness_min": res.best.cost.late_min_total,
                    "jobs": x["jobs"],
                    "machines": x["machines"],
                    "optimum": x["optimum"],
                    "budget_s": b,
                    "time_s": round(dt, 2),
                    "broken": res.best.cost.late_ro_count,
                    "makespan": mk,
                    "gap_pct": round(100 * (mk - x["optimum"]) / x["optimum"], 2) if mk else None,
                    "oracle_ok": ok,
                }
            )
            r = rows[-1]
            print(
                f"{r['instance']:6s} {r['jobs']}x{r['machines']} opt {r['optimum']} b={b} broken {r['broken']} makespan {r['makespan']} gap {r['gap_pct']}% {dt:.1f}s ok={ok}",
                flush=True,
            )
    summary = {}
    for sl, b in [(sl, b) for sl in slacks for b in budgets]:
        rs = [r for r in rows if r["budget_s"] == b and r["promise_x_optimum"] == sl]
        gaps = [r["gap_pct"] for r in rs if r["gap_pct"] is not None]
        summary[f"promise={sl}xopt,budget={b}s"] = {
            "instances": len(rs),
            "zero_broken_pct": round(100 * sum(r["broken"] == 0 for r in rs) / len(rs), 1),
            "within_5pct_of_optimum_pct": round(100 * sum(g <= 5 for g in gaps) / len(rs), 1),
            "within_10pct_of_optimum_pct": round(100 * sum(g <= 10 for g in gaps) / len(rs), 1),
            "mean_gap_pct": round(statistics.fmean(gaps), 2) if gaps else None,
            "feasible_pct": round(100 * sum(r["oracle_ok"] for r in rs) / len(rs), 1),
        }
    return {"summary": summary, "rows": rows, "source": "JSPLIB (github.com/tamy0612/JSPLIB), instances with proven optimum <= 1,440"}


# ------------------------------------------------------------------ VW dealer days
def run_vw(n_days: int, seed: int = 7) -> dict:
    csv_path = EXT / "SampleCarServiceData" / "Sample Volkswagen Service Data English.csv"
    visits = load_visits(csv_path)
    days = by_day(visits)
    eligible = sorted(d for d, v in days.items() if d.weekday() < 6 and 20 <= len(v) <= 160)
    rng = random.Random(seed)
    sample = sorted(rng.sample(eligible, min(n_days, len(eligible))))
    years = {}
    for d, v in days.items():
        years[d.year] = years.get(d.year, 0) + len(v)
    full_years = [c for y, c in years.items() if 2006 <= y <= 2012]
    rows = []
    for i, d in enumerate(sample):
        morning = day_snapshot(d, days[d], seed=10_000 + i)
        sc = generate_scenario(10_000 + i, "metro", morning=morning)
        snap = sc.snapshot
        br = blast_radius(snap)
        t = time.perf_counter()
        res = plan_hybrid(snap, weights=W)
        dt = time.perf_counter() - t
        b = baseline_plans(snap, W, include_best_rule=False, cache=res.rule_cache)
        adv = b["B2_advisor_rule"]
        ov = {p: o.eta_p90_min for p, o in res.best.sourcing.items() if o.offer_id}
        prop = build_recovery_proposal(snap, res.best.ops, res.best.sourcing, proposer_id="vw", idempotency_key=f"vw-{d}")
        rows.append(
            {
                "day": d.isoformat(),
                "vehicles": len(days[d]),
                "jobs": len(snap.operations),
                "technicians": len(snap.technicians),
                "disruptions": [x.kind for x in sc.disruptions],
                "ros_at_risk": br["summary"]["ros_at_risk"],
                "broken_advisor": adv.cost.late_ro_count,
                "broken_pravex": res.best.cost.late_ro_count,
                "spill_min_advisor": adv.cost.spilled_labour_min,
                "spill_min_pravex": res.best.cost.spilled_labour_min,
                "cost_advisor": adv.total_usd,
                "cost_pravex": res.best.total_usd,
                "expected_kept_advisor": promise_confidence(snap, adv.ops)["summary"]["expected_kept"],
                "expected_kept_pravex": promise_confidence(snap, res.best.ops)["summary"]["expected_kept"],
                "time_s": round(dt, 2),
                "oracle_ok": check_plan(snap, res.best.ops, ov).ok,
                "verified": prop is None or IndependentVerifier().verify(prop, snap).ok,
            }
        )
        r = rows[-1]
        print(
            f"{r['day']} vehicles {r['vehicles']:3d} broken {r['broken_advisor']:2d}->{r['broken_pravex']:2d} E[kept] {r['expected_kept_advisor']:.1f}->{r['expected_kept_pravex']:.1f} {dt:.1f}s ok={r['oracle_ok']} ver={r['verified']}",
            flush=True,
        )

    adv_b = sum(r["broken_advisor"] for r in rows)
    px_b = sum(r["broken_pravex"] for r in rows)
    at_risk = sum(r["ros_at_risk"] for r in rows) or 1
    bay_h = sum(max(0, r["spill_min_advisor"] - r["spill_min_pravex"]) for r in rows) / 60.0
    per_stall_promises = (adv_b - px_b) / at_risk
    per_stall_hours = bay_h / at_risk
    annual = round(statistics.fmean(full_years))
    pb = PriceBook()
    stalls = annual * 0.05
    promises = stalls * per_stall_promises
    hours = stalls * per_stall_hours
    value = promises * pb.dealer_value_per_promise + hours * pb.dealer_value_per_bay_hour
    fees = promises * pb.fee_per_promise + hours * pb.fee_per_bay_hour
    revenue = fees + 12 * pb.platform_fee_per_rooftop_month
    cost_to_serve = 12 * 3000.0
    return {
        "days": len(rows),
        "summary": {
            "no_more_broken_than_advisor_pct": round(100 * sum(r["broken_pravex"] <= r["broken_advisor"] for r in rows) / len(rows), 1),
            "broken_per_day_advisor": round(adv_b / len(rows), 2),
            "broken_per_day_pravex": round(px_b / len(rows), 2),
            "breaks_prevented_pct": round(100 * (1 - px_b / adv_b), 1) if adv_b else None,
            # 95% bootstrap interval, resampled by day
            "breaks_prevented_ci95": [round(100 - x, 1) for x in reversed(ci_pct(rows, ratio_of_sums("broken_pravex", "broken_advisor")))] if adv_b else None,
            "expected_kept_gain_per_day": round(statistics.fmean(r["expected_kept_pravex"] - r["expected_kept_advisor"] for r in rows), 2),
            "bay_hours_recovered_per_day": round(bay_h / len(rows), 2),
            "cost_reduction_pct": round(100 * (1 - sum(r["cost_pravex"] for r in rows) / sum(r["cost_advisor"] for r in rows)), 1),
            "verified_pct": round(100 * sum(r["verified"] for r in rows) / len(rows), 1),
            "oracle_ok_pct": round(100 * sum(r["oracle_ok"] for r in rows) / len(rows), 1),
            "time_p95_s": sorted(r["time_s"] for r in rows)[min(len(rows) - 1, int(0.95 * len(rows)))],
        },
        "business_at_this_dealer": {
            "annual_service_visits": annual,
            "stall_events_per_year": round(stalls),
            "promises_protected_per_stall": round(per_stall_promises, 3),
            "bay_hours_recovered_per_stall": round(per_stall_hours, 3),
            "promises_protected_per_year": round(promises),
            "bay_hours_recovered_per_year": round(hours),
            "dealer_value_inr": round(value),
            "pravex_revenue_inr": round(revenue),
            "dealer_net_gain_inr": round(value - revenue),
            "dealer_roi_multiple": round(value / revenue, 1),
            "pravex_gross_margin_pct": round(100 * (revenue - cost_to_serve) / revenue, 1),
            "assumptions": "5% stall rate and INR unit values from the ideation deck (unvalidated); per-stall outcomes measured on these real days",
        },
        "rows": rows,
        "source": "github.com/selmandikici/SampleCarServiceData (no licence file: evaluated locally, not redistributed); date, model and invoice only",
    }


def run_vw_headroom(n_days: int = 60, picks: tuple[int, ...] = (1, 6, 14, 16, 19, 28, 48, 56), seed: int = 7) -> dict:
    """Is recovery near its ceiling on real days? Re-solve the busiest sampled days with a 30 s search."""
    visits = load_visits(EXT / "SampleCarServiceData" / "Sample Volkswagen Service Data English.csv")
    days = by_day(visits)
    eligible = sorted(d for d, v in days.items() if d.weekday() < 6 and 20 <= len(v) <= 160)
    sample = sorted(random.Random(seed).sample(eligible, min(n_days, len(eligible))))
    rows = []
    for i in picks:
        d = sample[i]
        snap = generate_scenario(10_000 + i, "metro", morning=day_snapshot(d, days[d], seed=10_000 + i)).snapshot
        r4 = plan_hybrid(snap, weights=W)
        r30 = plan_hybrid(snap, weights=W, budget_s=30.0)
        adv = baseline_plans(snap, W, include_best_rule=False, cache=r4.rule_cache)["B2_advisor_rule"].cost.late_ro_count
        rows.append(
            {
                "day": d.isoformat(),
                "advisor": adv,
                "pravex_4_4s": r4.best.cost.late_ro_count,
                "search_30s": r30.best.cost.late_ro_count,
                "status_30s": r30.cpsat_status,
            }
        )
        print(rows[-1], flush=True)
    gain = sum(r["advisor"] - r["pravex_4_4s"] for r in rows)
    ref = sum(r["advisor"] - r["search_30s"] for r in rows)
    return {"rows": rows, "captured_pct": round(100 * gain / ref, 1) if ref else 100.0, "proven_optimal_days": sum("OPTIMAL" in r["status_30s"] for r in rows)}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--part", choices=["jsplib", "jsplib_slack", "jsplib_gate", "vw", "vw_headroom", "all"], default="all")
    ap.add_argument("--vw-days", type=int, default=60)
    ap.add_argument("--out", type=Path, default=ROOT / "docs" / "public_data_results.json")
    a = ap.parse_args()
    out = json.loads(a.out.read_text()) if a.out.exists() else {}
    if a.part in ("jsplib", "all"):
        out["jsplib"] = run_jsplib((4.4, 30.0))
        print(json.dumps(out["jsplib"]["summary"], indent=1))
    if a.part in ("jsplib_slack", "all"):
        out["jsplib_slack"] = run_jsplib((4.4,), (1.05, 1.10))
        print(json.dumps(out["jsplib_slack"]["summary"], indent=1))
    if a.part == "jsplib_gate":  # release gate: the product budget with a 5% promise buffer only
        out["jsplib_gate"] = run_jsplib((4.4,), (1.05,))
        print(json.dumps(out["jsplib_gate"]["summary"], indent=1))
    if a.part in ("vw", "all"):
        out["vw"] = run_vw(a.vw_days)
        print(json.dumps({k: out["vw"][k] for k in ("summary", "business_at_this_dealer")}, indent=1))
    if a.part in ("vw_headroom", "all"):
        out["vw_headroom"] = run_vw_headroom(a.vw_days)
        print(json.dumps({k: v for k, v in out["vw_headroom"].items() if k != "rows"}))
    a.out.write_text(json.dumps(out, indent=2))
