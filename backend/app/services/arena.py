from __future__ import annotations

import threading
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from app.domain.scenario import SCENARIO_ID, snapshot_hash
from app.services.recovery import create_recovery
from app.services.store import Store, _entity_versions
from app.services.verifier import verify_actions


def build_read_set(state: dict) -> dict:
    """Capture complete entity-level read-set versions for optimistic concurrency control."""
    return {
        "state_version": state["state_version"],
        "snapshot_hash": snapshot_hash(state),
        **_entity_versions(state),
    }


def _find_critical_contending_op(state: dict, actions_a: list[dict]) -> tuple[str, str, dict]:
    """Identify the primary critical RO, its critical operation ID, and assigned action."""
    orders = state.get("repair_orders", [])
    crit_ro = next((o for o in orders if o.get("priority") == "CRITICAL"), None) or (orders[0] if orders else {})
    crit_ro_id = crit_ro.get("id", "RO-104")
    ro_actions = [a for a in actions_a if a["repair_order_id"] == crit_ro_id]
    if not ro_actions:
        return crit_ro_id, actions_a[0]["operation_id"], actions_a[0]
    target_action = next(
        (a for a in ro_actions if a.get("bay_id") == "B-08" and a.get("required_parts")),
        next((a for a in ro_actions if a.get("required_parts")), ro_actions[-1]),
    )
    return crit_ro_id, target_action["operation_id"], target_action


def _contending_schedule_b(initial_state: dict, actions_a: list[dict], supplier_id: str | None) -> list[dict]:
    """Produce a distinct C1-C7 valid schedule contending on the critical bay & technician."""
    crit_ro_id, crit_op_id, crit_act_a = _find_critical_contending_op(initial_state, actions_a)
    completed_ops = {
        op["operation_id"]
        for op in initial_state.get("operations", [])
        if op.get("status") == "COMPLETED"
    }

    # S-MATH-01 legacy explicit shift (+15 min on RO-104 and downstream RO-106) or multi-op search.
    candidate_sets: list[set[str]] = []
    if crit_ro_id == "RO-104":
        candidate_sets.append(
            {a["operation_id"] for a in actions_a if a["repair_order_id"] in {"RO-104", "RO-106"}}
        )

    crit_chain_ids = {
        a["operation_id"]
        for a in actions_a
        if a["repair_order_id"] == crit_ro_id and a["operation_id"] not in completed_ops
    }
    crit_techs = {a["technician_id"] for a in actions_a if a["operation_id"] in crit_chain_ids}
    if crit_chain_ids:
        candidate_sets.append(crit_chain_ids)
        # Also include downstream ops on shared technicians after critical op starts.
        extended = set(crit_chain_ids)
        for a in actions_a:
            if (
                a["operation_id"] not in completed_ops
                and a["technician_id"] in crit_techs
                and int(a["start_min"]) >= int(crit_act_a["start_min"])
            ):
                extended.add(a["operation_id"])
        if extended != crit_chain_ids:
            candidate_sets.append(extended)

    for op_set in candidate_sets:
        for shift_min in (15, 10, 5, 20, 25, 30, -5):
            trial = deepcopy(actions_a)
            for action in trial:
                if action["operation_id"] in op_set:
                    action["start_min"] = int(action["start_min"]) + shift_min
                    action["end_min"] = int(action["end_min"]) + shift_min
                    if "start_tick" in action and action.get("tick_minutes", 5) == 5:
                        ticks = shift_min // 5
                        action["start_tick"] = int(action["start_tick"]) + ticks
                        action["end_tick"] = int(action["end_tick"]) + ticks
            if verify_actions("arena-contender-probe", trial, initial_state, supplier_id).verdict == "PASS":
                crit_act_b = next(a for a in trial if a["operation_id"] == crit_op_id)
                overlap = min(crit_act_a["end_min"], crit_act_b["end_min"]) - max(
                    crit_act_a["start_min"], crit_act_b["start_min"]
                )
                if overlap > 0 and crit_act_b["start_min"] != crit_act_a["start_min"]:
                    return trial

    raise ValueError("Unable to construct a valid C1-C7 contending schedule for Agent B")


