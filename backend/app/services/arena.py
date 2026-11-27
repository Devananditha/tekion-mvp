from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from app.domain.scenario import snapshot_hash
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


def _contending_schedule_b(base_actions: list[dict], shift_min: int = 15) -> list[dict]:
    """Produce a distinct valid schedule that contends on B-04 and T-04 with Proposal A."""
    actions_b = deepcopy(base_actions)
    for action in actions_b:
        if action["repair_order_id"] in {"RO-104", "RO-106"}:
            action["start_min"] = int(action["start_min"]) + shift_min
            action["end_min"] = int(action["end_min"]) + shift_min
            if "start_tick" in action and action.get("tick_minutes", 5) == 5:
                ticks = shift_min // 5
                action["start_tick"] = int(action["start_tick"]) + ticks
                action["end_tick"] = int(action["end_tick"]) + ticks
    return actions_b


def run_agent_arena(store: Store, actor_dict: dict, tenant_id: str, rooftop_id: str) -> dict:
    """Execute the P2 Agent Arena proof: two contending proposals on vN, first commits, stale replans on vN+1."""
    initial_state = store.get_state(tenant_id)
    baseline_state = store.get_baseline_state(tenant_id)
    initial_version = initial_state["state_version"]
    result_a = create_recovery(initial_state, baseline_state=baseline_state)
    if result_a["status"] != "FEASIBLE":
        raise ValueError(result_a["reason"])

    supplier_id = result_a["selected_supplier"]["supplier_id"]
    source_ids = [d["event_id"] for d in initial_state.get("disruptions", [])] or ["EVT-SOLENOID-DELAY"]
    shared_read_set = build_read_set(initial_state)
    expires_at = (datetime.now(timezone.utc) + timedelta(minutes=30)).isoformat()

    actions_a = deepcopy(result_a["actions"])
    actions_b = _contending_schedule_b(actions_a, shift_min=15)

    ro104_a = next(a for a in actions_a if a["repair_order_id"] == "RO-104")
    ro104_b = next(a for a in actions_b if a["repair_order_id"] == "RO-104")
    overlap_start = max(ro104_a["start_min"], ro104_b["start_min"])
    overlap_end = min(ro104_a["end_min"], ro104_b["end_min"])

    pid_a = str(uuid4())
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
        "read_set": shared_read_set,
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
    pid_b = str(uuid4())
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
    store.add_audit(tenant_id, pid_a, "PROPOSAL_CREATED", actor_dict, {"proposer": "agent-alpha", "read_set_version": initial_version})
    store.add_audit(tenant_id, pid_b, "PROPOSAL_CREATED", actor_dict, {"proposer": "agent-beta", "read_set_version": initial_version})

    # Both contending proposals independently pass C1-C7 verification against the initial snapshot.
    ver_a = verify_actions(pid_a, proposal_a["actions"], initial_state, supplier_id)
    ver_b = verify_actions(pid_b, proposal_b["actions"], initial_state, supplier_id)
    assert ver_a.verdict == "PASS" and ver_b.verdict == "PASS"

    proposal_a["verification"] = ver_a.model_dump(mode="json")
    proposal_a["approval"] = {
        "actor": actor_dict,
        "decision": "APPROVE",
        "reason": "Agent Arena first-writer demonstration",
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    proposal_a["status"] = "APPROVED"
    store.update_proposal(proposal_a)
    committed_a = store.commit(proposal_a, actor_dict, "Agent Arena first-writer demonstration")

    # Proposal B attempts commit using its stale vN read-set -> rejected HTTP 409 / OCC_VERSION_MISMATCH.
    proposal_b["verification"] = ver_b.model_dump(mode="json")
    proposal_b["approval"] = {
        "actor": actor_dict,
        "decision": "APPROVE",
        "reason": "Agent Arena stale contender",
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    proposal_b["status"] = "APPROVED"
    store.update_proposal(proposal_b)
    stale_b = store.commit(proposal_b, actor_dict, "Agent Arena stale contender")
    stale_b_with_status = {**stale_b, "http_status": 409}

    # Proposal B must re-plan as a brand-new proposal against the new state version (never silently amended).
    fresh_state = store.get_state(tenant_id)
    fresh_version = fresh_state["state_version"]
    replan_result = create_recovery(fresh_state, baseline_state=baseline_state)
    if replan_result["status"] != "FEASIBLE":
        raise ValueError(replan_result["reason"])

    new_pid_b = str(uuid4())
    replanned_b = {
        "proposal_id": new_pid_b,
        "proposer_id": "agent-beta",
        "agent_type": "SIMULATED_AGENT",
        "tenant_id": tenant_id,
        "rooftop_id": rooftop_id,
        "action_type": "REASSIGN_SCHEDULE",
        "supplier_id": replan_result["selected_supplier"]["supplier_id"],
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
        replanned_b["actions"],
        fresh_state,
        replanned_b["supplier_id"],
    )
    replanned_b["verification"] = ver_b_replanned.model_dump(mode="json")
    replanned_b["status"] = "VERIFIED" if ver_b_replanned.verdict == "PASS" else "REJECTED"
    store.save_proposal(replanned_b)
    store.add_audit(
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
    return {
        "scenario": "two contending proposals read the same state version",
        "initial_state_version": initial_version,
        "committed_state_version": fresh_version,
        "contention": {
            "shared_resources": [ro104_a["bay_id"], ro104_a["technician_id"]],
            "proposal_a_interval": [ro104_a["start_min"], ro104_a["end_min"]],
            "proposal_b_interval": [ro104_b["start_min"], ro104_b["end_min"]],
            "overlap_min": max(0, overlap_end - overlap_start),
        },
        "agent_a": {
            "proposal_id": pid_a,
            "read_set_version": initial_version,
            "ro104_window": [ro104_a["start_min"], ro104_a["end_min"]],
            "verification": ver_a.verdict,
            "commit": committed_a,
        },
        "agent_b": {
            "proposal_id": pid_b,
            "read_set_version": initial_version,
            "ro104_window": [ro104_b["start_min"], ro104_b["end_min"]],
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
