from __future__ import annotations

import json
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from app.domain.scenario import snapshot_hash
from app.services.store import _entity_versions


def _snapshot_kernel_invariants(client, store) -> tuple[str, dict, int, str, int]:
    state = store.get_state()
    state_digest = snapshot_hash(state)
    versions = _entity_versions(state)
    replay = client.get(f"/api/v1/replay/{state.get('scenario_id', 'S-MATH-01')}").json()
    outbox_count = len(replay["outbox"])
    outbox_digest = store.outbox_digest("tenant-demo")
    audit_count = len(replay["audit"])
    return state_digest, versions, outbox_count, outbox_digest, audit_count


def test_hash_chained_audit_verifies_valid_chain_and_detects_tamper(client):
    c, store = client
    prop = c.post("/api/v1/recovery/proposals").json()
    c.post(f"/api/v1/proposals/{prop['proposal_id']}/verify")
    c.post(
        f"/api/v1/proposals/{prop['proposal_id']}/approve",
        json={"decision": "APPROVE", "reason": "Populate hash-chained audit trail for verification."},
    )

    verified = c.get("/api/v1/audit/verify-chain")
    assert verified.status_code == 200, verified.text
    v_body = verified.json()
    assert v_body["valid"] is True
    assert v_body["checked_records"] >= 3
    assert v_body["broken_at_id"] is None
    assert v_body["scope"] == "local_demo_sqlite"
    assert isinstance(v_body["head_hash"], str) and len(v_body["head_hash"]) == 64

    # Tamper directly with persisted SQLite row 2 payload and verify chain breaks at row 2.
    with store.connection() as conn:
        conn.execute(
            "UPDATE audit SET payload_json=? WHERE tenant_id='tenant-demo' AND seq=2",
            (json.dumps({"tampered": True}),),
        )

    tampered = c.get("/api/v1/audit/verify-chain")
    assert tampered.status_code == 200
    t_body = tampered.json()
    assert t_body["valid"] is False
    assert t_body["broken_at_id"] == 2
    assert t_body["scope"] == "local_demo_sqlite"


