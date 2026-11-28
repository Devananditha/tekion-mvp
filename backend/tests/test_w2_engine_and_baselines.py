from __future__ import annotations

import json
from pathlib import Path

from app.datagen.generator import build_day, build_hero_day
from app.domain.scenario import build_scenario
from app.services.baselines import run_baseline_comparison
from app.services.recovery import create_recovery
from app.services.verifier import verify_actions

ROOT = Path(__file__).resolve().parents[2]


def test_blr_hero_01_multi_op_recovery_and_independent_c1_to_c7_within_10s():
    hero = build_hero_day()
    recovery = create_recovery(hero)
    assert recovery["status"] == "FEASIBLE"
    assert recovery["engine"] == "CP_SAT"
    assert recovery["solver_status"] == "OPTIMAL"
    assert recovery["termination_reason"] == "PROVEN_OPTIMAL"
    assert recovery["fallback_reason"] is None
    assert recovery["currency"] == "INR"
    assert recovery["solver_runtime_ms"] <= 10000.0
    assert recovery["selected_supplier"]["supplier_id"] == "SUP-BLR-HOTSHOT"
    assert recovery["objective"]["currency"] == "INR"
    assert "objective_components" in recovery

    # All 67 operations across 31 ROs must be scheduled cleanly and independently verified.
    assert len(recovery["actions"]) == len(hero["operations"]) == 67
    ver = verify_actions("blr-hero-check", recovery["actions"], hero, recovery["selected_supplier"]["supplier_id"])
    assert ver.verdict == "PASS", ver.violations

    # RO-BLR-014 completes before 16:00 (960) promise & no non-completed op touches T-12 after 11:15 (675).
    ro14_ops = [a for a in recovery["actions"] if a["repair_order_id"] == "RO-BLR-014"]
    assert max(a["end_min"] for a in ro14_ops) <= 960
    assert recovery["metrics"]["heavy_bay_blocked_avoided_min"] == 165
    for a in recovery["actions"]:
        orig = next(op for op in hero["operations"] if op["operation_id"] == a["operation_id"])
        if orig.get("status") != "COMPLETED" and a["technician_id"] == "T-12":
            assert a["end_min"] <= 675


def test_verifier_enforces_real_multi_op_c3_precedence_and_completeness():
    hero = build_hero_day()
    recovery = create_recovery(hero)
    supplier = recovery["selected_supplier"]["supplier_id"]

    # Violate C3: push OP-BLR-014-3 earlier than OP-BLR-014-2 completion.
    broken_prec = [dict(a) for a in recovery["actions"]]
    op2 = next(a for a in broken_prec if a["operation_id"] == "OP-BLR-014-2")
    op3 = next(a for a in broken_prec if a["operation_id"] == "OP-BLR-014-3")
    op3["start_min"] = op2["end_min"] - 10
    op3["end_min"] = op3["start_min"] + 30
    res_prec = verify_actions("blr-c3-fail", broken_prec, hero, supplier)
    assert res_prec.verdict == "FAIL"
    assert not next(c for c in res_prec.constraints if c.constraint_id == "C3").passed

    # Violate C3 completeness: drop one chained operation from the 67-op plan.
    missing_op = [dict(a) for a in recovery["actions"] if a["operation_id"] != "OP-BLR-014-3"]
    res_missing = verify_actions("blr-c3-missing", missing_op, hero, supplier)
    assert res_missing.verdict == "FAIL"
    assert not next(c for c in res_missing.constraints if c.constraint_id == "C3").passed


def test_all_three_disruption_families_recover_and_pass_verifier():
    for family in ("PARTS_DELAY", "TECH_ABSENCE", "BAY_OUTAGE"):
        day = build_day(20261108, disruption_family=family)
        rec = create_recovery(day)
        assert rec["status"] == "FEASIBLE", f"{family}: {rec.get('reason')}"
        assert rec["engine"] == "CP_SAT"
        assert rec["solver_status"] in {"OPTIMAL", "FEASIBLE"}
        sup_id = rec["selected_supplier"]["supplier_id"] if rec.get("selected_supplier") else None
        ver = verify_actions(f"fam-{family}", rec["actions"], day, sup_id)
        assert ver.verdict == "PASS", f"{family}: {ver.violations}"


