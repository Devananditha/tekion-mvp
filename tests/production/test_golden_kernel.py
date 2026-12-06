"""Golden kernel tests: the invariants the Promise Kernel must never break, whatever happens around it.

K1  atomicity: a failure half-way through a commit leaves no trace (no state change, audit row, outbox row)
K2  freshness: a commit on drifted state is refused with zero writes
K3  binding: an approval for a different plan hash, or by the wrong person or role, commits nothing
K4  scope: nothing crosses tenants or rooftops
K5  exactly-once: N concurrent approvals of one plan commit it once
K6  history: after any random mix of operations the state version, audit chain, proposals and outbox agree
K7  replay: the audit log's COMMIT row names the exact plan that was committed
"""

from __future__ import annotations

import random
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from tests.conftest import make_agent_principal, make_canonical_snapshot, make_manager_principal

from pravex.agents.sdk import ProposalBuilder
from pravex.domain.errors import EntityNotFoundError, ScopeMismatchError
from pravex.domain.models import Principal, Role
from pravex.domain.proposals import Action, ActionType, ApprovalInput, CommitStatus
from pravex.kernel.audit import verify_audit_chain
from pravex.kernel.commit import PromiseKernel
from pravex.state.db import Database
from pravex.state.read import ReadRepository
from pravex.state.write import KernelWriteRepository

T, R = "tenant-demo", "roof-demo"


@pytest.fixture()
def k(tmp_path: Path):  # type: ignore[no-untyped-def]
    db = Database(f"sqlite:///{tmp_path / 'golden.db'}")
    repo = ReadRepository(db)
    kernel = PromiseKernel(db, repo)
    kernel.seed_rooftop(make_canonical_snapshot())
    return kernel, repo, db


def _hold(snap, key: str, ro: str = "RO-101", qty: int = 1, agent: str = "agent-g"):  # type: ignore[no-untyped-def]
    return ProposalBuilder(snap, agent).build(
        idempotency_key=key, read_keys=["part:FLT-009"], actions=[Action(action_type=ActionType.HOLD_PART, ro_id=ro, part_id="FLT-009", qty=qty)]
    )


def _approve(p, mgr: Principal, reason: str = "golden test") -> ApprovalInput:  # type: ignore[no-untyped-def]
    return ApprovalInput(actor_id=mgr.sub, actor_role=mgr.role.value, reason=reason, proposal_hash=p.proposal_hash(), approved_at=datetime.now(UTC))


def _counts(repo: ReadRepository) -> tuple[int, int, int, int]:
    snap = repo.get_snapshot(T, R)
    audit = repo.list_audit_rows(T, R)
    return snap.state_version, len(audit), sum(1 for a in audit if a["kind"] == "COMMIT"), len(repo.list_outbox_rows(T, R))


def test_k1_failure_mid_commit_leaves_no_trace(k, monkeypatch: pytest.MonkeyPatch) -> None:  # type: ignore[no-untyped-def]
    kernel, repo, _ = k
    snap = repo.get_snapshot(T, R)
    stored, rep = kernel.submit_proposal(_hold(snap, "k1"), make_agent_principal("agent-g"))
    assert rep.ok
    mgr = make_manager_principal("mgr-k1")
    before = _counts(repo)
    for target in ("enqueue_outbox", "update_proposal_outcome"):
        original = getattr(KernelWriteRepository, target)

        def boom(*a, **kw):  # type: ignore[no-untyped-def]
            raise RuntimeError("disk full")

        monkeypatch.setattr(KernelWriteRepository, target, boom)
        with pytest.raises(RuntimeError):
            kernel.commit(stored.proposal_id, _approve(stored, mgr), mgr)
        monkeypatch.setattr(KernelWriteRepository, target, original)
        version, _, commits, outbox = _counts(repo)
        assert (version, commits, outbox) == (before[0], before[2], before[3]), f"partial write after failure in {target}"
        assert repo.get_proposal_row(T, R, str(stored.proposal_id))["status"] != "COMMITTED"
        assert verify_audit_chain(repo.list_audit_rows(T, R))[0]
    res = kernel.commit(stored.proposal_id, _approve(stored, mgr), mgr)
    assert res.status == CommitStatus.COMMITTED, "the same plan commits once the fault is gone"


def test_k2_drifted_state_is_refused_with_zero_writes(k) -> None:  # type: ignore[no-untyped-def]
    kernel, repo, _ = k
    snap = repo.get_snapshot(T, R)
    a, _ = kernel.submit_proposal(_hold(snap, "k2a", "RO-101"), make_agent_principal("agent-g"))
    b, _ = kernel.submit_proposal(_hold(snap, "k2b", "RO-102", agent="agent-h"), make_agent_principal("agent-h"))
    mgr = make_manager_principal("mgr-k2")
    assert kernel.commit(a.proposal_id, _approve(a, mgr), mgr).status == CommitStatus.COMMITTED
    before = _counts(repo)
    res = kernel.commit(b.proposal_id, _approve(b, mgr), mgr)
    assert res.status == CommitStatus.STALE_READ_SET and res.http_status == 409 and "part:FLT-009" in res.stale_entities
    after = _counts(repo)
    assert after[0] == before[0] and after[2] == before[2] and after[3] == before[3]


