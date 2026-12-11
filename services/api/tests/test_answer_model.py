"""The answer model (docs/assistant.md, "Answer model"): the Admin chooses Gemini Flash
or Claude Haiku, and the other is the backup. Claude is a fake Anthropic client;
nothing here reaches Google or Anthropic."""

import json
from types import SimpleNamespace

import anthropic
import httpx2
import pytest
from sqlalchemy import select

from app.db.models import AiUsage
from app.main import app
from app.routers.assistant import get_claude_client
from tests.fake_google import too_many
from tests.fake_intuit import SETTINGS, headers
from tests.test_assistant import NEAR, SEPARATION, indexed, text_of, use  # noqa: F401

WITH_CLAUDE = NEAR.model_copy(update={"anthropic_api_key": "claude-key"})


def api_error(cls, status: int):
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    return cls("Overloaded", response=httpx2.Response(status, request=request), body=None)


class FakeStream:
    def __init__(self, pieces, stop_reason, error):
        self.pieces, self.stop_reason, self.error = pieces, stop_reason, error

    def __enter__(self):
        if self.error and not self.pieces:
            raise self.error  # refused before the stream started
        return self

    def __exit__(self, *exc):
        return False

    @property
    def text_stream(self):
        yield from self.pieces
        if self.error:
            raise self.error  # broke off mid-answer

    def get_final_message(self):
        return SimpleNamespace(stop_reason=self.stop_reason)


class FakeClaude:
    """Stands in for anthropic.Anthropic: messages.stream(...) as a context manager."""

    def __init__(self):
        self.calls: list[dict] = []
        self.queue: list = []  # pieces, an exception, or ("refusal", pieces)
        self.messages = self

    def stream(self, **kwargs):
        self.calls.append(kwargs)
        answer = self.queue.pop(0) if self.queue else ["Claude says [FIN-01 §4]."]
        if isinstance(answer, Exception):
            return FakeStream([], "end_turn", answer)
        if isinstance(answer, tuple):
            return FakeStream(answer[1], answer[0], None)
        if answer and isinstance(answer[-1], Exception):
            return FakeStream(answer[:-1], "end_turn", answer[-1])
        return FakeStream(answer, "end_turn", None)


@pytest.fixture
def claude(indexed):  # noqa: F811
    fake = FakeClaude()
    app.dependency_overrides[get_claude_client] = lambda: fake
    use(WITH_CLAUDE)
    return fake


def ask(api, question=SEPARATION) -> list[dict]:
    resp = api.post("/assistant/ask", headers=headers(), json={"question": question})
    assert resp.status_code == 200, resp.text
    return [json.loads(line) for line in resp.text.splitlines()]


def choose(api, name: str, access="admin"):
    return api.put("/assistant/answer-model", headers=headers(access), json={"name": name})


def answers(sessions) -> dict[str, int]:
    with sessions() as db:
        rows = db.scalars(select(AiUsage).where(AiUsage.kind == "generate"))
        return {u.provider: u.requests for u in rows}


def test_claude_answers_when_chosen(indexed, claude, google, sessions):  # noqa: F811
    assert choose(indexed, "claude").json() == {"chosen": "claude"}
    events = ask(indexed)
    assert text_of(events) == "Claude says [FIN-01 §4]."
    assert events[-1]["model"] == "claude-haiku-5-5" and events[-1]["cited"] == ["FIN-01 §4"]
    assert google.calls("generate") == []
    (call,) = claude.calls
    assert call["model"] == "claude-haiku-5-5"
    assert call["output_config"] == {"effort": "low"}
    assert "temperature" not in call  # Haiku 5.5 rejects sampling parameters
    assert "only its standard operating procedures" in call["system"]
    assert call["messages"][-1]["role"] == "user"
    assert '<section cite="FIN-01 §4">' in call["messages"][-1]["content"]
    assert answers(sessions) == {"anthropic": 1}


def test_the_conversation_reaches_claude_with_its_roles(indexed, claude):  # noqa: F811
    choose(indexed, "claude")
    history = [
        {"role": "user", "text": "Who approves $3,200?"},
        {"role": "assistant", "text": "The Controller [FIN-01 §2]."},
    ]
    indexed.post(
        "/assistant/ask", headers=headers(), json={"question": "And more?", "history": history}
    )
    roles = [m["role"] for m in claude.calls[0]["messages"]]
    assert roles == ["user", "assistant", "user"]


def test_claude_is_the_backup_when_gemini_is_busy(indexed, claude, google, sessions):  # noqa: F811
    google.generate_queue += [too_many()] * 5  # every retry used up
    events = ask(indexed)
    assert events[-1]["model"] == "claude-haiku-5-5"
    assert text_of(events) == "Claude says [FIN-01 §4]."
    assert answers(sessions) == {"anthropic": 1}  # Gemini never started an answer


def test_gemini_is_the_backup_when_claude_is_busy_or_declines(indexed, claude, sessions):  # noqa: F811
    choose(indexed, "claude")
    claude.queue.append(api_error(anthropic.RateLimitError, 429))
    assert ask(indexed)[-1]["model"] == "gemini-3.5-flash"
    claude.queue.append(("refusal", []))
    assert ask(indexed)[-1]["model"] == "gemini-3.5-flash"
    assert answers(sessions) == {"gemini": 2, "anthropic": 1}  # the refusal was a request


def test_no_backup_once_text_was_shown(indexed, claude, google):  # noqa: F811
    choose(indexed, "claude")
    claude.queue.append(["Partly ", api_error(anthropic.OverloadedError, 529)])
    events = ask(indexed)
    assert text_of(events) == "Partly "
    assert events[-1] == {
        "type": "error",
        "message": "Claude is busy or the account's limit was reached. Try again in a minute.",
    }
    assert google.calls("generate") == []


def test_without_an_anthropic_key_there_is_no_backup(indexed, google):  # noqa: F811
    google.generate_queue += [too_many()] * 5
    events = ask(indexed)
    assert events[-1]["type"] == "error"
    assert "free tier is busy or used up" in events[-1]["message"]


def test_claude_cant_be_chosen_without_its_key(indexed):  # noqa: F811
    resp = choose(indexed, "claude")
    assert resp.status_code == 409
    assert resp.json()["detail"] == (
        "Claude Haiku can't be chosen: ANTHROPIC_API_KEY is not set on the server."
    )


def test_choosing_is_admin_only_and_checked(indexed, claude):  # noqa: F811
    assert choose(indexed, "claude", "staff").status_code == 403
    assert choose(indexed, "gpt").status_code == 422
    choose(indexed, "claude")
    status = indexed.get("/sop/status", headers=headers()).json()["answer_models"]
    assert status["chosen"] == "claude"
    claude_option = status["options"][1]
    assert claude_option["available"] is True
    assert claude_option["detail"] == "Paid per token, about $0.0005 an answer."
    assert SETTINGS.anthropic_api_key == ""
