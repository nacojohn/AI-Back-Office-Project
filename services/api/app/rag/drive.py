"""Reads the SOPs folder in Google Drive with the read-only service account
(docs/assistant.md, "Access to Google" and "Reading Drive").

Google Docs are exported as Markdown, which keeps headings and tables; PDF and Word
files are downloaded and turned into the same kind of Markdown, so one section
parser reads them all."""

import io
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import httpx

from app.config import get_settings
from app.google_api import GoogleApiError, error_detail, send

API = "https://www.googleapis.com/drive/v3/files"
SCOPES = ("https://www.googleapis.com/auth/drive.readonly",)
FIELDS = "nextPageToken,files(id,name,mimeType,modifiedTime,md5Checksum,webViewLink)"

GOOGLE_DOC = "application/vnd.google-apps.document"
PDF = "application/pdf"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
MARKDOWN = "text/markdown"
TEXT = "text/plain"
READABLE = (GOOGLE_DOC, PDF, DOCX, MARKDOWN, TEXT)
EXTENSIONS = re.compile(r"\.(pdf|docx|md|txt)$", re.IGNORECASE)
SECTION_LINE = re.compile(r"^\s*Section\s+\d+\b")

TokenSource = Callable[[], str]


class DriveError(GoogleApiError):
    pass


@dataclass(frozen=True)
class DriveFile:
    id: str
    name: str
    mime_type: str
    modified_time: str
    checksum: str | None  # md5, for uploaded files only; Google Docs have none
    link: str | None

    @property
    def title(self) -> str:
        return EXTENSIONS.sub("", self.name).strip()


class ServiceAccountToken:
    """Access tokens for the service account's JSON key, refreshed when they expire.
    The key is always used, also on Cloud Run, so the app can move to another Google
    account by swapping it."""

    def __init__(self, key_file: str):
        self.key_file = key_file
        self._credentials = None
        self._lock = threading.Lock()

    def __call__(self) -> str:
        from google.auth.exceptions import GoogleAuthError
        from google.auth.transport.requests import Request
        from google.oauth2 import service_account

        with self._lock:
            if self._credentials is None:
                if not self.key_file:
                    raise DriveError(
                        "GOOGLE_SERVICE_ACCOUNT_FILE is not set: the server has no key to "
                        "read the SOPs in Drive."
                    )
                if not Path(self.key_file).is_file():
                    raise DriveError(
                        f"The Drive service account key was not found at {self.key_file}."
                    )
                try:
                    self._credentials = service_account.Credentials.from_service_account_file(
                        self.key_file, scopes=SCOPES
                    )
                except (ValueError, KeyError) as e:
                    raise DriveError(
                        "The Drive service account key could not be read. Download a new JSON key."
                    ) from e
            if not self._credentials.valid:
                try:
                    self._credentials.refresh(Request())
                except GoogleAuthError as e:
                    raise DriveError(f"Google refused the Drive service account key: {e}") from e
            return self._credentials.token


@lru_cache
def get_drive_token() -> TokenSource:
    """The token source for the configured key (replaced in tests)."""
    return ServiceAccountToken(get_settings().google_service_account_file)


class DriveClient:
    def __init__(self, http: httpx.Client, token: TokenSource):
        self.http = http
        self.token = token

    def _get(self, url: str, what: str, **params) -> httpx.Response:
        resp = send(
            self.http,
            "GET",
            url,
            what="Google Drive",
            params=params,
            headers={"Authorization": f"Bearer {self.token()}"},
        )
        if resp.status_code in (403, 404):
            raise DriveError(
                f"Drive refused to {what} ({resp.status_code}): {error_detail(resp)}. "
                "Check that the SOPs folder is shared with the service account as Viewer."
            )
        if resp.status_code >= 400:
            raise DriveError(f"Drive could not {what} ({resp.status_code}): {error_detail(resp)}")
        return resp

    def list_folder(self, folder_id: str) -> list[DriveFile]:
        """Every file directly in the folder that is not in the trash."""
        files: list[DriveFile] = []
        page: str | None = None
        while True:
            params = {
                "q": f"'{folder_id}' in parents and trashed = false",
                "fields": FIELDS,
                "pageSize": 100,
                "orderBy": "name",
                "supportsAllDrives": "true",
                "includeItemsFromAllDrives": "true",
            }
            if page:
                params["pageToken"] = page
            body = self._get(API, "list the SOPs folder", **params).json()
            files += [
                DriveFile(
                    id=f["id"],
                    name=f["name"],
                    mime_type=f["mimeType"],
                    modified_time=f["modifiedTime"],
                    checksum=f.get("md5Checksum"),
                    link=f.get("webViewLink"),
                )
                for f in body.get("files", [])
            ]
            page = body.get("nextPageToken")
            if not page:
                return files

    def read(self, f: DriveFile) -> str:
        """The file as Markdown."""
        what = f"read {f.name}"
        if f.mime_type == GOOGLE_DOC:
            return self._get(f"{API}/{f.id}/export", what, mimeType=MARKDOWN).text
        content = self._get(f"{API}/{f.id}", what, alt="media", supportsAllDrives="true").content
        if f.mime_type == PDF:
            return pdf_to_markdown(content, f.title)
        if f.mime_type == DOCX:
            return docx_to_markdown(content)
        return content.decode("utf-8", errors="replace")


def _mark_sections(lines: list[str], title: str | None) -> str:
    """Plain text to Markdown: "Section N" lines become headings, and the title the
    top heading, so the section parser treats it like an exported Google Doc."""
    out = [f"# {title}", ""] if title else []
    for line in lines:
        out.append(f"## {line.strip()}" if SECTION_LINE.match(line) else line)
    return "\n".join(out)


def pdf_to_markdown(content: bytes, title: str | None = None) -> str:
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    try:
        reader = PdfReader(io.BytesIO(content))
        text = "\n".join(page.extract_text() or "" for page in reader.pages)
    except (PdfReadError, ValueError) as e:
        raise DriveError(f"The PDF {title or ''} could not be read: {e}") from e
    return _mark_sections(text.splitlines(), title)


def _table_markdown(table) -> list[str]:
    rows = [
        [" ".join(cell.text.split()).replace("|", "\\|") for cell in row.cells]
        for row in table.rows
    ]
    if not rows:
        return []
    lines = ["| " + " | ".join(rows[0]) + " |", "|" + " --- |" * len(rows[0])]
    lines += ["| " + " | ".join(r) + " |" for r in rows[1:]]
    return ["", *lines, ""]


def docx_to_markdown(content: bytes) -> str:
    from docx import Document
    from docx.table import Table

    try:
        doc = Document(io.BytesIO(content))
    except Exception as e:  # python-docx raises several unrelated types
        raise DriveError(f"A Word file could not be read: {e}") from e
    lines: list[str] = []
    for block in doc.iter_inner_content():
        if isinstance(block, Table):
            lines += _table_markdown(block)
            continue
        text = block.text.strip()
        style = (block.style.name if block.style is not None else "") or ""
        if not text:
            lines.append("")
        elif style == "Title" or style == "Heading 1":
            lines.append(f"# {text}")
        elif style.startswith("Heading") or SECTION_LINE.match(text):
            lines.append(f"## {text}")
        elif style.startswith("List"):
            lines.append(f"- {text}")
        else:
            lines.append(text)
    return "\n".join(lines)
