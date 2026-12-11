"""OpenAI embeddings through its REST API, the backup encoder (docs/assistant.md,
"Encoder setting (4e)"). Paid per token, so there is no pacer; set a monthly spend
limit on the OpenAI account."""

from collections.abc import Callable, Sequence

import httpx

from app.google_api import error_detail, send
from app.llm.errors import EncoderError
from app.llm.gemini import DIMENSIONS, Task, normalise

API = "https://api.openai.com/v1/embeddings"
BATCH = 256  # OpenAI takes up to 2,048 inputs a request; smaller keeps requests short


class OpenAIError(EncoderError):
    pass


class OpenAIEncoder:
    """Embeds text with an OpenAI embedding model at 768 dimensions, like Gemini's, so
    the same table holds either. The task is ignored: OpenAI has no task types."""

    def __init__(
        self,
        http: httpx.Client,
        api_key: str,
        model: str,
        on_request: Callable[[int], None] = lambda texts: None,
    ):
        if not api_key:
            raise OpenAIError("OPENAI_API_KEY is not set, so SOPs can't be embedded with OpenAI.")
        self.http = http
        self.api_key = api_key
        self.name = model
        self.on_request = on_request
        self.requests = 0
        self.texts = 0

    def embed(self, texts: Sequence[str], task: Task, pace: bool = True) -> list[list[float]]:
        vectors: list[list[float]] = []
        for start in range(0, len(texts), BATCH):
            vectors += self._batch(texts[start : start + BATCH])
        return vectors

    def _batch(self, texts: Sequence[str]) -> list[list[float]]:
        resp = send(
            self.http,
            "POST",
            API,
            what="OpenAI",
            headers={"authorization": f"Bearer {self.api_key}"},
            json={
                "model": self.name,
                "input": list(texts),
                "dimensions": DIMENSIONS,
                "encoding_format": "float",
            },
        )
        if resp.status_code == 429:
            raise OpenAIError(
                "OpenAI's rate or spend limit was reached. Try again later, or check the "
                f"account's limits. OpenAI said: {error_detail(resp)}"
            )
        if resp.status_code >= 400:
            raise OpenAIError(
                f"OpenAI refused the request ({resp.status_code}): {error_detail(resp)}"
            )
        self.requests += 1
        self.texts += len(texts)
        self.on_request(len(texts))
        data = sorted(resp.json().get("data", []), key=lambda d: d["index"])
        if len(data) != len(texts):
            raise OpenAIError(f"OpenAI returned {len(data)} vectors for {len(texts)} texts.")
        vectors = [normalise(d["embedding"]) for d in data]
        if any(len(v) != DIMENSIONS for v in vectors):
            raise OpenAIError(f"OpenAI returned vectors that are not {DIMENSIONS} long.")
        return vectors
