from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import time

from fastapi.testclient import TestClient
import pytest

from app.domain.scenario import build_scenario
from app.main import create_app
from app.services.recovery import create_recovery
from app.services.store import Store
from app.services.verifier import verify_actions


@pytest.fixture()
def client(tmp_path):
    store = Store(tmp_path / "upgrades_p2_test.db")
    app = create_app(store)
    return TestClient(app), store


# ---------------------------------------------------------------------------
# 1. P1-05: Live Operational State Projection on Event Ingestion
# ---------------------------------------------------------------------------


def test_p1_05_confirmed_supplier_eta_and_tech_absence_project_into_live_state_and_reset(client):
    c, store = client
    assert c.post("/api/v1/demo/reset?scenario_id=BLR-HERO-01").status_code == 200

    # Baseline SUP-BLR-HOTSHOT arrives at 795 (1:15 PM) -> RO-BLR-014 completes 915 (3:15 PM).
    before_rec = c.post("/api/v1/recovery/proposals").json()
    assert before_rec["recovery"]["selected_supplier"]["supplier_id"] == "SUP-BLR-HOTSHOT"
    assert before_rec["recovery"]["selected_supplier"]["eta_p50"] == 795

    # Confirm supplier intake delaying PART-BLR-AWD-SOL courier to 2:00 PM IST (840 min).
    raw = "Whitefield Rush Courier: PART-BLR-AWD-SOL qty 1 confirmed arriving today at 2:00 PM IST for RO-BLR-014."
    ext = c.post("/api/v1/intake/extract", json={"raw_text": raw}).json()
    assert ext["status"] == "EXTRACTED"
    conf = c.post(
        "/api/v1/intake/confirm",
        json={
            "raw_text": raw,
            "idempotency_key": "p1-05-eta-shift-840",
            "candidate_event": ext["candidate_event"],
        },
    )
    assert conf.status_code == 200

    # Live state offer ETA MUST update to 840, causing recovery to pick updated 840 ETA
    # without wiping OEM baseline parts delay.
    live_state = store.get_state("tenant-demo")
    assert live_state["parts"]["PART-BLR-AWD-SOL"]["status"] == "DELAYED"
    after_rec = c.post("/api/v1/recovery/proposals").json()
    assert after_rec["recovery"]["selected_supplier"]["eta_p50"] == 840
    assert after_rec["recovery"]["metrics"]["critical_completion_min"] > 915

    # Ingesting a TECH_ABSENCE projects into live state disruptions and blast-radius graph!
    before_blast = c.get("/api/v1/blast-radius").json()
    tech_evt = c.post(
        "/api/v1/events",
        json={
            "event_type": "TECH_ABSENCE",
            "target": "T-04",
            "idempotency_key": "p1-05-tech-absence-t04",
            "payload": {
                "technician_id": "T-04",
                "absent_from_min": 675,
                "absent_to_min": 1080,
                "observed_at_min": 675,
            },
        },
    )
    assert tech_evt.status_code == 200
    after_blast = c.get("/api/v1/blast-radius").json()
    disruption_nodes = [n for n in after_blast["nodes"] if n["kind"] == "disruption"]
    assert any("T-04" in n["label"] for n in disruption_nodes)
    assert len(disruption_nodes) > len([n for n in before_blast["nodes"] if n["kind"] == "disruption"])

    # Reset cleanly restores BLR-HERO-01 baseline.
    c.post("/api/v1/demo/reset?scenario_id=BLR-HERO-01")
    restored = c.post("/api/v1/recovery/proposals").json()
    assert restored["recovery"]["selected_supplier"]["eta_p50"] == 795


# ---------------------------------------------------------------------------
# 2. P2-07: Causal start_min >= now_min Lower Bound
# ---------------------------------------------------------------------------


