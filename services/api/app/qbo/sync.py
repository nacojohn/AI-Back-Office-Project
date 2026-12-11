"""Reading QuickBooks back into the app (docs/upload.md, batch 2f).

The cache (`qbo_transactions`) holds a copy of every transaction of the six types the
upload writes. It is filled two ways:

- **Changes only:** one change data capture request returns everything created,
  changed or deleted since the last sync. The normal path, and the one QuickBooks
  webhooks will use in Phase 6.
- **Full load:** every record, a page of 1,000 at a time. Used for the first sync,
  when the last one is older than change data capture reaches back (30 days), when
  a type has more changes than one answer holds (1,000), or when asked for. Cached
  rows it does not see are marked deleted, so it also repairs the cache.

It only reads from QuickBooks. Like the upload, it runs as a background task."""

import logging
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from itertools import batched
from uuid import UUID

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.db.models import Job, QboTransaction
from app.qbo import connection
from app.qbo.client import CDC_LIMIT, PAGE_SIZE, QboClient
from app.qbo.connection import NotConnected, connected_client
from app.uploads.job import EXPECTED, STOPPED, _aware, active_job, job_updater

log = logging.getLogger(__name__)

KIND = "sync"
# The QuickBooks types the upload writes, and what the template calls them.
TEMPLATE_TYPE = {
    "Bill": "Bill",
    "BillPayment": "BillPayment",
    "Purchase": "Expense",
    "Invoice": "Invoice",
    "Payment": "Payment",
    "Deposit": "Deposit",
}
ENTITIES = tuple(TEMPLATE_TYPE)
# Change data capture reaches back 30 days; a day's margin.
CDC_WINDOW = timedelta(days=29)
# The next sync starts this far before this one did: covers a difference between
# this server's clock and Intuit's, and records saved while this sync was reading.
OVERLAP = timedelta(minutes=5)
FULL_REASONS = {
    "asked": "asked for",
    "first": "first sync",
    "stale": "last sync over 29 days ago",
    "too_many": "more changes than one answer holds",
}

NOTE_FIELD = re.compile(r"(TXN_ID|ENTERED_BY|APPROVED_BY):\s*([^|]*)")
METHODS = {"CreditCard": "Card", "Check": "Check", "Cash": "Cash"}


# Reading one QuickBooks record


def parse_note(note: str | None) -> tuple[str | None, str | None, list[str]]:
    """(txn_id, entered_by, approved_by) from a private note such as
    `TXN_ID: KL-000101 | ENTERED_BY: Luis Ortega | APPROVED_BY: A. Okafor; D. Whitaker`."""
    found = {k: v.strip() for k, v in NOTE_FIELD.findall(note or "")}
    approved = [n.strip() for n in found.get("APPROVED_BY", "").split(";") if n.strip()]
    return found.get("TXN_ID") or None, found.get("ENTERED_BY") or None, approved


def _date(value) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10]) if value else None
    except ValueError:
        return None


def _time(value) -> datetime | None:
    try:
        return _aware(datetime.fromisoformat(str(value))) if value else None
    except ValueError:
        return None