def test_kernel_negative_invariants_preserve_state_outbox_and_single_rejection_audit(client, monkeypatch):
    c, store = client

    def _assert_rejection_invariants(before_snap, expected_audit_delta: int = 1):
        b_hash, b_ver, b_ob_cnt, b_ob_dig, b_aud_cnt = before_snap
        a_hash, a_ver, a_ob_cnt, a_ob_dig, a_aud_cnt = _snapshot_kernel_invariants(c, store)
        assert a_hash == b_hash
        assert a_ver == b_ver
        assert a_ob_cnt == b_ob_cnt
        assert a_ob_dig == b_ob_dig
        assert a_aud_cnt == b_aud_cnt + expected_audit_delta

    # 1. Hard constraint failure (C1-C7 violation) + forged verified=true ignored by server.
    p_c1 = c.post("/api/v1/recovery/proposals").json()
    saved_c1 = store.get_proposal(p_c1["proposal_id"])
    saved_c1["actions"][0]["technician_id"] = "UNKNOWN-TECH"
    saved_c1["verification"] = {"verdict": "PASS", "forged": True}
    store.update_proposal(saved_c1)
    snap = _snapshot_kernel_invariants(c, store)
    r_c1 = c.post(
        f"/api/v1/proposals/{p_c1['proposal_id']}/approve",
        json={"decision": "APPROVE", "reason": "Try forged verified claim on invalid C1 plan.", "verified": True},
    )
    assert r_c1.status_code == 422
    assert r_c1.json()["detail"]["code"] == "VERIFICATION_FAILED"
    _assert_rejection_invariants(snap, expected_audit_delta=1)

    # 2. Expired proposal rejected with single audit record.
    p_exp = c.post("/api/v1/recovery/proposals").json()
    saved_exp = store.get_proposal(p_exp["proposal_id"])
    saved_exp["expires_at"] = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    store.update_proposal(saved_exp)
    snap = _snapshot_kernel_invariants(c, store)
    r_exp = c.post(
        f"/api/v1/proposals/{p_exp['proposal_id']}/approve",
        json={"decision": "APPROVE", "reason": "Try approving expired proposal."},
    )
    assert r_exp.status_code == 409
    assert r_exp.json()["detail"]["code"] == "PROPOSAL_EXPIRED"
    _assert_rejection_invariants(snap, expected_audit_delta=1)

    # 3. Unauthorised demo role rejected with single audit record.
    p_role = c.post("/api/v1/recovery/proposals").json()
    snap = _snapshot_kernel_invariants(c, store)
    r_role = c.post(
        f"/api/v1/proposals/{p_role['proposal_id']}/approve",
        json={"decision": "APPROVE", "reason": "Advisor role lacks approval authority."},
        headers={"X-Role": "service_advisor"},
    )
    assert r_role.status_code == 403
    assert r_role.json()["detail"]["code"] == "AUTHORITY_DENIED"
    _assert_rejection_invariants(snap, expected_audit_delta=1)

    # 4. Spend-limit breach (USD > $100 workshop_controller limit).
    p_spend_usd = c.post("/api/v1/recovery/proposals").json()
    saved_spend = store.get_proposal(p_spend_usd["proposal_id"])
    saved_spend["recovery"]["selected_supplier"]["freight"] = 250.0
    store.update_proposal(saved_spend)
    snap = _snapshot_kernel_invariants(c, store)
    r_spend_usd = c.post(
        f"/api/v1/proposals/{p_spend_usd['proposal_id']}/approve",
        json={"decision": "APPROVE", "reason": "Controller exceeding $100 USD limit."},
        headers={"X-Role": "workshop_controller"},
    )
    assert r_spend_usd.status_code == 403
    assert r_spend_usd.json()["detail"]["code"] == "SPENDING_LIMIT_EXCEEDED"
    _assert_rejection_invariants(snap, expected_audit_delta=1)

    # 5. Allow-list smuggling (action_type + rogue supplier).
    p_smug = c.post("/api/v1/recovery/proposals").json()
    saved_smug = store.get_proposal(p_smug["proposal_id"])
    saved_smug["action_type"] = "DISPATCH_EXTERNAL_DMS_WRITE"
    store.update_proposal(saved_smug)
    snap = _snapshot_kernel_invariants(c, store)
    r_smug = c.post(
        f"/api/v1/proposals/{p_smug['proposal_id']}/approve",
        json={"decision": "APPROVE", "reason": "Try smuggling non-allowlisted action."},
    )
    assert r_smug.status_code == 422
    assert r_smug.json()["detail"]["code"] == "ACTION_NOT_ALLOW_LISTED"
    _assert_rejection_invariants(snap, expected_audit_delta=1)

    p_rogue_sup = c.post("/api/v1/recovery/proposals").json()
    saved_rogue = store.get_proposal(p_rogue_sup["proposal_id"])
    saved_rogue["supplier_id"] = "ROGUE-UNVERIFIED-SUPPLIER"
    store.update_proposal(saved_rogue)
    snap = _snapshot_kernel_invariants(c, store)
    r_rogue = c.post(
        f"/api/v1/proposals/{p_rogue_sup['proposal_id']}/approve",
        json={"decision": "APPROVE", "reason": "Try smuggling rogue supplier ID."},
    )
    assert r_rogue.status_code == 422
    assert r_rogue.json()["detail"]["code"] == "VERIFICATION_FAILED"
    _assert_rejection_invariants(snap, expected_audit_delta=1)

    # 6. Stale read-set rejected with 409 and single rejection audit record.
    p_stale = c.post("/api/v1/recovery/proposals").json()
    assert (
        c.post(
            "/api/v1/events",
            json={
                "event_type": "BAY_SENSOR_PING",
                "target": "B-04",
                "idempotency_key": "stale-trigger-key-01",
                "payload": {},
            },
        ).status_code
        == 200
    )
    snap = _snapshot_kernel_invariants(c, store)
    r_stale = c.post(
        f"/api/v1/proposals/{p_stale['proposal_id']}/approve",
        json={"decision": "APPROVE", "reason": "Approve stale read-set proposal."},
    )
    assert r_stale.status_code == 409
    assert r_stale.json()["detail"]["code"] == "STALE_READ_SET"
    assert r_stale.json()["detail"]["occ_code"] == "OCC_VERSION_MISMATCH"
    _assert_rejection_invariants(snap, expected_audit_delta=1)

    # 7. Cross-rooftop / cross-tenant mismatch leaves state & outbox untouched.
    p_tenant = c.post("/api/v1/recovery/proposals").json()
    snap = _snapshot_kernel_invariants(c, store)
    r_cross = c.post(
        f"/api/v1/proposals/{p_tenant['proposal_id']}/approve",
        json={"decision": "APPROVE", "reason": "Attempt cross-rooftop commit."},
        headers={"X-Rooftop-ID": "roof-other"},
    )
    assert r_cross.status_code == 403
    assert r_cross.json()["detail"]["code"] == "TENANT_SCOPE_DENIED"
    _assert_rejection_invariants(snap, expected_audit_delta=0)

    # 8. Crash mid-commit rolls back atomically (state, outbox, audit unchanged).
    p_crash = c.post("/api/v1/recovery/proposals").json()
    snap = _snapshot_kernel_invariants(c, store)

    def _boom(*args, **kwargs):
        raise RuntimeError("Simulated mid-commit crash")

    monkeypatch.setattr(store, "_insert_outbox_intent", _boom)
    try:
        c.post(
            f"/api/v1/proposals/{p_crash['proposal_id']}/approve",
            json={"decision": "APPROVE", "reason": "Trigger mid-commit rollback test."},
        )
        assert False, "Expected RuntimeError"
    except RuntimeError:
        pass
    monkeypatch.undo()
    _assert_rejection_invariants(snap, expected_audit_delta=0)

    # 9. Duplicate idempotent commit replays cleanly; conflicting idempotency key fails 409 with 1 audit record.
    p_ok = c.post("/api/v1/recovery/proposals").json()
    ok1 = c.post(
        f"/api/v1/proposals/{p_ok['proposal_id']}/approve",
        json={"decision": "APPROVE", "reason": "Commit with idempotency key.", "idempotency_key": "w3-idem-key-1"},
    )
    assert ok1.status_code == 200
    snap_after_commit = _snapshot_kernel_invariants(c, store)
    ok2 = c.post(
        f"/api/v1/proposals/{p_ok['proposal_id']}/approve",
        json={"decision": "APPROVE", "reason": "Commit with idempotency key.", "idempotency_key": "w3-idem-key-1"},
    )
    assert ok2.status_code == 200
    assert ok2.json()["duplicate"] is True
    _assert_rejection_invariants(snap_after_commit, expected_audit_delta=0)

    r_conflict = c.post(
        f"/api/v1/proposals/{p_ok['proposal_id']}/approve",
        json={"decision": "REJECT", "reason": "Conflicting key use.", "idempotency_key": "w3-idem-key-1"},
    )
    assert r_conflict.status_code == 409
    assert r_conflict.json()["detail"]["code"] == "IDEMPOTENCY_CONFLICT"
    _assert_rejection_invariants(snap_after_commit, expected_audit_delta=1)

    # 10. Switch to INR BLR-HERO-01 and verify INR spend limit (controller limit ₹1500 < ₹1850 hotshot).
    c.post("/api/v1/demo/reset?scenario_id=BLR-HERO-01")
    p_inr = c.post("/api/v1/recovery/proposals").json()
    snap_inr = _snapshot_kernel_invariants(c, store)
    r_spend_inr = c.post(
        f"/api/v1/proposals/{p_inr['proposal_id']}/approve",
        json={"decision": "APPROVE", "reason": "Controller exceeding INR 1500 limit."},
        headers={"X-Role": "workshop_controller"},
    )
    assert r_spend_inr.status_code == 403
    assert r_spend_inr.json()["detail"]["code"] == "SPENDING_LIMIT_EXCEEDED"
    _assert_rejection_invariants(snap_inr, expected_audit_delta=1)

    assert c.get("/api/v1/audit/verify-chain").json()["valid"] is True


