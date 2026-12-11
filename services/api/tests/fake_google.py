"""A fake Google (Drive v3 and Gemini embeddings) behind httpx.MockTransport. Nothing
here reaches Google. Fixtures are registered in conftest.py."""

import hashlib
import io
import json
import re
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from app.rag.drive import GOOGLE_DOC

FOLDER = "folder-sops"
LINK = "https://docs.google.com/document/d/{}/edit"


def fake_vector(text: str, dims: int = 768) -> list[float]:
    """Deterministic and not unit length, so normalising is tested."""
    digest = hashlib.sha256(text.encode()).digest()
    return [((digest[i % 32] + i) % 17 - 8) * 0.5 for i in range(dims)]


class FakeGoogle:
    def __init__(self):
        self.requests: list[httpx.Request] = []
        self.files: dict[str, dict] = {}  # Drive id -> file metadata
        self.content: dict[str, bytes] = {}
        self.page_size = 100
        self.queue: list[httpx.Response] = []  # canned answers served first
        self.embed_queue: list[httpx.Response] = []  # canned answers to Gemini only
        self.openai_queue: list[httpx.Response] = []  # canned answers to OpenAI only
        # What Gemini writes next, in pieces, or a canned answer; else it cites the
        # first section it was sent.
        self.generate_queue: list[list[str] | httpx.Response] = []
        # Gemini's next structured (JSON) reply, or a canned answer; else a checklist
        # with one day-1 item per section sent and one week-1 item.
        self.structured_queue: list[dict | str | httpx.Response] = []
        self.seq = 0

    # Arranging Drive

    def put(
        self,
        name: str,
        content: str | bytes,
        mime: str = GOOGLE_DOC,
        file_id: str | None = None,
        folder: str = FOLDER,
    ) -> str:
        """Adds or edits a file; an edit gets a new modified time (and checksum)."""
        self.seq += 1
        file_id = file_id or f"file-{self.seq}"
        data = content.encode() if isinstance(content, str) else content
        meta = {
            "id": file_id,
            "name": name,
            "mimeType": mime,
            "modifiedTime": f"2026-12-10T10:00:{self.seq:02d}.000Z",
            "webViewLink": LINK.format(file_id),
            "parents": [folder],
        }
        if mime != GOOGLE_DOC:
            meta["md5Checksum"] = hashlib.md5(data).hexdigest()
        self.files[file_id] = meta
        self.content[file_id] = data
        return file_id

    def remove(self, file_id: str) -> None:
        del self.files[file_id]

    # Reading what was asked

    def calls(self, kind: str) -> list[httpx.Request]:
        """kind: list | export | media | embed | generate | structured"""
        return [r for r in self.requests if self.kind(r) == kind]

    def embedded_texts(self) -> list[str]:
        return [
            item["content"]["parts"][0]["text"]
            for r in self.calls("embed")
            for item in json.loads(r.content)["requests"]
        ]

    def openai_texts(self) -> list[str]:
        return [t for r in self.calls("openai") for t in json.loads(r.content)["input"]]

    @staticmethod
    def kind(request: httpx.Request) -> str:
        path = request.url.path
        if path.endswith(":batchEmbedContents"):
            return "embed"
        if request.url.host == "api.openai.com":
            return "openai"
        if path.endswith(":streamGenerateContent"):
            return "generate"
        if path.endswith(":generateContent"):
            return "structured"
        if path.endswith("/export"):
            return "export"
        if path == "/drive/v3/files":
            return "list"
        return "media"

    # The transport

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.queue:
            return self.queue.pop(0)
        kind = self.kind(request)
        if kind == "embed" and self.embed_queue:
            return self.embed_queue.pop(0)
        if kind == "embed":
            return self.embed(request)
        if kind == "openai" and self.openai_queue:
            return self.openai_queue.pop(0)
        if kind == "openai":
            return self.openai(request)
        if kind == "generate":
            return self.generate(request)
        if kind == "structured":
            return self.structured(request)
        if request.headers.get("authorization") != "Bearer test-token":
            return httpx.Response(401, json={"error": {"message": "Invalid Credentials"}})
        params = {k: v[0] for k, v in parse_qs(urlparse(str(request.url)).query).items()}
        if kind == "list":
            return self.list(params)
        file_id = request.url.path.split("/")[4]
        if file_id not in self.files:
            return httpx.Response(404, json={"error": {"message": f"File not found: {file_id}"}})
        if kind == "export":
            assert params["mimeType"] == "text/markdown"
        else:
            assert params["alt"] == "media"
        return httpx.Response(200, content=self.content[file_id])

    def list(self, params: dict) -> httpx.Response:
        folder = re.match(r"'([^']+)' in parents and trashed = false", params["q"]).group(1)
        rows = sorted(
            (f for f in self.files.values() if folder in f["parents"]), key=lambda f: f["name"]
        )
        start = int(params.get("pageToken", 0))
        page = rows[start : start + self.page_size]
        body = {"files": [{k: v for k, v in f.items() if k != "parents"} for f in page]}
        if start + self.page_size < len(rows):
            body["nextPageToken"] = str(start + self.page_size)
        return httpx.Response(200, json=body)

    def embed(self, request: httpx.Request) -> httpx.Response:
        if request.headers.get("x-goog-api-key") != "gemini-key":
            return httpx.Response(400, json={"error": {"message": "API key not valid."}})
        body = json.loads(request.content)
        assert len(body["requests"]) <= 100
        out = []
        for item in body["requests"]:
            assert item["outputDimensionality"] == 768
            assert item["taskType"] in ("RETRIEVAL_DOCUMENT", "RETRIEVAL_QUERY")
            out.append({"values": fake_vector(item["content"]["parts"][0]["text"])})
        return httpx.Response(200, json={"embeddings": out})

    def openai(self, request: httpx.Request) -> httpx.Response:
        """OpenAI's embeddings endpoint; vectors come back in reverse order, with their
        index, to test that they are put back in order."""
        if request.headers.get("authorization") != "Bearer openai-key":
            return httpx.Response(401, json={"error": {"message": "Incorrect API key provided"}})
        body = json.loads(request.content)
        assert body["model"] == "text-embedding-3-small" and body["dimensions"] == 768
        assert len(body["input"]) <= 2048
        data = [
            {"object": "embedding", "index": i, "embedding": fake_vector("openai:" + text)}
            for i, text in enumerate(body["input"])
        ]
        return httpx.Response(200, json={"object": "list", "data": data[::-1]})

    def generate(self, request: httpx.Request) -> httpx.Response:
        if request.headers.get("x-goog-api-key") != "gemini-key":
            return httpx.Response(400, json={"error": {"message": "API key not valid."}})
        assert request.url.params["alt"] == "sse"
        answer = self.generate_queue.pop(0) if self.generate_queue else None
        if isinstance(answer, httpx.Response):
            return answer
        if answer is None:
            prompt = json.loads(request.content)["contents"][-1]["parts"][0]["text"]
            first = re.search(r'cite="([^"]+)"', prompt).group(1)
            answer = ["The answer ", f"is here [{first}]."]
        return httpx.Response(200, content=sse(answer))

    def structured(self, request: httpx.Request) -> httpx.Response:
        if request.headers.get("x-goog-api-key") != "gemini-key":
            return httpx.Response(400, json={"error": {"message": "API key not valid."}})
        body = json.loads(request.content)
        config = body["generationConfig"]
        assert config["responseMimeType"] == "application/json"
        assert config["responseJsonSchema"]["required"]
        reply = self.structured_queue.pop(0) if self.structured_queue else None
        if isinstance(reply, httpx.Response):
            return reply
        if reply is None:
            prompt = body["contents"][-1]["parts"][0]["text"]
            cites = re.findall(r'cite="([^"]+)"', prompt)
            reply = {
                "intro": "Here is your first week.",
                "day1": [{"text": f"Do what {c} says.", "cite": c} for c in cites],
                "week1": [{"text": "Shadow a colleague.", "cite": cites[0]}],
            }
        text = reply if isinstance(reply, str) else json.dumps(reply)
        parts = [{"text": "thinking", "thought": True}, {"text": text}]
        return httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": parts}, "finishReason": "STOP"}]},
        )


