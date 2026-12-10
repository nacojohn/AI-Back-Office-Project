"""QuickBooks connection, client and setup (docs/upload.md, batch 2b). Intuit is faked
with httpx.MockTransport; the connection row lives in in-memory SQLite."""

import json
import re
from base64 import b64decode
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import Settings, get_settings
from app.db.models import QboConnection
from app.db.session import get_db
from app.main import app
from app.qbo import connection, oauth
from app.qbo.client import BATCH_SIZE, Pacer, QboClient, QboError
from app.qbo.connection import NotConnected, TokenSource
from app.qbo.oauth import OAuthError, Tokens
from app.qbo.setup import (
    ACCOUNTS,
    BANK,
    CARD,
    INCOME,
    ITEM,
    SetupError,
    ensure_company,
    ensure_parties,
)
from app.routers.qbo import get_http

REALM = "9341453050071234"
SETTINGS = Settings(
    internal_secret="test-secret",
    database_url="",
    qbo_client_id="client-id",
    qbo_client_secret="client-secret",
    qbo_redirect_uri="http://localhost:3000/api/qbo/callback",
    qbo_environment="sandbox",
    qbo_token_key=Fernet.generate_key().decode(),
)


class FakeIntuit:
    """Just enough of Intuit's OAuth and Accounting API for these tests."""

    def __init__(self):
        self.requests: list[httpx.Request] = []
        self.store: dict[str, list[dict]] = {
            "Account": [
                {"Id": "1", "Name": "Utilities", "AccountType": "Expense", "Active": True},
                {"Id": "2", "Name": "Checking", "AccountType": "Bank", "Active": True},
            ],
            "Item": [],
            "Vendor": [{"Id": "50", "DisplayName": "Lakeshore Property Group", "Active": True}],
            "Customer": [],
        }
        self.next_id = 100
        self.refresh_tokens = 0
        self.token_error: str | None = None
        self.refuse_names: set[str] = set()
        self.queue: list[httpx.Response] = []  # canned answers served first

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.queue:
            return self.queue.pop(0)
        host, path = request.url.host, request.url.path
        if host == "oauth.platform.intuit.com":
            return self.token(request)
        if host == "developer.api.intuit.com":
            return httpx.Response(200)
        assert path.startswith(f"/v3/company/{REALM}/")
        assert request.url.params["minorversion"] == "75"
        resource = path.rsplit("/", 1)[1]
        if resource == "query":
            return self.query(request.url.params["query"])
        body = json.loads(request.content)
        if resource == "batch":
            return httpx.Response(200, json={"BatchItemResponse": self.batch(body)})
        entity = next(e for e in self.store if e.lower() == resource)
        return httpx.Response(200, json={entity: self.write(entity, body)})

    def token(self, request: httpx.Request) -> httpx.Response:
        auth = b64decode(request.headers["authorization"].split()[1]).decode()
        assert auth == "client-id:client-secret"
        if self.token_error:
            return httpx.Response(400, json={"error": self.token_error})
        form = parse_qs(request.content.decode())
        self.refresh_tokens += 1
        assert form["grant_type"][0] in ("authorization_code", "refresh_token")
        return httpx.Response(
            200,
            json={
                "access_token": f"access-{self.refresh_tokens}",
                "refresh_token": f"refresh-{self.refresh_tokens}",
                "expires_in": 3600,
                "x_refresh_token_expires_in": 8726400,
            },
        )

    def query(self, statement: str) -> httpx.Response:
        entity = re.search(r"FROM (\w+)", statement).group(1)
        if entity == "CompanyInfo":
            return httpx.Response(
                200, json={"QueryResponse": {"CompanyInfo": [{"CompanyName": "Sandbox Co"}]}}
            )
        start = int(re.search(r"STARTPOSITION (\d+)", statement).group(1))
        size = int(re.search(r"MAXRESULTS (\d+)", statement).group(1))
        rows = self.store[entity][start - 1 : start - 1 + size]
        return httpx.Response(200, json={"QueryResponse": {entity: rows} if rows else {}})

    def write(self, entity: str, body: dict) -> dict:
        if "Id" in body:
            row = next(r for r in self.store[entity] if r["Id"] == body["Id"])
            row.update({k: v for k, v in body.items() if k != "sparse"})
            return row
        self.next_id += 1
        row = {"Id": str(self.next_id), "Active": True, **body}
        self.store[entity].append(row)
        return row

    def batch(self, body: dict) -> list[dict]:
        out = []
        for item in body["BatchItemRequest"]:
            entity = next(e for e in self.store if e in item)
            if item[entity].get("DisplayName") in self.refuse_names:
                fault = {"Error": [{"Message": "Duplicate Name Exists Error", "code": "6240"}]}
                out.append({"bId": item["bId"], "Fault": fault})
            else:
                out.append({"bId": item["bId"], entity: self.write(entity, item[entity])})
        return out

    def api_calls(self, resource: str) -> list[httpx.Request]:
        return [r for r in self.requests if r.url.path.endswith("/" + resource)]