def test_agent_arena_v2_blr_hero_01_step_through_and_barrier_race(client):
    c, store = client
    c.post("/api/v1/demo/reset?scenario_id=BLR-HERO-01")
    res = c.post("/api/v1/agent-arena/run")
    assert res.status_code == 200, res.text
    body = res.json()

    assert body["scenario_id"] == "BLR-HERO-01"
    assert "B-08" in body["contention"]["shared_resources"]
    assert body["contention"]["overlap_min"] > 0
    assert body["initial_state_version"] == 42
    assert body["committed_state_version"] == 43
    assert body["winner"]["commit"]["committed"] is True
    assert body["winner"]["commit"]["outbox_count"] == 3

    loser = body["loser"]
    assert loser["http_status"] == 409
    assert loser["code"] == "STALE_READ_SET"
    assert loser["occ_code"] == "OCC_VERSION_MISMATCH"
    assert loser["before_state_hash"] == loser["after_state_hash"]
    assert loser["before_outbox_count"] == loser["after_outbox_count"] == 3
    assert loser["before_outbox_digest"] == loser["after_outbox_digest"]
    assert loser["rejection_audit_event_id"]
    assert loser["zero_side_effects_verified"] is True

    replanned = body["agent_b_replanned"]
    assert replanned["read_set_version"] == 43
    assert replanned["never_silently_amended"] is True
    assert replanned["auto_committed"] is False
    assert len(body["replay_steps"]) == 5

    # Reset and run genuine deterministic Barrier(2) HTTP concurrency race on BLR-HERO-01.
    c.post("/api/v1/demo/reset?scenario_id=BLR-HERO-01")
    p_a = c.post("/api/v1/recovery/proposals").json()
    p_b = c.post("/api/v1/recovery/proposals").json()
    saved_b = store.get_proposal(p_b["proposal_id"])
    for act in saved_b["actions"]:
        if act["operation_id"] in {"OP-BLR-014-2", "OP-BLR-014-3"}:
            act["start_min"] += 15
            act["end_min"] += 15
    store.update_proposal(saved_b)

    barrier = threading.Barrier(2)

    def _race_approve(pid: str):
        barrier.wait(timeout=10)
        return c.post(
            f"/api/v1/proposals/{pid}/approve",
            json={"decision": "APPROVE", "reason": "Barrier(2) genuine concurrent BLR-HERO-01 race."},
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_race_approve, p_a["proposal_id"])
        f2 = pool.submit(_race_approve, p_b["proposal_id"])
        r1, r2 = f1.result(), f2.result()

    assert sorted([r1.status_code, r2.status_code]) == [200, 409]
    replay = c.get("/api/v1/replay/BLR-HERO-01").json()
    assert len(replay["outbox"]) == 3
    assert c.get("/api/v1/audit/verify-chain").json()["valid"] is True