def test_p2_07_causal_now_min_blocks_scheduling_pending_ops_in_the_past():
    state = {
        "scenario_id": "CAUSAL-NOW-CHECK",
        "currency": "INR",
        "state_version": 1,
        "now_min": 720,
        "operating_calendar": {"open_min": 480, "close_min": 1080, "tick_minutes": 5, "overtime_approved": False},
        "technicians": [
            {"id": "T-01", "name": "Tech 1", "skills": ["general"], "certifications": [], "available_from": 480, "available_to": 1080}
        ],
        "bays": [
            {"id": "B-01", "name": "Bay 1", "online": True, "capabilities": ["general"], "lift_capacity_kg": 3000, "equipment": []}
        ],
        "parts": {},
        "supplier_offers": [],
        "disruptions": [],
        "repair_orders": [
            {
                "id": "RO-PENDING",
                "operation_id": "OP-PENDING",
                "priority": "CRITICAL",
                "promise_min": 780,
                "duration_min": 60,
                "earliest_start_min": 480,  # Intentionally stale morning earliest_start_min
                "start_min": 720,
                "end_min": 780,
                "technician_id": "T-01",
                "bay_id": "B-01",
                "required_skills": ["general"],
                "required_certifications": [],
                "required_parts": [],
                "dependencies": [],
                "status": "WAITING_PARTS",
                "physical_state": "STABLE",
                "gross_inr": 5000.0,
            }
        ],
    }

    # Solver must schedule at >= now_min (720), never at open_min (480).
    rec = create_recovery(state)
    assert rec["status"] == "FEASIBLE"
    assert rec["actions"][0]["start_min"] >= 720

    # Verifier C5 must reject any plan placing that unstarted pending op before now_min=720.
    past_actions = [dict(rec["actions"][0], start_min=540, end_min=600)]
    ver = verify_actions("causal-past-check", past_actions, state)
    assert ver.verdict == "FAIL"
    c5 = next(c for c in ver.constraints if c.constraint_id == "C5")
    assert not c5.passed
    assert any("now_min" in v for v in c5.violations)


# ---------------------------------------------------------------------------
# 3. P2-10: Multi-Part Simultaneous Sourcing
# ---------------------------------------------------------------------------


