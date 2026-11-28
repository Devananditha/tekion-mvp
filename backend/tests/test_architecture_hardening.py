from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from app.domain.scenario import build_scenario, snapshot_hash
from app.main import create_app
from app.services.intake import extract_supplier_event
from app.services.recovery import _fallback_plan, create_recovery
from app.services.store import Store
from app.services.verifier import verify_actions


@pytest.fixture()
def client(tmp_path):
    store = Store(tmp_path / "hardening_test.db")
    app = create_app(store)
    return TestClient(app), store


# ---------------------------------------------------------------------------
# Block A — Promise Kernel Concurrency, Atomicity & Genuine Agent Arena
# ---------------------------------------------------------------------------


def test_p1_01_committed_proposal_cannot_be_clobbered_to_stale_by_second_commit(client):
    c, store = client
    prop = c.post("/api/v1/recovery/proposals").json()
    pid = prop["proposal_id"]
    ver = c.post(f"/api/v1/proposals/{pid}/verify")
    assert ver.status_code == 200 and ver.json()["verdict"] == "PASS"

    first = c.post(
        f"/api/v1/proposals/{pid}/approve",
        json={
            "decision": "APPROVE",
            "reason": "Initial guarded commit for P1-01 regression.",
            "idempotency_key": "p1-01-first-approve",
        },
    )
    assert first.status_code == 200
    assert first.json()["state_version"] == 43

    # Simulate a concurrent approver that passed admission before BEGIN IMMEDIATE
    # and now enters store.commit() with stale expected state_version=42 and a different key.
    stale_payload = deepcopy(prop)
    stale_payload["status"] = "APPROVED"
    race_res = store.commit(
        stale_payload,
        {"tenant_id": "tenant-demo", "rooftop_id": "roof-demo", "actor_id": "racer", "role": "service_manager"},
        "Racing duplicate approve must not clobber COMMITTED to STALE.",
        idempotency_key="p1-01-second-approve",
    )
    assert race_res["committed"] is False
    assert race_res["code"] == "INVALID_PROPOSAL_STATE"

    # Proposal row MUST remain COMMITTED and retrievable as latest committed proposal.
    stored = store.get_proposal(pid)
    assert stored is not None and stored["status"] == "COMMITTED"
    latest_committed = store.get_latest_committed_proposal("tenant-demo")
    assert latest_committed is not None and latest_committed["proposal_id"] == pid
    assert store.get_state("tenant-demo")["state_version"] == 43


def test_p1_02_commit_detects_cross_proposal_idempotency_collision_inside_lock(client):
    c, store = client
    p1 = c.post("/api/v1/recovery/proposals").json()
    p2 = c.post("/api/v1/recovery/proposals").json()
    assert c.post(f"/api/v1/proposals/{p1['proposal_id']}/verify").json()["verdict"] == "PASS"
    assert c.post(f"/api/v1/proposals/{p2['proposal_id']}/verify").json()["verdict"] == "PASS"

    shared_key = "p1-02-shared-idem-key"
    r1 = c.post(
        f"/api/v1/proposals/{p1['proposal_id']}/approve",
        json={"decision": "APPROVE", "reason": "Commit proposal 1 first.", "idempotency_key": shared_key},
    )
    assert r1.status_code == 200

    # Bypass main.py's pre-lock check by invoking store.commit() directly on p2 with the same key.
    p2_live = store.get_proposal(p2["proposal_id"])
    assert p2_live is not None
    p2_live["status"] = "APPROVED"
    conflict = store.commit(
        p2_live,
        {"tenant_id": "tenant-demo", "rooftop_id": "roof-demo", "actor_id": "demo-manager", "role": "service_manager"},
        "Attempt cross-proposal reuse inside BEGIN IMMEDIATE.",
        idempotency_key=shared_key,
    )
    assert conflict.get("idempotency_conflict") is True
    assert conflict.get("prior_proposal_id") == p1["proposal_id"]
    assert not conflict.get("duplicate")