@pytest.fixture
def intuit() -> FakeIntuit:
    return FakeIntuit()


@pytest.fixture
def http(intuit) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(intuit))


class Clock:
    def __init__(self):
        self.now = 0.0
        self.slept: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


def make_client(http: httpx.Client, tokens=None, clock: Clock | None = None) -> QboClient:
    clock = clock or Clock()
    return QboClient(
        http,
        REALM,
        "sandbox",
        tokens or (lambda force: "access-token"),
        requests=Pacer(450, clock, clock.sleep),
        batches=Pacer(36, clock, clock.sleep),
        sleep=clock.sleep,
    )


@pytest.fixture
def sessions():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE users (id CHAR(32) PRIMARY KEY, full_name TEXT)"))
    QboConnection.__table__.create(engine)
    return sessionmaker(bind=engine)


def tokens(access_in: timedelta = timedelta(hours=1)) -> Tokens:
    now = datetime.now(UTC)
    return Tokens("access-0", now + access_in, "refresh-0", now + timedelta(days=100))


# Pacing


def test_pacer_spaces_calls_evenly():
    clock = Clock()
    pacer = Pacer(40, clock, clock.sleep)
    for _ in range(4):
        pacer.wait()
    assert clock.slept == pytest.approx([1.5, 1.5, 1.5])


def test_batches_are_paced_under_the_batch_limit(http, intuit):
    clock = Clock()
    client = make_client(http, clock=clock)
    names = [f"Vendor {i:03}" for i in range(BATCH_SIZE * 3)]
    client.batch(
        {"bId": str(i), "operation": "create", "Vendor": {"DisplayName": n}}
        for i, n in enumerate(names)
    )
    batches = intuit.api_calls("batch")
    assert [len(json.loads(r.content)["BatchItemRequest"]) for r in batches] == [30, 30, 30]
    assert clock.now >= 2 * 60 / 36  # three batches need two intervals of 1.67 s


# Retries and errors


def test_throttled_requests_are_retried_after_the_wait_asked_for(http, intuit):
    clock = Clock()
    intuit.queue = [
        httpx.Response(429, headers={"Retry-After": "7"}),
        httpx.Response(503),
    ]
    client = make_client(http, clock=clock)
    assert client.company_info()["CompanyName"] == "Sandbox Co"
    assert len(intuit.requests) == 3
    assert 7 in clock.slept


def test_a_401_refreshes_the_token_once(http, intuit):
    asked: list[bool] = []

    def provider(force: bool) -> str:
        asked.append(force)
        return "new" if force or len(asked) > 2 else "old"

    intuit.queue = [httpx.Response(401)]
    make_client(http, tokens=provider).company_info()
    assert True in asked
    assert intuit.requests[-1].headers["authorization"] == "Bearer new"


def test_a_failed_write_is_not_retried(http, intuit):
    intuit.queue = [httpx.Response(500, json={})]
    with pytest.raises(QboError) as e:
        make_client(http).create("Vendor", {"DisplayName": "X"})
    assert e.value.status == 500
    assert len(intuit.requests) == 1


def test_a_failed_read_is_retried(http, intuit):
    intuit.queue = [httpx.Response(502), httpx.Response(500)]
    assert make_client(http).company_info()["CompanyName"] == "Sandbox Co"


def test_faults_carry_intuit_messages(http, intuit):
    fault = {"Error": [{"Message": "Duplicate", "Detail": "The name is taken", "code": "6240"}]}
    intuit.queue = [httpx.Response(400, json={"Fault": fault})]
    with pytest.raises(QboError, match="The name is taken") as e:
        make_client(http).create("Vendor", {"DisplayName": "X"})
    assert e.value.codes == {"6240"}


def test_gives_up_after_repeated_throttling(http, intuit):
    intuit.queue = [httpx.Response(429) for _ in range(10)]
    with pytest.raises(QboError, match="busy"):
        make_client(http).company_info()


def test_query_all_reads_every_page(http, intuit, monkeypatch):
    monkeypatch.setattr("app.qbo.client.PAGE_SIZE", 2)
    intuit.store["Customer"] = [{"Id": str(i), "DisplayName": f"C{i}"} for i in range(5)]
    rows = list(make_client(http).query_all("Customer"))
    assert [r["Id"] for r in rows] == ["0", "1", "2", "3", "4"]
    assert len(intuit.api_calls("query")) == 3


# OAuth


