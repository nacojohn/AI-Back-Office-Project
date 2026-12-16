"""The MCP server's reads (docs/mcp.md): plain functions of a session, built on the API's
own query code, with results kept small enough for a model's context. None of them
writes, calls QuickBooks or asks a model to write anything."""

import calendar
from collections import defaultdict
from datetime import date
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import Flag, QboTransaction, SopChunk
from app.detection.catalog import CHECKS, SEVERITY_ORDER
from app.llm import encoders
from app.qbo.sync import TEMPLATE_TYPE
from app.rag.index import active_index
from app.rag.search import SECTION_NUMBER, search
from app.routers.flags import Severity, detail, inbox_order, summary
from app.routers.transactions import like_pattern, open_flags_of
from mcp_server.config import get_mcp_settings
from mcp_server.embed import Embed

SECTION_CHARS = 1500  # one SOP section
SOP_CHARS = 12000  # a whole SOP
REASON_CHARS = 400
MAX_ROWS = 50
NO_INDEX = "There is no active SOP index yet. An Admin must run a resync in the app first."

BRIEF = ("id", "title", "rule_id", "severity", "type", "txn_id", "date", "party", "amount", "sop")
SHOWN_DETAILS = {"title", "reason", "txn_id", "date", "party", "amount"}


def trim(text: str | None, limit: int) -> str | None:
    if text is None:
        return None
    text = text.strip()
    return text if len(text) <= limit else text[:limit].rstrip() + " … [trimmed]"


def _brief(flag_view: dict) -> dict:
    """A flag in a list: what it is, where, and which SOP it cites."""
    out = {k: flag_view.get(k) for k in BRIEF}
    out["reason"] = trim(flag_view.get("reason"), REASON_CHARS)
    return out


# Flags


def open_flags(db: Session, severity: Severity | None, limit: int) -> dict:
    """Open flags in the inbox's order: High first, then the newest transaction."""
    query = select(Flag).where(Flag.status == "open")
    if severity:
        query = query.where(Flag.severity == severity)
    flags = sorted(db.scalars(query), key=inbox_order)
    if not flags:
        which = f"{severity} " if severity else ""
        return {"total_open": 0, "flags": [], "message": f"There are no open {which}flags."}
    shown = [_brief(summary(f)) for f in flags[:limit]]
    return {"total_open": len(flags), "shown": len(shown), "flags": shown}


def flag(db: Session, flag_id: UUID) -> dict:
    """One flag as its page in the app shows it, trimmed."""
    found = db.get(Flag, flag_id)
    if found is None:
        return {
            "found": False,
            "message": f"No flag has the id {flag_id}. list_open_flags gives the ids.",
        }
    full = detail(db, found)
    cited = []
    for c in full["citations"]:
        section = {k: c[k] for k in ("tag", "title", "section", "link")}
        section["text"] = trim(c["text"], SECTION_CHARS)
        if c["text"] is None:
            section["note"] = "This section is not in the active SOP index."
        cited.append(section)
    explanation = full["explanation"]
    out = {
        "found": True,
        **_brief(full),
        "status": full["status"],
        "method": full["method"],
        "reason": full["reason"],
        "numbers": {k: v for k, v in full["details"].items() if k not in SHOWN_DETAILS},
        "transaction": full["record"],
        "related_transactions": full["related"][:10],
        "cited_sop_sections": cited,
        "other_flags_on_this_transaction": full["other_flags"],
        "review_note": full["review_note"],
        "reviewed_by": full["reviewed_by"],
    }
    if explanation:
        out["explanation"] = {
            "text": explanation["text"],
            "next_steps": explanation["steps"],
            "from_current_sop_index": explanation["current"],
            "written_by": explanation["model"],
        }
    else:
        out["explanation"] = None
        out["explanation_note"] = (
            "No explanation has been written yet. Opening the flag in the app writes one."
        )
    return out


def flag_counts(db: Session) -> dict:
    """Open flags by severity and by type. A type can appear at two severities (a
    budget overrun over 125% is High)."""
    rows = db.execute(
        select(Flag.severity, Flag.rule_id, func.count())
        .where(Flag.status == "open")
        .group_by(Flag.severity, Flag.rule_id)
    ).all()
    by_severity = {"high": 0, "medium": 0, "low": 0}
    by_type = []
    for severity, rule_id, n in rows:
        by_severity[severity] = by_severity.get(severity, 0) + n
        check = CHECKS.get(rule_id)
        by_type.append(
            {
                "type": rule_id,
                "title": check.title if check else rule_id,
                "severity": severity,
                "open": n,
                "sop": check.sop if check else None,
            }
        )
    by_type.sort(key=lambda t: (SEVERITY_ORDER.get(t["severity"], 9), -t["open"], t["type"]))
    return {"open_total": sum(by_severity.values()), "by_severity": by_severity, "by_type": by_type}


def month_flags(db: Session, month: str, limit: int = 40) -> tuple[list[dict], int]:
    """Open flags on transactions dated in `month` ("2026-11"), in the inbox's order,
    and how many there are in all."""
    flags = [
        f
        for f in db.scalars(select(Flag).where(Flag.status == "open"))
        if str((f.details or {}).get("date") or "").startswith(month)
    ]
    flags.sort(key=inbox_order)
    return [_brief(summary(f)) for f in flags[:limit]], len(flags)


# SOPs


