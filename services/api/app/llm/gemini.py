"""Gemini through its REST API (docs/assistant.md). Only synthetic company data is
sent: on the free tier Google may use inputs to improve its products."""

import json
import math
import threading
import time
from collections import deque
from collections.abc import Callable, Iterator, Sequence
from typing import Literal

import httpx

from app.google_api import GoogleApiError, error_detail, open_stream, send
from app.llm.errors import GeneratorError

API = "https://generativelanguage.googleapis.com/v1beta"
DIMENSIONS = 768
# The free tier counts every text in a batch as one request: 100 a minute, 1,000 a
# day. Batches stay under the minute's limit, leaving room for questions.
TEXTS_PER_MINUTE = 90
BATCH = TEXTS_PER_MINUTE

Task = Literal["RETRIEVAL_DOCUMENT", "RETRIEVAL_QUERY"]


class GeminiError(GoogleApiError, GeneratorError):
    pass


class TextPacer:
    """Keeps the texts embedded in any 60 seconds at or under `per_minute`, across
    every encoder in this process."""

    def __init__(
        self,
        per_minute: int,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.per_minute = per_minute
        self.clock = clock
        self.sleep = sleep
        self._sent: deque[tuple[float, int]] = deque()
        self._lock = threading.Lock()

    def wait(self, n: int) -> None:
        with self._lock:
            while True:
                now = self.clock()
                while self._sent and self._sent[0][0] <= now - 60:
                    self._sent.popleft()
                used = sum(count for _, count in self._sent)
                if not self._sent or used + n <= self.per_minute:
                    self._sent.append((now, n))
                    return
                self.sleep(self._sent[0][0] + 60 - now)


PACER = TextPacer(TEXTS_PER_MINUTE)  # replaced in tests


def normalise(values: Sequence[float]) -> list[float]:
    """Unit length: Google's vectors below the full 3,072 dimensions are not."""
    norm = math.sqrt(sum(v * v for v in values))
    return [v / norm for v in values] if norm else list(values)


class GeminiEncoder:
    """Embeds text with a Gemini embedding model at 768 dimensions."""

    def __init__(
        self,
        http: httpx.Client,
        api_key: str,
        model: str,
        on_request: Callable[[int], None] = lambda texts: None,
    ):
        if not api_key:
            raise GeminiError("GEMINI_API_KEY is not set, so SOPs can't be embedded.")
        if not model:
            raise GeminiError("GEMINI_EMBED_MODEL is not set.")
        self.http = http
        self.api_key = api_key
        self.name = model
        self.on_request = on_request
        self.requests = 0  # HTTP requests
        self.texts = 0  # what the free tier counts

    def embed(self, texts: Sequence[str], task: Task, pace: bool = True) -> list[list[float]]:
        """`pace=False` for a question: the pacer keeps resyncs at 90 texts a minute so
        that questions have the rest of the free tier's 100."""
        vectors: list[list[float]] = []
        for start in range(0, len(texts), BATCH):
            vectors += self._batch(texts[start : start + BATCH], task, pace)
        return vectors

    def _batch(self, texts: Sequence[str], task: Task, pace: bool) -> list[list[float]]:
        model = f"models/{self.name}"
        if pace:
            PACER.wait(len(texts))
        resp = send(
            self.http,
            "POST",
            f"{API}/{model}:batchEmbedContents",
            what="Gemini",
            headers={"x-goog-api-key": self.api_key},
            json={
                "requests": [
                    {
                        "model": model,
                        "content": {"parts": [{"text": text}]},
                        "taskType": task,
                        "outputDimensionality": DIMENSIONS,
                    }
                    for text in texts
                ]
            },
        )
        if resp.status_code == 429:
            raise GeminiError(
                "Gemini's free-tier limit was reached. Try again in a minute, or tomorrow "
                f"if today's requests are used up. Gemini said: {error_detail(resp)}"
            )
        if resp.status_code >= 400:
            raise GeminiError(
                f"Gemini refused the request ({resp.status_code}): {error_detail(resp)}"
            )
        self.requests += 1
        self.texts += len(texts)
        self.on_request(len(texts))
        embeddings = resp.json().get("embeddings", [])
        if len(embeddings) != len(texts):
            raise GeminiError(f"Gemini returned {len(embeddings)} vectors for {len(texts)} texts.")
        vectors = [normalise(e["values"]) for e in embeddings]
        if any(len(v) != DIMENSIONS for v in vectors):
            raise GeminiError(f"Gemini returned vectors that are not {DIMENSIONS} long.")
        return vectors


BUSY = (
    "Gemini's free tier is busy or used up for now. Try again in a minute, or tomorrow "
    "if today's requests are used up."
)


class GeminiGenerator:
    """Writes text with a Gemini Flash model, streamed as it is written."""

    def __init__(
        self,
        http: httpx.Client,
        api_key: str,
        model: str,
        thinking: str = "low",
        on_request: Callable[[], None] = lambda: None,
    ):
        if not api_key:
            raise GeminiError("GEMINI_API_KEY is not set, so the assistant can't answer.")
        if not model:
            raise GeminiError("GEMINI_MODEL is not set, so the assistant can't answer.")
        self.http = http
        self.api_key = api_key
        self.name = model
        self.thinking = thinking
        self.on_request = on_request

    def stream(self, system: str, turns: list[dict]) -> Iterator[str]:
        """Yields the answer's text in pieces. `turns`: {"role": "user" | "assistant",
        "text": ...}, ending with the question."""
        contents = [
            {"role": "user" if t["role"] == "user" else "model", "parts": [{"text": t["text"]}]}
            for t in turns
        ]
        config: dict = {"temperature": 0.2}
        if self.thinking:
            config["thinkingConfig"] = {"thinkingLevel": self.thinking}
        resp = open_stream(
            self.http,
            "POST",
            f"{API}/models/{self.name}:streamGenerateContent",
            what="Gemini",
            params={"alt": "sse"},
            headers={"x-goog-api-key": self.api_key},
            json={
                "systemInstruction": {"parts": [{"text": system}]},
                "contents": contents,
                "generationConfig": config,
            },
        )
        if resp.status_code in (429, 503):
            raise GeminiError(f"{BUSY} Gemini said: {error_detail(resp)}")
        if resp.status_code >= 400:
            raise GeminiError(
                f"Gemini refused the request ({resp.status_code}): {error_detail(resp)}"
            )
        self.on_request()
        try:
            for line in resp.iter_lines():
                if not line.startswith("data:"):
                    continue
                event = json.loads(line[5:])
                if "error" in event:
                    raise GeminiError(f"Gemini stopped: {event['error'].get('message', '')}")
                for candidate in event.get("candidates", [])[:1]:
                    for part in (candidate.get("content") or {}).get("parts", []):
                        if part.get("text") and not part.get("thought"):
                            yield part["text"]
        except httpx.TransportError as e:
            raise GeminiError(f"Gemini stopped answering: {e}") from e
        finally:
            resp.close()