def run_agent_arena(store: Store, actor_dict: dict, tenant_id: str, rooftop_id: str) -> dict:
    """Execute Agent Arena v2 using a deterministic Barrier(2) race on S-MATH-01 or BLR-HERO-01."""
    initial_state = store.get_state(tenant_id)
    baseline_state = store.get_baseline_state(tenant_id)
    scenario_id = initial_state.get("scenario_id", SCENARIO_ID)
    initial_version = initial_state["state_version"]
    initial_state_hash = snapshot_hash(initial_state)

    result_a = create_recovery(initial_state, baseline_state=baseline_state)
    if result_a["status"] != "FEASIBLE":
        raise ValueError(result_a["reason"])

    supplier_id = result_a["selected_supplier"]["supplier_id"] if result_a.get("selected_supplier") else None
    source_ids = [d["event_id"] for d in initial_state.get("disruptions", [])] or ["EVT-SOLENOID-DELAY"]
    shared_read_set = build_read_set(initial_state)
    expires_at = (datetime.now(timezone.utc) + timedelta(minutes=30)).isoformat()

    actions_a = deepcopy(result_a["actions"])
    actions_b = _contending_schedule_b(initial_state, actions_a, supplier_id)

    crit_ro_id, crit_op_id, crit_act_a = _find_critical_contending_op(initial_state, actions_a)
    crit_act_b = next(a for a in actions_b if a["operation_id"] == crit_op_id)
    overlap_start = max(int(crit_act_a["start_min"]), int(crit_act_b["start_min"]))
    overlap_end = min(int(crit_act_a["end_min"]), int(crit_act_b["end_min"]))
    overlap_min = max(0, overlap_end - overlap_start)

    pid_a = str(uuid4())
    pid_b = str(uuid4())
    proposal_a = {
        "proposal_id": pid_a,
        "proposer_id": "agent-alpha",
        "agent_type": "SIMULATED_AGENT",
        "tenant_id": tenant_id,
        "rooftop_id": rooftop_id,
        "action_type": "REASSIGN_SCHEDULE",
        "supplier_id": supplier_id,
        "source_event_ids": source_ids,
        "actions": actions_a,
        "baseline_snapshot": initial_state,
        "read_set": deepcopy(shared_read_set),
        "expires_at": expires_at,
        "policy_version": "demo-policy/1.0",
        "status": "PROPOSED",
        "engine": result_a["engine"],
        "solver_status": result_a["solver_status"],
        "termination_reason": result_a["termination_reason"],
        "fallback_reason": result_a["fallback_reason"],
        "recovery": result_a,
        "verification": None,
        "approval": None,
    }
    proposal_b = {
        "proposal_id": pid_b,
        "proposer_id": "agent-beta",
        "agent_type": "SIMULATED_AGENT",
        "tenant_id": tenant_id,
        "rooftop_id": rooftop_id,
        "action_type": "REASSIGN_SCHEDULE",
        "supplier_id": supplier_id,
        "source_event_ids": source_ids,
        "actions": actions_b,
        "baseline_snapshot": initial_state,
        "read_set": deepcopy(shared_read_set),
        "expires_at": expires_at,
        "policy_version": "demo-policy/1.0",
        "status": "PROPOSED",
        "engine": result_a["engine"],
        "solver_status": result_a["solver_status"],
        "termination_reason": result_a["termination_reason"],
        "fallback_reason": result_a["fallback_reason"],
        "recovery": result_a,
        "verification": None,
        "approval": None,
    }
    store.save_proposal(proposal_a)
    store.save_proposal(proposal_b)
    store.add_audit(
        tenant_id,
        pid_a,
        "PROPOSAL_CREATED",
        actor_dict,
        {"proposer": "agent-alpha", "read_set_version": initial_version, "scenario_id": scenario_id},
    )
    store.add_audit(
        tenant_id,
        pid_b,
        "PROPOSAL_CREATED",
        actor_dict,
        {"proposer": "agent-beta", "read_set_version": initial_version, "scenario_id": scenario_id},
    )

    # Genuine concurrent Barrier(2) SQLite write-lock race (no choreographed wait).
    barrier = threading.Barrier(2)
    prep_lock = threading.Lock()
    race_state: dict[str, dict] = {}
    errors: list[BaseException] = []

    def _run_agent(tag: str, pid: str, proposer_id: str, prop: dict, acts: list[dict], commit_reason: str):
        try:
            ver = verify_actions(pid, acts, initial_state, supplier_id)
            if ver.verdict != "PASS":
                raise ValueError(f"{proposer_id} failed independent verification: {ver.violations}")
            prop["verification"] = ver.model_dump(mode="json")
            prop["approval"] = {
                "actor": actor_dict,
                "decision": "APPROVE",
                "reason": commit_reason,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
            prop["status"] = "APPROVED"
            with prep_lock:
                store.update_proposal(prop)
            barrier.wait(timeout=10)
            commit_res = store.commit(prop, actor_dict, commit_reason)
            crit_act = next(a for a in acts if a["operation_id"] == crit_op_id)
            race_state[tag] = {
                "proposal_id": pid,
                "proposer_id": proposer_id,
                "ver": ver,
                "commit": commit_res,
                "window": [int(crit_act["start_min"]), int(crit_act["end_min"])],
            }
        except BaseException as exc:
            errors.append(exc)

    t_a = threading.Thread(
        target=_run_agent,
        args=("alpha", pid_a, "agent-alpha", proposal_a, actions_a, "Agent Arena concurrent writer alpha"),
        name="arena-agent-alpha",
        daemon=True,
    )
    t_b = threading.Thread(
        target=_run_agent,
        args=("beta", pid_b, "agent-beta", proposal_b, actions_b, "Agent Arena concurrent writer beta"),
        name="arena-agent-beta",
        daemon=True,
    )
    t_a.start()
    t_b.start()
    t_a.join(timeout=15)
    t_b.join(timeout=15)
    if errors:
        err = errors[0]
        raise err if isinstance(err, ValueError) else ValueError(str(err))

    alpha_entry = race_state.get("alpha")
    beta_entry = race_state.get("beta")
    if not alpha_entry or not beta_entry:
        raise ValueError("Agent Arena barrier threads failed to produce both commit results")

    if alpha_entry["commit"].get("committed") and not beta_entry["commit"].get("committed"):
        winner_entry, loser_entry = alpha_entry, beta_entry
    elif beta_entry["commit"].get("committed") and not alpha_entry["commit"].get("committed"):
        winner_entry, loser_entry = beta_entry, alpha_entry
    else:
        raise ValueError("Concurrent Barrier(2) race did not produce exactly one winner and one stale loser")

    fresh_state = store.get_state(tenant_id)
    fresh_version = fresh_state["state_version"]
    committed_state_hash = snapshot_hash(fresh_state)
    after_hash = committed_state_hash
    after_outbox_summary = store.outbox_summary(tenant_id)
    after_outbox_digest = store.outbox_digest(tenant_id)

    winner_commit = winner_entry["commit"]
    loser_commit = loser_entry["commit"]
    before_state_hash = str(winner_commit.get("snapshot_hash") or committed_state_hash)
    before_outbox_count = int(winner_commit.get("outbox_count", 0))
    before_outbox_digest = str(winner_commit.get("outbox_digest") or after_outbox_digest)
    loser_commit_with_status = {**loser_commit, "http_status": 409}

    # Loser re-plans as a brand-new proposal against the post-commit version (never silently amended).
    replan_result = create_recovery(fresh_state, baseline_state=baseline_state)
    if replan_result["status"] != "FEASIBLE":
        raise ValueError(replan_result["reason"])

    replan_sup = (
        replan_result["selected_supplier"]["supplier_id"] if replan_result.get("selected_supplier") else None
    )
    new_pid_loser = str(uuid4())
    replanned_loser = {
        "proposal_id": new_pid_loser,
        "proposer_id": loser_entry["proposer_id"],
        "agent_type": "SIMULATED_AGENT",
        "tenant_id": tenant_id,
        "rooftop_id": rooftop_id,
        "action_type": "REASSIGN_SCHEDULE",
        "supplier_id": replan_sup,
        "source_event_ids": source_ids,
        "parent_stale_proposal_id": loser_entry["proposal_id"],
        "actions": replan_result["actions"],
        "baseline_snapshot": fresh_state,
        "read_set": build_read_set(fresh_state),
        "expires_at": (datetime.now(timezone.utc) + timedelta(minutes=30)).isoformat(),
        "policy_version": "demo-policy/1.0",
        "status": "PROPOSED",
        "engine": replan_result["engine"],
        "solver_status": replan_result["solver_status"],
        "termination_reason": replan_result["termination_reason"],
        "fallback_reason": replan_result["fallback_reason"],
        "recovery": replan_result,
        "verification": None,
        "approval": None,
    }
    ver_loser_replanned = verify_actions(
        new_pid_loser,
        replan_result["actions"],
        fresh_state,
        replan_sup,
    )
    replanned_loser["verification"] = ver_loser_replanned.model_dump(mode="json")
    replanned_loser["status"] = "VERIFIED" if ver_loser_replanned.verdict == "PASS" else "REJECTED"
    store.save_proposal(replanned_loser)
    replan_audit = store.add_audit(
        tenant_id,
        new_pid_loser,
        "PROPOSAL_REPLANNED",
        actor_dict,
        {
            "proposer": loser_entry["proposer_id"],
            "stale_proposal_id": loser_entry["proposal_id"],
            "stale_read_set_version": initial_version,
            "new_read_set_version": fresh_version,
            "never_silently_amended": True,
        },
    )

    stored_stale_loser = store.get_proposal(loser_entry["proposal_id"])
    stored_a = store.get_proposal(pid_a)
    stored_b = store.get_proposal(pid_b)
    loser_info = {
        "proposal_id": loser_entry["proposal_id"],
        "proposer_id": loser_entry["proposer_id"],
        "expected_version": initial_version,
        "current_version": loser_commit.get("actual_version", fresh_version),
        "http_status": 409,
        "code": loser_commit.get("code", "STALE_READ_SET"),
        "occ_code": loser_commit.get("occ_code", "OCC_VERSION_MISMATCH"),
        "before_state_hash": before_state_hash,
        "after_state_hash": after_hash,
        "before_outbox_count": before_outbox_count,
        "after_outbox_count": after_outbox_summary["total"],
        "before_outbox_digest": before_outbox_digest,
        "after_outbox_digest": after_outbox_digest,
        "rejection_audit_event_id": loser_commit.get("rejection_audit_event_id"),
        "commit": loser_commit_with_status,
        "original_proposal_status": stored_stale_loser["status"] if stored_stale_loser else "STALE",
        "zero_side_effects_verified": (
            before_state_hash == after_hash
            and before_outbox_count == after_outbox_summary["total"]
            and before_outbox_digest == after_outbox_digest
            and not loser_commit.get("committed")
        ),
    }

    winner_info = {
        "proposal_id": winner_entry["proposal_id"],
        "proposer_id": winner_entry["proposer_id"],
        "read_set_version": initial_version,
        "new_state_version": fresh_version,
        "new_state_hash": committed_state_hash,
        "outbox_count": winner_commit.get("outbox_count", 0),
        "outbox_digest": before_outbox_digest,
        "commit_audit_id": winner_commit.get("commit_audit_id"),
        "ro104_window": winner_entry["window"],
        "verification": winner_entry["ver"].verdict,
        "commit": winner_commit,
    }

    replay_steps = [
        {
            "step": 1,
            "phase": "CONCURRENT_READ",
            "summary": f"Both Agent Alpha and Agent Beta read snapshot v{initial_version} ({scenario_id}) and synchronize on Barrier(2).",
            "state_version": initial_version,
            "state_hash": initial_state_hash,
        },
        {
            "step": 2,
            "phase": "INDEPENDENT_VERIFICATION",
            "summary": f"Both proposals pass independent C1-C7 checks against v{initial_version} while contending on {crit_act_a['bay_id']} & {crit_act_a['technician_id']} ({overlap_min} min overlap).",
            "agent_a_verdict": alpha_entry["ver"].verdict,
            "agent_b_verdict": beta_entry["ver"].verdict,
        },
        {
            "step": 3,
            "phase": "WINNER_COMMIT_ATOMIC",
            "summary": f"{winner_entry['proposer_id']} acquires SQLite BEGIN IMMEDIATE lock first, advancing state v{initial_version} -> v{fresh_version} with {winner_commit.get('outbox_count', 0)} local outbox intents.",
            "proposal_id": winner_entry["proposal_id"],
            "state_version": fresh_version,
            "state_hash": committed_state_hash,
            "outbox_count": winner_commit.get("outbox_count", 0),
        },
        {
            "step": 4,
            "phase": "LOSER_STALE_ABORT_ZERO_SIDE_EFFECTS",
            "summary": f"{loser_entry['proposer_id']} attempts commit with expected v{initial_version}; rejected HTTP 409 OCC_VERSION_MISMATCH (current v{fresh_version}) with identical state hash & outbox digest.",
            "proposal_id": loser_entry["proposal_id"],
            "http_status": 409,
            "rejection_audit_event_id": loser_commit.get("rejection_audit_event_id"),
            "zero_side_effects_verified": loser_info["zero_side_effects_verified"],
        },
        {
            "step": 5,
            "phase": "LOSER_FRESH_REPLAN_PROPOSED",
            "summary": f"{loser_entry['proposer_id']} re-plans against v{fresh_version} as brand-new proposal {new_pid_loser[:8]} (never silently amended, auto_committed=false).",
            "new_proposal_id": new_pid_loser,
            "read_set_version": fresh_version,
            "replan_audit_id": replan_audit["audit_id"],
        },
    ]

    replanned_summary = {
        "proposal_id": new_pid_loser,
        "parent_stale_proposal_id": loser_entry["proposal_id"],
        "read_set_version": fresh_version,
        "verification": ver_loser_replanned.verdict,
        "status": replanned_loser["status"],
        "auto_committed": False,
        "never_silently_amended": True,
    }

    return {
        "scenario": f"two contending proposals barrier-raced on {scenario_id} v{initial_version}",
        "scenario_id": scenario_id,
        "barrier_used": True,
        "initial_state_version": initial_version,
        "initial_state_hash": initial_state_hash,
        "committed_state_version": fresh_version,
        "committed_state_hash": committed_state_hash,
        "contention": {
            "critical_repair_order_id": crit_ro_id,
            "critical_operation_id": crit_op_id,
            "shared_resources": [crit_act_a["bay_id"], crit_act_a["technician_id"]],
            "proposal_a_interval": [int(crit_act_a["start_min"]), int(crit_act_a["end_min"])],
            "proposal_b_interval": [int(crit_act_b["start_min"]), int(crit_act_b["end_min"])],
            "overlap_min": overlap_min,
        },
        "winner": winner_info,
        "loser": loser_info,
        "replan": replanned_summary,
        "steps": replay_steps,
        "replay_steps": replay_steps,
        "agent_a": {
            "proposal_id": pid_a,
            "read_set_version": initial_version,
            "ro104_window": alpha_entry["window"],
            "verification": alpha_entry["ver"].verdict,
            "verification_against_original_snapshot": alpha_entry["ver"].verdict,
            "commit": (
                alpha_entry["commit"]
                if alpha_entry["commit"].get("committed")
                else {**alpha_entry["commit"], "http_status": 409}
            ),
            "original_proposal_status": stored_a["status"] if stored_a else None,
        },
        "agent_b": {
            "proposal_id": pid_b,
            "read_set_version": initial_version,
            "ro104_window": beta_entry["window"],
            "verification": beta_entry["ver"].verdict,
            "verification_against_original_snapshot": beta_entry["ver"].verdict,
            "commit": (
                beta_entry["commit"]
                if beta_entry["commit"].get("committed")
                else {**beta_entry["commit"], "http_status": 409}
            ),
            "original_proposal_status": stored_b["status"] if stored_b else None,
        },
        "agent_b_replanned": replanned_summary,
        "expected": "First writer commits once; second writer receives HTTP 409 STALE_READ_SET (OCC_VERSION_MISMATCH) with zero outbox events and re-plans as a brand-new proposal on the new version",
    }
