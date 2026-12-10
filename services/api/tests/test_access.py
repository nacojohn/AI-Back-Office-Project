"""Admin-only access and the rule that every route needs the shared secret."""

import re
from uuid import uuid4

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.main import app
from app.security import Caller, require_admin

SECRET = {"X-Internal-Secret": "test-secret"}

# Routes allowed without the shared secret (CLAUDE.md: /health and QuickBooks webhooks,
# which check Intuit's signature instead).
PUBLIC_PATHS = {"/health"}
PUBLIC_PREFIXES = ("/webhooks/quickbooks",)

admin_app = FastAPI()
admin_app.dependency_overrides[get_settings] = lambda: Settings(internal_secret="test-secret")


@admin_app.post("/admin-only")
def admin_only(caller: Caller = Depends(require_admin)) -> dict:
    return {"user_id": str(caller.user_id)}


admin_client = TestClient(admin_app)


def user(access: str) -> dict:
    return {**SECRET, "X-User-Id": str(uuid4()), "X-User-Access": access}


def test_admin_route_allows_admin():
    headers = user("admin")
    resp = admin_client.post("/admin-only", headers=headers)
    assert resp.status_code == 200
    assert resp.json() == {"user_id": headers["X-User-Id"]}


def test_admin_route_refuses_staff():
    resp = admin_client.post("/admin-only", headers=user("staff"))
    assert resp.status_code == 403


def test_admin_route_needs_secret_and_user():
    no_secret = {"X-User-Id": str(uuid4()), "X-User-Access": "admin"}
    assert admin_client.post("/admin-only", headers=no_secret).status_code == 401
    assert admin_client.post("/admin-only", headers=SECRET).status_code == 401


def test_every_route_rejects_a_wrong_secret():
    """Calls every operation in the OpenAPI schema with a wrong secret. Path parameters get a
    dummy value; the secret is checked before anything else, so the answer must be 401."""
    app.dependency_overrides[get_settings] = lambda: Settings(
        internal_secret="test-secret", database_url=""
    )
    client = TestClient(app)
    checked = []
    for path, operations in app.openapi()["paths"].items():
        if path in PUBLIC_PATHS or path.startswith(PUBLIC_PREFIXES):
            continue
        url = re.sub(r"\{[^}]+\}", str(uuid4()), path)
        for method in operations:
            headers = user("admin") | {"X-Internal-Secret": "wrong"}
            resp = client.request(method.upper(), url, headers=headers)
            assert resp.status_code == 401, f"{method.upper()} {path} accepted a wrong secret"
            checked.append(path)
    assert "/whoami" in checked and "/health/db" in checked  # the test reaches real routes
