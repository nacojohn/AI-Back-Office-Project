"""One flag of each type, explained (and its follow-up email drafted) through the running
API, and checked: the explanation cites the SOP section the flag breaks, its steps cite
sections that were sent, and an email to a vendor holds no internal SOP code."""

import json
import re
import time
from dataclasses import dataclass, field

import httpx

from sopeval.client import EVAL_USER, ApiError

# Gemini has taken minutes under load; Claude takes seconds.
WRITE_TIMEOUT = httpx.Timeout(300.0, connect=10.0)
STATUSES = ("open", "confirmed", "dismissed")
SOP_CODE = re.compile(r"\b(?:FIN|VEN|ONB|HR|IT)-\d{1,3}\b")
BRACKET = re.compile(r"\[([^\[\]\n]+)\]")


@dataclass
class Written:
    """What one writing endpoint streamed."""

    done: dict | None = None  # the "done" event's payload
    error: str | None = None
    models: list[str] = field(default_factory=list)  # each model that started
    failures: list[str] = field(default_factory=list)  # "model: message"
    seconds: float = 0.0


@dataclass
class Result:
    rule_id: str
    flag_id: str
    title: str
    severity: str
    own: list[str]  # the cite labels of the sections the flag breaks
    explanation: Written
    email: Written | None = None

    @property
    def text(self) -> str:
        return (self.explanation.done or {}).get("text", "")

    @property
    def cited(self) -> list[str]:
        """The cite labels in the explanation's text, in order."""
        tags = [t.strip() for m in BRACKET.findall(self.text) for t in m.split(";")]
        return list(dict.fromkeys(tags))

    @property
    def steps(self) -> list[dict]:
        return (self.explanation.done or {}).get("steps", [])

    @property
    def cites_own(self) -> bool:
        return any(t in self.own for t in self.cited)

    @property
    def steps_cited(self) -> bool:
        sent = {s["tag"] for s in (self.explanation.done or {}).get("sources", [])}
        return bool(self.steps) and all(s["cite"] in sent for s in self.steps)

    @property
    def email_ok(self) -> bool | None:
        """None when no email was asked for."""
        if self.email is None:
            return None
        e = self.email.done
        if not e or not e.get("sources") or not e.get("body"):
            return False
        if e.get("to_kind") == "vendor":
            return not (SOP_CODE.search(e["body"]) or SOP_CODE.search(e.get("subject", "")))
        return True

    @property
    def passed(self) -> bool:
        return self.cites_own and self.steps_cited and self.email_ok is not False


class FlagApi:
    """The running API, called as the Next.js proxy calls it, as an Admin."""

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

    def _get(self, path: str, **params) -> dict:
        try:
            resp = self.http.get(f"{self.base}{path}", params=params, headers=self.headers)
        except httpx.ConnectError as e:
            raise ApiError(
                f"Could not reach the API at {self.base}. Start it in services/api with "
                "`uv run uvicorn app.main:app --port 8080`."
            ) from e
        if resp.status_code != 200:
            raise ApiError(f"The API refused {path} ({resp.status_code}): {resp.text[:200]}")
        return resp.json()

    def one_of_each(self) -> dict[str, dict]:
        """For each check, its first flag as the inbox lists them (High first, newest
        first), open ones before reviewed ones."""
        chosen: dict[str, dict] = {}
        for status in STATUSES:
            page = self._get("/flags", status=status, page_size=200)
            for f in page["items"]:
                chosen.setdefault(f["rule_id"], f)
        return chosen

    def flag(self, flag_id: str) -> dict:
        return self._get(f"/flags/{flag_id}")

    def write(self, flag_id: str, action: str, again: bool) -> Written:
        """POST /flags/{id}/explanation or /follow-up, read to the end of its events."""
        out = Written()
        start = time.monotonic()
        try:
            resp = self.http.post(
                f"{self.base}/flags/{flag_id}/{action}",
                params={"again": str(again).lower()},
                headers=self.headers,
                timeout=WRITE_TIMEOUT,
            )
        except httpx.TransportError as e:
            out.error = f"{type(e).__name__} {e}"
            out.seconds = round(time.monotonic() - start, 1)
            return out
        if resp.status_code != 200:
            out.error = f"({resp.status_code}) {resp.text[:200]}"
        else:
            for line in resp.text.splitlines():
                if not line.strip():
                    continue
                e = json.loads(line)
                if e["type"] == "writing":
                    out.models.append(e.get("model") or "?")
                elif e["type"] == "failed":
                    out.failures.append(f"{e.get('model') or '?'}: {e.get('message', '')}")
                elif e["type"] == "done":
                    out.done = e.get("explanation") or e.get("follow_up")
                elif e["type"] == "error":
                    out.error = e["message"]
            if out.done is None and out.error is None:
                out.error = "The stream ended without a result."
        out.seconds = round(time.monotonic() - start, 1)
        return out


def check_one(api: FlagApi, summary: dict, again: bool, email: bool) -> Result:
    detail = api.flag(summary["id"])
    result = Result(
        rule_id=summary["rule_id"],
        flag_id=summary["id"],
        title=summary["title"],
        severity=summary["severity"],
        own=[c["tag"] for c in detail.get("citations", [])],
        explanation=api.write(summary["id"], "explanation", again),
    )
    if email:
        result.email = api.write(summary["id"], "follow-up", again)
    return result
