import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.db.session import get_db, get_sessions
from app.google_api import get_google_http
from app.main import app
from app.qbo.client import get_http
from app.rag.drive import get_drive_token
from tests.fake_google import ghttp, google  # noqa: F401  (fixtures)
from tests.fake_intuit import SETTINGS, http, intuit, sessions  # noqa: F401  (fixtures)


@pytest.fixture(autouse=True)
def no_pacing(monkeypatch):
    """Clients built without their own pacers (jobs, endpoints) must not sleep in tests,
    and Google retries don't wait."""
    from app import google_api
    from app.llm import gemini
    from app.qbo import client

    monkeypatch.setattr(client, "REQUESTS", client.Pacer(1e9))
    monkeypatch.setattr(client, "BATCHES", client.Pacer(1e9))
    monkeypatch.setattr(google_api, "SLEEP", lambda seconds: None)
    monkeypatch.setattr(gemini, "PACER", gemini.TextPacer(10**9))


@pytest.fixture
def api(sessions, http, ghttp):  # noqa: F811  (sessions, http and ghttp are fixtures)
    """The app against the test database, the fake Intuit and the fake Google."""

    def db():
        with sessions() as s:
            yield s

    before = dict(app.dependency_overrides)
    app.dependency_overrides[get_settings] = lambda: SETTINGS
    app.dependency_overrides[get_db] = db
    app.dependency_overrides[get_sessions] = lambda: sessions
    app.dependency_overrides[get_http] = lambda: http
    app.dependency_overrides[get_google_http] = lambda: ghttp
    app.dependency_overrides[get_drive_token] = lambda: lambda: "test-token"
    yield TestClient(app)
    app.dependency_overrides.clear()
    app.dependency_overrides.update(before)
