"""A flag's follow-up email (docs/sop-links.md, 5b).

The answer writer gets the same SOP sections and facts as the explanation, plus the
explanation itself when there is one and the reviewer's name, and drafts the one email
the SOP steps call for first: to the vendor, or to the colleague who has to act. The
app never sends it: the reviewer copies it or opens it in their email app."""

import json
import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel

from app.llm.writers import Factory
from app.rag.answer import read_tag, sections_block
from app.rag.explain import ExplainError, Progress, tries
from app.rag.search import Hit

FAILED = "The assistant couldn't draft the email. Try again in a minute."
SUBJECT_CHARS = 150
BODY_CHARS = 3000
# An SOP code such as FIN-03: internal, never in an email to a vendor.
SOP_CODE = re.compile(r"\b(?:FIN|VEN|ONB|HR|IT)-\d{1,3}\b")

SYSTEM = """You draft one follow-up email for a bookkeeper reviewing a flag that the \
company's back-office app raised on a QuickBooks transaction. The message gives SOP \
sections, each with a cite label, then the flag: what was found, the records, the \
explanation if one was written, and the reviewer who will send the email.

Choose the one email the SOP steps for this flag call for first:
- to the vendor when the SOPs say to contact the vendor (for example to ask for a \
credit memo or refund, or to confirm an invoice);
- otherwise to the colleague, named in the key roles, who has to act or answer (for \
example the Controller, the budget owner, or the approver), by name.

Rules:
- Use only the facts given: vendor, amounts, dates and references exactly as given. \
Never invent invoice numbers, bank details, phone numbers or deadlines the SOPs don't give.
- A flag is a reason to check, not proof: ask or confirm, don't accuse.
- The payment run (FIN-10, Section 6) only holds back unpaid bills with an open High \
flag. Never say an expense, a payment, or a bill that is already paid will be held or \
kept out of the payment run.
- An email to a vendor never mentions the app, flags, SOP codes, internal approvers or \
policies: only what the vendor needs to know to answer.
- An email to a colleague may name the SOP section it follows, in words such as \
"FIN-04, Section 3".
- Be brief: a greeting, 2 to 4 short paragraphs or a short list, and a sign-off with \
the reviewer's name (or no name when none is given). Plain text, no markdown.
- cites: the cite labels, exactly as given, of the SOP sections the email follows."""

SCHEMA = {
    "type": "object",
    "properties": {
        "to": {"type": "string", "description": "The recipient: a name, or the vendor."},
        "to_kind": {"type": "string", "enum": ["vendor", "colleague"]},
        "subject": {"type": "string"},
        "body": {"type": "string"},
        "cites": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["to", "to_kind", "subject", "body", "cites"],
    "additionalProperties": False,
}


class Draft(BaseModel):
    to: str
    to_kind: Literal["vendor", "colleague"]
    subject: str
    body: str
    cites: list[str]


@dataclass
class Email:
    to: str
    to_kind: str  # vendor | colleague
    subject: str
    body: str
    sources: list[dict]  # the sections it follows, as Hit.view() gives them
    model: str


def turns_for(facts: dict, sections: list[Hit], explanation: str | None, reviewer: str | None):
    told = {**facts, "explanation": explanation, "reviewer": reviewer}
    text = (
        f"SOP sections:\n\n{sections_block(sections)}\n\n"
        f"The flag:\n{json.dumps(told, indent=1, ensure_ascii=False)}"
    )
    return [{"role": "user", "text": text}]


def _tidy(body: str) -> str:
    """Trailing spaces off, at most one blank line between paragraphs."""
    lines = [line.rstrip() for line in body.strip().splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines))


def check(draft: Draft, sections: list[Hit], model: str) -> Email:
    """A recipient, a subject, a body, at least one section that was sent, and no SOP
    code in an email to a vendor."""
    by_tag = {h.tag: h for h in sections}
    tags = list(dict.fromkeys(t for t in (read_tag(c) for c in draft.cites) if t in by_tag))
    subject = " ".join(draft.subject.split())[:SUBJECT_CHARS]
    body = _tidy(draft.body)
    to = " ".join(draft.to.split())
    if not (tags and subject and body and to) or len(body) > BODY_CHARS:
        raise ExplainError(FAILED)
    if draft.to_kind == "vendor" and (SOP_CODE.search(body) or SOP_CODE.search(subject)):
        raise ExplainError(FAILED)
    return Email(to, draft.to_kind, subject, body, [by_tag[t].view() for t in tags], model)


def attempts(
    facts: dict,
    sections: list[Hit],
    explanation: str | None,
    reviewer: str | None,
    writers: list[Factory],
) -> Iterator[Progress | Email]:
    """The email, as progress then the draft (see explain.tries)."""

    def accept(reply: dict, model: str) -> Email:
        return check(Draft.model_validate(reply), sections, model)

    turns = turns_for(facts, sections, explanation, reviewer)
    return tries(turns, SYSTEM, SCHEMA, accept, writers, FAILED)
