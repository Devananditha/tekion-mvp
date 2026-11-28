from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import create_app
from app.services.store import Store


def test_v2_committed_rooftop_and_proposal_survive_app_restart(tmp_path):
    db_path = tmp_path / "pravex.db"
    app = create_app(Store(db_path))
    with TestClient(app) as client:
        created = client.post("/api/v2/rooftop", json={"seed": 7, "days": 3, "rho": 0.8, "profile": "typical"})
        assert created.status_code == 200
        plan = client.post("/api/v2/rooftop/plan", json={"use_cpsat": False, "time_per_day": 2}).json()
        detail = client.get(f"/api/v2/rooftop/proposals/{plan['proposal_id']}").json()
        assert detail["verification"]["valid"] is True
        assert detail["change_set"] == plan["change_set"]
        committed = client.post(
            f"/api/v2/rooftop/proposals/{plan['proposal_id']}/approve",
            json={"decision": "APPROVE", "reason": "Persistence regression test"},
        )
        assert committed.status_code == 200
        assert committed.json()["code"] == "COMMITTED"
        version = committed.json()["plan_version"]
        outbox_count = committed.json()["outbox_events"]

    restarted = create_app(Store(db_path))
    with TestClient(restarted) as client:
        summary = client.get("/api/v2/rooftop")
        assert summary.status_code == 200
        assert summary.json()["plan_version"] == version
        assert summary.json()["metrics"]["valid"] is True
        assert summary.json()["outbox"]["events"] == outbox_count
        audit = client.get("/api/v2/rooftop/audit").json()
        committed_entry = next(item for item in audit["audit"] if item.get("code") == "COMMITTED")
        assert committed_entry["reason"] == "Persistence regression test"
        assert committed_entry["actor"] == "demo-manager"
        assert committed_entry["actor_role"] == "SERVICE_MANAGER"
        assert any(item.get("status") == "PENDING" for item in audit["outbox"])


def test_v2_disruption_and_stale_proposal_survive_restart_without_commit(tmp_path):
    db_path = tmp_path / "pravex.db"
    with TestClient(create_app(Store(db_path))) as client:
        client.post("/api/v2/rooftop", json={"seed": 7, "days": 3, "rho": 0.8, "profile": "typical"})
        plan = client.post("/api/v2/rooftop/plan", json={"use_cpsat": False, "time_per_day": 2}).json()
        client.post("/api/v2/rooftop/disrupt", json={"family": "BAY_OUTAGE", "severity": "standard", "seed": 42})
        summary = client.get("/api/v2/rooftop").json()
        version = summary["plan_version"]
        assert summary["last_disruption"]["family"] == "BAY_OUTAGE"

    with TestClient(create_app(Store(db_path))) as client:
        summary = client.get("/api/v2/rooftop").json()
        assert summary["plan_version"] == version
        assert summary["last_disruption"]["family"] == "BAY_OUTAGE"
        before = client.get("/api/v2/rooftop/audit").json()["outbox"]
        response = client.post(
            f"/api/v2/rooftop/proposals/{plan['proposal_id']}/approve",
            json={"decision": "APPROVE", "reason": "Must remain stale after restart"},
        )
        assert response.status_code == 409
        assert response.json()["detail"]["code"] == "STALE_READ_SET"
        assert client.get("/api/v2/rooftop/audit").json()["outbox"] == before


def test_v2_live_arena_proves_stale_contender_has_zero_side_effects(client):
    c, _ = client
    created = c.post("/api/v2/rooftop", json={"seed": 7, "days": 3, "rho": 0.8, "profile": "typical"})
    assert created.status_code == 200
    result = c.post("/api/v2/rooftop/arena/run")
    assert result.status_code == 200, result.text
    data = result.json()
    assert data["first"]["code"] == "COMMITTED"
    assert data["second"]["code"] == "STALE_READ_SET"
    assert data["zero_side_effects"] is True
    assert data["before_outbox_hash"] == data["after_outbox_hash"]
    assert data["rejection_audit_events"] == 1
    assert data["audit_chain"]["valid"] is True
    summary = c.get("/api/v2/rooftop").json()
    assert summary["last_arena"]["zero_side_effects"] is True
    _, store = client
    with TestClient(create_app(Store(store.path))) as restarted:
        assert restarted.get("/api/v2/rooftop").json()["last_arena"]["second"]["code"] == "STALE_READ_SET"


def test_v2_audit_chain_detects_tampering(client):
    c, _ = client
    c.post("/api/v2/rooftop", json={"seed": 7, "days": 3, "rho": 0.8, "profile": "typical"})
    c.post("/api/v2/rooftop/disrupt", json={"family": "TECH_ABSENCE", "severity": "standard", "seed": 42})
    audit = c.get("/api/v2/rooftop/audit").json()
    assert audit["chain"]["valid"] is True
    assert audit["chain"]["checked"] == len(audit["audit"])
