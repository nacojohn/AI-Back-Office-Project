"""A fake Intuit (OAuth and Accounting API) behind httpx.MockTransport, an in-memory
SQLite database for the connection and jobs, and a fake clock. Fixtures are
registered in conftest.py."""

import json
import re
from base64 import b64decode
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs
from uuid import uuid4

import httpx
import pytest
from cryptography.fernet import Fernet
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import Settings
from app.db.models import (
    AiUsage,
    AnomalyLabel,
    AppSetting,
    Flag,
    Job,
    Onboarding,
    QboConnection,
    QboTransaction,
    SopChunk,
    SopIndex,
)
from app.qbo import connection
from app.qbo.client import Pacer, QboClient
from app.qbo.oauth import Tokens

REALM = "9341453050071234"
SETTINGS = Settings(
    internal_secret="test-secret",
    database_url="",
    qbo_client_id="client-id",
    qbo_client_secret="client-secret",
    qbo_redirect_uri="http://localhost:3000/api/qbo/callback",
    qbo_environment="sandbox",
    qbo_token_key=Fernet.generate_key().decode(),
    gemini_api_key="gemini-key",
    gemini_model="gemini-3.5-flash",
    anthropic_api_key="",  # not from .env: tests that use Claude set it
    openai_api_key="",  # not from .env: tests that use OpenAI set it
    gemini_embed_model="gemini-embedding-001",
    sop_folder_id="folder-sops",
)


TRANSACTIONS = (
    "Bill",
    "BillPayment",
    "Purchase",
    "Invoice",
    "Payment",
    "Deposit",
    "CreditCardPayment",
    "RefundReceipt",
    "CreditMemo",
    "SalesReceipt",
    "Transfer",
    "VendorCredit",
    "JournalEntry",
    "TimeActivity",
    "Estimate",
    "PurchaseOrder",
)