def test_p1_03_ingest_event_rejects_same_idempotency_key_with_mutated_payload(client):
    c, store = client
    base_event = {
        "event_type": "PARTS_DELAY_RECHECK",
        "target": "RO-104",
        "source": "ops-test",
        "idempotency_key": "p1-03-event-key",
        "payload": {"delay_min": 30},
    }
    first = c.post("/api/v1/events", json=base_event)
    assert first.status_code == 200
    assert first.json()["duplicate"] is False

    # Exact replay succeeds with duplicate=True
    same = c.post("/api/v1/events", json=base_event)
    assert same.status_code == 200
    assert same.json()["duplicate"] is True

    # Mutated payload with same idempotency_key MUST fail with HTTP 409 IDEMPOTENCY_CONFLICT
    mutated = {**base_event, "payload": {"delay_min": 999}}
    bad = c.post("/api/v1/events", json=mutated)
    assert bad.status_code == 409
    assert bad.json()["detail"]["code"] == "IDEMPOTENCY_CONFLICT"
    assert store.get_state()["state_version"] == 43


def test_p1_04_p1_07_p1_11_atomic_reject_inr_authority_metadata_and_tenant_scoped_constraints(client):
    c, store = client
    # 1. Verify schema constraints on outbox(tenant_id, idempotency_key) and audit(tenant_id, seq)
    with store.connection() as conn:
        outbox_idx = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='outbox'").fetchone()[0]
        assert "UNIQUE(tenant_id" in outbox_idx or "sqlite_autoindex" in outbox_idx or conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='audit' AND sql LIKE '%UNIQUE%'"
        ).fetchone() is not None
        audit_unique = conn.execute(
            "SELECT sql FROM sqlite_master WHERE tbl_name='audit' AND sql LIKE '%UNIQUE%'"
        ).fetchall()
        assert audit_unique, "Expected UNIQUE(tenant_id, seq) enforcement on audit table"

    # Same outbox idempotency_key in two different tenants must be allowed by UNIQUE(tenant_id, idempotency_key)
    with store.connection() as conn:
        conn.execute(
            "INSERT INTO outbox VALUES('ob-t1','tenant-demo','prop-1','HOLD_PART','shared-ob-key','SIMULATED_PENDING','{}','2026-11-28T00:00:00Z')"
        )
        conn.execute(
            "INSERT INTO outbox VALUES('ob-t2','tenant-other','prop-1','HOLD_PART','shared-ob-key','SIMULATED_PENDING','{}','2026-11-28T00:00:00Z')"
        )
        conn.execute("DELETE FROM outbox WHERE outbox_id IN ('ob-t1', 'ob-t2')")

    # 2. INR reject uses atomic Store.reject_proposal and emits currency-accurate authority_limit + authority_currency='INR'
    assert c.post("/api/v1/demo/reset?scenario_id=BLR-HERO-01").status_code == 200
    prop = c.post("/api/v1/recovery/proposals").json()
    rej = c.post(
        f"/api/v1/proposals/{prop['proposal_id']}/approve",
        json={
            "decision": "REJECT",
            "reason": "Testing atomic reject and INR metadata.",
            "idempotency_key": "p1-04-reject-inr",
        },
    )
    assert rej.status_code == 200
    saved = store.get_proposal(prop["proposal_id"])
    assert saved is not None and saved["status"] == "REJECTED"
    assert saved["approval"]["authority_currency"] == "INR"
    assert saved["approval"]["authority_limit"] == 12000.0
    assert "authority_limit_usd" not in saved["approval"]

    replay_rej = c.post(
        f"/api/v1/proposals/{prop['proposal_id']}/approve",
        json={
            "decision": "REJECT",
            "reason": "Retry reject.",
            "idempotency_key": "p1-04-reject-inr",
        },
    )
    assert replay_rej.status_code == 200
    assert replay_rej.json()["duplicate"] is True


def test_p3_07_mutating_endpoints_reject_unknown_or_unprivileged_roles(client):
    c, _ = client
    bad_headers = {"X-Role": "guest"}
    mutating_calls = [
        ("POST", "/api/v1/events", {"event_type": "PARTS_DELAY", "target": "RO-104", "idempotency_key": "guest-evt-01"}),
        ("POST", "/api/v1/recovery/proposals", None),
        ("POST", "/api/v1/proposals/nonexistent/verify", None),
        ("POST", "/api/v1/outbox/reconcile", None),
        ("POST", "/api/v1/agent-arena/run", None),
        (
            "POST",
            "/api/v1/intake/confirm",
            {
                "raw_text": "test",
                "idempotency_key": "guest-intake-01",
                "candidate_event": {"part_id": "PART-SOLENOID", "revised_eta_min": 800, "quantity": 1},
            },
        ),
        ("POST", "/api/v1/demo/reset?scenario_id=S-MATH-01", None),
    ]
    for method, path, body in mutating_calls:
        resp = c.request(method, path, json=body, headers=bad_headers)
        assert resp.status_code == 403, f"{path} returned {resp.status_code}: {resp.text}"
        assert resp.json()["detail"]["code"] == "AUTHORITY_DENIED"


