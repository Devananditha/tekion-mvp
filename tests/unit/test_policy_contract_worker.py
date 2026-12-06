"""Kernel contract, policy edges, shadow outbox worker loop, auth and configuration guards."""

from __future__ import annotations

import tempfile
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import jwt
import pytest
from tests.conftest import make_agent_principal, make_canonical_snapshot, make_manager_principal

from pravex.adapters.simulated_dms import ShadowDmsAdapter
from pravex.agents.sdk import ProposalBuilder
from pravex.api.auth import verify_jwt_token
from pravex.config import Settings, UnsafeConfigurationError
from pravex.domain.errors import PolicyDeniedError, ProposalContractError, ScopeMismatchError
from pravex.domain.models import AutonomyLevel, Principal, Role
from pravex.domain.proposals import Action, ActionType, ApprovalInput
from pravex.kernel.commit import PromiseKernel
from pravex.outbox.worker import list_rooftops_with_pending_outbox, run_forever
from pravex.policy.rules import PolicyEngine
from pravex.state.db import Database
from pravex.state.read import ReadRepository


def _kernel(policy: PolicyEngine | None = None) -> tuple[PromiseKernel, Database]:
    db = Database(f"sqlite:///{Path(tempfile.mkdtemp()) / 'k.db'}")
    k = PromiseKernel(db, ReadRepository(db), policy=policy)
    k.seed_rooftop(make_canonical_snapshot())
    return k, db


def _hold(snap, proposer: str, key: str, read: list[str] | None = None, ttl: int = 900):
    return ProposalBuilder(snap, proposer).build(
        idempotency_key=key,
        read_keys=read if read is not None else ["part:FLT-009"],
        actions=[Action(action_type=ActionType.HOLD_PART, ro_id="RO-101", part_id="FLT-009", qty=1)],
        expires_in_s=ttl,
    )


def _approve(p, actor: Principal, actor_id: str | None = None) -> ApprovalInput:
    return ApprovalInput(
        actor_id=actor_id or actor.sub,
        actor_role=actor.role.value,
        reason="test approval",
        proposal_hash=p.proposal_hash(),
        approved_at=datetime.now(UTC),
    )


def test_contract_rejects_uncovered_writes_missing_fields_and_long_ttl() -> None:
    k, _ = _kernel()
    snap = make_canonical_snapshot()
    ag = make_agent_principal("agent-c")
    with pytest.raises(ProposalContractError):
        k.submit_proposal(_hold(snap, ag.sub, "c1", read=["calendar:main"]), ag)
    with pytest.raises(ProposalContractError):
        k.submit_proposal(_hold(snap, ag.sub, "c2", ttl=10_000), ag)
    bad = ProposalBuilder(snap, ag.sub).build(
        idempotency_key="c3", read_keys=["op:OP-101"], actions=[Action(action_type=ActionType.RESCHEDULE_OPERATION, op_id="OP-101")]
    )
    with pytest.raises(ProposalContractError):
        k.submit_proposal(bad, ag)
    with pytest.raises(ScopeMismatchError):
        k.submit_proposal(_hold(snap, "someone-else", "c4"), ag)


def test_approval_identity_must_match_principal_and_policy_edges() -> None:
    k, _ = _kernel()
    snap = make_canonical_snapshot()
    ag, mgr = make_agent_principal("agent-p"), make_manager_principal("mgr-p")
    stored, _ = k.submit_proposal(_hold(snap, ag.sub, "p1"), ag)
    forged = k.commit(stored.proposal_id, _approve(stored, mgr, actor_id="ceo"), mgr)
    assert forged.status.value == "POLICY_DENIED"
    assert k.commit(stored.proposal_id, None, mgr).status.value == "POLICY_DENIED"  # A2 needs a human
    ok = k.commit(stored.proposal_id, _approve(stored, mgr), mgr)
    assert ok.status.value == "COMMITTED"

    pol = PolicyEngine(autonomy_level=AutonomyLevel.A1)
    with pytest.raises(PolicyDeniedError):
        pol.authorise(stored, _approve(stored, mgr), mgr)
    a3 = PolicyEngine(autonomy_level=AutonomyLevel.A3, a3_enabled=True)
    a3.authorise(stored, None, mgr)  # bounded autonomy within caps
    poor = Principal(sub="mgr-poor", role=Role.SERVICE_MANAGER, tenant_id=mgr.tenant_id, rooftop_id=mgr.rooftop_id, spend_limit_usd=0.0)
    costly = ProposalBuilder(snap, ag.sub).build(
        idempotency_key="p2",
        read_keys=["part:FLT-009"],
        actions=[Action(action_type=ActionType.HOLD_PART, part_id="FLT-009", qty=1, incremental_cost_usd=50.0)],
    )
    with pytest.raises(PolicyDeniedError):
        PolicyEngine().authorise(costly, _approve(costly, poor), poor)
    with pytest.raises(PolicyDeniedError):
        PolicyEngine().authorise(costly, _approve(stored, mgr), mgr)  # hash bound to another proposal


