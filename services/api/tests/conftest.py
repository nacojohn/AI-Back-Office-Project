import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.db.session import get_db, get_sessions
from app.main import app
from app.qbo.client import get_http
from tests.fake_intuit import SETTINGS, http, intuit, sessions  # noqa: F401  (fixtures)


@pytest.fixture(autouse=True)
def no_pacing(monkeypatch):
    """Clients built without their own pacers (jobs, endpoints) must not sleep in tests."""
    from app.qbo import client

    monkeypatch.setattr(client, "REQUESTS", client.Pacer(1e9))
    monkeypatch.setattr(client, "BATCHES", client.Pacer(1e9))


@pytest.fixture
def api(sessions, http):  # noqa: F811  (sessions and http are fixtures)
    """The app against the test database and the fake Intuit."""

    def db():
        with sessions() as s:
            yield s

    before = dict(app.dependency_overrides)
    app.dependency_overrides[get_settings] = lambda: SETTINGS
    app.dependency_overrides[get_db] = db
    app.dependency_overrides[get_sessions] = lambda: sessions
    app.dependency_overrides[get_http] = lambda: http
    yield TestClient(app)
    app.dependency_overrides.clear()
    app.dependency_overrides.update(before)
