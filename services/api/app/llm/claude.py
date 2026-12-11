"""Claude through the Anthropic SDK: the other answer writer (docs/assistant.md,
"Answer model"). Claude Haiku at low effort: the cheapest current Claude, which is
enough to answer from a few SOP sections."""

import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager

import anthropic

from app.llm.errors import GeneratorError

MAX_TOKENS = 8000  # answers are a short paragraph or a few bullets
RETRIES = 4  # the SDK retries 429, 529 and 5xx with backoff before the stream starts

BUSY = "Claude is busy or the account's limit was reached. Try again in a minute."


class ClaudeError(GeneratorError):
    pass


def make_client(api_key: str) -> anthropic.Anthropic:
    return anthropic.Anthropic(api_key=api_key, max_retries=RETRIES, timeout=120.0)


@contextmanager
def _plain_errors():
    """The SDK's errors as messages fit to show the person asking."""
    try:
        yield
    except anthropic.AuthenticationError as e:
        raise ClaudeError("Claude refused the API key (ANTHROPIC_API_KEY).") from e
    except (anthropic.RateLimitError, anthropic.OverloadedError) as e:
        raise ClaudeError(BUSY) from e
    except anthropic.APIStatusError as e:
        raise ClaudeError(f"Claude refused the request ({e.status_code}): {e.message}") from e
    except anthropic.APIConnectionError as e:
        raise ClaudeError(f"Could not reach Claude: {e}") from e


class ClaudeGenerator:
    """Writes text with a Claude model, streamed as it is written."""

    def __init__(
        self,
        api_key: str,
        model: str,
        effort: str = "low",
        on_request: Callable[[], None] = lambda: None,
        client: anthropic.Anthropic | None = None,
    ):
        if not api_key and client is None:
            raise ClaudeError("ANTHROPIC_API_KEY is not set, so Claude can't answer.")
        if not model:
            raise ClaudeError("ANTHROPIC_MODEL is not set, so Claude can't answer.")
        self.client = client or make_client(api_key)
        self.name = model
        self.effort = effort
        self.on_request = on_request

    def _request(self, system: str, turns: list[dict], **config) -> dict:
        if self.effort:
            config["effort"] = self.effort
        return {
            "model": self.name,
            "max_tokens": MAX_TOKENS,
            "system": system,
            "messages": [{"role": t["role"], "content": t["text"]} for t in turns],
            "output_config": config,
        }

    def stream(self, system: str, turns: list[dict]) -> Iterator[str]:
        """Yields the answer's text in pieces. `turns`: {"role": "user" | "assistant",
        "text": ...}, ending with the question."""
        with _plain_errors(), self.client.messages.stream(**self._request(system, turns)) as stream:
            self.on_request()
            yield from stream.text_stream
            final = stream.get_final_message()
        if final.stop_reason == "refusal":
            # Branch on stop_reason; stop_details is informational and may be empty.
            raise ClaudeError("Claude declined to answer this question.")

    def structured(self, system: str, turns: list[dict], schema: dict) -> dict:
        """One reply as JSON that follows `schema` (structured outputs)."""
        request = self._request(system, turns, format={"type": "json_schema", "schema": schema})
        with _plain_errors():
            message = self.client.messages.create(**request)
        self.on_request()
        if message.stop_reason == "refusal":
            raise ClaudeError("Claude declined to write this.")
        if message.stop_reason == "max_tokens":
            raise ClaudeError("Claude's reply was cut off before it was complete.")
        text = next((b.text for b in message.content if b.type == "text"), "")
        try:
            return json.loads(text)
        except ValueError as e:
            raise ClaudeError("Claude's reply wasn't valid JSON.") from e