def test_p2_10_multi_part_simultaneous_sourcing_expedites_both_parts_and_passes_c1_c7():
    state = {
        "scenario_id": "MULTI-PART-2X",
        "currency": "INR",
        "state_version": 1,
        "now_min": 600,
        "operating_calendar": {"open_min": 480, "close_min": 1080, "tick_minutes": 5, "overtime_approved": False},
        "technicians": [
            {"id": "T-01", "name": "Tech 1", "skills": ["general"], "certifications": [], "available_from": 480, "available_to": 1080},
            {"id": "T-02", "name": "Tech 2", "skills": ["brakes"], "certifications": [], "available_from": 480, "available_to": 1080},
        ],
        "bays": [
            {"id": "B-01", "name": "Bay 1", "online": True, "capabilities": ["general"], "lift_capacity_kg": 3000, "equipment": []},
            {"id": "B-02", "name": "Bay 2", "online": True, "capabilities": ["brakes"], "lift_capacity_kg": 3000, "equipment": []},
        ],
        "parts": {
            "PART-A": {"fitment": "OEM-A", "fitment_verified": True, "quantity": 1, "ready_at": 1020, "status": "DELAYED"},
            "PART-B": {"fitment": "OEM-B", "fitment_verified": True, "quantity": 1, "ready_at": 1020, "status": "DELAYED"},
        },
        "supplier_offers": [
            {
                "supplier_id": "SUP-A-FAST",
                "supplier_name": "Courier A",
                "part_id": "PART-A",
                "fitment": "OEM-A",
                "quantity": 1,
                "stock_status": "IN_STOCK",
                "eta_p10": 690,
                "eta_p50": 720,
                "eta_p90": 750,
                "eta_samples": [690, 720, 720, 720, 750],
                "freight_inr": 900.0,
                "quote_valid": True,
                "fresh": True,
                "geographically_feasible": True,
                "receiving_feasible": True,
            },
            {
                "supplier_id": "SUP-B-FAST",
                "supplier_name": "Courier B",
                "part_id": "PART-B",
                "fitment": "OEM-B",
                "quantity": 1,
                "stock_status": "IN_STOCK",
                "eta_p10": 720,
                "eta_p50": 750,
                "eta_p90": 780,
                "eta_samples": [720, 750, 750, 750, 780],
                "freight_inr": 1100.0,
                "quote_valid": True,
                "fresh": True,
                "geographically_feasible": True,
                "receiving_feasible": True,
            },
        ],
        "disruptions": [
            {"event_id": "EVT-A", "type": "PARTS_DELAY", "target": "RO-1", "part_id": "PART-A", "observed_at_min": 580},
            {"event_id": "EVT-B", "type": "PARTS_DELAY", "target": "RO-2", "part_id": "PART-B", "observed_at_min": 580},
        ],
        "repair_orders": [
            {
                "id": "RO-1",
                "operation_id": "OP-1",
                "priority": "CRITICAL",
                "promise_min": 840,
                "duration_min": 60,
                "earliest_start_min": 600,
                "start_min": 1020,
                "end_min": 1080,
                "technician_id": "T-01",
                "bay_id": "B-01",
                "required_skills": ["general"],
                "required_certifications": [],
                "required_parts": ["PART-A"],
                "dependencies": [],
                "status": "WAITING_PARTS",
                "physical_state": "STABLE",
                "gross_inr": 6000.0,
            },
            {
                "id": "RO-2",
                "operation_id": "OP-2",
                "priority": "HIGH",
                "promise_min": 870,
                "duration_min": 60,
                "earliest_start_min": 600,
                "start_min": 1020,
                "end_min": 1080,
                "technician_id": "T-02",
                "bay_id": "B-02",
                "required_skills": ["brakes"],
                "required_certifications": [],
                "required_parts": ["PART-B"],
                "dependencies": [],
                "status": "WAITING_PARTS",
                "physical_state": "STABLE",
                "gross_inr": 5000.0,
            },
        ],
    }

    rec = create_recovery(state)
    assert rec["status"] == "FEASIBLE"
    assert rec["selected_supplier_ids"] == {"PART-A": "SUP-A-FAST", "PART-B": "SUP-B-FAST"}
    assert rec["metrics"]["freight_inr"] == 2000.0

    ver = verify_actions(
        "multi-part-check",
        rec["actions"],
        state,
        rec["selected_supplier"]["supplier_id"],
        supplier_ids=rec["selected_supplier_ids"],
    )
    assert ver.verdict == "PASS", ver.violations


# ---------------------------------------------------------------------------
# 4. Phase 4 §2: Typed OpenAPI Schemas & Replay Proposal/Outbox Fields
# ---------------------------------------------------------------------------


def test_phase4_typed_openapi_schemas_and_replay_fields(client):
    c, _ = client
    spec = c.get("/openapi.json").json()
    schemas = spec.get("components", {}).get("schemas", {})
    assert "ApiError" in schemas
    assert "MetricsResponse" in schemas
    assert "ProposalResponse" in schemas
    assert "AuditVerifyChainResponse" in schemas

    # Metrics preserves USD compatibility string while also providing clean currency_code
    metrics_usd = c.get("/api/v1/metrics").json()
    assert metrics_usd["currency_code"] == "USD"

    # Replay populates proposal created_at and outbox_id cleanly
    prop = c.post("/api/v1/recovery/proposals").json()
    c.post(f"/api/v1/proposals/{prop['proposal_id']}/verify")
    c.post(
        f"/api/v1/proposals/{prop['proposal_id']}/approve",
        json={"decision": "APPROVE", "reason": "Verify replay created_at and outbox_id fields."},
    )
    replay = c.get("/api/v1/replay/S-MATH-01").json()
    assert all(p.get("created_at") for p in replay["proposals"])
    assert all(o.get("outbox_id") for o in replay["outbox"])


# ---------------------------------------------------------------------------
# 5. P3-10: Dual-Mode Cryptographic Auth & HMAC Audit Seal
# ---------------------------------------------------------------------------