def test_baseline_comparison_four_planners_on_same_snapshot_inr_and_usd():
    # 1. Bengaluru multi-op hero snapshot (INR)
    hero = build_hero_day()
    cmp_blr = run_baseline_comparison(hero)
    assert cmp_blr["currency"] == "INR"
    planners = cmp_blr["planners"]
    assert set(planners.keys()) == {"FIFO", "EDD", "CP_SAT_NO_SOURCING", "PRAVEX_INTEGRATED"}
    for key in ("FIFO", "EDD", "CP_SAT_NO_SOURCING", "PRAVEX_INTEGRATED"):
        assert planners[key]["status"] == "FEASIBLE"
        assert planners[key]["verification_verdict"] == "PASS"

    pravex_late = planners["PRAVEX_INTEGRATED"]["metrics"]["weighted_lateness_min"]
    fifo_late = planners["FIFO"]["metrics"]["weighted_lateness_min"]
    edd_late = planners["EDD"]["metrics"]["weighted_lateness_min"]
    assert pravex_late < fifo_late
    assert pravex_late < edd_late
    assert (
        planners["PRAVEX_INTEGRATED"]["metrics"]["heavy_bay_blocked_min"]
        < planners["CP_SAT_NO_SOURCING"]["metrics"]["heavy_bay_blocked_min"]
    )

    # 2. Preserved S-MATH-01 Stage 2 golden snapshot (USD)
    s_math = build_scenario()
    cmp_usd = run_baseline_comparison(s_math)
    assert cmp_usd["currency"] == "USD"
    assert cmp_usd["planners"]["PRAVEX_INTEGRATED"]["status"] == "FEASIBLE"
    assert cmp_usd["planners"]["PRAVEX_INTEGRATED"]["verification_verdict"] == "PASS"
    assert cmp_usd["planners"]["PRAVEX_INTEGRATED"]["ledger"]["delta"]["net_objective_delta_usd"] == 300.5


def test_dual_scenario_store_and_api_switching_between_s_math_01_and_blr_hero_01(client):
    c, _ = client
    # 1. Default scenario remains S-MATH-01 (USD)
    scens = c.get("/api/v1/scenarios").json()
    assert scens["active_scenario_id"] == "S-MATH-01"
    ids = {s["scenario_id"]: s for s in scens["scenarios"]}
    assert ids["S-MATH-01"]["currency"] == "USD"
    assert ids["BLR-HERO-01"]["currency"] == "INR"

    # 2. Switch cleanly to BLR-HERO-01 (INR)
    switched = c.post("/api/v1/demo/reset?scenario_id=BLR-HERO-01").json()
    assert switched["status"] == "RESET"
    assert switched["scenario_id"] == "BLR-HERO-01"
    state = c.get("/api/v1/state").json()
    assert state["scenario_id"] == "BLR-HERO-01"
    assert len(state["repair_orders"]) == 31
    assert len(state["operations"]) == 67

    metrics_inr = c.get("/api/v1/metrics").json()
    assert metrics_inr["currency"] == "INR"
    assert metrics_inr["active_ro_count"] == 31
    assert metrics_inr["active_bay_count"] == 10
    assert "objective_components" in metrics_inr

    prop = c.post("/api/v1/recovery/proposals").json()
    assert prop["engine"] == "CP_SAT"
    assert prop["solver_status"] == "OPTIMAL"
    assert len(prop["actions"]) == 67

    ver = c.post(f"/api/v1/proposals/{prop['proposal_id']}/verify").json()
    assert ver["verdict"] == "PASS"

    appr = c.post(
        f"/api/v1/proposals/{prop['proposal_id']}/approve",
        json={"decision": "APPROVE", "reason": "Approve W2 BLR-HERO-01 multi-operation recovery."},
    )
    assert appr.status_code == 200
    assert appr.json()["outbox_count"] == 3

    cmp_api = c.get("/api/v1/baselines/compare").json()
    assert cmp_api["currency"] == "INR"
    assert cmp_api["planners"]["PRAVEX_INTEGRATED"]["verification_verdict"] == "PASS"

    replay_blr = c.get("/api/v1/replay/BLR-HERO-01").json()
    assert replay_blr["ledger"]["currency"] == "INR"

    # 3. Reset back to S-MATH-01 (USD) preserves exact baseline metrics
    back = c.post("/api/v1/demo/reset?scenario_id=S-MATH-01").json()
    assert back["scenario_id"] == "S-MATH-01"
    assert c.get("/api/v1/metrics").json()["objective_delta_usd"] == 300.5


