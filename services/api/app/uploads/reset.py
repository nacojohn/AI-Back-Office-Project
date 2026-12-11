"""The reset job (docs/upload.md, "Reset"): deletes every transaction in the connected
QuickBooks company, and the app's flags and answer-key labels.

Vendors, customers, accounts, items and payment methods stay: QuickBooks can't delete
them (only make them inactive), and the next upload reuses them. Like the upload, it
runs as a background task in the service; if it stops, running it again deletes what
is left."""

import logging
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import UUID

import httpx
from sqlalchemy import delete
from sqlalchemy.orm import sessionmaker

from app.config import Settings
from app.db.models import AnomalyLabel, Flag, Job
from app.qbo.client import BATCH_SIZE, QboClient, QboError, fault_message
from app.qbo.connection import connected_client
from app.uploads.job import EXPECTED, STOPPED

log = logging.getLogger(__name__)

KIND = "reset"
CONFIRM = "CLEAR"
# Every transaction type, deleted in this order so a record goes before the ones it
# links to: deposits before the payments they hold, payments and credits before the
# bills and invoices they apply to, invoices before the estimates they came from.
ORDER = (
    "Deposit",
    "Payment",
    "BillPayment",
    "CreditCardPayment",
    "RefundReceipt",
    "CreditMemo",
    "SalesReceipt",
    "Transfer",
    "Purchase",
    "VendorCredit",
    "JournalEntry",
    "TimeActivity",
    "Bill",
    "Invoice",
    "Estimate",
    "PurchaseOrder",
)
# A delete refused because of a link is tried again in the next pass, once what it
# links to is gone.
MAX_PASSES = 3
MAX_FAILURES = 50


@dataclass
class ResetOutcome:
    deleted: Counter = field(default_factory=Counter)  # by QuickBooks entity
    failed: int = 0
    failures: list[dict] = field(default_factory=list)
    passes: int = 0

    def as_dict(self) -> dict:
        return {
            "deleted": sum(self.deleted.values()),
            "deleted_by_type": dict(self.deleted),
            "failed": self.failed,
            "failures": self.failures,
            "passes": self.passes,
        }


class Resetter:
    def __init__(self, client: QboClient, progress: Callable[[int], None] = lambda done: None):
        self.client = client
        self.progress = progress
        self.outcome = ResetOutcome()

    def count(self) -> int:
        """Transactions in the company, for the progress bar."""
        return sum(
            int(self.client.query(f"SELECT COUNT(*) FROM {entity}").get("totalCount", 0))
            for entity in ORDER
        )

    def run(self) -> ResetOutcome:
        refused: dict[tuple[str, str], dict] = {}
        for number in range(1, MAX_PASSES + 1):
            self.outcome.passes = number
            before = sum(self.outcome.deleted.values())
            refused = {}
            for entity in ORDER:
                rows = list(self.client.query_all(entity))
                for i in range(0, len(rows), BATCH_SIZE):
                    refused.update(self._delete(entity, rows[i : i + BATCH_SIZE]))
            if not refused or sum(self.outcome.deleted.values()) == before:
                break
        self.outcome.failed = len(refused)
        self.outcome.failures = list(refused.values())[:MAX_FAILURES]
        return self.outcome

    def _delete(self, entity: str, rows: list[dict]) -> dict[tuple[str, str], dict]:
        """Deletes one batch; returns the rows QuickBooks refused, with its reason."""
        requests = [
            {
                "bId": f"{entity}-{r['Id']}",
                "operation": "delete",
                entity: {"Id": r["Id"], "SyncToken": r["SyncToken"]},
            }
            for r in rows
        ]
        try:
            responses = self.client.batch(requests)
        except QboError as e:
            responses = [{"Fault": {"Error": [{"Message": str(e)}]}} for _ in rows]
        refused = {}
        for r, resp in zip(rows, responses, strict=True):
            if "Fault" in resp:
                refused[(entity, r["Id"])] = {
                    "type": entity,
                    "id": r["Id"],
                    "date": r.get("TxnDate"),
                    "problem": fault_message(resp["Fault"]),
                }
            else:
                self.outcome.deleted[entity] += 1
        self.progress(sum(self.outcome.deleted.values()))
        return refused


def run_reset(job_id: UUID, sessions: sessionmaker, settings: Settings, http: httpx.Client) -> None:
    def update(result: dict | None = None, **fields) -> None:
        with sessions() as db:
            job = db.get(Job, job_id)
            for name, value in fields.items():
                setattr(job, name, value)
            if result:
                job.result = {**(job.result or {}), **result}
            job.updated_at = datetime.now(UTC)
            db.commit()

    try:
        update(status="running", message="Counting transactions in QuickBooks")
        resetter = Resetter(connected_client(sessions, settings, http))
        total = resetter.count()

        # Flags and labels point at QuickBooks records about to go, so they go first.
        # (Phase 3 adds the cached copy of QuickBooks here.)
        with sessions() as db:
            flags = db.execute(delete(Flag)).rowcount
            labels = db.execute(delete(AnomalyLabel)).rowcount
            db.commit()
        update(
            progress_total=total,
            message="Deleting transactions",
            result={"flags_deleted": flags, "labels_deleted": labels, "found": total},
        )
        resetter.progress = lambda done: update(progress_done=min(done, total))
        outcome = resetter.run()
    except EXPECTED as e:
        update(status="failed", message=str(e))
        return
    except Exception:
        log.exception("reset job %s failed", job_id)
        update(status="failed", message=STOPPED[KIND])
        return

    result = outcome.as_dict()
    message = f"{result['deleted']:,} transactions deleted"
    if outcome.failed:
        message += f", {outcome.failed:,} could not be deleted"
    update(
        status="done",
        progress_done=result["deleted"],
        progress_total=max(total, result["deleted"]),
        message=message + ".",
        result=result,
    )
