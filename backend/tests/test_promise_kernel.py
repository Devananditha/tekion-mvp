import json


def create_proposal(client):
    response = client.post("/api/v1/recovery/proposals")
    assert response.status_code == 200, response.text
    return response.json()


def test_valid_approval_commits_state_and_three_outbox_intents_atomically(client):
    c, store = client
    before = store.get_state()["state_version"]
    proposal = create_proposal(c)
    response = c.post(
        f"/api/v1/proposals/{proposal['proposal_id']}/approve",
        json={"decision": "APPROVE", "reason": "Reviewed the verified recovery plan."},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "COMMITTED"
    assert body["outbox_count"] == 3
    assert store.get_state()["state_version"] == before + 1
    replay = c.get("/api/v1/replay/S-MATH-01").json()
    assert len(replay["outbox"]) == 3
    assert {o["action_type"] for o in replay["outbox"]} == {
        "HOLD_PART",
        "RESCHEDULE_OPERATION",
        "UPDATE_PROMISE_DRAFT",
    }
    assert all(o["status"] == "SIMULATED_PENDING" for o in replay["outbox"])


def test_approval_idempotency_key_prevents_duplicate_commits_and_outbox(client):
    c, store = client
    before = store.get_state()["state_version"]
    proposal = create_proposal(c)
    pid = proposal["proposal_id"]
    req = {
        "decision": "APPROVE",
        "reason": "Idempotent approval check for canonical recovery.",
        "idempotency_key": "approve-idem-key-001",
    }
    first = c.post(f"/api/v1/proposals/{pid}/approve", json=req)
    assert first.status_code == 200, first.text
    assert first.json()["duplicate"] is False
    assert first.json()["outbox_count"] == 3

    second = c.post(f"/api/v1/proposals/{pid}/approve", json=req)
    assert second.status_code == 200, second.text
    assert second.json()["duplicate"] is True
    assert store.get_state()["state_version"] == before + 1
    assert len(c.get("/api/v1/replay/S-MATH-01").json()["outbox"]) == 3

    # Reusing the same idempotency key for a different decision fails with 409 conflict.
    conflict = c.post(
        f"/api/v1/proposals/{pid}/approve",
        json={
            "decision": "REJECT",
            "reason": "Conflicting decision with reused key.",
            "idempotency_key": "approve-idem-key-001",
        },
    )
    assert conflict.status_code == 409
    assert conflict.json()["detail"]["code"] == "IDEMPOTENCY_CONFLICT"


def test_stale_proposal_aborts_without_state_or_outbox_effects(client):
    c, store = client
    proposal = create_proposal(c)
    event = {
        "event_type": "PARTS_STATUS_REFRESH",
        "target": "RO-104",
        "idempotency_key": "fresh-event-key-001",
        "payload": {"status": "still-delayed"},
    }
    assert c.post("/api/v1/events", json=event).status_code == 200
    version_after_event = store.get_state()["state_version"]
    response = c.post(
        f"/api/v1/proposals/{proposal['proposal_id']}/approve",
        json={"decision": "APPROVE", "reason": "Approve only if state remains fresh."},
    )
    assert response.status_code == 409
    detail = response.json()["detail"]
    assert detail["code"] == "STALE_READ_SET"
    assert detail["occ_code"] == "OCC_VERSION_MISMATCH"
    assert store.get_state()["state_version"] == version_after_event
    replay = c.get("/api/v1/replay/S-MATH-01").json()
    assert replay["outbox"] == []
    assert any(x["event_type"] == "STALE_COMMIT_REJECTED" for x in replay["audit"])


def test_event_ingestion_is_idempotent(client):
    c, _ = client
    event = {
        "event_type": "PARTS_DELAY",
        "target": "RO-104",
        "idempotency_key": "same-event-key-123",
        "payload": {},
    }
    first = c.post("/api/v1/events", json=event).json()
    second = c.post("/api/v1/events", json=event).json()
    assert first["duplicate"] is False
    assert second["duplicate"] is True
    assert first["event"]["event_id"] == second["event"]["event_id"]


def test_agent_arena_first_commit_wins_and_stale_contender_has_no_outbox(client):
    c, store = client
    initial_version = store.get_state()["state_version"]
    result = c.post("/api/v1/agent-arena/run").json()

    # 1. Both proposals read the same snapshot version and genuinely contend on B-04 & T-04.
    assert result["initial_state_version"] == initial_version
    assert result["contention"]["shared_resources"] == ["B-04", "T-04"]
    assert result["contention"]["overlap_min"] > 0
    assert result["agent_a"]["ro104_window"] != result["agent_b"]["ro104_window"]

    # 2. Both proposals pass C1-C7 verification against vN.
    assert result["agent_a"]["verification"] == "PASS"
    assert result["agent_b"]["verification_against_original_snapshot"] == "PASS"

    # 3. Genuine Barrier(2) winner commits first, advancing state version by +1 and emitting 3 outbox intents.
    winner = result["winner"]
    loser = result["loser"]
    assert winner["commit"]["committed"] is True
    assert winner["commit"]["state_version"] == initial_version + 1
    assert winner["commit"]["outbox_count"] == 3

    # 4. Contending loser fails with HTTP 409 / STALE_READ_SET / OCC_VERSION_MISMATCH and zero outbox events.
    assert loser["commit"]["committed"] is False
    assert loser["http_status"] == 409
    assert loser["code"] == "STALE_READ_SET"
    assert loser["occ_code"] == "OCC_VERSION_MISMATCH"
    assert loser["original_proposal_status"] == "STALE"
    assert loser["zero_side_effects_verified"] is True
    assert store.get_state()["state_version"] == initial_version + 1

    # 5. Loser re-plans as a brand-new proposal against vN+1 (never silently amended or auto-committed).
    replanned = result["agent_b_replanned"]
    assert replanned["proposal_id"] != loser["proposal_id"]
    assert replanned["parent_stale_proposal_id"] == loser["proposal_id"]
    assert replanned["read_set_version"] == initial_version + 1
    assert replanned["verification"] == "PASS"
    assert replanned["status"] == "VERIFIED"
    assert replanned["auto_committed"] is False
    assert replanned["never_silently_amended"] is True

    replay = c.get("/api/v1/replay/S-MATH-01").json()
    assert len(replay["outbox"]) == 3
    assert any(a["event_type"] == "PROPOSAL_REPLANNED" for a in replay["audit"])
    old_loser = next(p for p in replay["proposals"] if p["proposal_id"] == loser["proposal_id"])
    new_loser = next(p for p in replay["proposals"] if p["proposal_id"] == replanned["proposal_id"])
    assert old_loser["status"] == "STALE"
    assert old_loser["read_set"]["state_version"] == initial_version
    assert new_loser["status"] == "VERIFIED"
    assert new_loser["read_set"]["state_version"] == initial_version + 1


def test_agent_arena_concurrent_http_approvals_enforce_single_winner_and_replan(client):
    from concurrent.futures import ThreadPoolExecutor

    c, store = client
    # Generate two contending proposals from the same snapshot (v42).
    p_a = create_proposal(c)
    p_b = create_proposal(c)
    saved_b = store.get_proposal(p_b["proposal_id"])
    for act in saved_b["actions"]:
        if act["repair_order_id"] in {"RO-104", "RO-106"}:
            act["start_min"] += 15
            act["end_min"] += 15
    store.update_proposal(saved_b)

    assert c.post(f"/api/v1/proposals/{p_a['proposal_id']}/verify").json()["verdict"] == "PASS"
    assert c.post(f"/api/v1/proposals/{p_b['proposal_id']}/verify").json()["verdict"] == "PASS"

    def submit_approve(pid: str):
        return c.post(
            f"/api/v1/proposals/{pid}/approve",
            json={"decision": "APPROVE", "reason": "Concurrent Agent Arena contention test."},
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_a = pool.submit(submit_approve, p_a["proposal_id"])
        f_b = pool.submit(submit_approve, p_b["proposal_id"])
        r_a, r_b = f_a.result(), f_b.result()

    statuses = sorted([r_a.status_code, r_b.status_code])
    assert statuses == [200, 409]
    loser_resp = r_b if r_b.status_code == 409 else r_a
    loser_pid = p_b["proposal_id"] if r_b.status_code == 409 else p_a["proposal_id"]
    assert loser_resp.json()["detail"]["code"] == "STALE_READ_SET"
    assert loser_resp.json()["detail"]["occ_code"] == "OCC_VERSION_MISMATCH"

    # Exactly 3 outbox intents (1 winning commit); loser never amended and re-plans as new v43 proposal.
    replay = c.get("/api/v1/replay/S-MATH-01").json()
    assert len(replay["outbox"]) == 3
    loser_record = store.get_proposal(loser_pid)
    assert loser_record["status"] == "STALE"

    replan = create_proposal(c)
    assert replan["proposal_id"] != loser_pid
    assert replan["read_set"]["state_version"] == store.get_state()["state_version"]


def test_role_without_approval_authority_is_rejected(client):
    c, _ = client
    proposal = create_proposal(c)
    response = c.post(
        f"/api/v1/proposals/{proposal['proposal_id']}/approve",
        json={"decision": "APPROVE", "reason": "Attempted approval without authority."},
        headers={"X-Role": "service_advisor"},
    )
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "AUTHORITY_DENIED"


def test_guarded_admit_rejects_non_allowlisted_action_and_missing_provenance(client):
    c, store = client
    proposal = create_proposal(c)
    saved = store.get_proposal(proposal["proposal_id"])
    saved["action_type"] = "EXECUTE_RAW_SQL"
    store.update_proposal(saved)
    res_action = c.post(
        f"/api/v1/proposals/{proposal['proposal_id']}/approve",
        json={"decision": "APPROVE", "reason": "Try unapproved action type."},
    )
    assert res_action.status_code == 422
    assert res_action.json()["detail"]["code"] == "ACTION_NOT_ALLOW_LISTED"

    p2 = create_proposal(c)
    saved2 = store.get_proposal(p2["proposal_id"])
    saved2["source_event_ids"] = []
    store.update_proposal(saved2)
    res_prov = c.post(
        f"/api/v1/proposals/{p2['proposal_id']}/approve",
        json={"decision": "APPROVE", "reason": "Try proposal without source provenance."},
    )
    assert res_prov.status_code == 422
    assert res_prov.json()["detail"]["code"] == "MISSING_EVENT_PROVENANCE"


def test_cross_tenant_and_cross_rooftop_scope_are_rejected(client):
    c, _ = client
    res_tenant = c.get("/api/v1/state", headers={"X-Tenant-ID": "tenant-other"})
    assert res_tenant.status_code == 403
    assert res_tenant.json()["detail"]["code"] == "TENANT_SCOPE_DENIED"

    res_rooftop = c.get("/api/v1/state", headers={"X-Rooftop-ID": "roof-other"})
    assert res_rooftop.status_code == 403
    assert res_rooftop.json()["detail"]["code"] == "TENANT_SCOPE_DENIED"

    proposal = create_proposal(c)
    res_approve_roof = c.post(
        f"/api/v1/proposals/{proposal['proposal_id']}/approve",
        json={"decision": "APPROVE", "reason": "Cross-rooftop approval attempt."},
        headers={"X-Rooftop-ID": "roof-other"},
    )
    assert res_approve_roof.status_code == 403
    assert res_approve_roof.json()["detail"]["code"] == "TENANT_SCOPE_DENIED"


def test_verifier_failure_does_not_commit_or_create_outbox(client):
    c, store = client
    proposal = create_proposal(c)
    saved = store.get_proposal(proposal["proposal_id"])
    saved["actions"][0]["technician_id"] = "TECHNICIAN-NOT-FOUND"
    store.update_proposal(saved)
    before = store.get_state()["state_version"]
    response = c.post(
        f"/api/v1/proposals/{proposal['proposal_id']}/approve",
        json={"decision": "APPROVE", "reason": "Try a deliberately invalid assignment."},
    )
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "VERIFICATION_FAILED"
    assert store.get_state()["state_version"] == before
    assert c.get("/api/v1/replay/S-MATH-01").json()["outbox"] == []


def test_entity_version_change_is_detected_even_if_rooftop_version_is_unchanged(client):
    c, store = client
    for group in ("technicians", "repair_orders", "supplier_offers"):
        proposal = create_proposal(c)
        state = store.get_state()
        state[group][0]["version"] += 1
        with store.connection() as conn:
            conn.execute(
                "UPDATE rooftop_state SET state_json=? WHERE tenant_id='tenant-demo'",
                (json.dumps(state),),
            )
        response = c.post(
            f"/api/v1/proposals/{proposal['proposal_id']}/approve",
            json={"decision": "APPROVE", "reason": f"Approve after {group} entity version bump."},
        )
        assert response.status_code == 409
        detail = response.json()["detail"]
        assert detail["code"] == "STALE_READ_SET"
        assert detail["occ_code"] == "OCC_VERSION_MISMATCH"
        assert any(m["entity_type"] == group for m in detail["entity_mismatches"])
        assert c.get("/api/v1/replay/S-MATH-01").json()["outbox"] == []

    # Operating calendar version change must also trigger OCC_VERSION_MISMATCH.
    cal_prop = create_proposal(c)
    cal_state = store.get_state()
    cal_state["operating_calendar"]["version"] += 1
    with store.connection() as conn:
        conn.execute(
            "UPDATE rooftop_state SET state_json=? WHERE tenant_id='tenant-demo'",
            (json.dumps(cal_state),),
        )
    cal_resp = c.post(
        f"/api/v1/proposals/{cal_prop['proposal_id']}/approve",
        json={"decision": "APPROVE", "reason": "Approve after operating calendar change."},
    )
    assert cal_resp.status_code == 409
    assert cal_resp.json()["detail"]["occ_code"] == "OCC_VERSION_MISMATCH"
    assert any(m["entity_type"] == "operating_calendar" for m in cal_resp.json()["detail"]["entity_mismatches"])
    assert c.get("/api/v1/replay/S-MATH-01").json()["outbox"] == []


def test_golden_path_verify_approve_replay_zero_violations_and_300_50_delta(client):
    c, _ = client
    proposal = create_proposal(c)
    pid = proposal["proposal_id"]

    verify_resp = c.post(f"/api/v1/proposals/{pid}/verify")
    assert verify_resp.status_code == 200, verify_resp.text
    v_data = verify_resp.json()
    assert v_data["verdict"] == "PASS"
    assert v_data["violations"] == []
    assert [x["constraint_id"] for x in v_data["constraints"]] == ["C1", "C2", "C3", "C4", "C5", "C6", "C7"]

    approve_resp = c.post(
        f"/api/v1/proposals/{pid}/approve",
        json={"decision": "APPROVE", "reason": "Verified golden-path recovery and C1-C7 pass."},
    )
    assert approve_resp.status_code == 200, approve_resp.text
    assert approve_resp.json()["status"] == "COMMITTED"

    replay = c.get("/api/v1/replay/S-MATH-01").json()
    assert replay["ledger"]["delta"]["net_objective_delta_usd"] == 300.5
    assert replay["proposals"][0]["verification"]["violations"] == []
    assert len(replay["outbox"]) == 3


def test_approve_endpoint_rejects_every_constraint_c1_through_c7(client):
    c, store = client
    cases = [
        ("C1", lambda p: p["actions"][0].update({"technician_id": "T-03"})),
        ("C2", lambda p: p["actions"][3].update({"start_min": 780, "end_min": 900})),
        ("C3", lambda p: p["actions"][4].update({"end_min": p["actions"][4]["start_min"] + 15})),
        ("C4", lambda p: p["actions"][0].update({"bay_id": "B-02"})),
        ("C5", lambda p: p["actions"][5].update({"start_min": 1020, "end_min": 1110})),
        (
            "C6",
            lambda p: p["actions"][5].update(
                {"technician_id": "T-04", "start_min": 840, "end_min": 930}
            ),
        ),
        ("C7", lambda p: p["actions"][3].update({"movement_required": True})),
    ]
    for constraint_id, mutator in cases:
        proposal = create_proposal(c)
        saved = store.get_proposal(proposal["proposal_id"])
        mutator(saved)
        store.update_proposal(saved)
        before_version = store.get_state()["state_version"]
        resp = c.post(
            f"/api/v1/proposals/{proposal['proposal_id']}/approve",
            json={"decision": "APPROVE", "reason": f"Test rejection for {constraint_id} violation."},
        )
        assert resp.status_code == 422, f"{constraint_id} should fail with 422, got {resp.status_code}"
        detail = resp.json()["detail"]
        assert detail["code"] == "VERIFICATION_FAILED"
        assert any(v.startswith(f"{constraint_id}:") for v in detail["violations"]), detail["violations"]
        assert store.get_state()["state_version"] == before_version
        assert c.get("/api/v1/replay/S-MATH-01").json()["outbox"] == []


def test_atomic_transaction_rolls_back_completely_on_outbox_failure(client, monkeypatch):
    c, store = client
    proposal = create_proposal(c)
    before_version = store.get_state()["state_version"]

    def fail_outbox(*args, **kwargs):
        raise RuntimeError("Simulated outbox write failure")

    monkeypatch.setattr(store, "_insert_outbox_intent", fail_outbox)
    try:
        c.post(
            f"/api/v1/proposals/{proposal['proposal_id']}/approve",
            json={"decision": "APPROVE", "reason": "Trigger mid-transaction outbox fault."},
        )
        assert False, "Expected exception from simulated outbox write failure"
    except RuntimeError:
        pass

    assert store.get_state()["state_version"] == before_version
    replay = c.get("/api/v1/replay/S-MATH-01").json()
    assert replay["outbox"] == []
    assert not any(a["event_type"] == "PROPOSAL_COMMITTED" for a in replay["audit"])


def test_metrics_and_replay_reconcile_to_one_ledger_before_and_after_commit(client):
    c, _ = client
    pre_metrics = c.get("/api/v1/metrics").json()
    assert pre_metrics["baseline_gross_usd"] == 780.0
    assert pre_metrics["baseline_lateness_usd"] == 480.0
    assert pre_metrics["baseline_objective_usd"] == 300.0
    assert pre_metrics["recovered_gross_usd"] == 1020.0
    assert pre_metrics["recovered_lateness_usd"] == 382.5
    assert pre_metrics["hotshot_freight_usd"] == 37.0
    assert pre_metrics["recovered_objective_usd"] == 600.5
    assert pre_metrics["objective_delta_usd"] == 300.5
    assert pre_metrics["baseline_completion_tick"] == 222
    assert pre_metrics["recovered_completion_tick"] == 189
    assert pre_metrics["completion_earlier_min"] == 165
    assert pre_metrics["heavy_bay_blocked_before_min"] == 195
    assert pre_metrics["heavy_bay_blocked_after_min"] == 30
    assert pre_metrics["heavy_bay_blocked_avoided_min"] == 165

    proposal = create_proposal(c)
    assert (
        c.post(
            f"/api/v1/proposals/{proposal['proposal_id']}/approve",
            json={"decision": "APPROVE", "reason": "Reviewed reconciled decision ledger and verified checks."},
        ).status_code
        == 200
    )

    post_metrics = c.get("/api/v1/metrics").json()
    replay = c.get("/api/v1/replay/S-MATH-01").json()
    assert post_metrics["recovered_objective_usd"] == replay["ledger"]["recovered"]["net_objective_usd"] == 600.5
    assert post_metrics["baseline_objective_usd"] == replay["ledger"]["baseline"]["net_objective_usd"] == 300.0
    assert post_metrics["objective_delta_usd"] == replay["ledger"]["delta"]["net_objective_delta_usd"] == 300.5


def test_cors_preflight_allows_local_and_lan_origins_and_blocks_external(client):
    c, _ = client
    req_headers = {
        "Access-Control-Request-Method": "GET",
        "Access-Control-Request-Headers": "content-type,x-tenant-id,x-rooftop-id,x-actor-id,x-role",
    }
    for allowed_origin in (
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://172.18.149.96:5173",
        "http://[::1]:5173",
        "http://localhost:4173",
    ):
        resp = c.options("/api/v1/state", headers={**req_headers, "Origin": allowed_origin})
        assert resp.status_code == 200, allowed_origin
        assert resp.headers.get("access-control-allow-origin") == allowed_origin

    blocked = c.options("/api/v1/state", headers={**req_headers, "Origin": "https://evil.example"})
    assert blocked.status_code == 400


def test_immutable_baseline_preserved_after_commits_and_demo_reset(client):
    c, _ = client
    p1 = create_proposal(c)
    assert (
        c.post(
            f"/api/v1/proposals/{p1['proposal_id']}/approve",
            json={"decision": "APPROVE", "reason": "First commit to advance state from v42 to v43."},
        ).status_code
        == 200
    )

    # Recompute on post-commit v43 state and run Agent Arena (v43 -> v44).
    p2 = c.post("/api/v1/recovery/proposals").json()
    assert p2["recovery"]["objective"]["baseline_usd"] == 300.0
    assert p2["recovery"]["objective"]["recovered_usd"] == 600.5
    assert p2["recovery"]["objective"]["delta_usd"] == 300.5
    assert p2["recovery"]["metrics"]["baseline_completion_tick"] == 222
    assert p2["recovery"]["metrics"]["ro104_completion_tick"] == 189
    assert p2["recovery"]["metrics"]["heavy_bay_blocked_before_min"] == 195
    assert p2["recovery"]["metrics"]["heavy_bay_blocked_avoided_min"] == 165

    arena_res = c.post("/api/v1/agent-arena/run").json()
    assert arena_res["committed_state_version"] == 44

    post_metrics = c.get("/api/v1/metrics").json()
    post_replay = c.get("/api/v1/replay/S-MATH-01").json()
    alpha_won = arena_res["winner"]["proposer_id"] == "agent-alpha"
    for ledger in (post_metrics["ledger"], post_replay["ledger"]):
        assert ledger["baseline"]["critical_completion_tick"] == 222
        assert ledger["baseline"]["heavy_bay_blocked_min"] == 195
        assert ledger["baseline"]["net_objective_usd"] == 300.0
        if alpha_won:
            assert ledger["recovered"]["critical_completion_tick"] == 189
            assert ledger["recovered"]["net_objective_usd"] == 600.5
            assert ledger["delta"]["heavy_bay_blocked_avoided_min"] == 165
            assert ledger["delta"]["net_objective_delta_usd"] == 300.5
        else:
            assert arena_res["winner"]["proposer_id"] == "agent-beta"
            assert ledger["recovered"]["critical_completion_tick"] == 192
            assert ledger["recovered"]["net_objective_usd"] > ledger["baseline"]["net_objective_usd"]
            assert ledger["delta"]["net_objective_delta_usd"] > 0

    # Reset demo endpoint restores clean v42 seed.
    reset_resp = c.post("/api/v1/demo/reset").json()
    assert reset_resp["status"] == "RESET"
    assert reset_resp["state_version"] == 42
    assert c.get("/api/v1/state").json()["state_version"] == 42
    replay_clean = c.get("/api/v1/replay/S-MATH-01").json()
    assert replay_clean["proposals"] == []
    assert replay_clean["outbox"] == []


def test_proposal_exposes_truthful_solver_status_contract_and_infeasible_422_metadata(client, monkeypatch):
    c, _ = client
    proposal = create_proposal(c)
    assert proposal["engine"] == "CP_SAT"
    assert proposal["solver_status"] == "OPTIMAL"
    assert proposal["termination_reason"] == "PROVEN_OPTIMAL"
    assert proposal["fallback_reason"] is None
    assert proposal["recovery"]["engine"] == "CP_SAT"
    assert proposal["recovery"]["solver_status"] == "OPTIMAL"
    assert proposal["recovery"]["termination_reason"] == "PROVEN_OPTIMAL"
    assert proposal["recovery"]["fallback_reason"] is None

    import app.main as main_mod

    monkeypatch.setattr(
        main_mod,
        "create_recovery",
        lambda state, **kwargs: {
            "status": "INFEASIBLE",
            "outcome": "NO_RECOVERY",
            "no_recovery_reason": "FALLBACK_VERIFICATION_FAILED",
            "engine": "DETERMINISTIC_FALLBACK",
            "solver_status": "NOT_RUN",
            "termination_reason": "DEPENDENCY_UNAVAILABLE",
            "fallback_reason": "ORTOOLS_NOT_INSTALLED",
            "reason": "Deterministic fallback failed independent C1-C7 verification.",
            "accepted_offers": [],
            "rejected_offers": [],
            "actions": [],
        },
    )
    resp = c.post("/api/v1/recovery/proposals")
    assert resp.status_code == 422
    detail = resp.json()["detail"]
    assert detail["code"] == "RECOVERY_INFEASIBLE"
    assert detail["no_recovery_reason"] == "FALLBACK_VERIFICATION_FAILED"
    assert detail["engine"] == "DETERMINISTIC_FALLBACK"
    assert detail["solver_status"] == "NOT_RUN"
    assert detail["termination_reason"] == "DEPENDENCY_UNAVAILABLE"
    assert detail["fallback_reason"] == "ORTOOLS_NOT_INSTALLED"
