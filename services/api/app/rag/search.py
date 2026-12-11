"""Search of the active SOP index (docs/assistant.md, "Answers (4c)")."""

import math
import re
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import SopChunk, SopIndex

TOP = 6  # sections sent to Gemini
SECTION_NUMBER = re.compile(r"^Section\s+(\d+)\b", re.IGNORECASE)


@dataclass(frozen=True)
class Hit:
    code: str | None
    title: str
    section: str | None
    text: str
    link: str | None
    distance: float  # cosine distance: 0 is the same direction, 2 the opposite

    @property
    def tag(self) -> str:
        """How the answer cites it: "FIN-01 §3", or the title when there is no code
        or section number."""
        return cite_tag(self.code, self.title, self.section)

    def view(self) -> dict:
        return {
            "tag": self.tag,
            "code": self.code,
            "title": self.title,
            "section": self.section,
            "link": self.link,
        }


def cite_tag(code: str | None, title: str, section: str | None) -> str:
    name = code or title
    number = SECTION_NUMBER.match(section or "")
    return f"{name} §{number.group(1)}" if number else name


def _hit(c: SopChunk, distance: float) -> Hit:
    return Hit(c.sop_code, c.doc_title, c.section, c.content, c.doc_link, float(distance))


def cosine_distance(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return 1 - dot / norm if norm else 1.0


def search(db: Session, index: SopIndex, vector: list[float], k: int = TOP) -> list[Hit]:
    """The k sections of this index closest to the vector, closest first. Postgres
    uses pgvector's HNSW index; other databases (the tests' SQLite) compare in Python."""
    where = SopChunk.index_id == index.id
    if db.get_bind().dialect.name == "postgresql":
        distance = SopChunk.embedding.cosine_distance(vector)
        rows = db.execute(select(SopChunk, distance).where(where).order_by(distance).limit(k))
        return [_hit(c, d) for c, d in rows]
    scored = [
        (cosine_distance(list(c.embedding), vector), c)
        for c in db.scalars(select(SopChunk).where(where))
    ]
    scored.sort(key=lambda pair: pair[0])
    return [_hit(c, d) for d, c in scored[:k]]


def sections_of(db: Session, index: SopIndex, code: str, number: int) -> list[Hit]:
    """Every chunk of one SOP section (a long one may be split), in stored order."""
    rows = db.scalars(
        select(SopChunk).where(SopChunk.index_id == index.id, SopChunk.sop_code == code)
    )
    return [
        _hit(c, 0.0)
        for c in rows
        if (m := SECTION_NUMBER.match(c.section or "")) and int(m.group(1)) == number
    ]