def test_authorize_url_asks_for_accounting_with_the_state():
    url = urlparse(oauth.authorize_url(SETTINGS, "s" * 32))
    q = parse_qs(url.query)
    assert url.netloc == "appcenter.intuit.com"
    assert q["scope"] == ["com.intuit.quickbooks.accounting"]
    assert q["state"] == ["s" * 32]
    assert q["redirect_uri"] == [SETTINGS.qbo_redirect_uri]
    assert q["client_id"] == ["client-id"]


def test_exchange_and_refresh_use_the_app_keys(http, intuit):
    first = oauth.exchange_code(http, SETTINGS, "the-code")
    assert first.access_token == "access-1"
    assert first.refresh_expires_at > datetime.now(UTC) + timedelta(days=99)
    form = parse_qs(intuit.requests[-1].content.decode())
    assert form["code"] == ["the-code"]
    assert form["redirect_uri"] == [SETTINGS.qbo_redirect_uri]
    assert oauth.refresh(http, SETTINGS, "refresh-1").refresh_token == "refresh-2"


def test_a_refused_refresh_says_why(http, intuit):
    intuit.token_error = "invalid_grant"
    with pytest.raises(OAuthError) as e:
        oauth.refresh(http, SETTINGS, "old")
    assert e.value.code == "invalid_grant"


# Stored connection


def save(sessions, t: Tokens) -> None:
    with sessions() as db:
        connection.save(
            db, SETTINGS, realm_id=REALM, company_name="Sandbox Co", tokens=t, connected_by=None
        )
        db.commit()


def test_tokens_are_stored_encrypted(sessions):
    save(sessions, tokens())
    with sessions() as db:
        row = connection.load(db)
        assert "access-0" not in row.access_token
        assert "refresh-0" not in row.refresh_token
        assert connection.refresh_token(db, SETTINGS) == "refresh-0"


def test_a_fresh_access_token_is_used_as_is(sessions, http, intuit):
    save(sessions, tokens())
    assert TokenSource(sessions, SETTINGS, http)() == "access-0"
    assert intuit.refresh_tokens == 0


def test_an_expiring_token_is_refreshed_and_the_new_refresh_token_saved(sessions, http, intuit):
    save(sessions, tokens(access_in=timedelta(minutes=2)))
    source = TokenSource(sessions, SETTINGS, http)
    assert source() == "access-1"
    form = parse_qs(intuit.requests[-1].content.decode())
    assert form["refresh_token"] == ["refresh-0"]
    with sessions() as db:
        assert connection.refresh_token(db, SETTINGS) == "refresh-1"
    assert source() == "access-1"  # now fresh: no second refresh
    assert intuit.refresh_tokens == 1


def test_a_revoked_connection_asks_to_connect_again(sessions, http, intuit):
    save(sessions, tokens(access_in=timedelta(0)))
    intuit.token_error = "invalid_grant"
    with pytest.raises(NotConnected, match="Connect QuickBooks again"):
        TokenSource(sessions, SETTINGS, http)()


def test_no_connection_and_a_changed_key_are_reported(sessions, http):
    with pytest.raises(NotConnected):
        TokenSource(sessions, SETTINGS, http)()
    save(sessions, tokens())
    other_key = SETTINGS.model_copy(update={"qbo_token_key": Fernet.generate_key().decode()})
    with pytest.raises(NotConnected, match="QBO_TOKEN_KEY"):
        TokenSource(sessions, other_key, http)()


def test_connected_client_refuses_another_environment(sessions, http):
    save(sessions, tokens())
    assert connection.connected_client(sessions, SETTINGS, http).base.endswith(REALM)
    production = SETTINGS.model_copy(update={"qbo_environment": "production"})
    with pytest.raises(NotConnected, match="sandbox"):
        connection.connected_client(sessions, production, http)


# Setup


def test_setup_creates_missing_accounts_and_the_item_once(http, intuit):
    client = make_client(http)
    refs = ensure_company(client)
    assert set(refs.accounts) == set(ACCOUNTS)
    assert refs.accounts["Utilities"] == "1"  # reused
    names = {a["Name"]: a for a in intuit.store["Account"]}
    assert names["Inventory Purchases"]["AccountType"] == "Cost of Goods Sold"
    assert names[BANK]["AccountType"] == "Bank"
    assert names[CARD]["AccountType"] == "Credit Card"
    item = intuit.store["Item"][0]
    assert item["Name"] == ITEM and item["IncomeAccountRef"]["value"] == refs.accounts[INCOME]
    assert len(refs.created) == len(ACCOUNTS) - 1 + 1

    again = ensure_company(client)
    assert again.created == [] and again.accounts == refs.accounts and again.item == refs.item


def test_setup_refuses_an_account_of_another_type(http, intuit):
    intuit.store["Account"].append({"Id": "9", "Name": "Rent", "AccountType": "Bank"})
    with pytest.raises(SetupError, match='"Rent"'):
        ensure_company(make_client(http))