def sop_search(db: Session, question: str, top_k: int, embed: Embed) -> dict:
    """The SOP sections closest to the question, as the assistant finds them."""
    index = active_index(db)
    if index is None:
        return {"question": question, "sections": [], "message": NO_INDEX}
    hits = search(db, index, embed(index.encoder, question), top_k)
    if not hits:
        return {"question": question, "sections": [], "message": "The SOP index is empty."}
    weak = hits[0].distance > encoders.refuse_distance(index.encoder, get_mcp_settings())
    out = {
        "question": question,
        "weak_match": weak,
        "sections": [
            {
                "sop_code": h.code,
                "title": h.title,
                "section": h.section,
                "cite": h.tag,
                "text": trim(h.text, SECTION_CHARS),
                "link": h.link,
                "distance": round(h.distance, 3),
            }
            for h in hits
        ],
    }
    if weak:
        out["message"] = (
            "Even the closest section is far from the question, so the SOPs probably "
            "don't cover it. Say so rather than answering from these sections."
        )
    return out


def sop_list(db: Session) -> list[dict]:
    """Every SOP in the active index: code, title, link and number of sections."""
    index = active_index(db)
    if index is None:
        return []
    rows = db.execute(
        select(SopChunk.sop_code, SopChunk.doc_title, SopChunk.doc_link, func.count())
        .where(SopChunk.index_id == index.id, SopChunk.sop_code.is_not(None))
        .group_by(SopChunk.sop_code, SopChunk.doc_title, SopChunk.doc_link)
        .order_by(SopChunk.sop_code)
    ).all()
    return [{"code": c, "title": t, "link": link, "sections": n} for c, t, link, n in rows]


def _section_number(section: str | None) -> int:
    m = SECTION_NUMBER.match(section or "")
    return int(m.group(1)) if m else 10**6


def sop_document(db: Session, code: str) -> str | None:
    """One SOP as Markdown, section by section; None if the index has no such code."""
    index = active_index(db)
    if index is None:
        return None
    chunks = db.scalars(
        select(SopChunk).where(SopChunk.index_id == index.id, SopChunk.sop_code == code)
    ).all()
    if not chunks:
        return None
    # A long section may be split in chunks: keep their stored order within it.
    ordered = [
        c for _, c in sorted(enumerate(chunks), key=lambda p: (_section_number(p[1].section), p[0]))
    ]
    first = ordered[0]
    heading = first.doc_title if code in first.doc_title else f"{code}: {first.doc_title}"
    parts = [f"# {heading}", f"Source: {first.doc_link}" if first.doc_link else ""]
    previous = None
    for c in ordered:
        if c.section and c.section != previous:
            parts.append(f"## {c.section}")
            previous = c.section
        parts.append(c.content.strip())
    return trim("\n\n".join(p for p in parts if p), SOP_CHARS)


# Vendors


def _today() -> date:  # replaced in tests
    return date.today()


def months_back(today: date, months: int) -> date:
    year, month = today.year, today.month - months
    while month <= 0:
        month += 12
        year -= 1
    return date(year, month, min(today.day, calendar.monthrange(year, month)[1]))


def _money(value: Decimal | None) -> str | None:
    return f"{value:.2f}" if value is not None else None


def vendor_history(db: Session, vendor: str, months: int, today: date | None = None) -> dict:
    """Transactions whose party name contains `vendor`, from `months` months ago to
    today, newest first, with totals by name and type and the open flags on each."""
    T = QboTransaction
    vendor = vendor.strip()
    since = months_back(today or _today(), months)
    match = (T.deleted_at.is_(None), T.party_name.ilike(like_pattern(vendor), escape="\\"))
    rows = db.scalars(
        select(T)
        .where(*match, T.txn_date >= since)
        .order_by(T.txn_date.desc(), T.qbo_type, T.qbo_id.desc())
    ).all()
    out: dict = {"vendor": vendor, "since": since.isoformat()}
    if not rows:
        latest = db.execute(
            select(T.party_name, T.txn_date).where(*match).order_by(T.txn_date.desc()).limit(1)
        ).first()
        if latest is None:
            out["message"] = f'No vendor or customer name contains "{vendor}".'
        else:
            out["message"] = (
                f'No transactions with "{vendor}" since {since.isoformat()}. The latest is '
                f"{latest.party_name} on {latest.txn_date.isoformat()}; ask for more months."
            )
        return {**out, "totals": [], "transactions": []}

    totals: dict[tuple[str, str], dict] = defaultdict(lambda: {"count": 0, "amount": Decimal(0)})
    for r in rows:
        t = totals[(r.party_name, TEMPLATE_TYPE.get(r.qbo_type, r.qbo_type))]
        t["count"] += 1
        t["amount"] += r.amount or 0
    shown = rows[:MAX_ROWS]
    flags = open_flags_of(db, shown)
    return {
        **out,
        "total_transactions": len(rows),
        "shown": len(shown),
        # By type, since a bill and the payment of it are the same money twice.
        "totals": [
            {"party": party, "type": kind, "count": t["count"], "amount": _money(t["amount"])}
            for (party, kind), t in sorted(totals.items())
        ],
        "transactions": [
            {
                "type": TEMPLATE_TYPE.get(r.qbo_type, r.qbo_type),
                "txn_id": r.txn_id,
                "date": r.txn_date.isoformat() if r.txn_date else None,
                "party": r.party_name,
                "category": r.category,
                "amount": _money(r.amount),
                "ref_no": r.doc_number,
                "payment_method": r.payment_method,
                "entered_by": r.entered_by,
                "approved_by": r.approved_by or [],
                "open_flags": flags.get((r.qbo_type, r.qbo_id), []),
            }
            for r in shown
        ],
    }
