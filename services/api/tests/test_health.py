from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.main import app


def settings_override() -> Settings:
    return Settings(internal_secret="test-secret", database_url="")


app.dependency_overrides[get_settings] = settings_override
client = TestClient(app)


def test_health_is_public():
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_db_health_rejects_missing_secret():
    assert client.get("/health/db").status_code == 401


def test_db_health_rejects_wrong_secret():
    resp = client.get("/health/db", headers={"X-Internal-Secret": "wrong"})
    assert resp.status_code == 401
