import pytest

from tests.fake_intuit import http, intuit, sessions  # noqa: F401  (fixtures)


@pytest.fixture(autouse=True)
def no_pacing(monkeypatch):
    """Clients built without their own pacers (jobs, endpoints) must not sleep in tests."""
    from app.qbo import client

    monkeypatch.setattr(client, "REQUESTS", client.Pacer(1e9))
    monkeypatch.setattr(client, "BATCHES", client.Pacer(1e9))