def test_p3_02_agent_arena_uses_genuine_barrier_race_without_scripted_event(client):
    arena_src = (Path(__file__).resolve().parents[1] / "app" / "services" / "arena.py").read_text(encoding="utf-8")
    assert "alpha_done.wait" not in arena_src, "Agent Arena must not serialize winner/loser via alpha_done.wait()"

    c, _ = client
    res = c.post("/api/v1/agent-arena/run")
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["winner"]["commit"]["committed"] is True
    assert body["loser"]["http_status"] == 409
    assert body["loser"]["zero_side_effects_verified"] is True
    assert body["agent_b_replanned"]["parent_stale_proposal_id"] == body["loser"]["proposal_id"]


# ---------------------------------------------------------------------------
# Block B — Verifier Independence & Solver Fairness
# ---------------------------------------------------------------------------


def test_p2_01_p2_02_p2_06_verifier_c2_parity_immutability_and_intra_ro_overlap():
    state = deepcopy(build_scenario())
    rec = create_recovery(state)
    actions = deepcopy(rec["actions"])
    sup_id = rec["selected_supplier"]["supplier_id"]

    # 1. C2 streaming P^2 parity: if eta_samples shift P50 to 950 while raw eta_p50 stays 700,
    # starting RO-104 before 950 MUST fail C2!
    s_eta = deepcopy(state)
    hotshot = next(o for o in s_eta["supplier_offers"] if o["supplier_id"] == sup_id)
    hotshot["eta_p50"] = 700
    hotshot["eta_samples"] = [950] * 12
    acts_early = deepcopy(actions)
    ro104 = next(a for a in acts_early if a["repair_order_id"] == "RO-104")
    ro104["start_min"] = 700
    ro104["end_min"] = 820
    ver_eta = verify_actions("c2-p2-parity", acts_early, s_eta, sup_id)
    assert ver_eta.verdict == "FAIL"
    assert not next(c for c in ver_eta.constraints if c.constraint_id == "C2").passed

    # 2. C2 internal DELAYED part without ready_at (or insufficient stock) MUST fail C2!
    s_del = deepcopy(state)
    part = s_del["parts"]["PART-SOLENOID"]
    part["status"] = "DELAYED"
    part.pop("ready_at", None)
    ver_del = verify_actions("c2-delayed-noready", actions, s_del, None)
    assert ver_del.verdict == "FAIL"
    assert not next(c for c in ver_del.constraints if c.constraint_id == "C2").passed

    # 3. COMPLETED op immutability: moving a COMPLETED op's bay or time MUST fail verification.
    s_done = deepcopy(state)
    s_done["repair_orders"][0]["status"] = "COMPLETED"
    acts_moved = deepcopy(actions)
    acts_moved[0]["start_min"] += 15
    acts_moved[0]["end_min"] += 15
    ver_done = verify_actions("immutable-completed", acts_moved, s_done, sup_id)
    assert ver_done.verdict == "FAIL"

    # 4. Intra-RO cross-bay overlap: two ops of same RO without dependency overlapping across bays MUST fail.
    s_multi = deepcopy(state)
    ro1 = s_multi["repair_orders"][0]
    s_multi["operations"] = [
        {
            "operation_id": f"OP-{o['id']}",
            "repair_order_id": o["id"],
            "sequence": 1,
            "start_min": o["start_min"],
            "end_min": o["end_min"],
            "duration_min": o["duration_min"],
            "earliest_start_min": o["earliest_start_min"],
            "technician_id": o["technician_id"],
            "bay_id": o["bay_id"],
            "required_skills": o["required_skills"],
            "required_certifications": o["required_certifications"],
            "required_equipment": o.get("required_equipment", []),
            "required_lift_capacity_kg": o.get("required_lift_capacity_kg", 0),
            "required_parts": o.get("required_parts", []),
            "dependencies": [],
            "status": o["status"],
        }
        for o in s_multi["repair_orders"]
    ]
    s_multi["operations"].append(
        {
            "operation_id": "OP-RO-101-EXTRA",
            "repair_order_id": ro1["id"],
            "sequence": 2,
            "start_min": 540,
            "end_min": 600,
            "duration_min": 60,
            "earliest_start_min": 480,
            "technician_id": "T-03",
            "bay_id": "B-03",
            "required_skills": ["service"],
            "required_certifications": [],
            "required_equipment": [],
            "required_lift_capacity_kg": 0,
            "required_parts": [],
            "dependencies": [],
            "status": "SCHEDULED",
        }
    )
    acts_multi = deepcopy(actions)
    for a in acts_multi:
        a["operation_id"] = f"OP-{a['repair_order_id']}"
    acts_multi.append(
        {
            **acts_multi[0],
            "operation_id": "OP-RO-101-EXTRA",
            "start_min": acts_multi[0]["start_min"],
            "end_min": acts_multi[0]["start_min"] + 60,
            "technician_id": "T-03",
            "bay_id": "B-03",
            "required_parts": [],
            "dependencies": [],
        }
    )
    ver_intra = verify_actions("intra-ro-overlap", acts_multi, s_multi, sup_id)
    assert ver_intra.verdict == "FAIL"
    assert not next(c for c in ver_intra.constraints if c.constraint_id in {"C3", "C7"} and not c.passed).passed


