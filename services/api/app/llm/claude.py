"""Claude through the Anthropic SDK: the backup answer writer (docs/assistant.md,
"Answer model"). Claude Haiku at low effort: the cheapest current Claude, which is
enough to answer from a few SOP sections."""

from collections.abc import Callable, Iterator

import anthropic

from app.llm.errors import GeneratorError

MAX_TOKENS = 8000  # answers are a short paragraph or a few bullets
RETRIES = 4  # the SDK retries 429, 529 and 5xx with backoff before the stream starts

BUSY = "Claude is busy or the account's limit was reached. Try again in a minute."


class ClaudeError(GeneratorError):
    pass


def make_client(api_key: str) -> anthropic.Anthropic:
    return anthropic.Anthropic(api_key=api_key, max_retries=RETRIES, timeout=120.0)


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

    def stream(self, system: str, turns: list[dict]) -> Iterator[str]:
        """Yields the answer's text in pieces. `turns`: {"role": "user" | "assistant",
        "text": ...}, ending with the question."""
        config = {"effort": self.effort} if self.effort else {}
        try:
            with self.client.messages.stream(
                model=self.name,
                max_tokens=MAX_TOKENS,
                system=system,
                messages=[{"role": t["role"], "content": t["text"]} for t in turns],
                output_config=config,
            ) as stream:
                self.on_request()
                yield from stream.text_stream
                final = stream.get_final_message()
        except anthropic.AuthenticationError as e:
            raise ClaudeError("Claude refused the API key (ANTHROPIC_API_KEY).") from e
        except (anthropic.RateLimitError, anthropic.OverloadedError) as e:
            raise ClaudeError(BUSY) from e
        except anthropic.APIStatusError as e:
            raise ClaudeError(f"Claude refused the request ({e.status_code}): {e.message}") from e
        except anthropic.APIConnectionError as e:
            raise ClaudeError(f"Could not reach Claude: {e}") from e
        if final.stop_reason == "refusal":
            # Branch on stop_reason; stop_details is informational and may be empty.
            raise ClaudeError("Claude declined to answer this question.")
