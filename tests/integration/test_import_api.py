"""Importing a dealer's open-RO export over HTTP: check first, then load through the kernel, audited."""

from __future__ import annotations

import base64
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

SECRET = "test-secret-for-import-api-0123456789abcd"
ROOF = f"roof-imp-{uuid.uuid4().hex[:8]}"
DATA = Path(__file__).resolve().parents[1] / "data"


def _token(sub: str, role: str) -> str:
    now = int(time.time())
    claims = {
        "sub": sub,
        "role": role,
        "tenant_id": "tenant-imp",
        "rooftop_id": ROOF,
        "iss": "https://auth.pravex.local",
        "aud": "pravex-api",
        "iat": now,
        "exp": now + 600,
    }
    return jwt.encode(claims, SECRET, algorithm="HS256")


def _h(tok: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {tok}"}


def _body(path: Path, mode: str) -> dict[str, str]:
    return {"filename": path.name, "content_base64": base64.b64encode(path.read_bytes()).decode(), "mode": mode}


@pytest.fixture(scope="module")
def client() -> TestClient:
    url = os.getenv("PRAVEX_DATABASE_URL", "")
    if not url.startswith("postgres"):
        url = f"sqlite:///{Path(tempfile.mkdtemp()) / 'imp.db'}"
    return TestClient(create_app(Settings(env="test", database_url=url, jwt_secret=SECRET, enable_demo_routes=True)))


@pytest.fixture(scope="module")
def mgr(client: TestClient) -> str:
    tok = _token("mgr-imp", "service_manager")
    assert client.post("/api/v1/demo/hub-fixture", json={}, headers=_h(tok)).status_code == 200
    return tok


def test_check_reports_without_writing(client: TestClient, mgr: str) -> None:
    before = client.get("/api/v1/repair-orders", headers=_h(mgr)).json()
    r = client.post("/api/v1/import/repair-orders", json=_body(DATA / "dealer_exports_set4" / "semicolon_bom.csv", "check"), headers=_h(mgr))
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["loaded"] is False and out["counts"]["accepted"] > 0 and out["counts"]["quarantined"] >= 0
    after = client.get("/api/v1/repair-orders", headers=_h(mgr)).json()
    assert after == before


def test_load_writes_through_the_kernel_and_is_audited(client: TestClient, mgr: str) -> None:
    path = DATA / "dealer_exports_set2" / "loading_sheet.xlsx"
    before = len(client.get("/api/v1/repair-orders", headers=_h(mgr)).json()["repair_orders"])
    r = client.post("/api/v1/import/repair-orders", json=_body(path, "load"), headers=_h(mgr))
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["loaded"] is True and out["state_version"] > 1
    after = len(client.get("/api/v1/repair-orders", headers=_h(mgr)).json()["repair_orders"])
    assert out["counts"]["repair_orders"] > 0 and after - before == out["counts"]["repair_orders"]
    acts = client.get("/api/v1/activity", headers=_h(mgr)).json()["items"]
    assert any(a["kind"] == "RO_IMPORT" for a in acts)
    assert client.get("/api/v1/audit/verify", headers=_h(mgr)).json()["ok"] is True
    # the same file again: every order is already open, so nothing new is loaded
    again = client.post("/api/v1/import/repair-orders", json=_body(path, "load"), headers=_h(mgr)).json()
    assert again["counts"]["accepted"] == 0 and again["loaded"] is False


def test_messy_file_is_reported_not_a_500(client: TestClient, mgr: str) -> None:
    junk = {"filename": "junk.csv", "content_base64": base64.b64encode(b"\x00\x01nothing useful here").decode(), "mode": "load"}
    r = client.post("/api/v1/import/repair-orders", json=junk, headers=_h(mgr))
    assert r.status_code == 200 and r.json()["loaded"] is False and r.json()["problems"]


def test_bad_base64_and_oversize_are_refused(client: TestClient, mgr: str) -> None:
    r = client.post("/api/v1/import/repair-orders", json={"filename": "a.csv", "content_base64": "@@@", "mode": "check"}, headers=_h(mgr))
    assert r.status_code == 422
    big = base64.b64encode(b"x" * 2_000_100).decode()
    r = client.post("/api/v1/import/repair-orders", json={"filename": "a.csv", "content_base64": big, "mode": "check"}, headers=_h(mgr))
    assert r.status_code in (413, 422)


def test_only_managers_can_import(client: TestClient, mgr: str) -> None:
    body = _body(DATA / "dealer_exports" / "pravex_native.csv", "check")
    for role in ("viewer", "agent"):
        r = client.post("/api/v1/import/repair-orders", json=body, headers=_h(_token(f"{role}-imp", role)))
        assert r.status_code == 403, (role, r.status_code)