def test_zero_temporal_lookahead_excludes_future_disruptions():
    """Disruptions with observed_at_min > now_min must not leak into readiness or scheduling."""
    from copy import deepcopy

    from app.services.ledger import resource_disruption_windows
    from app.services.readiness import evaluate_all

    # Baseline clean copy at now_min=600 with future disruptions observed at 660
    state = deepcopy(build_day(20261108, disruption_family="TECH_ABSENCE"))
    state["now_min"] = 600
    state["disruptions"] = [
        {
            "event_id": "EVT-FUTURE-TECH",
            "type": "TECH_ABSENCE",
            "target": "T-04",
            "absent_from_min": 660,
            "absent_to_min": 1020,
            "observed_at_min": 660,
        },
        {
            "event_id": "EVT-FUTURE-BAY",
            "type": "BAY_OUTAGE",
            "target": "B-01",
            "offline_from_min": 660,
            "offline_to_min": 960,
            "observed_at_min": 660,
        },
        {
            "event_id": "EVT-FUTURE-PART",
            "type": "PARTS_DELAY",
            "target": state["repair_orders"][0]["id"],
            "part_id": "PART-BLR-SERV-KIT",
            "original_eta_min": 480,
            "revised_eta_min": 900,
            "delay_min": 420,
            "observed_at_min": 660,
        },
    ]

    tech_wins, bay_wins = resource_disruption_windows(state)
    assert tech_wins == {}
    assert bay_wins == {}

    readiness_at_600 = evaluate_all(state)
    for item in readiness_at_600:
        joined = " ".join(item["reasons"])
        assert "unavailable during scheduled window" not in joined
        assert "out of service during scheduled window" not in joined

    rec_at_600 = create_recovery(state)
    assert rec_at_600["status"] == "FEASIBLE"
    assert rec_at_600.get("selected_supplier") is None

    # Once clock advances to observation time (660), both future outages become active.
    state["now_min"] = 660
    tech_wins_now, bay_wins_now = resource_disruption_windows(state)
    assert "T-04" in tech_wins_now
    assert "B-01" in bay_wins_now

    # Legacy S-MATH-01 disruptions without observed_at_min remain active.
    s_math = build_scenario()
    s_math_readiness = {r["repair_order_id"]: r for r in evaluate_all(s_math)}
    assert s_math_readiness["RO-104"]["readiness"] == "BLOCKED"


def test_create_recovery_respects_total_time_limit_cap_truthfully():
    """create_recovery bounds total Pareto loop wall time and marks TIME_LIMIT truthfully."""
    from copy import deepcopy

    hero = build_hero_day()
    # Add 5 non-dominated eligible Pareto offers (faster/pricier vs slower/cheaper trade-offs)
    base_offer = deepcopy(next(o for o in hero["supplier_offers"] if o["supplier_id"] == "SUP-BLR-HOTSHOT"))
    extra_offers = []
    for idx in range(1, 6):
        o = deepcopy(base_offer)
        o["supplier_id"] = f"SUP-BLR-PARETO-{idx}"
        o["supplier_name"] = f"Pareto Courier {idx}"
        eta = 765 + idx * 15
        o["eta_p10"] = eta - 10
        o["eta_p50"] = eta
        o["eta_p90"] = eta + 25 + idx * 5
        o["eta_samples"] = [o["eta_p10"], o["eta_p50"], o["eta_p90"]]
        o["freight_inr"] = float(2500 - idx * 250)
        extra_offers.append(o)
    hero["supplier_offers"].extend(extra_offers)

    # Strict 0.35s cumulative cap across 6 non-dominated offers must stop cleanly before 6 full solves.
    capped = create_recovery(hero, stage_time_limit_sec=2.0, total_time_limit_sec=0.35)
    assert capped["solver_runtime_ms"] < 2500.0
    assert capped["termination_reason"] == "TIME_LIMIT"
    assert capped["solver_status"] in {"FEASIBLE", "UNKNOWN"}
    if capped["status"] == "FEASIBLE":
        sup_id = capped["selected_supplier"]["supplier_id"] if capped.get("selected_supplier") else None
        ver = verify_actions("capped-pareto", capped["actions"], hero, sup_id)
        assert ver.verdict == "PASS", ver.violations

    # Tiny exhausted cap (0.001s) before any offer solves returns UNKNOWN / TIME_LIMIT cleanly.
    exhausted = create_recovery(hero, stage_time_limit_sec=0.001, total_time_limit_sec=0.001)
    assert exhausted["termination_reason"] == "TIME_LIMIT"
    assert exhausted["solver_status"] in {"FEASIBLE", "UNKNOWN"}
