from __future__ import annotations

import json


def test_customer_tracker_projections_work_for_both_blr_hero_and_s_math(client):
    c, _ = client

    for scenario_id, expected_currency, hero_token, hero_ro in (
        ("S-MATH-01", "USD", "veh-d94", "RO-104"),
        ("BLR-HERO-01", "INR", "veh-blr-014", "RO-BLR-014"),
    ):
        assert c.post(f"/api/v1/demo/reset?scenario_id={scenario_id}").status_code == 200

        vehicles_resp = c.get("/api/v1/customer/vehicles")
        assert vehicles_resp.status_code == 200, vehicles_resp.text
        v_data = vehicles_resp.json()
        assert v_data["scenario_id"] == scenario_id
        assert v_data["currency"] == expected_currency
        assert v_data["read_only"] is True
        assert v_data["commit_authority"] is False
        assert v_data["synthetic"] is True
        assert v_data["pii_present"] is False
        tokens = {v["vehicle_token"]: v for v in v_data["vehicles"]}
        assert hero_token in tokens
        assert tokens[hero_token]["ro_id"] == hero_ro

        tracker_resp = c.get(f"/api/v1/customer/tracker/{hero_token}")
        assert tracker_resp.status_code == 200, tracker_resp.text
        t = tracker_resp.json()
        assert t["scenario_id"] == scenario_id
        assert t["currency"] == expected_currency
        assert t["vehicle_token"] == hero_token
        assert t["ro_id"] == hero_ro
        assert t["read_only"] is True
        assert t["commit_authority"] is False
        assert t["synthetic"] is True

        # 6-stage timeline strictly ordered
        stages = [s["stage_id"] for s in t["stage_timeline"]]
        assert stages == [
            "checked_in",
            "in_bay",
            "parts_awaited",
            "in_progress",
            "quality_check",
            "ready",
        ]
        assert any(s["state"] == "CURRENT" for s in t["stage_timeline"])

        # Promise card & Handover design target anchored to jdp_india_csi_2023
        assert t["promise_card"]["original_promise_min"] == 960
        assert t["promise_card"]["eta_window"]["p10"] <= t["promise_card"]["eta_window"]["p50"]
        assert t["promise_card"]["eta_window"]["p50"] <= t["promise_card"]["eta_window"]["p90"]
        assert t["handover"]["handover_target"]["source_id"] == "jdp_india_csi_2023"
        assert t["handover"]["handover_target"]["target_handover_min"] == 20
        assert t["handover"]["handover_target"]["classification"] == "design_target_not_measured_result"

    # Unknown vehicle token returns clean 404
    missing = c.get("/api/v1/customer/tracker/veh-nonexistent-999")
    assert missing.status_code == 404


def test_customer_promise_transitions_and_original_promise_immutability(client):
    c, _ = client
    assert c.post("/api/v1/demo/reset?scenario_id=BLR-HERO-01").status_code == 200

    # 1. Initial disrupted state before any recovery proposal: parts_awaited active, original_promise=960
    t0 = c.get("/api/v1/customer/tracker/veh-blr-014").json()
    assert t0["promise_card"]["original_promise_min"] == 960
    assert t0["promise_card"]["current_forecast_min"] == 1080
    assert t0["promise_card"]["revised_promise_status"] != "APPROVED_SIMULATED"
    parts_stage = next(s for s in t0["stage_timeline"] if s["stage_id"] == "parts_awaited")
    assert parts_stage["state"] == "CURRENT"

    # 2. Manager runs recovery + C1-C7 verification (proposal exists, NOT committed yet -> PENDING_ADVISOR_APPROVAL)
    prop = c.post("/api/v1/recovery/proposals").json()
    ver = c.post(f"/api/v1/proposals/{prop['proposal_id']}/verify").json()
    assert ver["verdict"] == "PASS"

    t1 = c.get("/api/v1/customer/tracker/veh-blr-014").json()
    assert t1["promise_card"]["original_promise_min"] == 960
    assert t1["promise_card"]["current_forecast_min"] == 915
    assert t1["promise_card"]["revised_promise_status"] == "PENDING_ADVISOR_APPROVAL"
    assert t1["promise_card"]["movement_reason"]

    # 3. Manager approves & commits -> UPDATE_PROMISE_DRAFT recorded -> APPROVED_SIMULATED
    appr = c.post(
        f"/api/v1/proposals/{prop['proposal_id']}/approve",
        json={"decision": "APPROVE", "reason": "Approve recovery plan for RO-BLR-014 customer promise protection."},
    )
    assert appr.status_code == 200

    t2 = c.get("/api/v1/customer/tracker/veh-blr-014").json()
    assert t2["state_version"] == 43
    assert t2["promise_card"]["original_promise_min"] == 960
    assert t2["promise_card"]["current_forecast_min"] == 915
    assert t2["promise_card"]["revised_promise_status"] == "APPROVED_SIMULATED"
    assert t2["handover"]["readiness_summary"] == "ON SCHEDULE (EXPEDITED)"
    assert t2["promise_card"]["simulated_only"] is True
    assert "no live" in t2["promise_card"]["status_label"].lower() or "simulated" in t2["promise_card"]["status_label"].lower()

    # Unaffected READY vehicle retains ON_ORIGINAL_PROMISE
    v_list = c.get("/api/v1/customer/vehicles").json()["vehicles"]
    completed_v = next(v for v in v_list if v["ro_id"] == "RO-BLR-001")
    t_done = c.get(f"/api/v1/customer/tracker/{completed_v['vehicle_token']}").json()
    assert t_done["promise_card"]["revised_promise_status"] == "ON_ORIGINAL_PROMISE"
    assert t_done["stage_timeline"][-1]["stage_id"] == "ready"
    assert t_done["stage_timeline"][-1]["state"] == "DONE"


def test_customer_tracker_enforces_zero_pii_and_read_only_http_methods(client):
    c, _ = client
    assert c.post("/api/v1/demo/reset?scenario_id=BLR-HERO-01").status_code == 200

    # No POST/PUT/PATCH/DELETE mutation authority on any /api/v1/customer/* route
    for method in ("post", "put", "patch", "delete"):
        if method == "delete":
            r1 = c.delete("/api/v1/customer/vehicles")
            r2 = c.delete("/api/v1/customer/tracker/veh-blr-014")
        else:
            r1 = getattr(c, method)("/api/v1/customer/vehicles", json={})
            r2 = getattr(c, method)("/api/v1/customer/tracker/veh-blr-014", json={"decision": "APPROVE"})
        assert r1.status_code == 405, f"{method} /vehicles allowed"
        assert r2.status_code == 405, f"{method} /tracker allowed"

    payload_text = json.dumps(
        [
            c.get("/api/v1/customer/vehicles").json(),
            c.get("/api/v1/customer/tracker/veh-blr-014").json(),
        ]
    ).lower()
    for forbidden in ("phone", "mobile", "email", "address", "license_plate", "vin_number", "registration_no"):
        assert forbidden not in payload_text