def test_p2_03_p2_04_p2_05_p2_09_solver_tier2_churn_immobilised_hold_tick_and_fallback():
    # 1. P2-04: Zero-immobilised day must NOT force Tier 2 sum(ends) churn on unaffected ROs.
    s_no_immob = {
        "scenario_id": "NO-IMMOB-CHURN",
        "currency": "INR",
        "state_version": 1,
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
                "id": "RO-A",
                "operation_id": "OP-A",
                "priority": "NORMAL",
                "promise_min": 960,
                "duration_min": 60,
                "earliest_start_min": 480,
                "start_min": 780,
                "end_min": 840,
                "technician_id": "T-01",
                "bay_id": "B-01",
                "required_skills": ["general"],
                "required_certifications": [],
                "required_parts": [],
                "dependencies": [],
                "status": "SCHEDULED",
                "physical_state": "STABLE",
                "gross_inr": 5000.0,
            }
        ],
    }
    rec_churn = create_recovery(s_no_immob)
    assert rec_churn["status"] == "FEASIBLE"
    assert rec_churn["ledger"]["churn"]["churn_min"] == 0

    # 2. P2-03: IMMOBILISED RO with bay_occupied_since_min=None and baseline start_min=780
    # must still be able to pull earlier to 540 without artificial infeasibility.
    s_immob = deepcopy(s_no_immob)
    s_immob["parts"] = {"P-1": {"fitment": "OEM", "fitment_verified": True, "status": "IN_STOCK", "quantity": 1, "ready_at": 540}}
    s_immob["repair_orders"][0].update(
        {
            "physical_state": "IMMOBILISED",
            "bay_occupied_since_min": None,
            "promise_min": 660,
            "start_min": 780,
            "end_min": 840,
            "required_parts": ["P-1"],
        }
    )
    rec_immob = create_recovery(s_immob)
    assert rec_immob["status"] == "FEASIBLE"
    assert rec_immob["actions"][0]["start_min"] < 780
    assert rec_immob["actions"][0]["end_min"] <= 660

    # 3. P2-05: Unaligned disruption window [602, 663) must drop tick unit to 1 min and pass verify_actions.
    s_unaligned = deepcopy(s_no_immob)
    s_unaligned["repair_orders"][0].update({"start_min": 600, "end_min": 660})
    s_unaligned["disruptions"] = [
        {
            "event_id": "EVT-UNALIGNED-BAY",
            "type": "BAY_OUTAGE",
            "target": "B-01",
            "offline_from_min": 602,
            "offline_to_min": 663,
            "observed_at_min": 480,
        }
    ]
    rec_unaligned = create_recovery(s_unaligned)
    assert rec_unaligned["status"] == "FEASIBLE"
    assert rec_unaligned["actions"][0]["start_min"] >= 663 or rec_unaligned["actions"][0]["end_min"] <= 602
    assert verify_actions("unaligned-check", rec_unaligned["actions"], s_unaligned).verdict == "PASS"

    # 4. P2-09: _fallback_plan enforces strict_equipment=True so it picks B-02 (equipped) over B-01 (unequipped).
    s_eq = deepcopy(s_no_immob)
    s_eq["bays"] = [
        {"id": "B-01", "name": "Bay 1", "online": True, "capabilities": ["general"], "lift_capacity_kg": 3000, "equipment": []},
        {"id": "B-02", "name": "Bay 2", "online": True, "capabilities": ["general"], "lift_capacity_kg": 3000, "equipment": ["ev_lift"]},
    ]
    s_eq["repair_orders"][0]["required_equipment"] = ["ev_lift"]
    fb = _fallback_plan(s_eq, {"OP-A": 0})
    assert fb is not None
    assert fb[0]["bay_id"] == "B-02"
    assert verify_actions("fb-eq", fb, s_eq).verdict == "PASS"