def test_setup_reactivates_an_inactive_account(http, intuit):
    intuit.store["Account"].append(
        {"Id": "9", "Name": "Marketing", "AccountType": "Expense", "Active": False}
    )
    refs = ensure_company(make_client(http))
    assert refs.accounts["Marketing"] == "9"
    assert next(a for a in intuit.store["Account"] if a["Id"] == "9")["Active"] is True


def test_parties_are_created_in_batches_and_reused(http, intuit):
    client = make_client(http)
    vendors = ["Lakeshore Property Group", "Midwest Paper Products", " Midwest Paper Products "]
    customers = [f"Customer {i}" for i in range(35)]
    refs = ensure_parties(client, vendors, customers)
    assert refs.vendors["Lakeshore Property Group"] == "50"
    assert set(refs.vendors) == {"Lakeshore Property Group", "Midwest Paper Products"}
    assert len(refs.customers) == 35
    assert len(intuit.api_calls("batch")) == 3  # 1 vendor batch, 2 customer batches
    assert len(refs.created) == 36

    again = ensure_parties(client, vendors, customers)
    assert again.created == [] and again.customers == refs.customers


def test_refused_parties_are_listed(http, intuit):
    intuit.refuse_names = {"Bad Name"}
    with pytest.raises(SetupError, match="Bad Name: Duplicate Name Exists Error"):
        ensure_parties(make_client(http), ["Good Name", "Bad Name"], [])


# Endpoints


@pytest.fixture
def api(sessions, http):
    def db():
        with sessions() as s:
            yield s

    before = dict(app.dependency_overrides)  # other test modules set theirs at import
    app.dependency_overrides[get_settings] = lambda: SETTINGS
    app.dependency_overrides[get_db] = db
    app.dependency_overrides[get_http] = lambda: http
    yield TestClient(app)
    app.dependency_overrides.clear()
    app.dependency_overrides.update(before)


def headers(access: str = "admin") -> dict:
    return {"X-Internal-Secret": "test-secret", "X-User-Id": str(uuid4()), "X-User-Access": access}


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/qbo/status"),
        ("GET", "/qbo/authorize?state=" + "a" * 32),
        ("POST", "/qbo/connect"),
        ("POST", "/qbo/disconnect"),
    ],
)
def test_endpoints_are_admin_only(api, method, path):
    assert api.request(method, path, headers=headers("staff")).status_code == 403


def test_authorize_returns_the_intuit_url(api):
    resp = api.get("/qbo/authorize", params={"state": "a" * 32}, headers=headers())
    assert resp.status_code == 200
    assert resp.json()["url"].startswith(oauth.AUTHORIZE_URL)
    assert (
        api.get("/qbo/authorize", params={"state": "short"}, headers=headers()).status_code == 422
    )


def test_authorize_says_what_is_missing(api):
    app.dependency_overrides[get_settings] = lambda: SETTINGS.model_copy(
        update={"qbo_client_secret": ""}
    )
    resp = api.get("/qbo/authorize", params={"state": "a" * 32}, headers=headers())
    assert resp.status_code == 503
    assert "QBO_CLIENT_SECRET" in resp.json()["detail"]


def test_connect_saves_the_company_and_sets_it_up(api, intuit, sessions):
    assert api.get("/qbo/status", headers=headers()).json()["connected"] is False
    resp = api.post("/qbo/connect", json={"code": "the-code", "realm_id": REALM}, headers=headers())
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["connected"] is True
    assert body["company_name"] == "Sandbox Co"
    assert body["environment"] == "sandbox"
    assert body["setup"]["ok"] is True and f"item {ITEM}" in body["setup"]["created"]
    assert "access" not in json.dumps({k: v for k, v in body.items() if k != "setup"})
    assert api.get("/qbo/status", headers=headers()).json()["realm_id"] == REALM


def test_connect_with_a_bad_code_saves_nothing(api, intuit, sessions):
    intuit.token_error = "invalid_grant"
    resp = api.post("/qbo/connect", json={"code": "stale", "realm_id": REALM}, headers=headers())
    assert resp.status_code == 400
    with sessions() as db:
        assert connection.load(db) is None


def test_connect_checks_the_realm_id(api):
    resp = api.post("/qbo/connect", json={"code": "c", "realm_id": "../x"}, headers=headers())
    assert resp.status_code == 422


def test_disconnect_revokes_and_forgets(api, intuit, sessions):
    save(sessions, tokens())
    resp = api.post("/qbo/disconnect", headers=headers())
    assert resp.json() == {"connected": False, "revoked": True}
    revoke = intuit.requests[-1]
    assert revoke.url.host == "developer.api.intuit.com"
    assert json.loads(revoke.content) == {"token": "refresh-0"}
    with sessions() as db:
        assert connection.load(db) is None