def test_p3_10_signed_bearer_auth_and_hmac_audit_seal(tmp_path, monkeypatch):
    from app.main import issue_signed_actor_token

    secret = "unit-test-pravex-auth-secret"
    monkeypatch.setenv("PRAVEX_AUTH_SECRET", secret)
    monkeypatch.setenv("PRAVEX_AUDIT_HMAC_KEY", "unit-test-audit-hmac-key")

    store = Store(tmp_path / "sec_p3_10.db")
    c = TestClient(create_app(store))

    # 1. Forged X-Role header without a valid signed bearer token MUST return 401
    no_tok = c.post(
        "/api/v1/recovery/proposals",
        headers={"X-Role": "fixed_ops_director"},
    )
    assert no_tok.status_code == 401

    # 2. Tampered or expired signed token MUST return 401
    bad_tok = c.get("/api/v1/state", headers={"Authorization": "Bearer invalid.tampered"})
    assert bad_tok.status_code == 401
    expired_tok = issue_signed_actor_token(
        {
            "tenant_id": "tenant-demo",
            "rooftop_id": "roof-demo",
            "actor_id": "ctrl-1",
            "role": "workshop_controller",
            "exp": int(time.time()) - 60,
        },
        secret,
    )
    exp_resp = c.get("/api/v1/state", headers={"Authorization": f"Bearer {expired_tok}"})
    assert exp_resp.status_code == 401

    # 3. Valid token enforces token's role ('workshop_controller', $100 USD limit) even if header tries to spoof 'fixed_ops_director'
    ctrl_tok = issue_signed_actor_token(
        {
            "tenant_id": "tenant-demo",
            "rooftop_id": "roof-demo",
            "actor_id": "ctrl-1",
            "role": "workshop_controller",
        },
        secret,
    )
    headers_spoof = {
        "Authorization": f"Bearer {ctrl_tok}",
        "X-Role": "fixed_ops_director",
    }
    st = c.get("/api/v1/state", headers=headers_spoof).json()
    assert st["identity_adapter"] == "hmac_signed_bearer_token"

    prop = c.post("/api/v1/recovery/proposals", headers=headers_spoof).json()
    saved = store.get_proposal(prop["proposal_id"])
    saved["recovery"]["selected_supplier"]["freight"] = 250.0  # > $100 workshop_controller limit
    store.update_proposal(saved)

    # Spoofed X-Role header CANNOT escalate past signed workshop_controller limit!
    spend_res = c.post(
        f"/api/v1/proposals/{prop['proposal_id']}/approve",
        json={"decision": "APPROVE", "reason": "Try header privilege escalation."},
        headers=headers_spoof,
    )
    assert spend_res.status_code == 403
    assert spend_res.json()["detail"]["code"] == "SPENDING_LIMIT_EXCEEDED"

    # 4. HMAC-sealed audit log validates cleanly and rejects plain-SHA256 forged rewrite
    chain = c.get("/api/v1/audit/verify-chain", headers=headers_spoof).json()
    assert chain["valid"] is True
    assert chain["seal_mode"] == "hmac-sha256"

    with store.connection() as conn:
        row = conn.execute(
            "SELECT audit_id, tenant_id, proposal_id, event_type, actor_json, created_at, seq, prev_hash "
            "FROM audit WHERE tenant_id='tenant-demo' AND seq=1"
        ).fetchone()
        tampered_payload = json.dumps({"tampered": True}, sort_keys=True)
        forged_canon = json.dumps(
            {
                "seq": int(row[6]),
                "audit_id": row[0],
                "tenant_id": row[1],
                "proposal_id": row[2],
                "event_type": row[3],
                "actor_json": row[4],
                "payload_json": tampered_payload,
                "created_at": row[5],
                "prev_hash": row[7],
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        plain_sha256_hash = hashlib.sha256(forged_canon.encode("utf-8")).hexdigest()
        conn.execute(
            "UPDATE audit SET payload_json=?, record_hash=? WHERE tenant_id='tenant-demo' AND seq=1",
            (tampered_payload, plain_sha256_hash),
        )

    tampered_chain = store.verify_audit_chain("tenant-demo")
    assert tampered_chain["valid"] is False
    assert tampered_chain["seal_mode"] == "hmac-sha256"
    assert tampered_chain["broken_at_id"] == 1
