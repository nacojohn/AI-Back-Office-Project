"""QuickBooks Online Accounting API client.

Limits (per company): 500 requests a minute and 40 batch requests a minute, with up
to 30 operations in a batch. The client paces itself under both, retries 429s and
503s with backoff, and refreshes the access token once on a 401.

Only the upload and reset jobs (and the setup they need) may write. Everything else
must stick to `query` and `read`."""

import random
import threading
import time
from collections.abc import Callable, Iterable, Iterator
from datetime import datetime
from functools import lru_cache
from typing import Any

import httpx

BASE_URLS = {
    "sandbox": "https://sandbox-quickbooks.api.intuit.com",
    "production": "https://quickbooks.api.intuit.com",
}
MINOR_VERSION = "75"
BATCH_SIZE = 30
PAGE_SIZE = 1000
CDC_LIMIT = 1000  # records per entity in one change data capture answer
MAX_ATTEMPTS = 6
TIMEOUT = httpx.Timeout(60.0)
BUSY = "QuickBooks is busy. Try again in a few minutes."

TokenProvider = Callable[[bool], str]  # (force_refresh) -> access token


class QboError(Exception):
    """QuickBooks refused a request. `errors` holds Intuit's fault entries."""

    def __init__(self, message: str, status: int = 0, errors: list[dict] | None = None):
        super().__init__(message)
        self.status = status
        self.errors = errors or []

    @property
    def codes(self) -> set[str]:
        return {str(e.get("code", "")) for e in self.errors}


def fault_message(fault: dict) -> str:
    errors = fault.get("Error") or []
    parts = [str(e.get("Detail") or e.get("Message") or "") for e in errors]
    return "; ".join(p for p in parts if p) or str(fault.get("type", "Unknown fault"))


