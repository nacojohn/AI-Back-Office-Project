"""Answers from the SOPs (docs/assistant.md, "Answers (4c)").

The question is embedded with the encoder that built the active index and the 6
closest sections are found. If even the closest is too far away the answer is a
refusal and no model is called. Otherwise the answer writer the Admin chose (Gemini
Flash or Claude Haiku, with the other as backup) gets those sections, plus ONB-02's
key roles so it can say who to ask, and writes an answer that cites them. Citations
are checked as the text streams: any that doesn't match a section that was sent is
removed."""

import json
import logging
import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, Field

from app.llm.errors import GeneratorError
from app.llm.writers import Factory
from app.rag.search import Hit

log = logging.getLogger(__name__)

# Always sent: who owns what, so a refusal can say who to ask.
ROLES = ("ONB-02", 2)
HISTORY_TURNS = 6
NOT_COVERED = "The SOPs don't cover this."
FAR_REFUSAL = (
    f"{NOT_COVERED} I couldn't find an SOP section close to your question. Try asking it "
    "another way, or ask your manager."
)
ERROR_MESSAGE = "The assistant couldn't finish the answer. Try again in a minute."


class Turn(BaseModel):
    role: Literal["user", "assistant"]
    text: str = Field(max_length=8000)


class Ask(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    history: list[Turn] = Field(default_factory=list, max_length=40)


def recent(history: list[Turn]) -> list[Turn]:
    """The last few turns, starting with a question."""
    turns = history[-HISTORY_TURNS:]
    while turns and turns[0].role != "user":
        turns = turns[1:]
    return turns


def search_text(ask: Ask) -> str:
    """What is embedded: the question, after the previous question when there is one,
    so a follow-up such as "and over $5,000?" still finds its sections."""
    asked = [t.text for t in recent(ask.history) if t.role == "user"]
    return f"{asked[-1].strip()}\n{ask.question.strip()}" if asked else ask.question.strip()


SYSTEM = f"""You answer employees' questions about how the company works, using only \
its standard operating procedures (SOPs). Each message gives you SOP sections, each \
with a cite label, then the question.

Rules:
- Answer only from the SOP sections given. Never use outside knowledge or guess.
- After each fact, cite the section it comes from with its cite label in square \
brackets, exactly as given, for example [FIN-01 §3]. Cite two sections as \
[FIN-01 §2; ONB-02 §5]. Never cite anything that is not a given label.
- If the sections don't answer the question, begin your reply with exactly \
"{NOT_COVERED}" and give no answer of your own. Then, if the sections show who is \
responsible for that topic (for example the key roles in ONB-02), suggest asking that \
person by name and job title, with the citation.
- If they answer only part of the question, answer that part and say which part the \
SOPs don't cover.
- Use names, amounts, days and limits exactly as the SOPs give them. Show a \
calculation only when the question needs one.
- Be brief: a short paragraph, or a few "- " bullet points for steps. Plain text; \
**bold** only for a key word or two. No headings."""


def sections_block(sections: list[Hit]) -> str:
    return "\n\n".join(
        f'<section cite="{h.tag}">\n{h.title}'
        + (f" - {h.section}" if h.section else "")
        + f"\n{h.text}\n</section>"
        for h in sections
    )


def turns_for(ask: Ask, sections: list[Hit]) -> list[dict]:
    """The conversation for the answer writer, ending with the sections and question."""
    turns = [{"role": t.role, "text": t.text} for t in recent(ask.history)]
    question = f"SOP sections:\n\n{sections_block(sections)}\n\nQuestion: {ask.question.strip()}"
    return [*turns, {"role": "user", "text": question}]


# Checked citations

BRACKET_MAX = 160
CODE_LIKE = re.compile(r"^[A-Z]{2,5}-\d{1,3}(\s*§\s*\d+)?$")
SECTION_WORD = re.compile(r"([A-Z]{2,5}-\d{1,3}),?\s*[Ss]ection\s+(\d+)")


def _normalise(part: str) -> str:
    part = re.sub(r"\s+", " ", part.strip())
    return re.sub(r"§\s*(\d+)", r"§\1", part)


def read_tag(raw: str) -> str:
    """One citation as its cite label: "ONB-03, Section 3", "[ONB-03 § 3]" and
    "ONB-03 §3" are all "ONB-03 §3"."""
    return _normalise(SECTION_WORD.sub(r"\1 §\2", raw.strip().strip("[]")))


class CitationFilter:
    """Fed the answer as it streams; returns the text that is safe to show. A citation
    that names a section that wasn't sent is removed; other brackets pass through."""

    def __init__(self, allowed: set[str]):
        self.allowed = allowed
        self.pending = ""
        self.cited: list[str] = []
        self.removed = 0

    def feed(self, text: str) -> str:
        self.pending += text
        out: list[str] = []
        while self.pending:
            start = self.pending.find("[")
            if start < 0:
                out.append(self.pending)
                self.pending = ""
                break
            out.append(self.pending[:start])
            self.pending = self.pending[start:]
            end = self.pending.find("]")
            if end < 0:
                if len(self.pending) > BRACKET_MAX or "\n" in self.pending:
                    out.append("[")  # not a citation: let it through
                    self.pending = self.pending[1:]
                    continue
                break  # wait for the rest
            out.append(self._check(self.pending[: end + 1]))
            self.pending = self.pending[end + 1 :]
        return "".join(out)

    def finish(self) -> str:
        rest, self.pending = self.pending, ""
        return rest

    def _check(self, bracket: str) -> str:
        # "FIN-01, Section 3" is read as "FIN-01 §3".
        inner = SECTION_WORD.sub(r"\1 §\2", bracket[1:-1])
        if "\n" in inner or "[" in inner:
            return bracket
        parts = [_normalise(p) for p in re.split(r"[;,]\s*(?=[A-Z])", inner) if p.strip()]
        if not any(p in self.allowed or CODE_LIKE.match(p) or "§" in p for p in parts):
            return bracket  # an ordinary bracket, not a citation
        kept = [p for p in parts if p in self.allowed]
        self.removed += len(parts) - len(kept)
        for p in kept:
            if p not in self.cited:
                self.cited.append(p)
        return f"[{'; '.join(kept)}]" if kept else ""


def is_refusal(text: str) -> bool:
    return text.strip().replace("’", "'").startswith(NOT_COVERED)


def event(kind: str, **fields) -> bytes:
    return (json.dumps({"type": kind, **fields}) + "\n").encode()


@dataclass
class Prepared:
    sections: list[Hit]  # sent to the answer writer, the closest first
    far: bool  # even the closest section was too far: refuse without a model


def stream_answer(ask: Ask, prepared: Prepared, writers: list[Factory]) -> Iterator[bytes]:
    """The answer as newline-delimited JSON events: "sources" (the sections sent), then
    "text" pieces, then "end" (whether it refused, which sections it cited and which
    model wrote it), or "error". `writers` are tried in order: the next one answers only
    if the one before failed before showing any text."""
    if prepared.far:
        yield event("sources", sources=[])
        yield event("text", text=FAR_REFUSAL)
        yield event("end", refused=True, cited=[], removed=0, model=None)
        return
    yield event("sources", sources=[h.view() for h in prepared.sections])
    turns = turns_for(ask, prepared.sections)
    failure = ERROR_MESSAGE
    for n, writer in enumerate(writers):
        check = CitationFilter({h.tag for h in prepared.sections})
        written: list[str] = []
        try:
            generator = writer()
            for piece in generator.stream(SYSTEM, turns):
                shown = check.feed(piece)
                if shown:
                    written.append(shown)
                    yield event("text", text=shown)
            rest = check.finish()
            if rest:
                written.append(rest)
                yield event("text", text=rest)
        except GeneratorError as e:
            failure = str(e)
            log.warning("answer writer %d failed: %s", n, e)
        except Exception:
            failure = ERROR_MESSAGE
            log.exception("answer writer %d failed", n)
        else:
            yield event(
                "end",
                refused=is_refusal("".join(written)),
                cited=check.cited,
                removed=check.removed,
                model=generator.name,
            )
            return
        if written:
            break  # text already shown can't be taken back, so no backup
    yield event("error", message=failure)
