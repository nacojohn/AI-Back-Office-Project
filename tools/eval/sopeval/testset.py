"""The test set: exported from the Google Sheet as CSV through the service account."""

import csv
import io
import re
from collections.abc import Callable
from dataclasses import dataclass

import httpx

DRIVE = "https://www.googleapis.com/drive/v3/files"
SCOPES = ("https://www.googleapis.com/auth/drive.readonly",)

Section = tuple[str, int]  # ("FIN-01", 2)


@dataclass(frozen=True)
class Question:
    id: str
    question: str
    expected: str
    source: str  # as written in the sheet
    sections: frozenset[Section]
    answerable: bool
    type: str
    difficulty: str


SOURCE = re.compile(r"([A-Z]+-\d+),\s*Sections?\s+([\d,\sand]+)", re.IGNORECASE)


def parse_sources(text: str) -> frozenset[Section]:
    """ "FIN-01, Section 2; ONB-02, Section 2" or "VEN-01, Sections 3 and 4"; "None"
    is empty."""
    found: set[Section] = set()
    for code, numbers in SOURCE.findall(text):
        found |= {(code.upper(), int(n)) for n in re.findall(r"\d+", numbers)}
    return frozenset(found)


TAG = re.compile(r"^([A-Z]+-\d+) §(\d+)$")


def section_of(tag: str) -> Section | None:
    """A cite tag ("FIN-01 §2") as a section; a tag without a number is None."""
    m = TAG.match(tag)
    return (m.group(1), int(m.group(2))) if m else None


COLUMNS = {
    "id": "ID",
    "question": "Question",
    "expected": "Expected answer",
    "source": "Source (SOP, section)",
    "answerable": "Answerable from SOPs",
    "type": "Question type",
    "difficulty": "Difficulty",
}


def parse_csv(text: str) -> list[Question]:
    rows = list(csv.DictReader(io.StringIO(text)))
    if rows:
        missing = [c for c in COLUMNS.values() if c not in rows[0]]
        if missing:
            raise ValueError(f"The test set has no column {', '.join(missing)}.")
    return [
        Question(
            id=r[COLUMNS["id"]].strip(),
            question=r[COLUMNS["question"]].strip(),
            expected=r[COLUMNS["expected"]].strip(),
            source=r[COLUMNS["source"]].strip(),
            sections=parse_sources(r[COLUMNS["source"]]),
            answerable=r[COLUMNS["answerable"]].strip().lower() == "yes",
            type=r[COLUMNS["type"]].strip(),
            difficulty=r[COLUMNS["difficulty"]].strip(),
        )
        for r in rows
        if r.get(COLUMNS["id"], "").strip()
    ]


def service_account_token(key_file: str) -> Callable[[], str]:
    def token() -> str:
        from google.auth.transport.requests import Request
        from google.oauth2 import service_account

        credentials = service_account.Credentials.from_service_account_file(key_file, scopes=SCOPES)
        credentials.refresh(Request())
        return credentials.token

    return token


def export_csv(http: httpx.Client, sheet_id: str, token: Callable[[], str]) -> str:
    """The sheet's first tab ("Test Set") as CSV."""
    resp = http.get(
        f"{DRIVE}/{sheet_id}/export",
        params={"mimeType": "text/csv"},
        headers={"authorization": f"Bearer {token()}"},
    )
    if resp.status_code != 200:
        raise RuntimeError(
            f"Drive could not export the test set ({resp.status_code}): {resp.text[:200]}. "
            "Share the sheet with the service account."
        )
    return resp.text
