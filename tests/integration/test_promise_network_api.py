"""Promise Network over HTTP: group-scoped, read-only, data-minimal, role-gated."""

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

SECRET = "test-secret-for-network-network-0123456789abcdef"
TENANT = f"tenant-network-{uuid.uuid4().hex[:6]}"
ROOF = f"roof-network-{uuid.uuid4().hex[:6]}"


def _h(sub: str, role: str, tenant: str = TENANT, roof: str = ROOF) -> dict[str, str]:
    now = int(time.time())
    claims = {
        "sub": sub,
        "role": role,
        "tenant_id": tenant,
        "rooftop_id": roof,
        "iss": "https://auth.pravex.local",
        "aud": "pravex-api",
        "iat": now,
        "exp": now + 900,
    }
    return {"Authorization": f"Bearer {jwt.encode(claims, SECRET, algorithm='HS256')}"}


MGR = _h("mgr", "service_manager")
BODY = {"jobs": [{"duration_min": 45, "required_skill": "general"}]}


@pytest.fixture(scope="module")
def c() -> TestClient:
    url = os.getenv("PRAVEX_DATABASE_URL", "")
    if not url.startswith("postgres"):
        url = f"sqlite:///{Path(tempfile.mkdtemp()) / 'v69n.db'}"
    client = TestClient(create_app(Settings(env="test", database_url=url, jwt_secret=SECRET, enable_demo_routes=True)))
    assert client.post("/api/v1/demo/scenario", json={"seed": 1004, "archetype": "high_volume"}, headers=MGR).status_code == 200
    return client


def test_no_group_means_404_not_a_leak(c: TestClient) -> None:
    assert c.get("/api/v1/network", headers=MGR).status_code == 404
    assert c.post("/api/v1/network/quote", json=BODY, headers=MGR).status_code == 404


def test_group_view_and_quote(c: TestClient) -> None:
    r = c.post("/api/v1/demo/network", headers=MGR)
    assert r.status_code == 200 and len(r.json()["group"]) == 4
    g = c.get("/api/v1/network", headers=MGR).json()
    assert g["home"] == ROOF and len(g["stores"]) == 4
    assert all(set(st) == {"rooftop_id", "store", "shares_capacity", "drive_min", "bays_online", "booked_to_close_pct"} for st in g["stores"])
    before = c.get("/api/v1/state", headers=MGR).json()["snapshot"]["state_version"]
    q = c.post("/api/v1/network/quote", json=BODY, headers=MGR).json()
    assert c.get("/api/v1/state", headers=MGR).json()["snapshot"]["state_version"] == before  # read-only
    assert q["recommendation"]["where"] in ("home", "sister", "tomorrow")
    for o in q["sisters"]:
        assert set(o) == {"rooftop_id", "store", "drive_min", "promise_min", "back_at_home_min", "p_on_time", "options"}  # no ROs, no customers
        assert o["back_at_home_min"] == o["promise_min"] + o["drive_min"]


def test_roles_and_tenant_isolation(c: TestClient) -> None:
    assert c.post("/api/v1/network/quote", json=BODY, headers=_h("v", "viewer")).status_code == 403
    assert c.get("/api/v1/network", headers=_h("g", "group_ops")).status_code == 200
    assert c.put("/api/v1/network/membership", json={"group_id": "x", "display_name": "X", "lat": 1, "lon": 1}, headers=MGR).status_code == 403
    other = _h("mgr2", "service_manager", tenant=f"other-{uuid.uuid4().hex[:6]}", roof=ROOF)
    assert c.get("/api/v1/network", headers=other).status_code == 404  # another tenant never sees this group


def test_admin_can_take_capacity_out_of_sharing(c: TestClient) -> None:
    sister = f"{ROOF}-east"
    adm = _h("adm", "admin", roof=sister)
    r = c.put(
        "/api/v1/network/membership",
        json={"group_id": f"group-{TENANT}"[:48], "display_name": "Store East", "lat": 12.958, "lon": 77.648, "shares_capacity": False},
        headers=adm,
    )
    assert r.status_code == 200
    q = c.post("/api/v1/network/quote", json=BODY, headers=MGR).json()
    assert all(o["rooftop_id"] != sister for o in q["sisters"])
    assert c.put("/api/v1/network/membership", json={"group_id": "../x", "display_name": "X", "lat": 1, "lon": 1}, headers=adm).status_code == 422