class Pacer:
    """Spaces calls evenly so no more than `per_minute` start in any minute."""

    def __init__(
        self,
        per_minute: float,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.interval = 60.0 / per_minute
        self.clock = clock
        self.sleep = sleep
        self._next = 0.0
        self._lock = threading.Lock()

    def wait(self) -> None:
        with self._lock:
            now = self.clock()
            start = max(now, self._next)
            self._next = start + self.interval
        if start > now:
            self.sleep(start - now)


@lru_cache
def get_http() -> httpx.Client:
    """One pooled HTTP client for Intuit, shared by requests in this process."""
    return httpx.Client(follow_redirects=False)


def quote(value: str) -> str:
    """A string literal for a QuickBooks query."""
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


# Shared by every client in this process, with a margin under Intuit's limits.
REQUESTS = Pacer(450)
BATCHES = Pacer(36)


class QboClient:
    def __init__(
        self,
        http: httpx.Client,
        realm_id: str,
        environment: str,
        tokens: TokenProvider,
        *,
        requests: Pacer | None = None,
        batches: Pacer | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.http = http
        self.base = f"{BASE_URLS[environment]}/v3/company/{realm_id}"
        self.tokens = tokens
        self.requests = requests or REQUESTS
        self.batches = batches or BATCHES
        self.sleep = sleep

    # Reads

    def query(self, statement: str) -> dict:
        """One page of a query: the QueryResponse object."""
        body = self._send("GET", "/query", params={"query": statement})
        return body.get("QueryResponse", {})

    def query_all(self, entity: str, where: str = "") -> Iterator[dict]:
        """Every row of `entity` matching `where`, a page at a time."""
        start = 1
        while True:
            clause = f" WHERE {where}" if where else ""
            page = self.query(
                f"SELECT * FROM {entity}{clause} STARTPOSITION {start} MAXRESULTS {PAGE_SIZE}"
            )
            rows = page.get(entity, [])
            yield from rows
            if len(rows) < PAGE_SIZE:
                return
            start += PAGE_SIZE

    def changes(self, entities: Iterable[str], since: datetime) -> dict[str, list[dict]]:
        """Change data capture: every record of these entities created, changed or
        deleted since `since` (at most 30 days back). A deleted record comes back as
        its Id with "status": "Deleted". QuickBooks returns at most CDC_LIMIT records
        per entity, with no paging."""
        entities = list(entities)
        body = self._send(
            "GET",
            "/cdc",
            params={
                "entities": ",".join(entities),
                "changedSince": since.isoformat(timespec="seconds"),
            },
        )
        out: dict[str, list[dict]] = {e: [] for e in entities}
        for response in body.get("CDCResponse") or []:
            for page in response.get("QueryResponse") or []:
                for entity in entities:
                    out[entity].extend(page.get(entity) or [])
        return out

    def read(self, entity: str, entity_id: str) -> dict:
        body = self._send("GET", f"/{entity.lower()}/{entity_id}")
        return body[entity]

    def company_info(self) -> dict:
        return self.query("SELECT * FROM CompanyInfo")["CompanyInfo"][0]

    # Writes (upload, reset and setup only)

    def create(self, entity: str, data: dict) -> dict:
        body = self._send("POST", f"/{entity.lower()}", json=data)
        return body[entity]

    def update(self, entity: str, data: dict, *, sparse: bool = True) -> dict:
        """`data` needs Id and SyncToken. A sparse update sends only the fields to
        change; a full update (needed for accounts) sends the whole object."""
        body = self._send("POST", f"/{entity.lower()}", json={**data, "sparse": sparse})
        return body[entity]

    def batch(self, items: Iterable[dict]) -> list[dict]:
        """Runs operations in batches of 30. Each item is a BatchItemRequest such as
        {"bId": "1", "operation": "create", "Vendor": {...}}. Returns the
        BatchItemResponse entries in order; a failed item carries a "Fault"."""
        items = list(items)
        out: list[dict] = []
        for i in range(0, len(items), BATCH_SIZE):
            chunk = items[i : i + BATCH_SIZE]
            body = self._send("POST", "/batch", json={"BatchItemRequest": chunk}, batch=True)
            by_id = {r.get("bId"): r for r in body.get("BatchItemResponse", [])}
            missing = {"Fault": {"Error": [{"Message": "No response for this item"}]}}
            out.extend(by_id.get(item["bId"], {"bId": item["bId"], **missing}) for item in chunk)
        return out

    # Transport

    def _send(
        self,
        method: str,
        path: str,
        *,
        params: dict | None = None,
        json: Any = None,
        batch: bool = False,
    ) -> dict:
        refreshed = False
        for attempt in range(MAX_ATTEMPTS):
            (self.batches if batch else self.requests).wait()
            if batch:
                self.requests.wait()  # a batch also counts as a request
            token = self.tokens(False)
            try:
                resp = self.http.request(
                    method,
                    self.base + path,
                    params={**(params or {}), "minorversion": MINOR_VERSION},
                    json=json,
                    headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
                    timeout=TIMEOUT,
                )
            except httpx.TransportError as e:
                # A write that timed out may have landed, so only reads are retried.
                if method == "GET" and attempt < MAX_ATTEMPTS - 1:
                    self.sleep(self._backoff(attempt))
                    continue
                raise QboError(f"Could not reach QuickBooks: {e.__class__.__name__}") from None

            if resp.status_code == 401 and not refreshed:
                self.tokens(True)
                refreshed = True
                continue
            # 429: throttled, nothing was done. 503: not processed. Other 5xx on a
            # write may have landed, so only reads retry those.
            retry = resp.status_code in (429, 503) or (
                method == "GET" and resp.status_code in (500, 502, 504)
            )
            if retry and attempt < MAX_ATTEMPTS - 1:
                self.sleep(self._retry_after(resp) or self._backoff(attempt))
                continue
            if resp.status_code in (429, 503):
                raise QboError(BUSY, status=resp.status_code)
            return self._parse(resp)
        # Only reached when a 401 came on the last attempt.
        raise QboError("QuickBooks refused the access token. Connect QuickBooks again.", 401)

    @staticmethod
    def _backoff(attempt: int) -> float:
        return min(60.0, 2.0 * 2**attempt) + random.uniform(0, 1)

    @staticmethod
    def _retry_after(resp: httpx.Response) -> float | None:
        value = resp.headers.get("retry-after", "")
        return min(float(value), 120.0) if value.isdigit() else None

    @staticmethod
    def _parse(resp: httpx.Response) -> dict:
        try:
            body = resp.json()
        except ValueError:
            body = {}
        if not isinstance(body, dict):
            body = {}
        fault = body.get("Fault") or body.get("fault")
        if resp.is_success and not fault:
            return body
        if fault:
            errors = fault.get("Error") or fault.get("error") or []
            raise QboError(fault_message({"Error": errors}), resp.status_code, errors)
        intuit_tid = resp.headers.get("intuit_tid", "")
        suffix = f" (intuit_tid {intuit_tid})" if intuit_tid else ""
        raise QboError(f"QuickBooks answered {resp.status_code}{suffix}", resp.status_code)
