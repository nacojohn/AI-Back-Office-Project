"""SOP Markdown to sections and chunks (docs/assistant.md, "Sections").

Each "Section N" of an SOP is one chunk, tables included. The preamble (owner,
effective date) and "Related SOPs" are left out: every test-set source is a numbered
section, and a list of other SOPs' names would match many questions loosely. A file
with no numbered sections is cut at its headings instead, or kept whole.

A section over about 1,500 characters is split between paragraphs, the last short
paragraph repeated at the start of the next part, and a split table repeats its
header rows."""

import re
from dataclasses import dataclass

MAX_CHARS = 1500
OVERLAP_CHARS = 300

HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
NUMBERED = re.compile(r"^Section\s+(\d+)\b", re.IGNORECASE)
CODE = re.compile(r"^\s*([A-Z]{2,5}-\d{1,3})\b")
# Markdown escapes Google adds (\$, \_, \., \|...). \| stays escaped in table rows.
ESCAPE = re.compile(r"\\([\\`*_{}\[\]()#+\-.!$<>~|])")
EMPHASIS = re.compile(r"(\*\*|__)(.+?)\1")


@dataclass(frozen=True)
class Section:
    heading: str | None  # "Section 3: No splitting"
    text: str


@dataclass(frozen=True)
class Chunk:
    code: str | None
    title: str
    section: str | None
    text: str

    @property
    def embed_text(self) -> str:
        """What is embedded: the title and section first, so a short section still
        says what it belongs to."""
        head = "\n".join(p for p in (self.title, self.section) if p)
        return f"{head}\n\n{self.text}"


def sop_code(*titles: str | None) -> str | None:
    """FIN-01 from "FIN-01 Expense and Payment Approval Policy"."""
    for title in titles:
        match = CODE.match(title or "")
        if match:
            return match.group(1)
    return None


def plain_heading(text: str) -> str:
    return " ".join(EMPHASIS.sub(r"\2", ESCAPE.sub(r"\1", text)).split())


def clean_line(line: str) -> str:
    # Lists indented in the Doc come out as block quotes.
    line = re.sub(r"^(\s*>\s?)+", "", line).rstrip()
    if line.lstrip().startswith("|"):
        return ESCAPE.sub(lambda m: m.group(0) if m.group(1) == "|" else m.group(1), line)
    return ESCAPE.sub(r"\1", line)


def _tidy(lines: list[str]) -> str:
    text = "\n".join(clean_line(line) for line in lines)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def parse(markdown: str) -> tuple[str | None, list[Section]]:
    """The document's top heading, and its sections."""
    lines = markdown.replace("\r\n", "\n").split("\n")
    headings = [
        (i, len(m.group(1)), plain_heading(m.group(2)))
        for i, line in enumerate(lines)
        if (m := HEADING.match(line))
    ]
    title = next((text for _, level, text in headings if level == 1), None)
    numbered = [h for h in headings if NUMBERED.match(h[2])]
    if numbered:
        chosen = numbered
    else:
        inner = [h for h in headings if h[1] > 1]
        top = min((level for _, level, _ in inner), default=None)
        chosen = [h for h in inner if h[1] == top]
    if not chosen:
        body = [line for line in lines if not (HEADING.match(line) and line.startswith("# "))]
        text = _tidy(body)
        return title, [Section(None, text)] if text else []

    sections = []
    for i, level, text in chosen:
        # A section runs to the next heading at its level or above; subheadings stay in.
        end = next((j for j, lv, _ in headings if j > i and lv <= level), len(lines))
        body = _tidy(lines[i + 1 : end])
        if body:
            sections.append(Section(text, body))
    return title, sections


def _blocks(text: str) -> list[str]:
    """Paragraphs, lists and tables; any longer than MAX_CHARS cut between lines."""
    out = []
    for block in re.split(r"\n\s*\n", text):
        if len(block) <= MAX_CHARS:
            out.append(block)
            continue
        lines = block.split("\n")
        header = lines[:2] if lines[0].startswith("|") and len(lines) > 2 else []
        part: list[str] = []
        for line in lines[len(header) :] if header else lines:
            if part and len("\n".join(header + part + [line])) > MAX_CHARS:
                out.append("\n".join(header + part))
                part = []
            part.append(line)
        if part:
            out.append("\n".join(header + part))
    return out


def split(text: str) -> list[str]:
    if len(text) <= MAX_CHARS:
        return [text]
    parts: list[list[str]] = [[]]
    for block in _blocks(text):
        current = parts[-1]
        if current and len("\n\n".join([*current, block])) > MAX_CHARS:
            carry = current[-1] if len(current[-1]) <= OVERLAP_CHARS else None
            parts.append([carry] if carry else [])
            # A carried paragraph never pushes the next part over the limit.
            if carry and len(carry) + 2 + len(block) > MAX_CHARS:
                parts[-1] = []
        parts[-1].append(block)
    return ["\n\n".join(p) for p in parts if p]


def chunk(markdown: str, name: str) -> tuple[str | None, str, list[Chunk]]:
    """The SOP code, title and chunks of one file. `name` is the Drive name without its
    extension; the document's own heading is used when the name has no code."""
    heading, sections = parse(markdown)
    code = sop_code(name, heading)
    title = name if sop_code(name) or not heading else heading
    chunks = [
        Chunk(code=code, title=title, section=s.heading, text=part)
        for s in sections
        for part in split(s.text)
    ]
    return code, title, chunks
