from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import hashlib
import json

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.services.dataset import generate_scale_rooftop, validate_rooftop
from app.services.scale_test import run_scale_test
from app.services.benchmark import _schedule
from app.services.store import Store



def test_scale_scheduler_preserves_baseline_assignments_for_golden_seed():
    dataset = generate_scale_rooftop(order_count=1000, seed=20261128)
    state = {key: dataset[key] for key in ("repair_orders", "technicians", "bays")}
    expected = {
        "FIFO": "ae1edb053f313257f3a3237a63df1ecbe5666b03751a4bc05a9b59032db1cf49",
        "EDD": "3dec0d1d75f0ee38e706f4c7478350bfbdf30c8af4d3bd9e7333ad6f9357ee2f",
    }
    for policy, digest in expected.items():
        actions = _schedule(state, policy)
        canonical = json.dumps(actions, sort_keys=True, separators=(",", ":")).encode()
        assert hashlib.sha256(canonical).hexdigest() == digest

def test_scale_dataset_has_unique_records_and_varied_cases():
    dataset = generate_scale_rooftop(order_count=5000, seed=117)
    report = validate_rooftop(dataset)
    assert report["valid"] is True
    orders = dataset["repair_orders"]
    assert len(orders) == 5000
    assert len({row["id"] for row in orders}) == 5000
    assert len({row["operation_id"] for row in orders}) == 5000
    assert len({row["vehicle_token"] for row in orders}) == 5000
    assert len({row["concern"] for row in orders}) >= 8
    assert len({row["status"] for row in orders}) >= 3
    assert len({row["locality"] for row in orders}) >= 5
    assert len({row["priority"] for row in orders}) == 3
    assert report["evidence"] == "SYNTHETIC"


def test_scale_dataset_is_deterministic_and_seed_sensitive():
    a = generate_scale_rooftop(order_count=5000, seed=118)
    b = generate_scale_rooftop(order_count=5000, seed=118)
    c = generate_scale_rooftop(order_count=5000, seed=119)
    assert a["dataset_sha256"] == b["dataset_sha256"]
    assert a["dataset_sha256"] != c["dataset_sha256"]


def test_scale_dataset_rejects_unbounded_sizes():
    for n in (0, 10001):
        with pytest.raises(ValueError):
            generate_scale_rooftop(order_count=n)


def test_scale_test_reports_all_orders_and_unassigned_counts():
    report = run_scale_test(order_count=5000, seed=120)
    assert report["counts"]["repair_orders"] == 5000
    assert report["counts"]["unique_repair_order_ids"] == 5000
    assert report["counts"]["unique_operation_ids"] == 5000
    assert report["counts"]["unique_vehicle_tokens"] == 5000
    for policy in ("FIFO", "EDD"):
        result = report["heuristic_evaluation"][policy]
        assert result["scheduled_orders"] + result["unassigned_orders"] == 5000
        assert 0 <= result["feasibility_pct"] <= 100
        assert result["scheduled_orders"] > 0
        assert result["unassigned_orders"] > 0
    assert report["unassigned_reason_counts"]["waiting_part_or_approval"] > 0
    assert report["unassigned_reason_counts"]["physical_state_blocked_or_movement_required"] > 0


def test_scale_api_caps_request_and_returns_compact_summary(tmp_path):
    store = Store(tmp_path / "api-cap.db")
    app = create_app(store)
    with TestClient(app) as client:
        ok = client.post("/api/v1/scale-tests/run?order_count=5000&seed=121")
        assert ok.status_code == 200
        body = ok.json()
        assert body["counts"]["repair_orders"] == 5000
        assert "limitations" in body
        too_large = client.post("/api/v1/scale-tests/run?order_count=10001")
        assert too_large.status_code == 422
        too_small = client.get("/api/v1/datasets/scale?order_count=0")
        assert too_small.status_code == 422


def test_scale_dataset_endpoint_paginates_and_preserves_unique_ids(tmp_path):
    store = Store(tmp_path / "page.db")
    app = create_app(store)
    with TestClient(app) as client:
        first = client.get("/api/v1/datasets/scale?order_count=5000&seed=122&limit=1000&offset=0")
        second = client.get("/api/v1/datasets/scale?order_count=5000&seed=122&limit=1000&offset=1000")
        assert first.status_code == second.status_code == 200
        a, b = first.json(), second.json()
        assert len(a["repair_orders"]) == len(b["repair_orders"]) == 1000
        assert a["pagination"]["has_next"] is True
        assert b["pagination"]["offset"] == 1000
        ids_a = {row["id"] for row in a["repair_orders"]}
        ids_b = {row["id"] for row in b["repair_orders"]}
        assert ids_a.isdisjoint(ids_b)
        assert a["quality"]["repair_orders"] == 5000
        too_many = client.get("/api/v1/datasets/scale?limit=1001")
        assert too_many.status_code == 422


def test_scale_api_rejects_when_concurrency_capacity_is_full(tmp_path, monkeypatch):
    import threading
    import app.main as main_module
    store = Store(tmp_path / "busy.db")
    app = create_app(store)
    app.state.scale_semaphore = threading.BoundedSemaphore(1)
    entered = threading.Event()
    release = threading.Event()

    def slow_scale(order_count, seed):
        entered.set()
        assert release.wait(timeout=5)
        return {"counts": {"repair_orders": order_count}}

    monkeypatch.setattr(main_module, "run_scale_test", slow_scale)
    first_result = {}

    def first_request():
        with TestClient(app) as client:
            first_result["response"] = client.post("/api/v1/scale-tests/run?order_count=5000")

    worker = threading.Thread(target=first_request)
    worker.start()
    assert entered.wait(timeout=5)
    with TestClient(app) as client:
        busy = client.post("/api/v1/scale-tests/run?order_count=5000")
    release.set()
    worker.join(timeout=5)
    assert not worker.is_alive()
    assert busy.status_code == 429
    assert busy.headers["retry-after"] == "2"
    assert first_result["response"].status_code == 200


def test_health_reads_remain_stable_under_parallel_load(tmp_path):
    store = Store(tmp_path / "parallel.db")
    app = create_app(store)
    # Each worker uses its own TestClient connection to the same app / SQLite file.
    def call_health(_):
        with TestClient(app) as client:
            response = client.get("/health")
            return response.status_code, response.json()["status"]

    with ThreadPoolExecutor(max_workers=16) as pool:
        results = list(pool.map(call_health, range(200)))
    assert all(result == (200, "ok") for result in results)


def test_dataset_endpoint_does_not_mutate_canonical_state(tmp_path):
    store = Store(tmp_path / "isolation.db")
    app = create_app(store)
    before = store.get_state()
    with TestClient(app) as client:
        response = client.get("/api/v1/datasets/scale?order_count=5000&seed=122")
        assert response.status_code == 200
        assert len(response.json()["repair_orders"]) == 500
        assert response.json()["pagination"]["total"] == 5000
    after = store.get_state()
    assert before == after
