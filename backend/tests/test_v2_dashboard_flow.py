from __future__ import annotations


def _post(client, path, payload):
    response = client.post(path, json=payload)
    assert response.status_code == 200, response.text
    return response.json()


def test_v2_rooftop_plan_exposes_preview_patch_and_commits_through_kernel(client):
    c, _ = client
    rooftop = _post(c, "/api/v2/rooftop", {"seed": 7, "days": 3, "rho": 0.8, "profile": "typical"})
    assert rooftop["orders"] == 204

    plan = _post(c, "/api/v2/rooftop/plan", {"use_cpsat": False, "time_per_day": 2})
    assert plan["verification"]["valid"] is True
    assert plan["changes"] == len(plan["change_set"])
    assert plan["change_set"]
    assert all({"job_id", "start", "tech", "bay"} <= set(change) for change in plan["change_set"])

    committed = _post(c, f"/api/v2/rooftop/proposals/{plan['proposal_id']}/approve", {"decision": "APPROVE", "reason": "Verified dashboard acceptance test"})
    assert committed["ok"] is True
    assert committed["code"] == "COMMITTED"
    assert committed["outbox_events"] == plan["changes"]

    summary = c.get("/api/v2/rooftop").json()
    assert summary["plan_version"] == committed["plan_version"]
    assert summary["metrics"]["valid"] is True
    assert summary["metrics"]["violation_count"] == 0


def test_v2_dashboard_disruption_recovery_returns_verified_preview(client):
    c, _ = client
    _post(c, "/api/v2/rooftop", {"seed": 7, "days": 3, "rho": 0.8, "profile": "typical"})
    event = _post(c, "/api/v2/rooftop/disrupt", {"family": "PARTS_DELAY", "severity": "standard", "seed": 42})
    assert event["family"] == "PARTS_DELAY"
    assert event["blast_radius"]["invalid_assignments"] >= 0

    recovery = _post(c, "/api/v2/rooftop/recover", {"use_cpsat": False, "time_per_day": 2})
    assert recovery["kind"] == "RECOVERY"
    assert recovery["verification"]["valid"] is True
    assert recovery["verification"]["violation_count"] == 0
    assert recovery["change_set"]
    assert recovery["after"]["on_time_all_pct"] >= 0


def test_v2_stale_dashboard_proposal_aborts_without_outbox_side_effects(client):
    c, _ = client
    _post(c, "/api/v2/rooftop", {"seed": 7, "days": 3, "rho": 0.8, "profile": "typical"})
    plan = _post(c, "/api/v2/rooftop/plan", {"use_cpsat": False, "time_per_day": 2})
    _post(c, "/api/v2/rooftop/disrupt", {"family": "BAY_OUTAGE", "severity": "standard", "seed": 42})
    before = c.get("/api/v2/rooftop/audit").json()["outbox"]

    response = c.post(f"/api/v2/rooftop/proposals/{plan['proposal_id']}/approve", json={"decision": "APPROVE", "reason": "Attempt stale proposal"})
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "STALE_READ_SET"

    after = c.get("/api/v2/rooftop/audit").json()["outbox"]
    assert after == before
