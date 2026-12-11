"""Requests to AI providers per day (ai_usage), for the Admin page and the free tier's
daily limits."""

from collections.abc import Callable
from datetime import UTC, date, datetime

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import AiUsage


def record(db: Session, provider: str, kind: str, n: int = 1, day: date | None = None) -> None:
    """Adds `n` requests to today's count (UTC) and commits."""
    day = day or datetime.now(UTC).date()
    where = (AiUsage.day == day, AiUsage.provider == provider, AiUsage.kind == kind)
    for _ in range(2):
        if db.execute(update(AiUsage).where(*where).values(requests=AiUsage.requests + n)).rowcount:
            db.commit()
            return
        db.add(AiUsage(day=day, provider=provider, kind=kind, requests=n))
        try:
            db.commit()
            return
        except IntegrityError:  # another request added today's row first
            db.rollback()


def recorder(sessions: sessionmaker, provider: str, kind: str) -> Callable[[int], None]:
    """A callback that counts `n` requests in a short transaction of its own. For
    Gemini embeddings that is the number of texts, as the free tier counts them."""

    def count(n: int = 1) -> None:
        with sessions() as db:
            record(db, provider, kind, n)

    return count


def today(db: Session) -> dict[str, dict[str, int]]:
    """Today's counts: {"gemini": {"embed": 2, "generate": 14}}."""
    rows = db.execute(
        select(AiUsage.provider, AiUsage.kind, AiUsage.requests).where(
            AiUsage.day == datetime.now(UTC).date()
        )
    )
    out: dict[str, dict[str, int]] = {}
    for provider, kind, requests in rows:
        out.setdefault(provider, {})[kind] = requests
    return out
