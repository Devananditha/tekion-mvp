"""Sparse job-shop models go to the exact CP-SAT model; dealer days keep the tuned portfolio."""

from __future__ import annotations

import pytest

from pravex.domain.models import Bay, OperatingCalendar, Operation, RepairOrder, RooftopSnapshot, Technician
from pravex.planning.economics import EconomicWeights
from pravex.planning.hybrid import assignment_literals, is_sequencing_problem, plan_hybrid
from pravex.sim.generator import generate_scenario


def _job_shop(n_jobs: int = 6, n_machines: int = 4) -> RooftopSnapshot:
    bays = tuple(Bay(bay_id=f"M{k}", bay_type="machine", capabilities=(f"m{k}",), max_lift_kg=4000) for k in range(n_machines))
    techs = tuple(Technician(tech_id=f"T{k}", name=f"T{k}", skills=(f"m{k}",), available_from=0, available_to=1440) for k in range(n_machines))
    ops, ros = [], []
    for j in range(n_jobs):
        prev = None
        for k in range(n_machines):
            m = (j + k) % n_machines
            oid = f"J{j}-{k}"
            ops.append(
                Operation(
                    op_id=oid,
                    ro_id=f"J{j}",
                    duration_min=10 + 7 * ((j * 3 + k) % 5),
                    required_skill=f"m{m}",
                    required_bay_capability=f"m{m}",
                    depends_on=(prev,) if prev else (),
                )
            )
            prev = oid
        ros.append(RepairOrder(ro_id=f"J{j}", vehicle_token=f"tok-{j}", promise_min=1440, lateness_penalty_usd_per_min=1.0))
    return RooftopSnapshot(
        tenant_id="t",
        rooftop_id="r",
        state_version=1,
        now_min=0,
        calendar=OperatingCalendar(open_min=0, close_min=1440),
        bays=bays,
        technicians=techs,
        repair_orders=tuple(ros),
        operations=tuple(ops),
    )


def test_job_shop_is_a_sequencing_problem() -> None:
    snap = _job_shop()
    n, lits = assignment_literals(snap)
    assert (n, lits) == (24, 48)
    assert is_sequencing_problem(snap)


@pytest.mark.parametrize("archetype", ["small", "metro", "high_volume"])
def test_dealer_days_never_take_the_sequencing_route(archetype: str) -> None:
    for seed in range(3):
        assert not is_sequencing_problem(generate_scenario(6800 + seed, archetype).snapshot)


def test_sequencing_route_uses_the_exact_model_and_keeps_every_promise() -> None:
    res = plan_hybrid(_job_shop(), weights=EconomicWeights(), budget_s=1.0)
    assert res.cpsat_status in ("OPTIMAL", "FEASIBLE")
    assert res.best.cost.late_ro_count == 0
