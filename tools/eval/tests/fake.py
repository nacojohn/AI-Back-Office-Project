"""A fake API, Drive, Gemini and Anthropic behind httpx.MockTransport. Nothing here
reaches the network."""

import csv
import io
import json

import httpx

from sopeval.config import Config

CONFIG = Config(
    api_url="http://api.test",
    internal_secret="secret",
    test_set_id="sheet-1",
    service_account_file="",
    gemini_api_key="gemini-key",
    gemini_model="gemini-flash",
    anthropic_api_key="claude-key",
    anthropic_model="claude-haiku-5-5",
)

HEADER = [
    "ID",
    "Question",
    "Expected answer",
    "Source (SOP, section)",
    "Answerable from SOPs",
    "Question type",
    "Difficulty",
]


def sheet(rows: list[list[str]]) -> str:
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(HEADER)
    w.writerows(rows)
    return out.getvalue()


def hit(tag: str, distance: float) -> dict:
    code, _, number = tag.partition(" §")
    return {
        "tag": tag,
        "code": code,
        "title": code,
        "section": f"Section {number}",
        "link": None,
        "distance": distance,
    }


class World:
    def __init__(self, csv_text: str):
        self.csv = csv_text
        self.requests: list[httpx.Request] = []
        self.active = {
            "encoder": "gemini-embedding-001",
            "sections": 112,
            "built_at": "2026-12-11T10:00:00+00:00",
            "documents": 19,
            "files": [],
        }
        self.searches: dict[str, list[dict]] = {}  # question -> hits
        self.answers: dict[str, list[dict]] = {}  # question -> events after sources
        self.gemini_queue: list[httpx.Response | dict] = []
        self.claude_queue: list[httpx.Response | dict] = []
        self.threshold = 0.45

    def calls(self, host: str, path: str = "") -> list[httpx.Request]:
        return [r for r in self.requests if r.url.host == host and r.url.path.startswith(path)]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        host, path = request.url.host, request.url.path
        if host == "api.test":
            if request.headers.get("x-internal-secret") != "secret":
                return httpx.Response(401, json={"detail": "Unauthorized"})
            assert request.headers["x-user-access"] == "admin"
            if path == "/sop/status":
                return httpx.Response(
                    200,
                    json={
                        "encoder": "gemini-embedding-001",
                        "active": self.active,
                        "answer_models": {"chosen": "claude"},
                    },
                )
            question = json.loads(request.content)["question"]
            if path == "/assistant/search":
                hits = self.searches.get(question, [hit("HR-01 §1", 0.40)])
                return httpx.Response(
                    200,
                    json={
                        "encoder": self.active["encoder"],
                        "refuse_distance": self.threshold,
                        "far": hits[0]["distance"] > self.threshold,
                        "hits": hits,
                    },
                )
            if path == "/assistant/ask":
                events = [
                    {"type": "sources", "sources": []},
                    *self.answers.get(
                        question,
                        [
                            {"type": "text", "text": "The SOPs don't cover this. Ask Grace Kim."},
                            {
                                "type": "end",
                                "refused": True,
                                "cited": [],
                                "removed": 0,
                                "model": "claude-haiku-5-5",
                            },
                        ],
                    ),
                ]
                body = "".join(json.dumps(e) + "\n" for e in events)
                return httpx.Response(200, text=body)
        if host == "www.googleapis.com":
            assert request.headers["authorization"] == "Bearer drive-token"
            assert request.url.params["mimeType"] == "text/csv"
            return httpx.Response(200, text=self.csv)
        if host == "generativelanguage.googleapis.com":
            reply = (
                self.gemini_queue.pop(0)
                if self.gemini_queue
                else {"verdict": "correct", "reason": "All facts match."}
            )
            if isinstance(reply, httpx.Response):
                return reply
            parts = [{"text": "hmm", "thought": True}, {"text": json.dumps(reply)}]
            return httpx.Response(200, json={"candidates": [{"content": {"parts": parts}}]})
        if host == "api.anthropic.com":
            reply = (
                self.claude_queue.pop(0)
                if self.claude_queue
                else {"verdict": "correct", "reason": "All facts match."}
            )
            if isinstance(reply, httpx.Response):
                return reply
            return httpx.Response(
                200, json={"content": [{"type": "text", "text": json.dumps(reply)}]}
            )
        raise AssertionError(f"unexpected request {request.url}")


def answered(text: str, cited: list[str], model: str = "claude-haiku-5-5") -> list[dict]:
    return [
        {"type": "text", "text": text},
        {"type": "end", "refused": False, "cited": cited, "removed": 0, "model": model},
    ]
