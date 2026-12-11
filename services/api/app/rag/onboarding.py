"""The onboarding checklist (docs/assistant.md, "Onboarding (4d)").

The person's answer to "What will you be working on?" is searched like a question,
which mostly finds ONB-03's checklists by role. The answer writer (Gemini Flash or
Claude Haiku, with the other as backup) gets those sections, plus ONB-03's "Everyone,
day 1" list and ONB-02's key roles, and returns the day-1 and week-1 items as JSON,
each with the section it comes from. An item that cites a section that wasn't sent is
dropped, as citations in answers are."""

import logging
from dataclasses import dataclass

from pydantic import BaseModel, Field, ValidationError

from app.llm.errors import GeneratorError
from app.llm.writers import Factory
from app.rag.answer import ROLES, read_tag, sections_block
from app.rag.search import Hit

log = logging.getLogger(__name__)

EVERYONE = ("ONB-03", 2)  # "Everyone, day 1": part of every checklist
ALWAYS = (EVERYONE, ROLES)  # ROLES: who to ask, by name
MAX_ITEMS = 15  # per list
ITEM_CHARS = 300

QUESTION = "What will you be working on?"
FAILED = "The assistant couldn't build your checklist. Try again in a minute."


def search_text(answer: str) -> str:
    """What is embedded: the answer framed as a checklist question, so it finds the
    role's checklist rather than the SOPs about that work."""
    return f"New hire day 1 and week 1 checklist for someone working on: {answer.strip()}"


SYSTEM = """You build a new employee's personal day-1 and week-1 checklist, using only \
the company's standard operating procedures (SOPs). The message gives SOP sections, \
each with a cite label, then what the person said they will be working on.

Rules:
- Use only the SOP sections given. Never add steps of your own.
- Find the role checklist in ONB-03 that matches what they will be working on. Day 1 \
is ONB-03's "Everyone, day 1" items, then that role's day-1 items; week 1 is that \
role's week-1 items.
- Where a step says "Complete Section 2", list the Section 2 items instead of that step.
- Include a step marked for one job title only (such as "Senior Bookkeeper only") only \
if what they said clearly matches that job title.
- Each item is one short, practical step in the imperative, for example "Read FIN-01 \
Expense and Payment Approval Policy". Keep names, SOP codes, job titles and days \
exactly as the SOPs give them.
- Give each item the cite label of the section it comes from, exactly as given, for \
example "ONB-03 §3".
- intro: one sentence to the person that names the role checklist you used, for \
example "Here is your first week in bookkeeping and accounts payable."
- If no role checklist matches, give only the "Everyone, day 1" items and no week-1 \
items, and say in the intro that the SOPs have no checklist for that work and who to \
ask (the HR and Office Manager in the key roles, by name)."""

ITEM = {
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
        "intro": {"type": "string"},
        "day1": {"type": "array", "items": ITEM},
        "week1": {"type": "array", "items": ITEM},
    },
    "required": ["intro", "day1", "week1"],
    "additionalProperties": False,
}


class DraftItem(BaseModel):
    text: str
    cite: str


class Draft(BaseModel):
    intro: str = ""
    day1: list[DraftItem] = Field(default_factory=list)
    week1: list[DraftItem] = Field(default_factory=list)


class OnboardingError(Exception):
    """The checklist couldn't be built; the message is fit to show the person."""


@dataclass
class Checklist:
    intro: str
    items: list[dict]  # {"id", "when": "day1" | "week1", "text", "cite"}
    sources: list[dict]  # the sections cited, as Hit.view() gives them
    model: str
    removed: int  # items dropped for citing a section that wasn't sent


def turns_for(answer: str, sections: list[Hit]) -> list[dict]:
    text = (
        f"SOP sections:\n\n{sections_block(sections)}\n\n"
        f'Asked "{QUESTION}", the new employee said: {answer.strip()}'
    )
    return [{"role": "user", "text": text}]


def check(draft: Draft, sections: list[Hit], model: str) -> Checklist:
    """Keeps the items that cite a section that was sent, gives them ids and keeps
    the cited sections' links."""
    by_tag = {h.tag: h for h in sections}
    items: list[dict] = []
    removed = 0
    for when, prefix, drafted in (("day1", "d", draft.day1), ("week1", "w", draft.week1)):
        kept = 0
        for item in drafted:
            cite, text = read_tag(item.cite), " ".join(item.text.split())[:ITEM_CHARS]
            if cite not in by_tag or not text:
                removed += 1
                continue
            if kept == MAX_ITEMS:
                break
            kept += 1
            items.append({"id": f"{prefix}{kept}", "when": when, "text": text, "cite": cite})
    if not any(i["when"] == "day1" for i in items):
        raise OnboardingError(FAILED)
    cited = list(dict.fromkeys(i["cite"] for i in items))
    return Checklist(
        intro=" ".join(draft.intro.split()),
        items=items,
        sources=[by_tag[tag].view() for tag in cited],
        model=model,
        removed=removed,
    )


def build(answer: str, sections: list[Hit], writers: list[Factory]) -> Checklist:
    """The checklist from the first writer that returns one; the next is tried when
    one fails or returns a checklist with no day-1 items left after the check."""
    turns = turns_for(answer, sections)
    failure = FAILED
    for n, writer in enumerate(writers):
        try:
            generator = writer()
            draft = Draft.model_validate(generator.structured(SYSTEM, turns, SCHEMA))
            return check(draft, sections, generator.name)
        except GeneratorError as e:
            failure = str(e)
            log.warning("checklist writer %d failed: %s", n, e)
        except (ValidationError, OnboardingError) as e:
            failure = FAILED
            log.warning("checklist writer %d returned an unusable checklist: %s", n, e)
        except Exception:
            failure = FAILED
            log.exception("checklist writer %d failed", n)
    raise OnboardingError(failure)
