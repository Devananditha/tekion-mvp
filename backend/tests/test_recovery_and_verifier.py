from app.domain.models import CONSTRAINT_NAMES
from app.domain.scenario import build_scenario
from app.services.eta_stats import P2QuantileEstimator, StreamingETAEstimator, WelfordStats
from app.services.ledger import reconcile_decision_ledger
from app.services.readiness import classify_order
from app.services.recovery import create_recovery, eligible_supplier_offers
from app.services.verifier import verify_actions


def test_supplier_filter_rejects_unknown_fitment_and_stale_data():
    state = build_scenario()
    accepted, rejected = eligible_supplier_offers(state, "PART-SOLENOID")
    assert [x["supplier_id"] for x in accepted] == ["REGIONAL-HOTSHOT", "SISTER-STORE"]
    bad = next(x for x in rejected if x["supplier_id"] == "LOW-COST-UNKNOWN")
    assert "FITMENT_MISMATCH_OR_UNKNOWN" in bad["rejection_reasons"]
    assert "STALE_SUPPLIER_DATA" in bad["rejection_reasons"]


def test_readiness_unknown_precedes_other_states():
    state = build_scenario()
    order = dict(state["repair_orders"][0])
    order["physical_state"] = "UNKNOWN"
    result = classify_order(order, state)
    assert result["readiness"] == "UNKNOWN"


def test_readiness_strict_precedence_and_fail_closed_gates():
    state = build_scenario()
    # Even when a part is DELAYED (which would otherwise be BLOCKED), UNKNOWN physical state wins.
    ro104 = dict(next(o for o in state["repair_orders"] if o["id"] == "RO-104"))
    ro104["physical_state"] = "UNKNOWN"
    assert classify_order(ro104, state)["readiness"] == "UNKNOWN"

    # Unverified fitment fails closed as UNKNOWN even if part status would otherwise block.
    state_unverified = build_scenario()
    state_unverified["parts"]["PART-SOLENOID"]["fitment"] = "UNVERIFIED"
    ro104_orig = next(o for o in state_unverified["repair_orders"] if o["id"] == "RO-104")
    assert classify_order(ro104_orig, state_unverified)["readiness"] == "UNKNOWN"

    # Missing required certification yields BLOCKED (not READY).
    state_cert = build_scenario()
    ro106 = dict(next(o for o in state_cert["repair_orders"] if o["id"] == "RO-106"))
    ro106["technician_id"] = "T-06"  # lacks high-voltage-safe certification
    res_cert = classify_order(ro106, state_cert)
    assert res_cert["readiness"] == "BLOCKED"
    assert any("certification" in r for r in res_cert["reasons"])


def test_streaming_eta_p2_and_welford_with_conservative_fallback():
    welford = WelfordStats()
    for val in [10.0, 20.0, 30.0, 40.0]:
        welford.update(val)
    assert welford.count == 4
    assert welford.mean == 25.0
    assert round(welford.variance, 4) == round(500.0 / 3.0, 4)

    p50 = P2QuantileEstimator(0.50)
    for val in [825, 825, 825, 830, 820, 825, 845, 825, 855, 825, 825, 835, 855, 825, 825, 855, 855, 825, 855, 825, 855, 855, 825]:
        p50.update(val)
    assert p50.estimate() is not None
    assert abs(p50.estimate() - 825.0) < 5.0

    # Sparse samples (< 5) trigger conservative prior fallback.
    sparse = StreamingETAEstimator()
    sparse.add_many([780, 800])
    summary = sparse.summarize(prior_p10=780, prior_p50=810, prior_p90=900, tick_minutes=5)
    assert summary["conservative_fallback_used"] is True
    assert summary["estimation_method"] == "CONSERVATIVE_PRIOR"
    assert summary["eta_p90"] == 900


