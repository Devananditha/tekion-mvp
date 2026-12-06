"""Realistic Bengaluru 31-RO dealership test, CSV export ingestion, and heuristic P&L integration."""

from __future__ import annotations

from pathlib import Path

from tests.conftest import make_canonical_snapshot

from pravex.adapters.realistic_data import load_bengaluru_rooftop, load_dealership_csv
from pravex.agents.sdk import ProposalBuilder
from pravex.domain.proposals import Action, ActionType
from pravex.impact.pnl import benchmark_cross_store, compute_event_pnl, detect_parts_anomalies
from pravex.planning.heuristic import plan_heuristic
from pravex.verify.constraints import IndependentVerifier

DATA_DIR = Path(__file__).resolve().parents[2] / "backend" / "data"


def test_bengaluru_31_ro_realistic_dealership_e2e() -> None:
    snap = load_bengaluru_rooftop(DATA_DIR / "bengaluru_rooftop.json")
    assert len(snap.repair_orders) == 31
    assert len(snap.bays) == 8
    assert len(snap.technicians) == 13
    assert all(r.vehicle_token.startswith("tok_") for r in snap.repair_orders)

    ok, planned_ops = plan_heuristic(snap, strategy="slack")
    assert ok and len(planned_ops) == 31

    snap_planned = snap.model_copy(update={"operations": tuple(planned_ops)})
    prop = ProposalBuilder(snap_planned, "agent-blr").build(
        idempotency_key="blr-verify-1",
        read_keys=["calendar:main"],
        actions=[Action(action_type=ActionType.UPDATE_PROMISE_DRAFT, ro_id=snap.repair_orders[0].ro_id, revised_promise_min=snap.repair_orders[0].promise_min)],
    )
    rep = IndependentVerifier().verify(prop, snap_planned)
    assert rep.ok, f"Bengaluru realistic schedule violations: {rep.violations[:3]}"


def test_csv_dealership_export_ingestion_and_pnl_engine() -> None:
    csv_data = """ro_id,vin,promise_min,priority,duration_min,skill
RO-901,1HGCM82633A004352,660,4,60,general
RO-902,2T1BURHE0JC012345,720,3,45,brakes
RO-903,3FA6P0H75HR123456,780,2,60,electrical
"""
    snap_csv = load_dealership_csv(csv_data)
    assert len(snap_csv.repair_orders) == 3
    assert all(r.vehicle_token.startswith("tok_") for r in snap_csv.repair_orders)
    ok, ops = plan_heuristic(snap_csv, strategy="slack")
    assert ok and len(ops) == 3

    snap = make_canonical_snapshot()
    ok_w, wait_ops = plan_heuristic(snap, strategy="slack")
    ok_r, rec_ops = plan_heuristic(snap, strategy="slack", part_eta_override={"SOL-221": 810})
    assert ok_w and ok_r

    pnl = compute_event_pnl(
        snap,
        list(snap.operations),
        wait_ops,
        rec_ops,
        currency="USD",
        contribution_per_bay_hour_usd=120.0,
        expedite_freight_usd=37.0,
    )
    assert pnl.is_profitable and pnl.net_profit_vs_unmitigated > 0.0 and pnl.net_profit_vs_wait_for_stock > 0.0

    pnl_store2 = compute_event_pnl(
        snap.model_copy(update={"rooftop_id": "roof-demo-2"}),
        list(snap.operations),
        wait_ops,
        rec_ops,
        currency="USD",
        contribution_per_bay_hour_usd=100.0,
        expedite_freight_usd=37.0,
    )
    rollup = benchmark_cross_store([pnl, pnl_store2])
    assert rollup.store_count == 2 and rollup.profitable_store_pct == 100.0

    anomalies = detect_parts_anomalies(snap, min_safety_buffer=2)
    assert any(a.part_id == "SOL-221" and a.severity == "CRITICAL_STOCKOUT" for a in anomalies)


def test_live_pnl_persistence_audit_and_cross_store_workflow(tmp_path: Path) -> None:
    from pravex.domain.models import Principal, Role
    from pravex.impact.pnl import EventPnLStatement
    from pravex.kernel.audit import verify_audit_chain
    from pravex.kernel.commit import PromiseKernel
    from pravex.state.db import Database
    from pravex.state.read import ReadRepository

    db = Database(f"sqlite:///{tmp_path / 'live_pnl.db'}")
    read_repo = ReadRepository(db)
    kernel = PromiseKernel(db, read_repo)

    snap1 = make_canonical_snapshot().model_copy(update={"tenant_id": "tenant-demo", "rooftop_id": "roof-01"})
    snap2 = make_canonical_snapshot().model_copy(update={"tenant_id": "tenant-demo", "rooftop_id": "roof-02"})
    kernel.seed_rooftop(snap1)
    kernel.seed_rooftop(snap2)

    ok_w, wait_ops = plan_heuristic(snap1, strategy="slack")
    ok_r, rec_ops = plan_heuristic(snap1, strategy="slack", part_eta_override={"SOL-221": 810})
    assert ok_w and ok_r

    actor1 = Principal(sub="mgr-1", role=Role.SERVICE_MANAGER, tenant_id="tenant-demo", rooftop_id="roof-01")
    actor2 = Principal(sub="mgr-2", role=Role.SERVICE_MANAGER, tenant_id="tenant-demo", rooftop_id="roof-02")

    stmt1 = compute_event_pnl(snap1, list(snap1.operations), wait_ops, rec_ops, currency="USD", contribution_per_bay_hour_usd=120.0, expedite_freight_usd=37.0)
    stmt2 = compute_event_pnl(snap2, list(snap2.operations), wait_ops, rec_ops, currency="USD", contribution_per_bay_hour_usd=100.0, expedite_freight_usd=37.0)

    pnl_id_1 = kernel.record_pnl_statement(actor1, stmt1.currency, stmt1.__dict__)
    pnl_id_2 = kernel.record_pnl_statement(actor2, stmt2.currency, stmt2.__dict__)
    assert pnl_id_1 and pnl_id_2

    # Verify hash-chained audit contains PNL_RECORDED and is intact
    ok_chain_1, _ = verify_audit_chain(read_repo.list_audit_rows("tenant-demo", "roof-01"))
    ok_chain_2, _ = verify_audit_chain(read_repo.list_audit_rows("tenant-demo", "roof-02"))
    assert ok_chain_1 and ok_chain_2

    # Reconstruct cross-store rollup from persisted rows
    persisted = read_repo.list_pnl_statements("tenant-demo")
    assert len(persisted) == 2
    rollup = benchmark_cross_store([EventPnLStatement(**r["payload"]) for r in persisted])
    assert rollup.store_count == 2 and rollup.profitable_store_pct == 100.0

    # Cross-tenant isolation: another tenant sees zero statements
    assert read_repo.list_pnl_statements("tenant-other") == []