# ---------------------------------------------------------------------------
# Block C — AI Intake Trust Boundary
# ---------------------------------------------------------------------------


def test_p3_01_p3_05_intake_confirm_binds_to_extraction_and_abstains_edge_cases(client):
    c, _ = client
    assert c.post("/api/v1/demo/reset?scenario_id=BLR-HERO-01").status_code == 200
    good_raw = "Courier: PART-BLR-AWD-SOL qty 1 reaching at 1:15 PM IST for RO-BLR-014."

    # 1. Swapping part_id vs server extraction must fail 422
    bad_part = c.post(
        "/api/v1/intake/confirm",
        json={
            "raw_text": good_raw,
            "idempotency_key": "p3-01-swap-part",
            "candidate_event": {
                "event_type": "SUPPLIER_ETA_UPDATE",
                "part_id": "PART-BLR-HV-RELAY",
                "ro_id": "RO-BLR-014",
                "revised_eta_min": 795,
                "quantity": 1,
            },
        },
    )
    assert bad_part.status_code == 422

    # 2. Arbitrary event_type or unknown ro_id must fail 422
    bad_type = c.post(
        "/api/v1/intake/confirm",
        json={
            "raw_text": good_raw,
            "idempotency_key": "p3-01-bad-type",
            "candidate_event": {
                "event_type": "ARBITRARY_HACK",
                "part_id": "PART-BLR-AWD-SOL",
                "ro_id": "RO-BLR-999",
                "revised_eta_min": 795,
                "quantity": 1,
            },
        },
    )
    assert bad_type.status_code == 422

    # 3. Conflicting multiple ROs & negative relative ETA must abstain
    state = build_scenario()
    multi_ro = extract_supplier_event("PART-SOLENOID ETA 2:30 PM for RO-104 and RO-102 qty 1", state)
    assert multi_ro["status"] == "ABSTAINED"
    assert multi_ro["abstention_reason"] == "CONFLICTING_RO_IDS"

    neg_rel = extract_supplier_event("PART-SOLENOID delayed -2 hours for RO-104 qty 1", state)
    assert neg_rel["status"] == "ABSTAINED"


# ---------------------------------------------------------------------------
# Block D — Metrics Memoization & Scenario-Isolated Trend
# ---------------------------------------------------------------------------


def test_phase4_metrics_memoizes_by_state_version_and_trend_isolates_s_math_01(tmp_path, monkeypatch):
    import app.main as main_mod
    from app.services import store as store_mod

    store = Store(tmp_path / "memo_test.db")
    calls = {"n": 0}
    orig_create = main_mod.create_recovery

    def counting_create_recovery(*args, **kwargs):
        calls["n"] += 1
        return orig_create(*args, **kwargs)

    monkeypatch.setattr(main_mod, "create_recovery", counting_create_recovery)
    app = main_mod.create_app(store)
    c = TestClient(app)

    # Multiple uncommitted /api/v1/metrics calls on the same (scenario_id, state_version)
    # should invoke create_recovery ONLY ONCE.
    assert c.get("/api/v1/metrics").status_code == 200
    assert c.get("/api/v1/metrics").status_code == 200
    assert c.get("/api/v1/replay/S-MATH-01").status_code == 200
    assert calls["n"] == 1

    # State-version advance invalidates preview cache.
    c.post(
        "/api/v1/events",
        json={"event_type": "PARTS_DELAY_RECHECK", "target": "RO-104", "idempotency_key": "memo-bump-v43"},
    )
    assert c.get("/api/v1/metrics").status_code == 200
    assert calls["n"] == 2

    # Trend for S-MATH-01 uses pre-2026-11-18 dates & 4-bay scale (<= 6 blocked ROs), not 10-bay Bengaluru days.
    trend = c.get("/api/v1/disruptions/trend").json()
    assert trend["scenario_id"] == "S-MATH-01"
    prior_days = [d for d in trend["days"] if d["label"] != "Today"]
    assert all(d["date"] < "2026-11-18" for d in prior_days)
    assert all(d["blocked_ro_count"] <= 6 for d in prior_days)
