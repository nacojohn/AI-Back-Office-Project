"""A full scan (docs/detection.md): bring the cache up to date with QuickBooks, run
every check on it, and save what is new as flags. Reads QuickBooks only through the
sync; never writes to it.

A flag is kept per check and transaction: a scan never adds a second one, whatever
the first one's status, so a dismissed flag stays dismissed."""

import logging
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from uuid import UUID

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.db.models import Flag, Job, QboTransaction
from app.detection.catalog import CHECKS, LIMITS, SEVERITY_ORDER, Limits
from app.detection.rows import Book, Hit, Row, to_row
from app.detection.rules.checks import RULES
from app.detection.stats.checks import STATS
from app.qbo.connection import connected_client
from app.qbo.sync import Syncer
from app.uploads.job import EXPECTED, STOPPED, job_updater

log = logging.getLogger(__name__)

KIND = "scan"
DetectFn = Callable[[Book, Limits], Iterable[Hit]]


def all_checks() -> dict[str, DetectFn]:
    return {**RULES, **STATS}


def load_book(db: Session) -> Book:
    """Every cached transaction QuickBooks still has."""
    txns = db.scalars(select(QboTransaction).where(QboTransaction.deleted_at.is_(None)))
    return Book([r for r in (to_row(t) for t in txns) if r is not None])


def detect(
    book: Book, limits: Limits = LIMITS, checks: dict[str, DetectFn] | None = None
) -> list[Hit]:
    """Every check's findings, one per check and transaction."""
    hits: dict[tuple, Hit] = {}
    for name, check in (checks or all_checks()).items():
        for hit in check(book, limits):
            hits.setdefault((name, *hit.row.key), hit)
    return list(hits.values())


def _related(row: Row) -> dict:
    return {"type": row.qbo_type, "id": row.qbo_id, "txn_id": row.txn_id}


def to_flag(hit: Hit, trigger: str) -> Flag:
    check = CHECKS[hit.check]
    row = hit.row
    return Flag(
        rule_id=hit.check,
        qbo_txn_type=row.qbo_type,
        qbo_txn_id=row.qbo_id,
        severity=hit.severity or check.severity,
        status="open",
        trigger=trigger,
        details={
            "title": check.title,
            "reason": hit.reason,
            "method": check.method,
            "txn_id": row.txn_id,
            "date": row.date.isoformat(),
            "party": row.party,
            "amount": f"{row.amount:.2f}",
            **hit.details,
        },
        related_txn_ids=[_related(r) for r in hit.related],
        sop_citation=check.sop,
    )


@dataclass
class ScanOutcome:
    checked: int = 0  # transactions in the cache
    found: int = 0  # findings this scan, new or not
    new: Counter = field(default_factory=Counter)  # new flags by check
    new_by_severity: Counter = field(default_factory=Counter)
    already: int = 0  # findings already flagged (any status)
    sync: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "checked": self.checked,
            "found": self.found,
            "new": sum(self.new.values()),
            "new_by_check": dict(self.new),
            "new_by_severity": dict(self.new_by_severity),
            "already_flagged": self.already,
            "sync": self.sync,
        }

    def summary(self) -> str:
        new = sum(self.new.values())
        if not new:
            text = f"{self.checked:,} transactions checked, no new flags"
        else:
            parts = [
                f"{self.new_by_severity[s]} {s.title()}"
                for s in sorted(self.new_by_severity, key=SEVERITY_ORDER.get)
            ]
            text = (
                f"{self.checked:,} transactions checked, {new:,} new "
                f"flag{'s' if new != 1 else ''} ({', '.join(parts)})"
            )
        if self.already:
            text += f"; {self.already:,} already flagged"
        return text + "."


def save_flags(db: Session, hits: list[Hit], trigger: str, outcome: ScanOutcome) -> None:
    """Adds a flag for each finding not flagged before. Repeats are skipped, including
    findings already confirmed or dismissed."""
    seen = {
        tuple(key) for key in db.execute(select(Flag.rule_id, Flag.qbo_txn_type, Flag.qbo_txn_id))
    }
    for hit in sorted(hits, key=lambda h: (h.row.order, h.check)):
        key = (hit.check, *hit.row.key)
        if key in seen:
            outcome.already += 1
            continue
        flag = to_flag(hit, trigger)
        db.add(flag)
        seen.add(key)
        outcome.new[hit.check] += 1
        outcome.new_by_severity[flag.severity] += 1
    db.commit()


def scan(sessions: sessionmaker, trigger: str = "full_scan") -> ScanOutcome:
    """Runs every check on the cache as it is and saves the new flags."""
    outcome = ScanOutcome()
    with sessions() as db:
        book = load_book(db)
        outcome.checked = len(book.rows)
        hits = detect(book)
        outcome.found = len(hits)
        save_flags(db, hits, trigger, outcome)
    return outcome


def new_job(db: Session, started_by: UUID | None) -> Job:
    job = Job(
        kind=KIND,
        status="queued",
        progress_done=0,
        progress_total=2,
        message="Waiting to start",
        result={},
        started_by=started_by,
    )
    db.add(job)
    db.commit()
    return job


def run_scan(job_id: UUID, sessions: sessionmaker, settings: Settings, http: httpx.Client) -> None:
    """The scan job: sync first (changes only, or a full load when needed), then check."""
    update = job_updater(sessions, job_id)
    try:
        update(status="running", message="Reading changes from QuickBooks")
        syncer = Syncer(
            connected_client(sessions, settings, http),
            sessions,
            status=lambda message: update(message=message),
        )
        synced = syncer.run()
        update(
            progress_done=1,
            message=f"Running {len(all_checks())} checks",
            result={"sync": synced.as_dict()},
        )
        outcome = scan(sessions)
        outcome.sync = synced.as_dict()
    except EXPECTED as e:
        update(status="failed", message=str(e))
        return
    except Exception:
        log.exception("scan job %s failed", job_id)
        update(status="failed", message=STOPPED[KIND])
        return
    update(status="done", progress_done=2, message=outcome.summary(), result=outcome.as_dict())
