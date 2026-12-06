"""Resilience: what happens when parts of the world fail.

R1  the optimiser library is missing: PRAVEX still returns a feasible, verified plan (rules + local search)
R2  almost no time to think (50 ms): still a feasible plan
R3  the database is unreachable: liveness stays up, readiness says 503, nothing crashes
R4  the DMS drops write-backs several times: delivered exactly once in the end, with backoff
R5  the DMS rejects a write-back permanently: it is parked as failed after the retry limit, never retried forever
R6  Promise Confidence on an empty or fully carried day does not fail
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from tests.conftest import make_agent_principal, make_canonical_snapshot, make_manager_principal
from tests.production.oracle import check_plan

from pravex.adapters.simulated_dms import FaultProfile, SimulatedDms
from pravex.agents.reference_agents import build_recovery_proposal
from pravex.agents.sdk import ProposalBuilder
from pravex.domain.models import OperationState
from pravex.domain.proposals import Action, ActionType, ApprovalInput, CommitStatus
from pravex.kernel.commit import PromiseKernel
from pravex.outbox.worker import OutboxWorker
from pravex.planning.economics import EconomicWeights
from pravex.planning.hybrid import plan_hybrid
from pravex.services.confidence import promise_confidence
from pravex.sim.generator import generate_scenario
from pravex.state.db import Database
from pravex.state.read import ReadRepository
from pravex.verify.constraints import IndependentVerifier

W = EconomicWeights()


def _feasible(snap, res) -> None:  # type: ignore[no-untyped-def]
    ov = {p: o.eta_p90_min for p, o in res.best.sourcing.items() if o.offer_id}
    assert check_plan(snap, res.best.ops, ov).ok
    prop = build_recovery_proposal(snap, res.best.ops, res.best.sourcing, proposer_id="r", idempotency_key="r")
    assert prop is None or IndependentVerifier().verify(prop, snap).ok


def test_r1_optimiser_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "ortools.sat.python", None)  # import now raises ImportError
    snap = generate_scenario(3600, "metro").snapshot
    res = plan_hybrid(snap, weights=W, budget_s=1.0)
    assert "ORTOOLS_UNAVAILABLE" in res.cpsat_status
    assert int(res.cpsat_status.rsplit("_", 1)[-1]) <= 2 if "LNS_" in res.cpsat_status else True, "no busy loop without an optimiser"
    _feasible(snap, res)


@pytest.mark.parametrize("arch", ["small", "metro", "high_volume"])
def test_r2_almost_no_time(arch: str) -> None:
    snap = generate_scenario(3601, arch).snapshot
    res = plan_hybrid(snap, weights=W, budget_s=0.05)
    _feasible(snap, res)


def test_r3_database_unreachable() -> None:
    from fastapi.testclient import TestClient

    from pravex.api.app import create_app
    from pravex.config import Settings

    app = create_app(Settings(env="test", database_url="postgresql+psycopg://x:y@127.0.0.1:1/none", jwt_secret="s" * 40))
    c = TestClient(app, raise_server_exceptions=False)
    assert c.get("/healthz").status_code == 200
    r = c.get("/readyz")
    assert r.status_code == 503 and r.json()["database"] is False


def _committed_outbox(tmp_path: Path):  # type: ignore[no-untyped-def]
    db = Database(f"sqlite:///{tmp_path / 'r.db'}")
    repo = ReadRepository(db)
    kernel = PromiseKernel(db, repo)
    snap = make_canonical_snapshot()
    kernel.seed_rooftop(snap)
    ag, mgr = make_agent_principal("agent-r"), make_manager_principal("mgr-r")
    p = ProposalBuilder(snap, ag.sub).build(
        idempotency_key="r4", read_keys=["part:FLT-009"], actions=[Action(action_type=ActionType.HOLD_PART, ro_id="RO-101", part_id="FLT-009", qty=1)]
    )
    stored, _ = kernel.submit_proposal(p, ag)
    appr = ApprovalInput(actor_id=mgr.sub, actor_role=mgr.role.value, reason="resilience", proposal_hash=stored.proposal_hash(), approved_at=datetime.now(UTC))
    assert kernel.commit(stored.proposal_id, appr, mgr).status == CommitStatus.COMMITTED
    return db, repo


def test_r4_dms_drops_then_recovers(tmp_path: Path) -> None:
    db, repo = _committed_outbox(tmp_path)
    dms = SimulatedDms(FaultProfile(drop_next=3))
    worker = OutboxWorker(db, dms)
    t = datetime.now(UTC)
    for i in range(10):
        worker.run_once("tenant-demo", "roof-demo", now=t + timedelta(minutes=2 * i))
        worker.reconcile_uncertain("tenant-demo", "roof-demo")
    rows = repo.list_outbox_rows("tenant-demo", "roof-demo")
    assert [r["status"] for r in rows] == ["CONFIRMED"]
    assert dms.apply_count == 1, "delivered exactly once despite three drops"
    assert int(rows[0]["attempts"]) >= 4


def test_r5_permanent_rejection_is_parked(tmp_path: Path) -> None:
    db, repo = _committed_outbox(tmp_path)
    dms = SimulatedDms(FaultProfile(reject_next=99))
    worker = OutboxWorker(db, dms, max_attempts=3)
    t = datetime.now(UTC)
    for i in range(12):
        worker.run_once("tenant-demo", "roof-demo", now=t + timedelta(minutes=5 * i))
    rows = repo.list_outbox_rows("tenant-demo", "roof-demo")
    assert rows[0]["status"] not in ("PENDING", "SENDING", "CONFIRMED")
    assert int(rows[0]["attempts"]) <= 3, "no retry storm"


def test_r6_confidence_on_degenerate_days() -> None:
    snap = generate_scenario(3602, "small").snapshot
    done = snap.model_copy(
        update={"operations": tuple(o.model_copy(update={"state": OperationState.COMPLETED}) for o in snap.operations if o.start_min is not None)}
    )
    assert promise_confidence(done)["summary"]["open_promises"] == 0
    carried = snap.model_copy(
        update={
            "operations": tuple(
                o.model_copy(update={"start_min": None, "end_min": None, "bay_id": None, "tech_id": None}) if o.state == OperationState.PENDING else o
                for o in snap.operations
            )
        }
    )
    c = promise_confidence(carried)
    assert all(r["p_on_time"] == 0.0 for r in c["promises"] if r["planned_finish_min"] is None)
