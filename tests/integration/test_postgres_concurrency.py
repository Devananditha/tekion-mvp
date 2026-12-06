"""PostgreSQL-backed RLS isolation and advisory-lock concurrency test (auto-skips when Postgres is absent)."""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

from tests.conftest import make_agent_principal, make_canonical_snapshot, make_manager_principal

from pravex.agents.sdk import ProposalBuilder
from pravex.domain.proposals import Action, ActionType, ApprovalInput, CommitStatus
from pravex.kernel.commit import PromiseKernel
from pravex.state.db import Database
from pravex.state.read import ReadRepository


def test_postgres_advisory_lock_and_rls_isolation() -> None:
    db_url = os.getenv("PRAVEX_DATABASE_URL", "")
    if not db_url.startswith("postgres"):
        try:
            import pytest

            pytest.skip("PRAVEX_DATABASE_URL is not PostgreSQL; skipping live Postgres concurrency test.")
        except ImportError:
            return

    db = Database(db_url)
    read_repo = ReadRepository(db)
    kernel = PromiseKernel(db, read_repo)
    snap = make_canonical_snapshot(state_version=42)
    kernel.seed_rooftop(snap)
    mgr = make_manager_principal("mgr-pg")

    import uuid

    run = uuid.uuid4().hex[:8]
    props = []
    for i in range(6):
        ag = make_agent_principal(f"pg-agent-{i}")
        p = ProposalBuilder(snap, ag.sub).build(
            idempotency_key=f"pg-race-{run}-{i}",
            read_keys=["part:FLT-009"],
            actions=[Action(action_type=ActionType.HOLD_PART, ro_id="RO-101", part_id="FLT-009", qty=1)],
        )
        stored, rep = kernel.submit_proposal(p, ag)
        assert rep.ok
        props.append(stored)

    def _commit(prop):
        appr = ApprovalInput(actor_id=mgr.sub, actor_role=mgr.role.value, reason="PG race", proposal_hash=prop.proposal_hash(), approved_at=datetime.now(UTC))
        return kernel.commit(prop.proposal_id, appr, mgr)

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(_commit, props))

    assert sum(1 for r in results if r.status == CommitStatus.COMMITTED) == 1
    assert sum(1 for r in results if r.status == CommitStatus.STALE_READ_SET) == 5
    assert read_repo.list_audit_rows("tenant-other", "roof-demo") == []

    # Cross-store P&L RLS check: 2 rooftops under tenant-demo visible to tenant-demo, invisible to tenant-other
    from pravex.domain.models import Principal, Role
    from pravex.impact.pnl import compute_event_pnl
    from pravex.planning.heuristic import plan_heuristic

    snap_r2 = make_canonical_snapshot(state_version=1).model_copy(update={"tenant_id": "tenant-demo", "rooftop_id": "roof-demo-2"})
    snap_other = make_canonical_snapshot(state_version=1).model_copy(update={"tenant_id": "tenant-other", "rooftop_id": "roof-other"})
    kernel.seed_rooftop(snap_r2)
    kernel.seed_rooftop(snap_other)

    ok_w, w_ops = plan_heuristic(snap, strategy="slack")
    ok_r, r_ops = plan_heuristic(snap, strategy="slack", part_eta_override={"SOL-221": 810})
    assert ok_w and ok_r

    for sc in (snap, snap_r2, snap_other):
        act = Principal(sub="mgr-rls", role=Role.SERVICE_MANAGER, tenant_id=sc.tenant_id, rooftop_id=sc.rooftop_id)
        stmt = compute_event_pnl(sc, list(sc.operations), w_ops, r_ops, currency="USD", expedite_freight_usd=37.0)
        kernel.record_pnl_statement(act, stmt.currency, stmt.__dict__)

    demo_rows = read_repo.list_pnl_statements("tenant-demo")
    assert len(demo_rows) >= 2
    assert {r["rooftop_id"] for r in demo_rows} >= {"roof-demo", "roof-demo-2"}
    assert all(r["tenant_id"] == "tenant-demo" for r in demo_rows)

    other_rows = read_repo.list_pnl_statements("tenant-other")
    assert all(r["tenant_id"] == "tenant-other" for r in other_rows)