def test_canonical_recovery_passes_independent_c1_to_c7_and_reconciles_ledger():
    state = build_scenario()
    recovery = create_recovery(state)
    assert recovery["status"] == "FEASIBLE"
    # Stage 3 §6/§7 solver contract: never conflate engine, native status, termination, and fallback.
    assert recovery["engine"] == "CP_SAT"
    assert recovery["solver_status"] == "OPTIMAL"
    assert recovery["termination_reason"] == "PROVEN_OPTIMAL"
    assert recovery["fallback_reason"] is None
    assert recovery["selected_supplier"]["supplier_id"] == "REGIONAL-HOTSHOT"
    assert recovery["selected_supplier"]["eta_stats"]["estimation_method"] == "P2_WELFORD_STREAMING"

    # Every non-selected offer retains typed rejection reasons.
    rejected_ids = {r["supplier_id"]: r["rejection_reasons"] for r in recovery["rejected_offers"]}
    assert "LOW-COST-UNKNOWN" in rejected_ids
    assert "SISTER-STORE" in rejected_ids
    assert len(rejected_ids["SISTER-STORE"]) > 0

    # Canonical S-MATH-01 ledger reconciliation checks.
    metrics = recovery["metrics"]
    obj = recovery["objective"]
    ledger = recovery["ledger"]
    assert metrics["baseline_completion_min"] == 1110
    assert metrics["baseline_completion_tick"] == 222
    assert metrics["ro104_completion_min"] == 945
    assert metrics["ro104_completion_tick"] == 189
    assert ledger["delta"]["completion_earlier_min"] == 165
    assert ledger["delta"]["completion_earlier_ticks"] == 33
    assert metrics["customer_promise_min"] == 960
    assert ledger["recovered"]["critical_promise_met"] is True
    assert metrics["heavy_bay_blocked_before_min"] == 195
    assert metrics["heavy_bay_blocked_after_min"] == 30
    assert metrics["heavy_bay_blocked_avoided_min"] == 165
    assert metrics["freight_usd"] == 37.0

    assert obj["baseline_gross_usd"] == 780.0
    assert obj["baseline_lateness_usd"] == 480.0
    assert obj["baseline_usd"] == 300.0
    assert obj["recovered_gross_usd"] == 1020.0
    assert obj["recovered_lateness_usd"] == 382.5
    assert obj["recovered_freight_usd"] == 37.0
    assert obj["recovered_usd"] == 600.5
    assert obj["delta_usd"] == 300.5

    result = verify_actions(
        "proposal-test",
        recovery["actions"],
        state,
        recovery["selected_supplier"]["supplier_id"],
    )
    assert result.verdict == "PASS"
    assert [c.constraint_id for c in result.constraints] == ["C1", "C2", "C3", "C4", "C5", "C6", "C7"]


def test_ledger_reconciliation_computes_dynamically_without_hardcoding():
    state = build_scenario()
    state["repair_orders"][0]["gross_usd"] = 200.0  # RO-101 +$80 in both baseline & recovered
    for offer in state["supplier_offers"]:
        if offer["supplier_id"] == "REGIONAL-HOTSHOT":
            offer["freight"] = 50.0  # +$13 freight
    recovery = create_recovery(state)
    obj = recovery["objective"]
    assert obj["baseline_gross_usd"] == 860.0
    assert obj["baseline_usd"] == 380.0
    assert obj["recovered_gross_usd"] == 1100.0
    assert obj["recovered_freight_usd"] == 50.0
    assert obj["recovered_usd"] == 667.5
    assert obj["delta_usd"] == 287.5


def test_cp_sat_fallback_works_when_ortools_unavailable(monkeypatch):
    import builtins

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name.startswith("ortools"):
            raise ImportError("Simulated missing ortools")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    state = build_scenario()
    recovery = create_recovery(state)
    assert recovery["status"] == "FEASIBLE"
    assert recovery["engine"] == "DETERMINISTIC_FALLBACK"
    assert recovery["solver_status"] == "NOT_RUN"
    assert recovery["termination_reason"] == "DEPENDENCY_UNAVAILABLE"
    assert recovery["fallback_reason"] == "ORTOOLS_NOT_INSTALLED"
    res = verify_actions("fallback-test", recovery["actions"], state, recovery["selected_supplier"]["supplier_id"])
    assert res.verdict == "PASS"


def test_cp_sat_unknown_time_limit_preserves_native_status_and_runs_verified_fallback(monkeypatch):
    from ortools.sat.python import cp_model

    monkeypatch.setattr(cp_model.CpSolver, "solve", lambda self, model: cp_model.UNKNOWN)
    state = build_scenario()
    recovery = create_recovery(state)
    assert recovery["status"] == "FEASIBLE"
    assert recovery["engine"] == "DETERMINISTIC_FALLBACK"
    assert recovery["solver_status"] == "UNKNOWN"
    assert recovery["termination_reason"] == "TIME_LIMIT"
    assert recovery["fallback_reason"] == "CP_SAT_TIME_LIMIT"
    res = verify_actions("timeout-fallback", recovery["actions"], state, recovery["selected_supplier"]["supplier_id"])
    assert res.verdict == "PASS"