def test_injected_faults_duplicate_event_expired_quote_and_uncertain_outbox(client):
    c, store = client

    # 1. Duplicate event ingestion does not advance state_version twice.
    ev = {
        "event_type": "PARTS_DELAY",
        "target": "RO-104",
        "idempotency_key": "fault-dup-event-001",
        "payload": {"delay_min": 30},
    }
    first = c.post("/api/v1/events", json=ev).json()
    second = c.post("/api/v1/events", json=ev).json()
    assert first["duplicate"] is False
    assert second["duplicate"] is True

    # 2. Expired supplier quote causes fail-closed NO_RECOVERY or rejects unverified commit.
    state = store.get_state()
    for off in state["supplier_offers"]:
        if off["supplier_id"] == "REGIONAL-HOTSHOT":
            off["quote_valid"] = False
    with store.connection() as conn:
        conn.execute(
            "UPDATE rooftop_state SET state_json=? WHERE tenant_id='tenant-demo'",
            (json.dumps(state),),
        )
    # Disqualify non-pareto slow offers if needed so zero eligible quotes -> 422 NO_RECOVERY.
    s2 = store.get_state()
    for off in s2["supplier_offers"]:
        off["quote_valid"] = False
    with store.connection() as conn:
        conn.execute(
            "UPDATE rooftop_state SET state_json=? WHERE tenant_id='tenant-demo'",
            (json.dumps(s2),),
        )
    no_quote_resp = c.post("/api/v1/recovery/proposals")
    assert no_quote_resp.status_code == 422
    assert no_quote_resp.json()["detail"]["code"] == "RECOVERY_INFEASIBLE"

    # 3. Reset, commit a valid recovery, inject UNCERTAIN outbox state, and reconcile cleanly.
    c.post("/api/v1/demo/reset?scenario_id=S-MATH-01")
    arena = c.post("/api/v1/agent-arena/run").json()
    assert arena["winner"]["commit"]["outbox_count"] == 3

    with store.connection() as conn:
        conn.execute(
            "UPDATE outbox SET status='UNCERTAIN' WHERE tenant_id='tenant-demo' AND action_type='HOLD_PART'"
        )
    rec = c.post("/api/v1/outbox/reconcile")
    assert rec.status_code == 200, rec.text
    r_body = rec.json()
    assert r_body["before_counts"]["UNCERTAIN"] == 1
    assert r_body["before_counts"]["SIMULATED_PENDING"] == 2
    assert r_body["reconciled_count"] == 1
    assert r_body["after_counts"]["UNCERTAIN"] == 0
    assert r_body["after_counts"]["SIMULATED_PENDING"] == 3
    assert c.get("/api/v1/audit/verify-chain").json()["valid"] is True


def test_identity_honesty_and_blast_radius_graph_api(client):
    c, _ = client
    prop = c.post("/api/v1/recovery/proposals").json()
    appr = c.post(
        f"/api/v1/proposals/{prop['proposal_id']}/approve",
        json={"decision": "APPROVE", "reason": "Verify local demo identity adapter disclosure."},
    ).json()
    assert appr["identity_adapter"] == "local_demo_header_adapter_not_production_auth"

    for scen in ("S-MATH-01", "BLR-HERO-01"):
        c.post(f"/api/v1/demo/reset?scenario_id={scen}")
        br = c.get("/api/v1/blast-radius")
        assert br.status_code == 200, br.text
        graph = br.json()
        assert graph["scenario_id"] == scen
        node_kinds = {n["kind"] for n in graph["nodes"]}
        assert {"disruption", "repair_order", "operation", "part", "bay", "technician", "promise"}.issubset(node_kinds)
        assert len(graph["edges"]) > 0
        assert graph["summary"]["disrupted_ro_count"] >= 1
        if scen == "BLR-HERO-01":
            by_id = {n["id"]: n for n in graph["nodes"]}
            assert by_id["tech:T-12"]["status"] == "ABSENT"
            assert by_id["tech:T-04"]["status"] == "CONTENDED"
            assert by_id["bay:B-08"]["status"] == "BLOCKED"
            if "bay:B-02" in by_id:
                assert by_id["bay:B-02"]["status"] == "CONTENDED"
