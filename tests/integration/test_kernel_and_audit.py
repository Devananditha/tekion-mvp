"""Golden path, idempotent replay, self-approval denial, and hash-chain audit tamper detection."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from tests.conftest import make_agent_principal, make_canonical_snapshot, make_manager_principal

from pravex.agents.reference_agents import AdversarialDemoAgent, DeterministicPlannerAgent
from pravex.domain.proposals import ApprovalInput, CommitStatus
from pravex.kernel.audit import verify_audit_chain
from pravex.kernel.commit import PromiseKernel
from pravex.state.db import Database
from pravex.state.read import ReadRepository


def test_golden_path_idempotency_self_approve_and_audit_tamper(tmp_path: Path) -> None:
    db = Database(f"sqlite:///{tmp_path / 'kernel_test.db'}")
    read_repo = ReadRepository(db)
    kernel = PromiseKernel(db, read_repo)
    snap = make_canonical_snapshot()
    kernel.seed_rooftop(snap)

    agent = make_agent_principal("agent-planner-det")
    mgr = make_manager_principal("mgr-1")

    bad_p = AdversarialDemoAgent().propose_hallucinated_part(snap, "idem-bad-1")
    _, bad_rep = kernel.submit_proposal(bad_p, make_agent_principal("agent-unreliable-llm"))
    assert not bad_rep.ok

    prop = DeterministicPlannerAgent().propose_recovery(snap, disrupted_part_id="SOL-221", idempotency_key="idem-rec-1")
    assert prop is not None
    stored, rep = kernel.submit_proposal(prop, agent)
    assert rep.ok

    self_approval = ApprovalInput(
        actor_id=agent.sub, actor_role="service_manager", reason="self approve", proposal_hash=stored.proposal_hash(), approved_at=datetime.now(UTC)
    )
    denied = kernel.commit(stored.proposal_id, self_approval, make_manager_principal(agent.sub))
    assert denied.status == CommitStatus.POLICY_DENIED and denied.http_status == 403

    approval = ApprovalInput(
        actor_id=mgr.sub, actor_role=mgr.role.value, reason="Protect 4 PM promise", proposal_hash=stored.proposal_hash(), approved_at=datetime.now(UTC)
    )
    res = kernel.commit(stored.proposal_id, approval, mgr)
    assert res.status == CommitStatus.COMMITTED and res.http_status == 200
    assert res.new_state_version == 43
    assert len(res.outbox_ids) == len(stored.actions)

    replay = kernel.commit(stored.proposal_id, approval, mgr)
    assert replay.status == CommitStatus.ALREADY_COMMITTED and replay.http_status == 200
    assert len(read_repo.list_outbox_rows("tenant-demo", "roof-demo")) == len(stored.actions)

    rows = read_repo.list_audit_rows("tenant-demo", "roof-demo")
    ok, broken = verify_audit_chain(rows)
    assert ok and broken is None

    with db.begin_scoped("tenant-demo", "roof-demo", write=True) as tx:
        tx.execute("UPDATE audit_log SET payload = %s WHERE seq = %s", ('{"tampered":true}', rows[-1]["seq"]))
    ok_after, broken_seq = verify_audit_chain(read_repo.list_audit_rows("tenant-demo", "roof-demo"))
    assert not ok_after and broken_seq == rows[-1]["seq"]
