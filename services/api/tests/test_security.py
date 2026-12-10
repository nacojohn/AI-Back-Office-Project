from uuid import uuid4

from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.main import app

app.dependency_overrides[get_settings] = lambda: Settings(internal_secret="test-secret")
client = TestClient(app)
SECRET = {"X-Internal-Secret": "test-secret"}


def test_whoami_returns_forwarded_user():
    uid = str(uuid4())
    resp = client.get("/whoami", headers={**SECRET, "X-User-Id": uid, "X-User-Access": "staff"})
    assert resp.status_code == 200
    assert resp.json() == {"user_id": uid, "access": "staff"}


def test_whoami_requires_secret_even_with_user_headers():
    headers = {"X-User-Id": str(uuid4()), "X-User-Access": "admin"}
    assert client.get("/whoami", headers=headers).status_code == 401


def test_whoami_rejects_bad_user_headers():
    assert client.get("/whoami", headers=SECRET).status_code == 401
    bad_access = {**SECRET, "X-User-Id": str(uuid4()), "X-User-Access": "root"}
    assert client.get("/whoami", headers=bad_access).status_code == 401
    bad_id = {**SECRET, "X-User-Id": "not-a-uuid", "X-User-Access": "staff"}
    assert client.get("/whoami", headers=bad_id).status_code == 401
