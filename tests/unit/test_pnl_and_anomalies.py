"""Independent unit tests for P&L currency safety, tenant-scoped cross-store rollup, and missing-inventory anomalies.

Zero OR-Tools dependency: runs in any Python environment.
"""

from __future__ import annotations

from tests.conftest import make_canonical_snapshot

from pravex.domain.models import PartRequirement
from pravex.impact.pnl import benchmark_cross_store, compute_event_pnl, detect_parts_anomalies
from pravex.planning.heuristic import plan_heuristic


def test_pnl_rejects_unconverted_inr_relabeling() -> None:
    snap = make_canonical_snapshot()
    ok_w, wait_ops = plan_heuristic(snap, strategy="slack")
    assert ok_w
    try:
        compute_event_pnl(snap, list(snap.operations), wait_ops, wait_ops, currency="INR")
        raise AssertionError("Expected ValueError when currency='INR' without explicit fx_rate_from_usd")
    except ValueError as exc:
        assert "fx_rate_from_usd" in str(exc)


def test_pnl_explicit_fx_conversion_and_overtime_freight() -> None:
    snap = make_canonical_snapshot()
    ok_w, wait_ops = plan_heuristic(snap, strategy="slack")
    ok_r, rec_ops = plan_heuristic(snap, strategy="slack", part_eta_override={"SOL-221": 810})
    assert ok_w and ok_r

    usd_stmt = compute_event_pnl(
        snap,
        list(snap.operations),
        wait_ops,
        rec_ops,
        currency="USD",
        contribution_per_bay_hour_usd=120.0,
        expedite_freight_usd=37.0,
    )
    inr_stmt = compute_event_pnl(
        snap,
        list(snap.operations),
        wait_ops,
        rec_ops,
        currency="INR",
        fx_rate_from_usd=84.0,
        contribution_per_bay_hour_usd=120.0,
        expedite_freight_usd=37.0,
    )
    assert usd_stmt.is_profitable and usd_stmt.net_profit_vs_unmitigated > 0.0
    assert inr_stmt.currency == "INR" and inr_stmt.fx_rate_from_usd == 84.0
    assert abs(inr_stmt.net_profit_vs_unmitigated - round(usd_stmt.net_profit_vs_unmitigated * 84.0, 2)) <= 0.5

    # Unprofitable case: excessive expedite freight causes negative net profit vs wait-for-stock
    loss_stmt = compute_event_pnl(
        snap,
        list(snap.operations),
        wait_ops,
        rec_ops,
        currency="USD",
        contribution_per_bay_hour_usd=120.0,
        expedite_freight_usd=5000.0,
    )
    assert not loss_stmt.is_profitable
    assert loss_stmt.net_profit_vs_wait_for_stock < 0.0


def test_cross_store_rollup_isolates_same_rooftop_id_across_tenants() -> None:
    snap_a = make_canonical_snapshot().model_copy(update={"tenant_id": "tenant-A", "rooftop_id": "roof-01"})
    snap_b = make_canonical_snapshot().model_copy(update={"tenant_id": "tenant-B", "rooftop_id": "roof-01"})
    ok_w, wait_ops = plan_heuristic(snap_a, strategy="slack")
    ok_r, rec_ops = plan_heuristic(snap_a, strategy="slack", part_eta_override={"SOL-221": 810})
    assert ok_w and ok_r

    s_a = compute_event_pnl(snap_a, list(snap_a.operations), wait_ops, rec_ops, currency="USD", expedite_freight_usd=37.0)
    s_b = compute_event_pnl(snap_b, list(snap_b.operations), wait_ops, rec_ops, currency="USD", expedite_freight_usd=37.0)

    rollup = benchmark_cross_store([s_a, s_b])
    assert rollup.store_count == 2
    assert {(tid, rid) for tid, rid, _ in rollup.ranked_rooftops} == {("tenant-A", "roof-01"), ("tenant-B", "roof-01")}

    # Mixed currency aggregation must raise ValueError
    s_inr = compute_event_pnl(snap_b, list(snap_b.operations), wait_ops, rec_ops, currency="INR", fx_rate_from_usd=84.0, expedite_freight_usd=37.0)
    try:
        benchmark_cross_store([s_a, s_inr])
        raise AssertionError("Expected ValueError on mixed currency aggregation")
    except ValueError as exc:
        assert "Currency isolation" in str(exc)