def test_cp_sat_feasible_without_optimal_proof_preserves_feasible_status(monkeypatch):
    from ortools.sat.python import cp_model

    orig_solve = cp_model.CpSolver.solve
    call_count = {"n": 0}

    def partial_solve(self, model):
        res = orig_solve(self, model)
        call_count["n"] += 1
        # Simulate stage 2 tie-break timing out with a feasible (non-proven-optimal) assignment.
        if call_count["n"] == 2 and res == cp_model.OPTIMAL:
            return cp_model.FEASIBLE
        return res

    monkeypatch.setattr(cp_model.CpSolver, "solve", partial_solve)
    state = build_scenario()
    recovery = create_recovery(state)
    assert recovery["status"] == "FEASIBLE"
    assert recovery["engine"] == "CP_SAT"
    assert recovery["solver_status"] == "FEASIBLE"
    assert recovery["termination_reason"] == "TIME_LIMIT"
    assert recovery["fallback_reason"] is None


def test_fallback_fails_closed_when_independent_verifier_rejects_schedule(monkeypatch):
    import builtins

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name.startswith("ortools"):
            raise ImportError("Simulated missing ortools")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    state = build_scenario()
    from app.services import recovery as rec_mod

    # Simulate an unverified fallback schedule emitting a C4-violating bay swap so gate fails closed.
    bad_fb = [dict(a) for a in create_recovery(build_scenario())["actions"]]
    next(a for a in bad_fb if a["repair_order_id"] == "RO-104")["bay_id"] = "B-01"
    monkeypatch.setattr(rec_mod, "_fallback_plan", lambda st, rmap: bad_fb)
    recovery = create_recovery(state)
    assert recovery["status"] == "INFEASIBLE"
    assert recovery["outcome"] == "NO_RECOVERY"
    assert recovery["no_recovery_reason"] == "FALLBACK_VERIFICATION_FAILED"
    assert recovery["actions"] == []
    assert recovery["engine"] == "DETERMINISTIC_FALLBACK"
    assert recovery["solver_status"] == "NOT_RUN"
    assert recovery["termination_reason"] == "DEPENDENCY_UNAVAILABLE"
    assert recovery["fallback_reason"] == "ORTOOLS_NOT_INSTALLED"


def test_verifier_detects_double_booked_technician():
    state = build_scenario()
    recovery = create_recovery(state)
    actions = recovery["actions"]
    actions[1]["technician_id"] = actions[0]["technician_id"]
    actions[1]["start_min"] = actions[0]["start_min"] + 5
    actions[1]["end_min"] = actions[0]["end_min"] + 5
    result = verify_actions("bad-plan", actions, state, recovery["selected_supplier"]["supplier_id"])
    c6 = next(c for c in result.constraints if c.constraint_id == "C6")
    assert not c6.passed
    assert result.verdict == "FAIL"


def test_verifier_checks_high_voltage_certification_bay_lift_and_equipment():
    state = build_scenario()
    recovery = create_recovery(state)
    supplier = recovery["selected_supplier"]["supplier_id"]
    actions = recovery["actions"]
    ro104 = next(a for a in actions if a["repair_order_id"] == "RO-104")
    ro104["technician_id"] = "T-05"
    ro104["bay_id"] = "B-01"
    result = verify_actions("unsafe-resource-plan", actions, state, supplier)
    c1 = next(c for c in result.constraints if c.constraint_id == "C1")
    c4 = next(c for c in result.constraints if c.constraint_id == "C4")
    assert not c1.passed
    assert not c4.passed
    assert any("lift capacity" in x for x in c4.violations)
    assert any("equipment missing" in x for x in c4.violations)