def test_k3_approval_is_bound_to_the_plan_the_person_and_the_role(k) -> None:  # type: ignore[no-untyped-def]
    kernel, repo, _ = k
    snap = repo.get_snapshot(T, R)
    p, _ = kernel.submit_proposal(_hold(snap, "k3"), make_agent_principal("agent-g"))
    mgr = make_manager_principal("mgr-k3")
    before = _counts(repo)
    wrong_hash = ApprovalInput(actor_id=mgr.sub, actor_role=mgr.role.value, reason="x approve", proposal_hash="0" * 64, approved_at=datetime.now(UTC))
    assert kernel.commit(p.proposal_id, wrong_hash, mgr).status == CommitStatus.POLICY_DENIED
    impostor = ApprovalInput(
        actor_id="someone-else", actor_role=mgr.role.value, reason="x approve", proposal_hash=p.proposal_hash(), approved_at=datetime.now(UTC)
    )
    assert kernel.commit(p.proposal_id, impostor, mgr).status == CommitStatus.POLICY_DENIED
    viewer = Principal(sub="viewer-k3", role=Role.VIEWER, tenant_id=T, rooftop_id=R)
    assert kernel.commit(p.proposal_id, _approve(p, viewer), viewer).status == CommitStatus.POLICY_DENIED
    agent = make_agent_principal("agent-g")
    assert kernel.commit(p.proposal_id, _approve(p, agent), agent).status == CommitStatus.POLICY_DENIED
    assert kernel.commit(p.proposal_id, None, mgr).status == CommitStatus.POLICY_DENIED, "no approval, no commit (autonomy A2)"
    after = _counts(repo)
    assert (after[0], after[2], after[3]) == (before[0], before[2], before[3])


def test_k4_nothing_crosses_tenants_or_rooftops(k) -> None:  # type: ignore[no-untyped-def]
    kernel, repo, _ = k
    snap = repo.get_snapshot(T, R)
    p, _ = kernel.submit_proposal(_hold(snap, "k4"), make_agent_principal("agent-g"))
    other = Principal(sub="mgr-other", role=Role.SERVICE_MANAGER, tenant_id=T, rooftop_id="roof-other")
    with pytest.raises((ScopeMismatchError, EntityNotFoundError)):  # from another rooftop the plan is not even visible
        kernel.commit(p.proposal_id, _approve(p, other), other)
    foreign = _hold(snap.model_copy(update={"rooftop_id": "roof-other"}), "k4b")
    with pytest.raises(ScopeMismatchError):
        kernel.submit_proposal(foreign, make_agent_principal("agent-g"))
    assert repo.list_outbox_rows(T, "roof-other") == []


def test_k5_concurrent_approvals_commit_exactly_once(k) -> None:  # type: ignore[no-untyped-def]
    kernel, repo, _ = k
    snap = repo.get_snapshot(T, R)
    p, _ = kernel.submit_proposal(_hold(snap, "k5"), make_agent_principal("agent-g"))
    mgr = make_manager_principal("mgr-k5")
    with ThreadPoolExecutor(max_workers=12) as pool:
        results = list(pool.map(lambda _: kernel.commit(p.proposal_id, _approve(p, mgr), mgr).status, range(12)))
    assert results.count(CommitStatus.COMMITTED) == 1
    assert results.count(CommitStatus.ALREADY_COMMITTED) == 11
    assert _counts(repo)[2] == 1 and _counts(repo)[3] == len(p.actions)


def test_k6_random_histories_keep_every_ledger_in_agreement(k) -> None:  # type: ignore[no-untyped-def]
    kernel, repo, _ = k
    rng = random.Random(2026)
    mgr = make_manager_principal("mgr-k6")
    v0 = repo.get_snapshot(T, R).state_version
    committed = 0
    open_props = []
    for step in range(40):
        snap = repo.get_snapshot(T, R)
        roll = rng.random()
        if roll < 0.45:
            agent = f"agent-{rng.randint(1, 3)}"
            qty = rng.choice([1, 1, 1, 50])  # 50 units cannot exist: the verifier must refuse
            p, rep = kernel.submit_proposal(
                _hold(snap, f"k6-{step}-{uuid4().hex[:6]}", rng.choice(["RO-101", "RO-102"]), qty, agent), make_agent_principal(agent)
            )
            if rep.ok:
                open_props.append(p)
        elif open_props:
            p = open_props.pop(rng.randrange(len(open_props)))
            res = kernel.commit(p.proposal_id, _approve(p, mgr), mgr)
            assert res.status in (CommitStatus.COMMITTED, CommitStatus.STALE_READ_SET, CommitStatus.VERIFIER_REJECTED)
            committed += res.status == CommitStatus.COMMITTED
    version, _, commits, outbox = _counts(repo)
    assert commits == committed and version == v0 + committed
    rows = repo.list_audit_rows(T, R)
    assert verify_audit_chain(rows)[0]
    statuses = repo.proposal_statuses(T, R)
    assert sum(1 for s in statuses.values() if s == "COMMITTED") == committed
    assert outbox == committed, "one HOLD_PART action per committed plan becomes exactly one outbox intent"


def test_k7_audit_names_the_exact_plan_committed(k) -> None:  # type: ignore[no-untyped-def]
    import json

    kernel, repo, _ = k
    snap = repo.get_snapshot(T, R)
    p, _ = kernel.submit_proposal(_hold(snap, "k7"), make_agent_principal("agent-g"))
    mgr = make_manager_principal("mgr-k7")
    kernel.commit(p.proposal_id, _approve(p, mgr), mgr)
    row = repo.get_proposal_row(T, R, str(p.proposal_id))
    commit_rows = [json.loads(a["payload"]) if isinstance(a["payload"], str) else a["payload"] for a in repo.list_audit_rows(T, R) if a["kind"] == "COMMIT"]
    assert len(commit_rows) == 1
    assert commit_rows[0]["proposal_hash"] == row["proposal_hash"] == p.proposal_hash()
    assert commit_rows[0]["approver"] == mgr.sub
