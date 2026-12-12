"""A flag's explanation and "What should I do?" (docs/sop-links.md, 5a).

The answer writer (Gemini Flash or Claude Haiku, with the other as backup) gets the
flag's facts and a fixed set of SOP sections: the ones the flag cites, its check's
procedure sections, and the sections on reviewing flags and who's who. It returns
the explanation and the steps as JSON. Citations are checked as in answers: the
explanation must still cite one of the flag's own sections, and a step citing a
section that wasn't sent is dropped."""

import json
import logging
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.orm import Session

from app.db.models import SopIndex
from app.detection.catalog import PROCEDURES, REVIEWING, Section
from app.llm.errors import GeneratorError
from app.llm.writers import Factory
from app.rag.answer import CitationFilter, read_tag, sections_block
from app.rag.search import Hit, sections_of

log = logging.getLogger(__name__)

MAX_STEPS = 6
STEP_CHARS = 300
EXPLANATION_CHARS = 1200
FAILED = "The assistant couldn't explain this flag. Try again in a minute."

# "FIN-02, Section 2", "FIN-01, Sections 2 and 5"
CITATION = re.compile(r"([A-Z]+-\d+),\s*Sections?\s+([\d,\sand]+)")


def cited(citation: str | None) -> list[Section]:
    """The sections a flag's SOP citation names, in order."""
    return [
        (code, int(n))
        for code, numbers in CITATION.findall(citation or "")
        for n in re.findall(r"\d+", numbers)
    ]


class ExplainError(Exception):
    """The explanation couldn't be written; the message is fit to show the person."""


def sections_for(
    db: Session, index: SopIndex, rule_id: str, citation: str | None
) -> tuple[list[Hit], set[str]]:
    """The sections sent for a flag, and the cite labels of its own (the ones it
    breaks). None of its own in the index is an error: the explanation must cite one."""
    own = [h for code, n in cited(citation) for h in sections_of(db, index, code, n)]
    if not own:
        raise ExplainError(
            f"The SOP index doesn't have {citation or 'the section this flag cites'}. "
            "An Admin can resync the SOPs on the Admin page."
        )
    wanted = [*PROCEDURES.get(rule_id, ()), *REVIEWING]
    out, seen = [], set()
    for h in [*own, *(h for code, n in wanted for h in sections_of(db, index, code, n))]:
        if (h.tag, h.text) not in seen:
            seen.add((h.tag, h.text))
            out.append(h)
    return out, {h.tag for h in own}


SYSTEM = """You help a bookkeeper review a flag that the company's back-office app \
raised on a QuickBooks transaction. Rules and statistics raised the flag; you explain \
it and say what to do next, using only the company's standard operating procedures \
(SOPs). The message gives SOP sections, each with a cite label, then the flag: what \
was found, the flagged record and the records related to it.

explanation: 2 to 4 sentences in plain English for the reviewer.
- Say what was found, with the vendor, amounts, dates and references from the flag, \
and why it matters under the SOPs.
- The flag's "sop_section" names the section it relates to. Always cite it, right after \
the fact it supports, with its cite label in square brackets exactly as given, for \
example [FIN-02 §2]. You may also cite other given sections; never cite a label that \
is not given.
- A flag is a reason to check, not proof: say "possible" or "may" where the facts \
don't settle it.
- Where the records show it (unpaid, paid, due, pays a bill), say what that means \
for what can still be done. Never refer to "today" or to how long ago something was.
- A rule the SOPs give for one severity (such as High flags kept out of the payment \
run, or only the Controller dismissing a High flag) applies only to a flag of that \
severity. The flag's severity is given; don't apply a High rule to a Medium or Low flag.
- The payment run (FIN-10, Section 6) only holds back unpaid bills with an open High \
flag. Never say an expense, a payment, or a bill that is already paid will be held or \
kept out of the payment run.

steps: what the reviewer should do next, 2 to 6 short steps in the imperative, in the \
order they are done: check the records first, then act, then record the outcome last.
- Take each step from the SOP sections given, and give it the cite label of its \
section, exactly as given, for example "FIN-03 §2".
- Choose the steps that fit this flag's situation: for example, a duplicate bill that \
is still unpaid follows the steps for one found before payment, not the ones for \
money already sent.
- Name people by name and job title as the key roles give them.
- End with recording the outcome on the flag (confirm with a note, or dismiss with a \
reason), citing the section on reviewing a flag.
- Never add steps that the SOPs don't give, and leave out opening the flag or \
reading its explanation: the reviewer is already doing that.

Plain text only: no markdown, headings or bullet characters."""

