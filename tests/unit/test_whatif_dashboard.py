"""What-if sandbox and dashboard read models: every perturbation branch, no mutation of the input."""

from __future__ import annotations

import pytest

from pravex.domain.errors import EntityNotFoundError
from pravex.domain.models import OperationState
from pravex.planning.economics import EconomicWeights
from pravex.services import dashboard as dash
from pravex.services.whatif import perturb, run_whatif
from pravex.sim.fixtures import build_hub_fixture


@pytest.fixture(scope="module")
def snap():  # type: ignore[no-untyped-def]
    s, _ = build_hub_fixture("t", "r")
    return s


def test_perturbations_never_mutate_input(snap) -> None:  # type: ignore[no-untyped-def]
    before = snap.model_dump_json()
    idle_tech = next(t.tech_id for t in snap.technicians if all(o.tech_id != t.tech_id or o.state != OperationState.IN_PROGRESS for o in snap.operations))
    idle_bay = next(b.bay_id for b in snap.bays if b.online and all(o.bay_id != b.bay_id or o.state != OperationState.IN_PROGRESS for o in snap.operations))
    late = perturb(snap, "PARTS_DELAY", "SYN-PAD-FR-0001", 90)
    early = perturb(snap, "PART_ARRIVES", "SYN-PAD-FR-0001", 0)
    gone = perturb(snap, "TECH_ABSENCE", idle_tech, 30)
    down = perturb(snap, "BAY_OUTAGE", idle_bay, 0)
    part = {p.part_id: p for p in snap.parts}["SYN-PAD-FR-0001"]
    assert {p.part_id: p for p in late.parts}["SYN-PAD-FR-0001"].ready_at_min == max(part.ready_at_min, snap.now_min) + 90
    assert {p.part_id: p for p in early.parts}["SYN-PAD-FR-0001"].ready_at_min == snap.now_min
    assert {t.tech_id: t for t in gone.technicians}[idle_tech].available_to == snap.now_min + 30
    assert not {b.bay_id: b for b in down.bays}[idle_bay].online
    assert snap.model_dump_json() == before


def test_perturb_rejects_unknown_and_unsafe_targets(snap) -> None:  # type: ignore[no-untyped-def]
    for kind in ("PARTS_DELAY", "TECH_ABSENCE", "BAY_OUTAGE"):
        with pytest.raises(EntityNotFoundError):
            perturb(snap, kind, "NOPE-1", 10)
    busy = next(o for o in snap.operations if o.state == OperationState.IN_PROGRESS)
    out = run_whatif(snap, "BAY_OUTAGE", str(busy.bay_id), 0, weights=EconomicWeights(), budget_s=0.5)
    assert out == {"sandbox": True, "accepted": False, "reason": "bay has a job in progress"}
    out = run_whatif(snap, "TECH_ABSENCE", str(busy.tech_id), 0, weights=EconomicWeights(), budget_s=0.5)
    assert not out["accepted"]


def test_overview_counts_are_consistent(snap) -> None:  # type: ignore[no-untyped-def]
    st = dash.ro_statuses(snap)
    ov = dash.overview(snap, st)
    assert ov["open_ros"] == sum(ov["status_counts"].values())
    assert ov["bays"]["online"] == sum(1 for b in snap.bays if b.online)
    rows = dash.repair_orders(snap, st)
    sev = [dash.SEVERITY[r["status"]] for r in rows]
    assert sev == sorted(sev, reverse=True), "most urgent first"
    po = dash.promise_outcomes(snap, snap.operations)
    assert po["late_ros"] >= 0 and po["carried_ros"] >= 0 and po["late_minutes"] >= 0


def test_unscheduled_job_promised_today_is_at_risk(snap) -> None:  # type: ignore[no-untyped-def]
    ro = next(r for r in snap.repair_orders if r.ro_id == "RO-318")
    ops = tuple(
        o.model_copy(update={"start_min": None, "end_min": None, "bay_id": None, "tech_id": None}) if o.ro_id == "RO-318" else o for o in snap.operations
    )
    st = dash.ro_statuses(snap.model_copy(update={"operations": ops}))["RO-318"]
    assert ro.promise_min <= snap.calendar.close_min
    assert st.status in ("AT_RISK", "BLOCKED", "UNKNOWN") and st.status != "ON_TRACK"
