"""Concurrent N-agent Agent Arena (OCC) and fault-injection Outbox exact-once tests."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

from tests.conftest import make_agent_principal, make_canonical_snapshot, make_manager_principal

from pravex.adapters.simulated_dms import FaultProfile, SimulatedDms
from pravex.agents.sdk import ProposalBuilder
from pravex.domain.proposals import Action, ActionType, ApprovalInput, CommitStatus
from pravex.kernel.audit import verify_audit_chain
from pravex.kernel.commit import PromiseKernel
from pravex.outbox.worker import OutboxWorker
from pravex.state.db import Database
from pravex.state.read import ReadRepository


def test_agent_arena_concurrent_conflict(tmp_path: Path, n_agents: int = 8) -> None:
    db = Database(f"sqlite:///{tmp_path / 'arena.db'}")
    read_repo = ReadRepository(db)
    kernel = PromiseKernel(db, read_repo)
    snap = make_canonical_snapshot(state_version=42)
    kernel.seed_rooftop(snap)
    mgr = make_manager_principal("mgr-arena")

    proposals = []
    for i in range(n_agents):
        ag = make_agent_principal(f"agent-{i}")
        p = ProposalBuilder(snap, proposer_id=ag.sub).build(
            idempotency_key=f"arena-hold-{i}",
            read_keys=["part:FLT-009", "ro:RO-101"],
            actions=[Action(action_type=ActionType.HOLD_PART, ro_id="RO-101", part_id="FLT-009", qty=1)],
        )
        stored, rep = kernel.submit_proposal(p, ag)
        assert rep.ok
        proposals.append(stored)

    def try_commit(prop):
        appr = ApprovalInput(
            actor_id=mgr.sub, actor_role=mgr.role.value, reason="Arena race", proposal_hash=prop.proposal_hash(), approved_at=datetime.now(UTC)
        )
        return kernel.commit(prop.proposal_id, appr, mgr)

    with ThreadPoolExecutor(max_workers=n_agents) as pool:
        results = list(pool.map(try_commit, proposals))

    winners = [r for r in results if r.status == CommitStatus.COMMITTED]
    stale = [r for r in results if r.status == CommitStatus.STALE_READ_SET]
    assert len(winners) == 1 and len(stale) == n_agents - 1
    assert len(read_repo.list_outbox_rows("tenant-demo", "roof-demo")) == 1
    assert read_repo.get_snapshot("tenant-demo", "roof-demo").state_version == 43
    ok, _ = verify_audit_chain(read_repo.list_audit_rows("tenant-demo", "roof-demo"))
    assert ok


def test_outbox_fault_injection_exact_once(tmp_path: Path) -> None:
    db = Database(f"sqlite:///{tmp_path / 'outbox.db'}")
    read_repo = ReadRepository(db)
    kernel = PromiseKernel(db, read_repo)
    snap = make_canonical_snapshot()
    kernel.seed_rooftop(snap)

    ag = make_agent_principal("agent-ob")
    mgr = make_manager_principal("mgr-ob")
    p = ProposalBuilder(snap, proposer_id=ag.sub).build(
        idempotency_key="ob-1",
        read_keys=["part:FLT-009"],
        actions=[Action(action_type=ActionType.HOLD_PART, ro_id="RO-101", part_id="FLT-009", qty=1)],
    )
    stored, _ = kernel.submit_proposal(p, ag)
    appr = ApprovalInput(actor_id=mgr.sub, actor_role=mgr.role.value, reason="Outbox test", proposal_hash=stored.proposal_hash(), approved_at=datetime.now(UTC))
    res = kernel.commit(stored.proposal_id, appr, mgr)
    assert res.status == CommitStatus.COMMITTED

    dms = SimulatedDms(FaultProfile(timeout_after_apply_next=1))
    worker = OutboxWorker(db, dms)
    r1 = worker.run_once("tenant-demo", "roof-demo")
    assert r1["uncertain"] == 1 and dms.apply_count == 1

    rec = worker.reconcile_uncertain("tenant-demo", "roof-demo")
    assert rec["confirmed"] == 1 and dms.apply_count == 1
    assert read_repo.list_outbox_rows("tenant-demo", "roof-demo")[0]["status"] == "CONFIRMED"