def test_verifier_rejects_unauthorised_movement_of_immobilised_vehicle():
    state = build_scenario()
    recovery = create_recovery(state)
    actions = recovery["actions"]
    next(a for a in actions if a["repair_order_id"] == "RO-104")["movement_required"] = True
    result = verify_actions("movement-plan", actions, state, recovery["selected_supplier"]["supplier_id"])
    c7 = next(c for c in result.constraints if c.constraint_id == "C7")
    assert not c7.passed
    assert any("movement is not authorised" in x for x in c7.violations)


def test_verifier_rebuilds_context_from_snapshot_and_defends_against_spoofed_actions():
    state = build_scenario()
    recovery = create_recovery(state)
    supplier = recovery["selected_supplier"]["supplier_id"]

    # Spoofed physical_state="STABLE" and bay move on an IMMOBILISED order must still fail C7.
    actions_spoof_move = [dict(a) for a in recovery["actions"]]
    ro104 = next(a for a in actions_spoof_move if a["repair_order_id"] == "RO-104")
    ro104["physical_state"] = "STABLE"
    ro104["bay_id"] = "B-02"
    ro104["movement_required"] = False
    res_move = verify_actions("spoof-move", actions_spoof_move, state, supplier)
    assert res_move.verdict == "FAIL"
    assert not next(c for c in res_move.constraints if c.constraint_id == "C7").passed

    # Stripping required_parts on OP-104 and starting early must still fail C2 against server snapshot.
    actions_strip_parts = [dict(a) for a in recovery["actions"]]
    ro104_p = next(a for a in actions_strip_parts if a["repair_order_id"] == "RO-104")
    ro104_p["required_parts"] = []
    ro104_p["start_min"] = 700
    ro104_p["end_min"] = 820
    res_parts = verify_actions("strip-parts", actions_strip_parts, state, supplier)
    assert res_parts.verdict == "FAIL"
    assert not next(c for c in res_parts.constraints if c.constraint_id == "C2").passed

    # Shrinking duration or omitting an RO from the schedule must fail C3 completeness/duration checks.
    actions_short = [dict(a) for a in recovery["actions"][:-1]]
    actions_short[0]["end_min"] = actions_short[0]["start_min"] + 10
    res_short = verify_actions("short-plan", actions_short, state, supplier)
    assert res_short.verdict == "FAIL"
    assert not next(c for c in res_short.constraints if c.constraint_id == "C3").passed


