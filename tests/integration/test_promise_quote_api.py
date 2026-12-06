"""Promise Quote over HTTP: read-only, role-gated, validated, and consistent with the live plan."""

from __future__ import annotations

import os
import tempfile
import time
import uuid
from pathlib import Path

import jwt
import pytest
from fastapi.testclient import TestClient

from pravex.api.app import create_app
from pravex.config import Settings

SECRET = "test-secret-for-quote-quote-0123456789abcdef"
ROOF = f"roof-quoteq-{uuid.uuid4().hex[:8]}"


def _h(sub: str, role: str) -> dict[str, str]:
    now = int(time.time())
    claims = {
        "sub": sub,
        "role": role,
        "tenant_id": "tenant-quote",
        "rooftop_id": ROOF,
        "iss": "https://auth.pravex.local",
        "aud": "pravex-api",
        "iat": now,
        "exp": now + 900,
    }
    return {"Authorization": f"Bearer {jwt.encode(claims, SECRET, algorithm='HS256')}"}


MGR = _h("mgr-quote", "service_manager")
VIEW = _h("viewer-quote", "viewer")
BODY = {"jobs": [{"duration_min": 30, "required_skill": "general"}]}


@pytest.fixture(scope="module")
def c() -> TestClient:
    url = os.getenv("PRAVEX_DATABASE_URL", "")
    if not url.startswith("postgres"):
        url = f"sqlite:///{Path(tempfile.mkdtemp()) / 'v68q.db'}"
    client = TestClient(create_app(Settings(env="test", database_url=url, jwt_secret=SECRET, enable_demo_routes=True)))
    assert client.post("/api/v1/demo/scenario", json={"seed": 1004, "archetype": "small"}, headers=MGR).status_code == 200
    return client


def test_quote_is_read_only_and_well_formed(c: TestClient) -> None:
    before = c.get("/api/v1/state", headers=MGR).json()["snapshot"]
    r = c.post("/api/v1/promise/quote", json=BODY, headers=MGR)
    assert r.status_code == 200, r.text
    q = r.json()
    assert q["state_version"] == before["state_version"]
    assert c.get("/api/v1/state", headers=MGR).json()["snapshot"]["state_version"] == before["state_version"]
    if q["same_day"]:
        times = [o["promise_min"] for o in q["options"] if o["promise_min"] is not None]
        assert times == sorted(times)  # more confidence never means an earlier promise
        assert all(t >= q["planned_finish_min"] for t in times)
        assert all(o["p_on_time"] >= o["confidence"] - 0.02 for o in q["options"] if o["promise_min"] is not None)


def test_quote_needs_a_manager_and_valid_jobs(c: TestClient) -> None:
    assert c.post("/api/v1/promise/quote", json=BODY, headers=VIEW).status_code == 403
    assert c.post("/api/v1/promise/quote", json={"jobs": []}, headers=MGR).status_code == 422
    assert c.post("/api/v1/promise/quote", json={"jobs": [{"duration_min": 30, "required_skill": "../etc"}]}, headers=MGR).status_code == 422
    assert c.post("/api/v1/promise/quote", json={"jobs": [{"duration_min": 3000}]}, headers=MGR).status_code == 422
    assert c.post("/api/v1/promise/quote", json={"jobs": [{"duration_min": 30, "evil": 1}]}, headers=MGR).status_code == 422


def test_unknown_skill_gets_an_honest_no(c: TestClient) -> None:
    q = c.post("/api/v1/promise/quote", json={"jobs": [{"duration_min": 30, "required_skill": "welding"}]}, headers=MGR).json()
    assert q["same_day"] is False and q["options"] == [] and "reason" in q


def test_same_supplier_message_confirmed_at_two_rooftops() -> None:
    """Found by the PostgreSQL test campaign: intake event ids were derived from the message text alone, so the
    same message confirmed at a second rooftop hit the primary key and returned a 500."""
    url = os.getenv("PRAVEX_DATABASE_URL", "")
    if not url.startswith("postgres"):
        url = f"sqlite:///{Path(tempfile.mkdtemp()) / 'v68i.db'}"
    client = TestClient(create_app(Settings(env="test", database_url=url, jwt_secret=SECRET, enable_demo_routes=True, enable_ai_intake=True)))
    text = "Hi, SYN-PAD-FR-0001 front pads x1 now arriving 3:45 pm today, sorry for the delay"
    for roof in (f"roof-a-{uuid.uuid4().hex[:6]}", f"roof-b-{uuid.uuid4().hex[:6]}"):
        now = int(time.time())
        claims = {
            "sub": "mgr",
            "role": "service_manager",
            "tenant_id": "tenant-quote",
            "rooftop_id": roof,
            "iss": "https://auth.pravex.local",
            "aud": "pravex-api",
            "iat": now,
            "exp": now + 900,
        }
        h = {"Authorization": f"Bearer {jwt.encode(claims, SECRET, algorithm='HS256')}"}
        assert client.post("/api/v1/demo/hub-fixture", json={}, headers=h).status_code == 200
        d = client.post("/api/v1/intake/extract", json={"text": text}, headers=h).json()
        r = client.post("/api/v1/intake/confirm", json={"text": text, "part_id": d["part_id"], "revised_eta_min": d["revised_eta_min"]}, headers=h)
        assert r.status_code == 200, r.text


def test_calibration_is_admin_only_validated_and_applied(c: TestClient) -> None:
    adm = _h("adm-quote", "admin")
    good = {"mapping": {"0.8": 0.6, "0.9": 0.72, "0.95": 0.85}, "history_quotes": 1200}
    assert c.put("/api/v1/promise/calibration", json=good, headers=MGR).status_code == 403
    assert c.put("/api/v1/promise/calibration", json={**good, "history_quotes": 50}, headers=adm).status_code == 422  # too little history
    assert c.put("/api/v1/promise/calibration", json={**good, "mapping": {"0.7": 0.6}}, headers=adm).status_code == 422
    assert c.put("/api/v1/promise/calibration", json={**good, "mapping": {"0.9": 0.2}}, headers=adm).status_code == 422
    assert c.put("/api/v1/promise/calibration", json=good, headers=adm).status_code == 200
    got = c.get("/api/v1/promise/calibration", headers=MGR).json()
    assert got["calibrated"] and got["mapping"]["0.9"] == 0.72
    assert c.post("/api/v1/promise/quote", json=BODY, headers=MGR).json()["calibrated"] is True