STEP = {
    "type": "object",
    "properties": {
        "text": {"type": "string", "description": "One short step, in the imperative."},
        "cite": {"type": "string", "description": "The cite label of its SOP section."},
    },
    "required": ["text", "cite"],
    "additionalProperties": False,
}
SCHEMA = {
    "type": "object",
    "properties": {
        "explanation": {"type": "string"},
        "steps": {"type": "array", "items": STEP},
    },
    "required": ["explanation", "steps"],
    "additionalProperties": False,
}


class DraftStep(BaseModel):
    text: str
    cite: str


class Draft(BaseModel):
    explanation: str
    steps: list[DraftStep] = Field(default_factory=list)


@dataclass
class Guidance:
    explanation: str
    steps: list[dict]  # {"text", "cite"}
    sources: list[dict]  # the sections cited, as Hit.view() gives them
    model: str
    removed: int  # citations and steps dropped for naming a section that wasn't sent


def turns_for(facts: dict, sections: list[Hit], own: set[str]) -> list[dict]:
    facts = {"sop_section": sorted(own), **facts}
    text = (
        f"SOP sections:\n\n{sections_block(sections)}\n\n"
        f"The flag:\n{json.dumps(facts, indent=1, ensure_ascii=False)}"
    )
    return [{"role": "user", "text": text}]


def check(draft: Draft, sections: list[Hit], own: set[str], model: str) -> Guidance:
    """Keeps what cites sections that were sent; the explanation must cite one of the
    flag's own."""
    by_tag = {h.tag: h for h in sections}
    filtered = CitationFilter(set(by_tag))
    explanation = filtered.feed(" ".join(draft.explanation.split())) + filtered.finish()
    explanation = explanation.replace(" .", ".").strip()[:EXPLANATION_CHARS]
    if not explanation or not own & set(filtered.cited):
        raise ExplainError(FAILED)
    steps, removed = [], filtered.removed
    for step in draft.steps:
        cite, text = read_tag(step.cite), " ".join(step.text.split())[:STEP_CHARS]
        if cite not in by_tag or not text:
            removed += 1
            continue
        if len(steps) < MAX_STEPS:
            steps.append({"text": text, "cite": cite})
    if not steps:
        raise ExplainError(FAILED)
    tags = list(dict.fromkeys([*filtered.cited, *(s["cite"] for s in steps)]))
    return Guidance(explanation, steps, [by_tag[t].view() for t in tags], model, removed)


@dataclass
class Progress:
    """A step the page shows while the explanation is written."""

    kind: str  # writing (a model has started) | failed (it failed; the next one tries)
    model: str | None
    message: str = ""


UNUSABLE = "Its reply didn't pass the citation check."


def tries[T](
    turns: list[dict],
    system: str,
    schema: dict,
    accept: Callable[[dict, str], T],
    writers: list[Factory],
    failed: str,
) -> Iterator[Progress | T]:
    """Each writer in turn, as progress, until one gives a reply that `accept` (the
    reply and the model's name) turns into a result, which comes last. The next writer
    is tried when one fails or `accept` refuses its reply (ValidationError or
    ExplainError); when none is left, ExplainError with `failed` or the writer's own
    message."""
    failure = failed
    for n, writer in enumerate(writers):
        name = None
        try:
            generator = writer()
            name = generator.name
            yield Progress("writing", name)
            yield accept(generator.structured(system, turns, schema), generator.name)
            return
        except GeneratorError as e:
            failure = shown = str(e)
            log.warning("writer %d failed: %s", n, e)
        except (ValidationError, ExplainError) as e:
            failure, shown = failed, UNUSABLE
            log.warning("writer %d returned an unusable reply: %s", n, e)
        except Exception:
            failure, shown = failed, "It failed."
            log.exception("writer %d failed", n)
        yield Progress("failed", name, shown)
    raise ExplainError(failure)


def attempts(
    facts: dict, sections: list[Hit], own: set[str], writers: list[Factory]
) -> Iterator[Progress | Guidance]:
    """The explanation, as progress then the guidance (see `tries`)."""

    def accept(reply: dict, model: str) -> Guidance:
        return check(Draft.model_validate(reply), sections, own, model)

    return tries(turns_for(facts, sections, own), SYSTEM, SCHEMA, accept, writers, FAILED)


def write(facts: dict, sections: list[Hit], own: set[str], writers: list[Factory]) -> Guidance:
    """The guidance from the first writer that gives a usable one, without progress."""
    for item in attempts(facts, sections, own, writers):
        if isinstance(item, Guidance):
            return item
    raise ExplainError(FAILED)