def test_intentional_c1_through_c7_violations_individually():
    # C1: missing skill and missing certification
    state_c1 = build_scenario()
    actions_c1 = create_recovery(state_c1)["actions"]
    ro101 = next(a for a in actions_c1 if a["repair_order_id"] == "RO-101")
    ro101["technician_id"] = "T-03"  # lacks "service" skill
    res_c1 = verify_actions("c1-skill", actions_c1, state_c1, "REGIONAL-HOTSHOT")
    assert res_c1.verdict == "FAIL"
    assert not next(c for c in res_c1.constraints if c.constraint_id == "C1").passed

    # C2: operation starts before supplier ETA / ineligible stale supplier
    state_c2 = build_scenario()
    actions_c2 = create_recovery(state_c2)["actions"]
    ro104_c2 = next(a for a in actions_c2 if a["repair_order_id"] == "RO-104")
    ro104_c2["start_min"] = 780
    ro104_c2["end_min"] = 900
    res_c2 = verify_actions("c2-parts", actions_c2, state_c2, "REGIONAL-HOTSHOT")
    assert res_c2.verdict == "FAIL"
    assert not next(c for c in res_c2.constraints if c.constraint_id == "C2").passed

    res_c2_bad_sup = verify_actions("c2-sup", create_recovery(state_c2)["actions"], state_c2, "LOW-COST-UNKNOWN")
    assert res_c2_bad_sup.verdict == "FAIL"
    assert not next(c for c in res_c2_bad_sup.constraints if c.constraint_id == "C2").passed

    # C3: precedence dependency unfinished before dependent start
    state_c3 = build_scenario()
    next(o for o in state_c3["repair_orders"] if o["id"] == "RO-105")["dependencies"] = ["OP-104"]
    actions_c3 = create_recovery(build_scenario())["actions"]  # OP-105 starts 660 < OP-104 end 945
    res_c3 = verify_actions("c3-prec", actions_c3, state_c3, "REGIONAL-HOTSHOT")
    assert res_c3.verdict == "FAIL"
    assert not next(c for c in res_c3.constraints if c.constraint_id == "C3").passed

    # C4: offline bay
    state_c4 = build_scenario()
    actions_c4 = create_recovery(state_c4)["actions"]
    next(b for b in state_c4["bays"] if b["id"] == "B-02")["online"] = False
    res_c4 = verify_actions("c4-bay", actions_c4, state_c4, "REGIONAL-HOTSHOT")
    assert res_c4.verdict == "FAIL"
    assert not next(c for c in res_c4.constraints if c.constraint_id == "C4").passed

    # C5: operating calendar close_min, working days, and technician shift exceeded
    state_c5 = build_scenario()
    actions_c5 = create_recovery(state_c5)["actions"]
    ro106_c5 = next(a for a in actions_c5 if a["repair_order_id"] == "RO-106")
    ro106_c5["start_min"] = 1020
    ro106_c5["end_min"] = 1110  # > close_min 1080 with overtime_approved=False
    res_c5 = verify_actions("c5-cal", actions_c5, state_c5, "REGIONAL-HOTSHOT")
    assert res_c5.verdict == "FAIL"
    assert not next(c for c in res_c5.constraints if c.constraint_id == "C5").passed

    state_c5_day = build_scenario()
    next(o for o in state_c5_day["repair_orders"] if o["id"] == "RO-101")["scheduled_day"] = 6
    res_c5_day = verify_actions("c5-day", create_recovery(build_scenario())["actions"], state_c5_day, "REGIONAL-HOTSHOT")
    assert res_c5_day.verdict == "FAIL"
    assert not next(c for c in res_c5_day.constraints if c.constraint_id == "C5").passed

    # C6: technician exclusivity violation (already tested above; confirm back-to-back passes cleanly)
    state_c6 = build_scenario()
    rec_c6 = create_recovery(state_c6)
    res_c6 = verify_actions("c6-ok", rec_c6["actions"], state_c6, "REGIONAL-HOTSHOT")
    assert next(c for c in res_c6.constraints if c.constraint_id == "C6").passed

    # C7: bay overlap + immobilised bay occupancy + UNKNOWN physical state
    state_c7 = build_scenario()
    actions_c7 = create_recovery(state_c7)["actions"]
    ro105_c7 = next(a for a in actions_c7 if a["repair_order_id"] == "RO-105")
    ro105_c7["bay_id"] = "B-04"
    ro105_c7["start_min"] = 800
    ro105_c7["end_min"] = 860  # overlaps immobilised RO-104 occupying B-04 from 795..945
    res_c7 = verify_actions("c7-bay-occ", actions_c7, state_c7, "REGIONAL-HOTSHOT")
    assert res_c7.verdict == "FAIL"
    assert not next(c for c in res_c7.constraints if c.constraint_id == "C7").passed

    state_c7_unk = build_scenario()
    next(o for o in state_c7_unk["repair_orders"] if o["id"] == "RO-101")["physical_state"] = "UNKNOWN"
    res_c7_unk = verify_actions("c7-unk", create_recovery(build_scenario())["actions"], state_c7_unk, "REGIONAL-HOTSHOT")
    assert res_c7_unk.verdict == "FAIL"
    assert not next(c for c in res_c7_unk.constraints if c.constraint_id == "C7").passed


def test_c1_to_c7_names_and_glossary_terms_match_canonical_contract():
    expected_names = {
        "C1": "Skill and certification",
        "C2": "Parts readiness",
        "C3": "Precedence",
        "C4": "Bay capability",
        "C5": "Operating calendar",
        "C6": "Technician exclusivity",
        "C7": "Bay exclusivity and physical state",
    }
    assert CONSTRAINT_NAMES == expected_names
    state = build_scenario()
    recovery = create_recovery(state)
    res = verify_actions("glossary-check", recovery["actions"], state, recovery["selected_supplier"]["supplier_id"])
    assert {c.constraint_id: c.name for c in res.constraints} == expected_names
    assert recovery["engine"] == "CP_SAT"
    assert recovery["solver_status"] == "OPTIMAL"
    assert recovery["termination_reason"] == "PROVEN_OPTIMAL"
    assert recovery["fallback_reason"] is None
    assert recovery["selected_supplier"]["eta_stats"]["estimation_method"] == "P2_WELFORD_STREAMING"
