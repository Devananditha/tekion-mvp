"""Planner job queue: asynchronous recovery through workers, exactly-once claims, failure recorded."""

from __future__ import annotations

import os
import tempfile
import threading
import time
import uuid
from pathlib import Path

import jwt
import pytest
from fastapi.testclient import TestClient

from pravex.api.app import create_app
from pravex.config import Settings
from pravex.state.db import Database
from pravex.worker.planner import PlannerWorker

SECRET = "test-secret-for-queue-queue-0123456789abcdef"
TENANT = f"tenant-queue-{uuid.uuid4().hex[:6]}"


def _h(roof: str, role: str = "service_manager") -> dict[str, str]:
    now = int(time.time())
    claims = {
        "sub": f"mgr-{roof}",
        "role": role,
        "tenant_id": TENANT,
        "rooftop_id": roof,
        "iss": "https://auth.pravex.local",
        "aud": "pravex-api",
        "iat": now,
        "exp": now + 900,
    }
    return {"Authorization": f"Bearer {jwt.encode(claims, SECRET, algorithm='HS256')}"}


@pytest.fixture(scope="module")
def env() -> tuple[TestClient, str]:
    url = os.getenv("PRAVEX_DATABASE_URL", "")
    if not url.startswith("postgres"):
        url = f"sqlite:///{Path(tempfile.mkdtemp()) / 'v691q.db'}"
    return TestClient(create_app(Settings(env="test", database_url=url, jwt_secret=SECRET, enable_demo_routes=True))), url


def test_async_recovery_round_trip_and_approval(env: tuple[TestClient, str]) -> None:
    c, url = env
    roof = f"roof-q-{uuid.uuid4().hex[:6]}"
    h = _h(roof)
    assert c.post("/api/v1/demo/scenario", json={"seed": 1004, "archetype": "small"}, headers=h).status_code == 200
    r = c.post("/api/v1/recovery/jobs", json={"budget_s": 1.0}, headers=h)
    assert r.status_code == 202
    job = r.json()["job_id"]
    assert c.get(f"/api/v1/recovery/jobs/{job}", headers=h).json()["status"] == "QUEUED"
    w = PlannerWorker(Database(url))
    for _ in range(20):  # other tests may share the queue on PostgreSQL: run until ours is done
        if w.run_once() is None or c.get(f"/api/v1/recovery/jobs/{job}", headers=h).json()["status"] == "DONE":
            break
    w.db.close()
    j = c.get(f"/api/v1/recovery/jobs/{job}", headers=h).json()
    assert j["status"] == "DONE", j
    assert j["result"]["verification"]["ok"] is True
    assert "technician_pay" in j["result"]["evidence"]
    pid = j["result"]["proposal"]["proposal_id"]
    a = c.post(f"/api/v1/proposals/{pid}/approve", json={"reason": "async"}, headers=h)
    assert a.status_code == 200 and a.json()["status"] == "COMMITTED"


def test_jobs_are_scoped_and_validated(env: tuple[TestClient, str]) -> None:
    c, _ = env
    roof = f"roof-q-{uuid.uuid4().hex[:6]}"
    h = _h(roof)
    c.post("/api/v1/demo/scenario", json={"seed": 1005, "archetype": "small"}, headers=h)
    job = c.post("/api/v1/recovery/jobs", json={}, headers=h).json()["job_id"]
    assert c.get(f"/api/v1/recovery/jobs/{job}", headers=_h(f"other-{roof}")).status_code == 404  # another rooftop
    assert c.get("/api/v1/recovery/jobs/../../etc", headers=h).status_code in (404, 422)
    assert c.post("/api/v1/recovery/jobs", json={"mode": "drop_tables"}, headers=h).status_code == 422
    assert c.post("/api/v1/recovery/jobs", json={}, headers=_h(roof, "viewer")).status_code == 403


def test_concurrent_workers_never_claim_the_same_job(env: tuple[TestClient, str]) -> None:
    c, url = env
    roofs = [f"roof-q-{uuid.uuid4().hex[:6]}" for _ in range(6)]
    jobs = []
    for i, roof in enumerate(roofs):
        c.post("/api/v1/demo/scenario", json={"seed": 1100 + i, "archetype": "small"}, headers=_h(roof))
        jobs.append(c.post("/api/v1/recovery/jobs", json={"budget_s": 0.5}, headers=_h(roof)).json()["job_id"])
    claimed: list[str] = []
    lock = threading.Lock()

    def claim(k: int) -> None:
        w = PlannerWorker(Database(url), worker_id=f"w{k}")
        while True:
            got = w.kernel.claim_planner_job(w.worker_id)
            if got is None:
                w.db.close()
                return
            with lock:
                claimed.append(got[0])

    ts = [threading.Thread(target=claim, args=(k,)) for k in range(4)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    mine = [j for j in claimed if j in jobs]
    assert sorted(mine) == sorted(jobs)  # every job claimed exactly once
    assert len(mine) == len(set(mine))


def test_a_failing_job_is_recorded_not_fatal(env: tuple[TestClient, str]) -> None:
    c, url = env
    roof = f"roof-q-{uuid.uuid4().hex[:6]}"
    h = _h(roof)  # no scenario loaded: the snapshot does not exist, so planning must fail cleanly
    job = c.post("/api/v1/recovery/jobs", json={}, headers=h).json()["job_id"]
    w = PlannerWorker(Database(url))
    for _ in range(20):
        if w.run_once() is None or c.get(f"/api/v1/recovery/jobs/{job}", headers=h).json()["status"] != "QUEUED":
            break
    w.db.close()
    j = c.get(f"/api/v1/recovery/jobs/{job}", headers=h).json()
    assert j["status"] == "FAILED" and "EntityNotFoundError" in j["error"]


def test_a_job_whose_worker_died_three_times_reads_as_failed(env: tuple[TestClient, str]) -> None:
    c, url = env
    roof = f"roof-q-{uuid.uuid4().hex[:6]}"
    h = _h(roof)
    job = c.post("/api/v1/recovery/jobs", json={}, headers=h).json()["job_id"]
    db = Database(url)
    with db.begin_scoped(TENANT, roof, write=True) as tx:  # simulate three crashed workers, long ago
        tx.execute("UPDATE planner_job SET status = 'RUNNING', attempts = 3, started_s = %s WHERE job_id = %s", (time.time() - 600, job))
    db.close()
    j = c.get(f"/api/v1/recovery/jobs/{job}", headers=h).json()
    assert j["status"] == "FAILED" and "stopped 3 times" in j["error"]
