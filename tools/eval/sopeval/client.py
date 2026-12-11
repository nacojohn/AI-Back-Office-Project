"""The running API, called as the Next.js proxy calls it: with the internal secret and
a signed-in Admin's headers."""

import json
import time
from dataclasses import dataclass, field
from uuid import UUID

import httpx

# Not a real user: the API trusts the proxy's headers and doesn't look the id up.
EVAL_USER = UUID("00000000-0000-4000-8000-00000000e7a1")
# Gemini has taken two minutes to start an answer under load (docs/assistant.md).
ASK_TIMEOUT = httpx.Timeout(300.0, connect=10.0)


@dataclass
class Search:
    encoder: str
    refuse_distance: float
    far: bool
    hits: list[dict]  # tag, code, title, section, link, distance; closest first

    @property
    def closest(self) -> float | None:
        return self.hits[0]["distance"] if self.hits else None


@dataclass
class Answer:
    text: str = ""
    refused: bool = False
    cited: list[str] = field(default_factory=list)
    removed: int = 0
    model: str | None = None
    error: str | None = None
    seconds: float = 0.0


class ApiError(Exception):
    """The run can't go on (no API, no index, refused)."""


class QuestionError(ApiError):
    """One question failed (a timeout, a dropped connection): recorded, and the run
    goes on."""


class Api:
    def __init__(self, http: httpx.Client, base_url: str, secret: str):
        if not secret:
            raise ApiError("INTERNAL_SECRET is not set in the API's .env.")
        self.http = http
        self.base = base_url
        self.headers = {
            "X-Internal-Secret": secret,
            "X-User-Id": str(EVAL_USER),
            "X-User-Access": "admin",
        }

    def _post(self, path: str, body: dict, **kwargs) -> httpx.Response:
        try:
            return self.http.post(f"{self.base}{path}", json=body, headers=self.headers, **kwargs)
        except httpx.ConnectError as e:
            raise ApiError(
                f"Could not reach the API at {self.base}. Start it in services/api with "
                "`uv run uvicorn app.main:app --port 8080`."
            ) from e
        except httpx.TransportError as e:  # a timeout or a dropped connection
            raise QuestionError(f"{path} failed: {type(e).__name__} {e}") from e

    def status(self) -> dict:
        try:
            resp = self.http.get(f"{self.base}/sop/status", headers=self.headers)
        except httpx.ConnectError as e:
            raise ApiError(f"Could not reach the API at {self.base}.") from e
        if resp.status_code != 200:
            raise ApiError(f"The API refused /sop/status ({resp.status_code}): {resp.text[:200]}")
        return resp.json()

    def search(self, question: str) -> Search:
        resp = self._post("/assistant/search", {"question": question})
        if resp.status_code != 200:
            raise ApiError(f"Search failed ({resp.status_code}): {resp.text[:200]}")
        b = resp.json()
        return Search(b["encoder"], b["refuse_distance"], b["far"], b["hits"])

    def ask(self, question: str) -> Answer:
        """One question with no conversation before it, read to the end of the stream."""
        start = time.monotonic()
        answer = Answer()
        try:
            resp = self._post(
                "/assistant/ask", {"question": question, "history": []}, timeout=ASK_TIMEOUT
            )
        except QuestionError as e:
            answer.error = str(e)
            answer.seconds = round(time.monotonic() - start, 1)
            return answer
        if resp.status_code != 200:
            answer.error = f"({resp.status_code}) {resp.text[:200]}"
        else:
            for line in resp.text.splitlines():
                if not line.strip():
                    continue
                e = json.loads(line)
                if e["type"] == "text":
                    answer.text += e["text"]
                elif e["type"] == "end":
                    answer.refused = e["refused"]
                    answer.cited = list(e["cited"])
                    answer.removed = e["removed"]
                    answer.model = e["model"]
                elif e["type"] == "error":
                    answer.error = e["message"]
        answer.seconds = round(time.monotonic() - start, 1)
        return answer
