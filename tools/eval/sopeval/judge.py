"""The judge: a model compares each answer with the test set's expected answer and says
correct, partly correct or wrong. Gemini by default (the plan's free-tier judge);
Claude when asked or when Gemini can't answer."""

import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

import httpx

Verdict = Literal["correct", "partly", "wrong"]

GEMINI = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
CLAUDE = "https://api.anthropic.com/v1/messages"
RETRY = frozenset({429, 500, 502, 503, 504, 529})
ATTEMPTS = 6
TIMEOUT = httpx.Timeout(180.0, connect=10.0)

SYSTEM = """You grade answers from a company's SOP assistant against an expected \
answer written by the person who made the test.

Verdicts:
- "correct": the answer gives every key fact of the expected answer (people, amounts, \
days, limits, steps, yes or no) and nothing that contradicts it or the expected answer's \
intent. Extra detail that is consistent is fine. Wording, order and citations in \
square brackets don't matter.
- "partly": nothing is wrong, but a key fact of the expected answer is missing.
- "wrong": a fact contradicts the expected answer, the yes or no is wrong, or the answer \
refuses or says the SOPs don't cover a question the expected answer answers.

Give the verdict and one short sentence saying why."""

SCHEMA = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": ["correct", "partly", "wrong"]},
        "reason": {"type": "string"},
    },
    "required": ["verdict", "reason"],
    "additionalProperties": False,
}


@dataclass
class Judgment:
    verdict: Verdict
    reason: str
    judge: str  # the model that judged


class JudgeError(Exception):
    pass


def prompt(question: str, expected: str, answer: str) -> str:
    return (
        f"Question:\n{question}\n\nExpected answer:\n{expected}\n\n"
        f"The assistant's answer:\n{answer or '(no answer)'}"
    )


def _retry_delay(resp: httpx.Response, attempt: int) -> float:
    backoff = 2.0**attempt
    asked = resp.headers.get("retry-after")
    try:
        if asked:
            return min(max(float(asked) + 1, backoff), 60.0)
        for d in resp.json().get("error", {}).get("details", []):
            if str(d.get("retryDelay", "")).endswith("s"):
                return min(max(float(d["retryDelay"][:-1]) + 1, backoff), 60.0)
    except (ValueError, AttributeError, TypeError):
        pass
    return min(backoff, 60.0)


def post(http: httpx.Client, url: str, sleep: Callable[[float], None], **kwargs) -> httpx.Response:
    """Retries busy answers (429, 5xx, Anthropic's 529) and dropped connections."""
    for attempt in range(ATTEMPTS):
        last = attempt == ATTEMPTS - 1
        try:
            resp = http.post(url, timeout=TIMEOUT, **kwargs)
        except httpx.TransportError as e:
            if last:
                raise JudgeError(f"Could not reach the judge: {e}") from e
            sleep(min(2.0**attempt, 60.0))
            continue
        if resp.status_code not in RETRY or last:
            return resp
        sleep(_retry_delay(resp, attempt))
    raise AssertionError("unreachable")


def _verdict(text: str, judge: str) -> Judgment:
    try:
        value = json.loads(text)
        verdict = value["verdict"]
        if verdict not in ("correct", "partly", "wrong"):
            raise ValueError(verdict)
        return Judgment(verdict, str(value.get("reason", "")), judge)
    except (ValueError, KeyError, TypeError) as e:
        raise JudgeError(f"{judge} gave no verdict: {text[:200]}") from e


class GeminiJudge:
    def __init__(self, http: httpx.Client, api_key: str, model: str, sleep=time.sleep):
        if not api_key:
            raise JudgeError("GEMINI_API_KEY is not set, so Gemini can't judge.")
        self.http, self.api_key, self.name, self.sleep = http, api_key, model, sleep

    def __call__(self, question: str, expected: str, answer: str) -> Judgment:
        resp = post(
            self.http,
            GEMINI.format(model=self.name),
            self.sleep,
            headers={"x-goog-api-key": self.api_key},
            json={
                "systemInstruction": {"parts": [{"text": SYSTEM}]},
                "contents": [
                    {"role": "user", "parts": [{"text": prompt(question, expected, answer)}]}
                ],
                "generationConfig": {
                    "temperature": 0,
                    "responseMimeType": "application/json",
                    "responseJsonSchema": SCHEMA,
                    "thinkingConfig": {"thinkingLevel": "low"},
                },
            },
        )
        if resp.status_code != 200:
            raise JudgeError(f"Gemini refused to judge ({resp.status_code}): {resp.text[:200]}")
        candidates = resp.json().get("candidates") or [{}]
        parts = (candidates[0].get("content") or {}).get("parts", [])
        return _verdict(
            "".join(p.get("text", "") for p in parts if not p.get("thought")), self.name
        )


class ClaudeJudge:
    def __init__(self, http: httpx.Client, api_key: str, model: str, sleep=time.sleep):
        if not api_key:
            raise JudgeError("ANTHROPIC_API_KEY is not set, so Claude can't judge.")
        self.http, self.api_key, self.name, self.sleep = http, api_key, model, sleep

    def __call__(self, question: str, expected: str, answer: str) -> Judgment:
        resp = post(
            self.http,
            CLAUDE,
            self.sleep,
            headers={"x-api-key": self.api_key, "anthropic-version": "2023-06-01"},
            json={
                "model": self.name,
                "max_tokens": 1000,
                "system": SYSTEM,
                "messages": [{"role": "user", "content": prompt(question, expected, answer)}],
                "output_config": {
                    "effort": "low",
                    "format": {"type": "json_schema", "schema": SCHEMA},
                },
            },
        )
        if resp.status_code != 200:
            raise JudgeError(f"Claude refused to judge ({resp.status_code}): {resp.text[:200]}")
        body = resp.json()
        text = "".join(
            b.get("text", "") for b in body.get("content", []) if b.get("type") == "text"
        )
        return _verdict(text, self.name)


class Judges:
    """The first judge, then the others when it fails (busy all day, out of quota)."""

    def __init__(self, judges: list):
        self.judges = judges

    def __call__(self, question: str, expected: str, answer: str) -> Judgment:
        errors = []
        for judge in self.judges:
            try:
                return judge(question, expected, answer)
            except JudgeError as e:
                errors.append(str(e))
        raise JudgeError(" / ".join(errors))
