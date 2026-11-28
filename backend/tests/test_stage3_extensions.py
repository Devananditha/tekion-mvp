from app.services.dataset import generate_rooftop, validate_rooftop
from app.services.benchmark import run_benchmark


def test_bengaluru_dataset_is_reproducible_and_valid():
    first = generate_rooftop()
    second = generate_rooftop()
    assert first["dataset_sha256"] == second["dataset_sha256"]
    assert first["dataset_id"] == "BLR-ROOFTOP-SYNTH-01"
    assert len(first["repair_orders"]) == 31
    assert len(first["bays"]) == 8
    assert len(first["technicians"]) == 13
    report = validate_rooftop(first)
    assert report["valid"] is True
    assert report["evidence"] == "SYNTHETIC"


def test_benchmark_is_paired_and_reports_denominators():
    result = run_benchmark(seeds=3, seed_start=7)
    assert result["paired"] is True
    assert len(result["runs"]) == 3
    assert set(result["policies"]) == {"FIFO", "EDD"}
    assert result["metrics"]["FIFO"]["weighted_late_minutes"]["n"] == 3
    assert result["metrics"]["EDD"]["feasibility_pct"]["n"] == 3
    assert result["metrics"]["FIFO"]["unassigned_orders"]["mean"] >= 0
    assert result["paired_completed_seed_count"] == 3
    assert result["config_sha256"]
    assert result["solver_settings"]["external_solver"] is False
    assert result["infeasible_or_partial_runs"]["FIFO"] >= 0
    assert all("disruption" in row for row in result["runs"])


def test_benchmark_rejects_unbounded_or_empty_seed_counts():
    import pytest
    with pytest.raises(ValueError):
        run_benchmark(seeds=0)
    with pytest.raises(ValueError):
        run_benchmark(seeds=501)


def test_paired_benchmark_returns_all_seed_results_and_differences():
    result = run_benchmark(seeds=4, seed_start=99)
    assert [row["seed"] for row in result["runs"]] == [99, 100, 101, 102]
    assert result["paired_differences"]["weighted_late_minutes"]["n"] == 4
    assert result["paired_differences"]["unassigned_orders"]["n"] == 4
    assert all(row["results"]["FIFO"]["status"] == "COMPLETE" for row in result["runs"])
    assert result["error_runs"] == {"FIFO": 0, "EDD": 0}
    # No policy is silently promoted as the winner; signed paired delta is inspectable.
    assert isinstance(result["paired_differences"]["weighted_late_minutes"]["edd_minus_fifo_mean"], float)
