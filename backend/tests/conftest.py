import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import pytest
from fastapi.testclient import TestClient
from app.main import create_app
from app.services.store import Store

@pytest.fixture
def client(tmp_path):
    store=Store(tmp_path/"test.db")
    app=create_app(store)
    with TestClient(app) as c:
        yield c,store