def sse(pieces: list[str]) -> bytes:
    """Gemini's streamed answer: one server-sent event per piece, with a thought first."""
    events = [{"candidates": [{"content": {"parts": [{"text": "thinking", "thought": True}]}}]}]
    events += [
        {"candidates": [{"content": {"parts": [{"text": p}], "role": "model"}}]} for p in pieces
    ]
    return "".join(f"data: {json.dumps(e)}\r\n\r\n" for e in events).encode()


def too_many(retry_delay: str | None = None) -> httpx.Response:
    """Gemini's free-tier answer; it may say how long to wait, as RetryInfo."""
    error = {"code": 429, "message": "Resource exhausted", "status": "RESOURCE_EXHAUSTED"}
    if retry_delay:
        error["details"] = [
            {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": retry_delay}
        ]
    return httpx.Response(429, json={"error": error})


def docx_bytes(
    title: str, sections: list[tuple[str, str]], table: list[list[str]] | None = None
) -> bytes:
    from docx import Document

    doc = Document()
    doc.add_heading(title, level=1)
    doc.add_paragraph("Document owner: Grace Kim")
    for heading, text in sections:
        doc.add_heading(heading, level=2)
        doc.add_paragraph(text)
        if table and heading == sections[0][0]:
            t = doc.add_table(rows=len(table), cols=len(table[0]))
            for r, row in enumerate(table):
                for c, value in enumerate(row):
                    t.cell(r, c).text = value
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


def pdf_bytes(lines: list[str]) -> bytes:
    """A one-page PDF with these lines of text, built by hand."""
    escaped = [line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") for line in lines]
    stream = "BT /F1 11 Tf 50 750 Td 14 TL " + " ".join(f"({t}) Tj T*" for t in escaped) + " ET"
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        "/Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = b"%PDF-1.4\n"
    offsets = []
    for n, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{n} 0 obj\n{obj}\nendobj\n".encode()
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode()
    return out


@pytest.fixture
def google() -> FakeGoogle:
    return FakeGoogle()


@pytest.fixture
def ghttp(google) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(google))