def test_parts_anomaly_flags_demanded_part_missing_from_inventory() -> None:
    snap = make_canonical_snapshot()
    ops = list(snap.operations)
    ops[0] = ops[0].model_copy(update={"required_parts": (PartRequirement(part_id="GHOST-PART-404", qty=2),)})
    snap_missing = snap.model_copy(update={"operations": tuple(ops)})
    anomalies = detect_parts_anomalies(snap_missing, min_safety_buffer=2)
    ghost = [a for a in anomalies if a.part_id == "GHOST-PART-404"]
    assert len(ghost) == 1
    assert ghost[0].severity == "MISSING_INVENTORY_RECORD"
    assert ghost[0].qty_on_hand == 0 and ghost[0].active_demand == 2 and ghost[0].recommended_reorder_qty == 4


def test_pnl_rejects_nan_inf_negative_and_bool_financial_inputs() -> None:
    import math

    snap = make_canonical_snapshot()
    ok_w, wait_ops = plan_heuristic(snap, strategy="slack")
    assert ok_w

    bad_cases = [
        {"currency": "INR", "fx_rate_from_usd": math.inf},
        {"currency": "INR", "fx_rate_from_usd": -math.inf},
        {"currency": "INR", "fx_rate_from_usd": math.nan},
        {"currency": "INR", "fx_rate_from_usd": 0.0},
        {"currency": "INR", "fx_rate_from_usd": -84.0},
        {"currency": "USD", "expedite_freight_usd": math.inf},
        {"currency": "USD", "expedite_freight_usd": math.nan},
        {"currency": "USD", "expedite_freight_usd": -10.0},
        {"currency": "USD", "contribution_per_bay_hour_usd": -50.0},
        {"currency": "USD", "handling_friction_usd": math.inf},
        {"currency": "USD", "expedite_freight_usd": True},
    ]
    for kwargs in bad_cases:
        try:
            compute_event_pnl(snap, list(snap.operations), wait_ops, wait_ops, **kwargs)
            raise AssertionError(f"Expected ValueError for invalid financial inputs: {kwargs}")
        except ValueError:
            pass


def test_api_schema_rejects_booleans_non_finite_negative_and_extra_fields() -> None:
    import math

    from pydantic import ValidationError

    from pravex.api.schemas import RecordPnLRequest

    # Valid payloads pass
    valid_usd = RecordPnLRequest.model_validate({"currency": "USD", "expedite_freight_usd": 37.0})
    assert valid_usd.expedite_freight_usd == 37.0
    valid_inr = RecordPnLRequest.model_validate({"currency": "INR", "fx_rate_from_usd": 84.5})
    assert valid_inr.fx_rate_from_usd == 84.5

    # Invalid payloads (booleans, NaN, inf, negatives, zero FX, extra fields) must fail before coercion
    bad_payloads = [
        {"expedite_freight_usd": True},
        {"expedite_freight_usd": False},
        {"contribution_per_bay_hour_usd": True},
        {"handling_friction_usd": False},
        {"currency": "INR", "fx_rate_from_usd": True},
        {"expedite_freight_usd": math.nan},
        {"expedite_freight_usd": math.inf},
        {"expedite_freight_usd": -1.0},
        {"currency": "INR", "fx_rate_from_usd": 0.0},
        {"currency": "INR", "fx_rate_from_usd": math.inf},
        {"unknown_field": 123},
    ]
    for payload in bad_payloads:
        try:
            RecordPnLRequest.model_validate(payload)
            raise AssertionError(f"RecordPnLRequest should have rejected: {payload}")
        except ValidationError:
            pass


def test_pnl_migration_chain_and_cross_rooftop_rls_sql() -> None:
    from pathlib import Path

    from pravex.state.schema import build_pnl_rls_sql

    mig_dir = Path(__file__).resolve().parents[2] / "backend" / "pravex" / "state" / "migrations" / "versions"
    mig_0002 = mig_dir / "0002_pnl_statement.py"
    assert mig_0002.exists()
    txt = mig_0002.read_text(encoding="utf-8")
    assert 'down_revision = "0001_baseline"' in txt
    assert "build_pnl_rls_sql" in txt

    rls_sql = build_pnl_rls_sql()
    assert "FORCE ROW LEVEL SECURITY" in rls_sql
    assert "FOR SELECT" in rls_sql
    assert "current_setting('app.rooftop_id', true) = '*'" in rls_sql
    assert "FOR ALL" in rls_sql
