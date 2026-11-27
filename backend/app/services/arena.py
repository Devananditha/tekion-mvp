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

    # Concurrent verification & deterministic Barrier(2) race (zero sleep hacks).
    barrier = threading.Barrier(2)
    alpha_done = threading.Event()
    race_state: dict[str, dict] = {}
    errors: list[BaseException] = []

    def _run_alpha():
        try:
            ver_a = verify_actions(pid_a, actions_a, initial_state, supplier_id)
            assert ver_a.verdict == "PASS"
            proposal_a["verification"] = ver_a.model_dump(mode="json")
            proposal_a["approval"] = {
                "actor": actor_dict,
                "decision": "APPROVE",
                "reason": "Agent Arena first-writer barrier winner",
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
            proposal_a["status"] = "APPROVED"
            store.update_proposal(proposal_a)
            barrier.wait(timeout=10)
            committed_a = store.commit(proposal_a, actor_dict, "Agent Arena first-writer barrier winner")
            race_state["alpha"] = {"ver": ver_a, "commit": committed_a}
        except BaseException as exc:
            errors.append(exc)
        finally:
            alpha_done.set()

    def _run_beta():
        try:
            ver_b = verify_actions(pid_b, actions_b, initial_state, supplier_id)
            assert ver_b.verdict == "PASS"
            proposal_b["verification"] = ver_b.model_dump(mode="json")
            proposal_b["approval"] = {
                "actor": actor_dict,
                "decision": "APPROVE",
                "reason": "Agent Arena contending writer",
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
            proposal_b["status"] = "APPROVED"
            store.update_proposal(proposal_b)
            barrier.wait(timeout=10)
            alpha_done.wait(timeout=10)

            before_hash = snapshot_hash(store.get_state(tenant_id))
            before_outbox_summary = store.outbox_summary(tenant_id)
            before_outbox_digest = store.outbox_digest(tenant_id)

            stale_b = store.commit(proposal_b, actor_dict, "Agent Arena stale contender")

            after_hash = snapshot_hash(store.get_state(tenant_id))
            after_outbox_summary = store.outbox_summary(tenant_id)
            after_outbox_digest = store.outbox_digest(tenant_id)
            race_state["beta"] = {
                "ver": ver_b,
                "commit": stale_b,
                "before_state_hash": before_hash,
                "after_state_hash": after_hash,
                "before_outbox_count": before_outbox_summary["total"],
                "after_outbox_count": after_outbox_summary["total"],
                "before_outbox_digest": before_outbox_digest,
                "after_outbox_digest": after_outbox_digest,
            }
        except BaseException as exc:
            errors.append(exc)

    t_a = threading.Thread(target=_run_alpha, name="arena-agent-alpha", daemon=True)
    t_b = threading.Thread(target=_run_beta, name="arena-agent-beta", daemon=True)
    t_a.start()
    t_b.start()
    t_a.join(timeout=15)
    t_b.join(timeout=15)
    if errors:
        raise errors[0]

    ver_a = race_state["alpha"]["ver"]
    committed_a = race_state["alpha"]["commit"]
    ver_b = race_state["beta"]["ver"]
    stale_b = race_state["beta"]["commit"]
    stale_b_with_status = {**stale_b, "http_status": 409}

    # Proposal B re-plans as a brand-new proposal against the post-commit version (never silently amended).
    fresh_state = store.get_state(tenant_id)
    fresh_version = fresh_state["state_version"]
    committed_state_hash = snapshot_hash(fresh_state)
    replan_result = create_recovery(fresh_state, baseline_state=baseline_state)
    if replan_result["status"] != "FEASIBLE":
        raise ValueError(replan_result["reason"])

    replan_sup = (
        replan_result["selected_supplier"]["supplier_id"] if replan_result.get("selected_supplier") else None
    )
    new_pid_b = str(uuid4())
    replanned_b = {
        "proposal_id": new_pid_b,
        "proposer_id": "agent-beta",
        "agent_type": "SIMULATED_AGENT",
        "tenant_id": tenant_id,
        "rooftop_id": rooftop_id,
        "action_type": "REASSIGN_SCHEDULE",
        "supplier_id": replan_sup,
        "source_event_ids": source_ids,
        "parent_stale_proposal_id": pid_b,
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
    ver_b_replanned = verify_actions(
        new_pid_b,
        replan_result["actions"],
        fresh_state,
        replan_sup,
    )
    replanned_b["verification"] = ver_b_replanned.model_dump(mode="json")
    replanned_b["status"] = "VERIFIED" if ver_b_replanned.verdict == "PASS" else "REJECTED"
    store.save_proposal(replanned_b)
    replan_audit = store.add_audit(
        tenant_id,
        new_pid_b,
        "PROPOSAL_REPLANNED",
        actor_dict,
        {
            "proposer": "agent-beta",
            "stale_proposal_id": pid_b,
            "stale_read_set_version": initial_version,
            "new_read_set_version": fresh_version,
            "never_silently_amended": True,
        },
    )

    stored_stale_b = store.get_proposal(pid_b)
    beta_proof = race_state["beta"]
    loser_info = {
        "proposal_id": pid_b,
        "proposer_id": "agent-beta",
        "expected_version": initial_version,
        "current_version": stale_b.get("actual_version", fresh_version),
        "http_status": 409,
        "code": stale_b.get("code", "STALE_READ_SET"),
        "occ_code": stale_b.get("occ_code", "OCC_VERSION_MISMATCH"),
        "before_state_hash": beta_proof["before_state_hash"],
        "after_state_hash": beta_proof["after_state_hash"],
        "before_outbox_count": beta_proof["before_outbox_count"],
        "after_outbox_count": beta_proof["after_outbox_count"],
        "before_outbox_digest": beta_proof["before_outbox_digest"],
        "after_outbox_digest": beta_proof["after_outbox_digest"],
        "rejection_audit_event_id": stale_b.get("rejection_audit_event_id"),
        "zero_side_effects_verified": (
            beta_proof["before_state_hash"] == beta_proof["after_state_hash"]
            and beta_proof["before_outbox_count"] == beta_proof["after_outbox_count"]
            and beta_proof["before_outbox_digest"] == beta_proof["after_outbox_digest"]
            and not stale_b.get("committed")
        ),
    }

    winner_info = {
        "proposal_id": pid_a,
        "proposer_id": "agent-alpha",
        "read_set_version": initial_version,
        "new_state_version": fresh_version,
        "new_state_hash": committed_state_hash,
        "outbox_count": committed_a.get("outbox_count", 0),
        "outbox_digest": beta_proof["before_outbox_digest"],
        "commit_audit_id": committed_a.get("commit_audit_id"),
        "commit": committed_a,
    }

    replay_steps = [
        {
            "step": 1,
            "phase": "CONCURRENT_READ",
            "summary": f"Both Agent Alpha and Agent Beta read snapshot v{initial_version} ({scenario_id}) and pass Barrier(2).",
            "state_version": initial_version,
            "state_hash": initial_state_hash,
        },
        {
            "step": 2,
            "phase": "INDEPENDENT_VERIFICATION",
            "summary": f"Both proposals pass independent C1-C7 checks against v{initial_version} while contending on {crit_act_a['bay_id']} & {crit_act_a['technician_id']} ({overlap_min} min overlap).",
            "agent_a_verdict": ver_a.verdict,
            "agent_b_verdict": ver_b.verdict,
        },
        {
            "step": 3,
            "phase": "WINNER_COMMIT_ATOMIC",
            "summary": f"Agent Alpha acquires SQLite BEGIN IMMEDIATE lock first, advancing state v{initial_version} -> v{fresh_version} with {committed_a.get('outbox_count', 0)} local outbox intents.",
            "proposal_id": pid_a,
            "state_version": fresh_version,
            "state_hash": committed_state_hash,
            "outbox_count": committed_a.get("outbox_count", 0),
        },
        {
            "step": 4,
            "phase": "LOSER_STALE_ABORT_ZERO_SIDE_EFFECTS",
            "summary": f"Agent Beta attempts commit with expected v{initial_version}; rejected HTTP 409 OCC_VERSION_MISMATCH (current v{fresh_version}) with identical state hash & outbox digest.",
            "proposal_id": pid_b,
            "http_status": 409,
            "rejection_audit_event_id": stale_b.get("rejection_audit_event_id"),
            "zero_side_effects_verified": loser_info["zero_side_effects_verified"],
        },
        {
            "step": 5,
            "phase": "LOSER_FRESH_REPLAN_PROPOSED",
            "summary": f"Agent Beta re-plans against v{fresh_version} as brand-new proposal {new_pid_b[:8]} (never silently amended, auto_committed=false).",
            "new_proposal_id": new_pid_b,
            "read_set_version": fresh_version,
            "replan_audit_id": replan_audit["audit_id"],
        },
    ]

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
        "replay_steps": replay_steps,
        "agent_a": {
            "proposal_id": pid_a,
            "read_set_version": initial_version,
            "ro104_window": [int(crit_act_a["start_min"]), int(crit_act_a["end_min"])],
            "verification": ver_a.verdict,
            "commit": committed_a,
        },
        "agent_b": {
            "proposal_id": pid_b,
            "read_set_version": initial_version,
            "ro104_window": [int(crit_act_b["start_min"]), int(crit_act_b["end_min"])],
            "verification_against_original_snapshot": ver_b.verdict,
            "commit": stale_b_with_status,
            "original_proposal_status": stored_stale_b["status"] if stored_stale_b else "STALE",
        },
        "agent_b_replanned": {
            "proposal_id": new_pid_b,
            "parent_stale_proposal_id": pid_b,
            "read_set_version": fresh_version,
            "verification": ver_b_replanned.verdict,
            "status": replanned_b["status"],
            "auto_committed": False,
            "never_silently_amended": True,
        },
        "expected": "Agent A commits once; Agent B receives HTTP 409 STALE_READ_SET (OCC_VERSION_MISMATCH) with zero outbox events and re-plans as a brand-new proposal on the new version",
    }