# Reference fields and the list they point into; EntityRef and Entity carry a type.
REF_LISTS = {
    "VendorRef": "Vendor",
    "CustomerRef": "Customer",
    "AccountRef": "Account",
    "DepositToAccountRef": "Account",
    "BankAccountRef": "Account",
    "CCAccountRef": "Account",
    "PaymentMethodRef": "PaymentMethod",
    "ItemRef": "Item",
}
PARTY_REFS = ("EntityRef", "Entity")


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
            "PaymentMethod": [
                {"Id": "1", "Name": "Cash", "Type": "NON_CREDIT_CARD", "Active": True},
                {"Id": "2", "Name": "Check", "Type": "NON_CREDIT_CARD", "Active": True},
            ],
            **{e: [] for e in TRANSACTIONS},
        }
        self.next_id = 100
        self.refresh_tokens = 0
        self.token_error: str | None = None
        self.refuse_names: set[str] = set()
        self.refuse_deletes: set[str] = set()  # Ids QuickBooks won't delete
        self.refuse_once: set[str] = set()  # Ids refused on the first try only
        self.queue: list[httpx.Response] = []  # canned answers served first
        self.fail_batches = 0  # refuse this many batch requests outright
        self.deleted: dict[str, list[dict]] = {e: [] for e in TRANSACTIONS}  # for CDC
        self.cdc_limit = 1000  # records per entity in one CDC answer

    @staticmethod
    def stamp() -> str:
        return datetime.now(UTC).isoformat()

    def touch(self, entity: str, entity_id: str, **changes) -> dict:
        """An edit made in QuickBooks: new SyncToken and LastUpdatedTime."""
        row = next(r for r in self.store[entity] if r["Id"] == entity_id)
        row.update(changes)
        row["SyncToken"] = str(int(row.get("SyncToken", "0")) + 1)
        row.setdefault("MetaData", {})["LastUpdatedTime"] = self.stamp()
        return row

    def name_of(self, kind: str | None, entity_id: str) -> str | None:
        row = next((r for r in self.store.get(kind or "", []) if r["Id"] == entity_id), None)
        return (row.get("DisplayName") or row.get("Name")) if row else None

    def named(self, obj):
        """A copy with `name` on every reference, as QuickBooks answers reads."""
        if isinstance(obj, list):
            return [self.named(x) for x in obj]
        if not isinstance(obj, dict):
            return obj
        out = {}
        for key, value in obj.items():
            kind = REF_LISTS.get(key)
            if isinstance(value, dict) and "value" in value and (kind or key in PARTY_REFS):
                name = self.name_of(kind or value.get("type"), value["value"])
                out[key] = {**value, "name": name} if name and "name" not in value else value
            else:
                out[key] = self.named(value)
        return out

    def cdc(self, params) -> httpx.Response:
        since = datetime.fromisoformat(params["changedSince"])
        if datetime.now(UTC) - since > timedelta(days=30):
            fault = {"Error": [{"Message": "changedSince is more than 30 days ago"}]}
            return httpx.Response(400, json={"Fault": fault})
        pages = []
        for entity in params["entities"].split(","):
            rows = [
                self.named(r)
                for r in self.store[entity]
                if datetime.fromisoformat(r["MetaData"]["LastUpdatedTime"]) >= since
            ] + [
                r
                for r in self.deleted[entity]
                if datetime.fromisoformat(r["MetaData"]["LastUpdatedTime"]) >= since
            ]
            pages.append({entity: rows[: self.cdc_limit]} if rows else {})
        return httpx.Response(
            200, json={"CDCResponse": [{"QueryResponse": pages}], "time": self.stamp()}
        )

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
        if resource == "cdc":
            return self.cdc(request.url.params)
        body = json.loads(request.content)
        if resource == "batch" and self.fail_batches:
            self.fail_batches -= 1
            fault = {"Error": [{"Message": "Bad batch"}]}
            return httpx.Response(400, json={"Fault": fault})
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
        if "COUNT(*)" in statement:
            return httpx.Response(
                200, json={"QueryResponse": {"totalCount": len(self.store[entity])}}
            )
        start = int(re.search(r"STARTPOSITION (\d+)", statement).group(1))
        size = int(re.search(r"MAXRESULTS (\d+)", statement).group(1))
        rows = self.store[entity]
        doc = re.search(r"DocNumber = '([^']*)'", statement)
        if doc:
            rows = [r for r in rows if r.get("DocNumber") == doc.group(1)]
        rows = rows[start - 1 : start - 1 + size]
        if entity in TRANSACTIONS:
            rows = self.named(rows)
        return httpx.Response(200, json={"QueryResponse": {entity: rows} if rows else {}})

    def write(self, entity: str, body: dict) -> dict:
        if "Id" in body:
            row = next(r for r in self.store[entity] if r["Id"] == body["Id"])
            row.update({k: v for k, v in body.items() if k != "sparse"})
            return row
        self.next_id += 1
        row = {"Id": str(self.next_id), "SyncToken": "0", "Active": True, **body}
        if entity in TRANSACTIONS:
            now = self.stamp()
            row["MetaData"] = {"CreateTime": now, "LastUpdatedTime": now}
        self.store[entity].append(row)
        return row

    def linked_to(self, entity: str, txn_id: str) -> bool:
        """Whether a payment still applies to this bill or invoice."""
        return any(
            linked.get("TxnId") == txn_id and linked.get("TxnType") == entity
            for kind in ("BillPayment", "Payment")
            for r in self.store[kind]
            for line in r.get("Line", [])
            for linked in line.get("LinkedTxn", [])
        )

    def delete(self, entity: str, body: dict) -> dict:
        """A fault, or None when deleted."""
        row = next((r for r in self.store[entity] if r["Id"] == body["Id"]), None)
        if row is None:
            return {"Error": [{"Message": "Object Not Found", "code": "610"}]}
        if body.get("SyncToken") != row.get("SyncToken"):
            return {"Error": [{"Message": "Stale Object Error", "code": "5010"}]}
        if body["Id"] in self.refuse_once:
            self.refuse_once.discard(body["Id"])
            return {"Error": [{"Message": "Try again later"}]}
        if body["Id"] in self.refuse_deletes:
            return {"Error": [{"Message": "Closed period", "Detail": "Books are closed"}]}
        if self.linked_to(entity, body["Id"]):
            return {"Error": [{"Message": "Transaction is linked", "code": "6000"}]}
        self.store[entity].remove(row)
        self.deleted[entity].append(
            {"Id": row["Id"], "status": "Deleted", "MetaData": {"LastUpdatedTime": self.stamp()}}
        )
        return None

    def batch(self, body: dict) -> list[dict]:
        out = []
        for item in body["BatchItemRequest"]:
            entity = next(e for e in self.store if e in item)
            body = item[entity]
            if item.get("operation") == "delete":
                fault = self.delete(entity, body)
                result = {"Fault": fault} if fault else {entity: {**body, "status": "Deleted"}}
                out.append({"bId": item["bId"], **result})
            elif self.refuse_names & {body.get("DisplayName"), body.get("DocNumber")}:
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

    @event.listens_for(engine, "connect")
    def postgres_functions(dbapi_connection, _):
        # Server defaults written for Postgres, used when rows are copied in SQL.
        dbapi_connection.create_function("gen_random_uuid", 0, lambda: uuid4().hex)

    with engine.begin() as conn:
        conn.execute(
            text("CREATE TABLE users (id CHAR(32) PRIMARY KEY, full_name TEXT, email TEXT)")
        )
    QboConnection.__table__.create(engine)
    Job.__table__.create(engine)
    AnomalyLabel.__table__.create(engine)
    Flag.__table__.create(engine)
    QboTransaction.__table__.create(engine)
    for model in (SopIndex, SopChunk, AppSetting, AiUsage, Onboarding):
        model.__table__.create(engine)
    return sessionmaker(bind=engine)


def tokens(access_in: timedelta = timedelta(hours=1)) -> Tokens:
    now = datetime.now(UTC)
    return Tokens("access-0", now + access_in, "refresh-0", now + timedelta(days=100))


def save(sessions, t: Tokens) -> None:
    with sessions() as db:
        connection.save(
            db, SETTINGS, realm_id=REALM, company_name="Sandbox Co", tokens=t, connected_by=None
        )
        db.commit()


def headers(access: str = "admin") -> dict:
    """What the Next.js proxy adds for a signed-in user."""
    return {"X-Internal-Secret": "test-secret", "X-User-Id": str(uuid4()), "X-User-Access": access}
