import os
import tempfile

import pytest

_tmp = tempfile.mkdtemp(prefix="arrhub-test-")
os.environ["ARRHUB_CONFIG_DIR"] = _tmp
os.environ["ARRHUB_SECRET_KEY"] = "test-secret-key-for-unit-tests-only"


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from app.db import init_db
    from app.main import create_app
    from app.security import login_limiter
    from app.services.watching import watching

    init_db("sqlite://")  # fresh in-memory DB per test
    from sqlalchemy.pool import StaticPool  # noqa: F401
    login_limiter.hits.clear()
    watching._reset()
    app = create_app(start_background=False)
    with TestClient(app, headers={"X-Requested-With": "ArrHub"}) as c:
        yield c


@pytest.fixture
def authed(client):
    r = client.post("/api/auth/setup", json={"username": "admin", "password": "correct-horse-battery"})
    assert r.status_code == 200, r.text
    return client