def _money(value) -> Decimal | None:
    try:
        return Decimal(str(value)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return None


# A bill's LinkedTxn names its payment by how it was paid; the cache keeps it under
# the entity it is read from, so a link can be looked up (found in Phase 5 on dev).
LINK_ENTITY = {"BillPaymentCheck": "BillPayment", "BillPaymentCreditCard": "BillPayment"}


def link_entity(txn_type: str | None) -> str | None:
    """The cached type a link points at: "BillPaymentCheck" is a "BillPayment"."""
    return LINK_ENTITY.get(txn_type or "", txn_type)


def _amount(obj: dict) -> Decimal | None:
    if obj.get("TotalAmt") is not None:
        return _money(obj["TotalAmt"])
    amounts = [line.get("Amount") for line in obj.get("Line") or [] if "Amount" in line]
    return _money(sum(Decimal(str(a)) for a in amounts)) if amounts else None


def _party(entity: str, obj: dict) -> tuple[str | None, dict]:
    if entity in ("Bill", "BillPayment"):
        return "Vendor", obj.get("VendorRef") or {}
    if entity in ("Invoice", "Payment"):
        return "Customer", obj.get("CustomerRef") or {}
    if entity == "Purchase":
        ref = obj.get("EntityRef") or {}
        return ref.get("type") or ("Vendor" if ref else None), ref
    for line in obj.get("Line") or []:  # Deposit: the customer is on the line
        ref = (line.get("DepositLineDetail") or {}).get("Entity") or {}
        if ref:
            return ref.get("type") or "Customer", ref
    return None, {}


def _category(obj: dict) -> str | None:
    for line in obj.get("Line") or []:
        detail = line.get("AccountBasedExpenseLineDetail")
        if detail:
            return (detail.get("AccountRef") or {}).get("name")
    return None


def _method(obj: dict) -> str | None:
    named = (obj.get("PaymentMethodRef") or {}).get("name")
    return named or METHODS.get(obj.get("PayType") or obj.get("PaymentType") or "")


def _linked(obj: dict) -> list[dict]:
    """Records this one is linked to: a payment's bill or invoice, a bill's payments."""
    out: list[dict] = []
    links = list(obj.get("LinkedTxn") or [])
    for line in obj.get("Line") or []:
        links.extend(line.get("LinkedTxn") or [])
    for link in links:
        item = {"type": link_entity(link.get("TxnType")), "id": str(link.get("TxnId"))}
        if link.get("TxnId") and item not in out:
            out.append(item)
    return out


def fields(entity: str, obj: dict) -> dict:
    """The cached columns for one QuickBooks record."""
    txn_id, entered_by, approved_by = parse_note(obj.get("PrivateNote"))
    party_type, ref = _party(entity, obj)
    meta = obj.get("MetaData") or {}
    return {
        "txn_id": txn_id,
        "txn_date": _date(obj.get("TxnDate")),
        "due_date": _date(obj.get("DueDate")),
        "doc_number": obj.get("DocNumber") or None,
        "party_type": party_type,
        "party_id": ref.get("value"),
        "party_name": ref.get("name"),
        "category": _category(obj) if entity in ("Bill", "Purchase") else None,
        "amount": _amount(obj),
        "payment_method": _method(obj),
        "entered_by": entered_by,
        "approved_by": approved_by,
        "linked": _linked(obj),
        "sync_token": obj.get("SyncToken"),
        "qbo_created_at": _time(meta.get("CreateTime")),
        "qbo_updated_at": _time(meta.get("LastUpdatedTime")),
        "data": obj,
    }


# The sync


@dataclass
class SyncOutcome:
    mode: str = "changes"  # changes | full
    reason: str | None = None  # why a full load (FULL_REASONS)
    added: Counter = field(default_factory=Counter)  # by QuickBooks type
    updated: Counter = field(default_factory=Counter)
    deleted: Counter = field(default_factory=Counter)
    unchanged: int = 0
    cached: int = 0  # transactions in the cache afterwards, not counting deleted ones

    @property
    def changed(self) -> int:
        return sum((self.added + self.updated + self.deleted).values())

    def as_dict(self) -> dict:
        return {
            "mode": self.mode,
            "reason": self.reason,
            "added": sum(self.added.values()),
            "updated": sum(self.updated.values()),
            "deleted": sum(self.deleted.values()),
            "unchanged": self.unchanged,
            "added_by_type": dict(self.added),
            "updated_by_type": dict(self.updated),
            "deleted_by_type": dict(self.deleted),
            "cached": self.cached,
        }

    def summary(self) -> str:
        if self.mode == "full":
            text = f"Full load ({FULL_REASONS.get(self.reason or '', self.reason)}): "
            text += f"{self.cached:,} transactions cached"
            if self.deleted:
                text += f", {sum(self.deleted.values()):,} marked deleted"
            return text + "."
        if not self.changed:
            return "No changes since the last sync."
        added, updated = sum(self.added.values()), sum(self.updated.values())
        deleted = sum(self.deleted.values())
        return f"{added:,} added, {updated:,} changed, {deleted:,} deleted."


class Syncer:
    def __init__(
        self,
        client: QboClient,
        sessions: sessionmaker,
        *,
        progress: Callable[[int, int], None] = lambda done, total: None,
        status: Callable[[str], None] = lambda message: None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ):
        self.client = client
        self.sessions = sessions
        self.progress = progress
        self.status = status
        self.now = now
        self.outcome = SyncOutcome()
        self.done = 0
        self.total = 0

    def run(self, full: bool = False) -> SyncOutcome:
        started = self.now()
        with self.sessions() as db:
            row = connection.load(db)
            if row is None:
                raise NotConnected("QuickBooks is not connected.")
            realm, since = row.realm_id, row.synced_through
        since = _aware(since) if since else None

        reason = (
            "asked"
            if full
            else "first"
            if since is None
            else "stale"
            if started - since > CDC_WINDOW
            else None
        )
        if reason is None:
            self.status("Reading changes from QuickBooks")
            changes = self.client.changes(ENTITIES, since)
            if any(len(rows) >= CDC_LIMIT for rows in changes.values()):
                reason = "too_many"
            else:
                self._changes(changes)
        if reason:
            self.outcome.mode, self.outcome.reason = "full", reason
            self.status("Reading every transaction from QuickBooks")
            self._full()

        with self.sessions() as db:
            self.outcome.cached = db.scalar(
                select(func.count())
                .select_from(QboTransaction)
                .where(QboTransaction.deleted_at.is_(None))
            )
            row = connection.load(db)
            # Not when the company was disconnected or changed meanwhile.
            if row is not None and row.realm_id == realm:
                row.synced_through = started - OVERLAP
            db.commit()
        return self.outcome

    def _changes(self, changes: dict[str, list[dict]]) -> None:
        self.total = sum(len(rows) for rows in changes.values())
        self.progress(0, self.total)
        for entity in ENTITIES:
            if changes.get(entity):
                self._store(entity, changes[entity])

    def _full(self) -> None:
        self.done = 0
        self.total = sum(
            int(self.client.query(f"SELECT COUNT(*) FROM {e}").get("totalCount", 0))
            for e in ENTITIES
        )
        self.progress(0, self.total)
        for entity in ENTITIES:
            seen: set[str] = set()
            for page in batched(self.client.query_all(entity), PAGE_SIZE):
                seen.update(str(obj["Id"]) for obj in page)
                self._store(entity, list(page))
            self._missing(entity, seen)

    def _store(self, entity: str, objs: list[dict]) -> None:
        now = self.now()
        with self.sessions() as db:
            existing = self._existing(db, entity, [str(o["Id"]) for o in objs])
            for obj in objs:
                qbo_id = str(obj["Id"])
                row = existing.get(qbo_id)
                if obj.get("status") == "Deleted":
                    if row is not None and row.deleted_at is None:
                        when = _time((obj.get("MetaData") or {}).get("LastUpdatedTime"))
                        row.deleted_at = when or now
                        self.outcome.deleted[entity] += 1
                    else:
                        self.outcome.unchanged += 1
                    continue
                values = fields(entity, obj)
                if row is None:
                    row = QboTransaction(qbo_type=entity, qbo_id=qbo_id, **values)
                    db.add(row)
                    existing[qbo_id] = row
                    self.outcome.added[entity] += 1
                elif (
                    row.deleted_at is None
                    and row.sync_token == values["sync_token"]
                    and _same_time(row.qbo_updated_at, values["qbo_updated_at"])
                ):
                    self.outcome.unchanged += 1
                else:
                    for name, value in values.items():
                        setattr(row, name, value)
                    row.deleted_at = None
                    self.outcome.updated[entity] += 1
            db.commit()
        self.done += len(objs)
        self.progress(self.done, max(self.total, self.done))

    def _missing(self, entity: str, seen: set[str]) -> None:
        """After a full load: cached rows QuickBooks no longer has were deleted there."""
        now = self.now()
        with self.sessions() as db:
            rows = db.scalars(
                select(QboTransaction).where(
                    QboTransaction.qbo_type == entity, QboTransaction.deleted_at.is_(None)
                )
            )
            for row in rows:
                if row.qbo_id not in seen:
                    row.deleted_at = now
                    self.outcome.deleted[entity] += 1
            db.commit()

    @staticmethod
    def _existing(db: Session, entity: str, ids: list[str]) -> dict[str, QboTransaction]:
        rows = db.scalars(
            select(QboTransaction).where(
                QboTransaction.qbo_type == entity, QboTransaction.qbo_id.in_(ids)
            )
        )
        return {r.qbo_id: r for r in rows}


def _same_time(a: datetime | None, b: datetime | None) -> bool:
    if a is None or b is None:
        return a is b
    return _aware(a) == _aware(b)


# The job


def new_job(db: Session, started_by: UUID | None, result: dict | None = None) -> Job:
    job = Job(
        kind=KIND,
        status="queued",
        progress_done=0,
        progress_total=0,
        message="Waiting to start",
        result=result or {},
        started_by=started_by,
    )
    db.add(job)
    db.commit()
    return job


def blocking_job(db: Session) -> Job | None:
    """A sync, scan (which syncs first) or reset still running: any of them would make
    a second sync wrong."""
    return active_job(db, (KIND, "scan", "reset"))


def run_sync(
    job_id: UUID,
    sessions: sessionmaker,
    settings: Settings,
    http: httpx.Client,
    full: bool = False,
) -> None:
    update = job_updater(sessions, job_id)
    try:
        update(status="running", message="Connecting to QuickBooks")
        syncer = Syncer(
            connected_client(sessions, settings, http),
            sessions,
            progress=lambda done, total: update(progress_done=done, progress_total=total),
            status=lambda message: update(message=message),
        )
        outcome = syncer.run(full)
    except EXPECTED as e:
        update(status="failed", message=str(e))
        return
    except Exception:
        log.exception("sync job %s failed", job_id)
        update(status="failed", message=STOPPED[KIND])
        return
    update(status="done", message=outcome.summary(), result=outcome.as_dict())


def sync_after_upload(
    upload_id: UUID, sessions: sessionmaker, settings: Settings, http: httpx.Client
) -> None:
    """Runs after an upload's background task, so the cache is current before the
    scan. Skipped when the upload failed or a sync or reset is already running."""
    with sessions() as db:
        upload = db.get(Job, upload_id)
        if upload is None or upload.status != "done" or blocking_job(db):
            return
        job = new_job(db, upload.started_by, {"after_upload": str(upload_id)})
        job_id = job.id
    run_sync(job_id, sessions, settings, http)
