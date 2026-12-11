"""Shared plumbing for Google APIs (Drive and Gemini): one pooled HTTP client, and
retries with backoff when Google answers 429 or a 5xx."""

import time
from functools import lru_cache

import httpx

RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
ATTEMPTS = 5
MAX_WAIT = 60.0
SLEEP = time.sleep  # replaced in tests


class GoogleApiError(Exception):
    """A Google API call failed; the message is fit to show an Admin."""


@lru_cache
def get_google_http() -> httpx.Client:
    """One pooled HTTP client for Google, shared by requests in this process."""
    return httpx.Client(timeout=httpx.Timeout(60.0, connect=10.0), follow_redirects=True)


def retry_delay(resp: httpx.Response) -> float | None:
    """How long Google asks us to wait: the Retry-After header, or Gemini's RetryInfo
    ("retryDelay": "5s") in the error body."""
    header = resp.headers.get("retry-after")
    if header:
        try:
            return float(header)
        except ValueError:
            pass
    try:
        details = resp.json().get("error", {}).get("details", [])
    except (ValueError, AttributeError):
        return None
    for detail in details if isinstance(details, list) else []:
        delay = str(detail.get("retryDelay", "")) if isinstance(detail, dict) else ""
        if delay.endswith("s"):
            try:
                return float(delay[:-1])
            except ValueError:
                pass
    return None


def _wait(resp: httpx.Response | None, attempt: int) -> float:
    backoff = 2.0**attempt
    asked = retry_delay(resp) if resp is not None else None
    # One extra second past Google's hint, so the quota window has really moved on.
    return min(max(backoff, asked + 1) if asked is not None else backoff, MAX_WAIT)


def _hopeless(resp: httpx.Response) -> bool:
    """Google asks for a longer wait than we would ever make, such as a free-tier daily
    quota used up until tomorrow: answer now rather than retry in vain."""
    asked = retry_delay(resp)
    return asked is not None and asked > MAX_WAIT


def send(http: httpx.Client, method: str, url: str, *, what: str, **kwargs) -> httpx.Response:
    """Sends one request, retrying on 429, 5xx and dropped connections. Returns the
    last answer, which may still be an error; `what` names the call in messages."""
    for attempt in range(ATTEMPTS):
        last = attempt == ATTEMPTS - 1
        try:
            resp = http.request(method, url, **kwargs)
        except httpx.TransportError as e:
            if last:
                raise GoogleApiError(f"Could not reach {what}: {e}") from e
            SLEEP(_wait(None, attempt))
            continue
        if resp.status_code not in RETRY_STATUSES or last or _hopeless(resp):
            return resp
        SLEEP(_wait(resp, attempt))
    raise AssertionError("unreachable")


def open_stream(
    http: httpx.Client, method: str, url: str, *, what: str, **kwargs
) -> httpx.Response:
    """Like `send`, for a streamed answer: retries until the answer's status is final,
    then returns it open, before its body is read. The caller closes it."""
    for attempt in range(ATTEMPTS):
        last = attempt == ATTEMPTS - 1
        try:
            resp = http.send(http.build_request(method, url, **kwargs), stream=True)
        except httpx.TransportError as e:
            if last:
                raise GoogleApiError(f"Could not reach {what}: {e}") from e
            SLEEP(_wait(None, attempt))
            continue
        if resp.status_code < 400:
            return resp
        resp.read()  # an error's body is small; read it for the message or retry delay
        resp.close()
        if resp.status_code not in RETRY_STATUSES or last or _hopeless(resp):
            return resp
        SLEEP(_wait(resp, attempt))
    raise AssertionError("unreachable")


def error_detail(resp: httpx.Response) -> str:
    """Google's own message from an error answer, if it has one."""
    try:
        body = resp.json()
    except ValueError:
        return resp.text[:200]
    error = body.get("error") if isinstance(body, dict) else None
    if isinstance(error, dict) and error.get("message"):
        return str(error["message"])
    return resp.text[:200]