def test_shadow_worker_drains_and_is_idempotent() -> None:
    k, db = _kernel()
    snap = make_canonical_snapshot()
    ag, mgr = make_agent_principal("agent-w"), make_manager_principal("mgr-w")
    stored, _ = k.submit_proposal(_hold(snap, ag.sub, "w1"), ag)
    assert k.commit(stored.proposal_id, _approve(stored, mgr), mgr).status.value == "COMMITTED"
    assert list_rooftops_with_pending_outbox(db) == [(snap.tenant_id, snap.rooftop_id)]
    sink = ShadowDmsAdapter()
    assert run_forever(db, sink, poll_s=0.0, max_cycles=2) == 2
    assert list_rooftops_with_pending_outbox(db) == []
    rows = k.read_repo.list_outbox_rows(snap.tenant_id, snap.rooftop_id)
    assert rows and all(r["status"] == "CONFIRMED" for r in rows)
    r1 = sink.deliver("HOLD_PART", {}, idempotency_key="x")
    assert sink.deliver("HOLD_PART", {}, idempotency_key="x") == r1 and sink.lookup("x") == r1


SECRET = "unit-test-secret-0123456789abcdefghijkl"


def _tok(**over: object) -> str:
    now = int(time.time())
    claims = {"sub": "u1", "role": "service_manager", "tenant_id": "t", "rooftop_id": "r", "iss": "iss", "aud": "aud", "exp": now + 60}
    claims.update(over)
    return jwt.encode(claims, SECRET, algorithm="HS256")


def test_auth_paths() -> None:
    p = verify_jwt_token(_tok(), secret=SECRET, issuer="iss", audience="aud")
    assert p.role == Role.SERVICE_MANAGER
    with pytest.raises(PolicyDeniedError):
        verify_jwt_token(_tok(), secret=SECRET, issuer="iss", audience="aud", algorithm="RS256")
    with pytest.raises(PolicyDeniedError):
        verify_jwt_token(_tok(exp=int(time.time()) - 10), secret=SECRET, issuer="iss", audience="aud")
    with pytest.raises(ScopeMismatchError):
        verify_jwt_token(_tok(), secret=SECRET, issuer="iss", audience="aud", header_tenant_id="other")
    with pytest.raises(PolicyDeniedError):
        verify_jwt_token(_tok(), secret=SECRET, issuer="iss", audience="aud", header_role="admin")
    with pytest.raises(PolicyDeniedError):
        verify_jwt_token(_tok(role="wizard"), secret=SECRET, issuer="iss", audience="aud")


def test_config_guard() -> None:
    Settings(env="dev").assert_safe_for_environment()
    with pytest.raises(UnsafeConfigurationError):
        Settings(env="production").assert_safe_for_environment()
    with pytest.raises(UnsafeConfigurationError):
        Settings(env="production", jwt_algorithm="RS256", hmac_key="k", enable_demo_routes=False).assert_safe_for_environment()
    Settings(env="production", jwt_secret="s" * 40, hmac_key="k" * 40, enable_demo_routes=False).assert_safe_for_environment()


def test_expired_proposal_cannot_commit() -> None:
    k, _ = _kernel()
    snap = make_canonical_snapshot()
    ag, mgr = make_agent_principal("agent-e"), make_manager_principal("mgr-e")
    stored, _ = k.submit_proposal(_hold(snap, ag.sub, "e1"), ag)
    res = k.commit(stored.proposal_id, _approve(stored, mgr), mgr, now=datetime.now(UTC) + timedelta(hours=2))
    assert res.status.value == "EXPIRED"
