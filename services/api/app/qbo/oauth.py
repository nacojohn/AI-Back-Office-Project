"""Intuit OAuth 2.0: the authorization URL, code exchange, refresh and revoke.
https://developer.intuit.com/app/developer/qbo/docs/develop/authentication-and-authorization/oauth-2.0"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

import httpx

from app.config import Settings

AUTHORIZE_URL = "https://appcenter.intuit.com/connect/oauth2"
TOKEN_URL = "https://oauth.platform.intuit.com/oauth2/v1/tokens/bearer"
REVOKE_URL = "https://developer.api.intuit.com/v2/oauth2/tokens/revoke"
SCOPE = "com.intuit.quickbooks.accounting"
TIMEOUT = httpx.Timeout(30.0)


class NotConfigured(Exception):
    """The QuickBooks app keys are missing from the environment."""


class OAuthError(Exception):
    """Intuit refused a token request. `invalid_grant` means the user must connect again."""

    def __init__(self, message: str, code: str = ""):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Tokens:
    access_token: str
    access_expires_at: datetime
    refresh_token: str
    refresh_expires_at: datetime


def require_keys(settings: Settings) -> None:
    missing = [
        name
        for name, value in (
            ("QBO_CLIENT_ID", settings.qbo_client_id),
            ("QBO_CLIENT_SECRET", settings.qbo_client_secret),
            ("QBO_REDIRECT_URI", settings.qbo_redirect_uri),
            ("QBO_TOKEN_KEY", settings.qbo_token_key),
        )
        if not value
    ]
    if settings.qbo_environment not in ("sandbox", "production"):
        missing.append("QBO_ENVIRONMENT (sandbox or production)")
    if missing:
        raise NotConfigured("QuickBooks is not configured: set " + ", ".join(missing))


def authorize_url(settings: Settings, state: str) -> str:
    require_keys(settings)
    query = {
        "client_id": settings.qbo_client_id,
        "response_type": "code",
        "scope": SCOPE,
        "redirect_uri": settings.qbo_redirect_uri,
        "state": state,
    }
    return f"{AUTHORIZE_URL}?{urlencode(query)}"


def _token_request(http: httpx.Client, settings: Settings, form: dict[str, str]) -> Tokens:
    require_keys(settings)
    now = datetime.now(UTC)
    try:
        resp = http.post(
            TOKEN_URL,
            data=form,
            auth=(settings.qbo_client_id, settings.qbo_client_secret),
            headers={"Accept": "application/json"},
            timeout=TIMEOUT,
        )
    except httpx.TransportError as e:
        raise OAuthError(f"Could not reach Intuit: {e.__class__.__name__}") from None
    body = _json(resp)
    if resp.status_code != 200:
        code = str(body.get("error", ""))
        raise OAuthError(f"Intuit refused the token request ({code or resp.status_code})", code)
    return Tokens(
        access_token=body["access_token"],
        access_expires_at=now + timedelta(seconds=int(body.get("expires_in", 3600))),
        refresh_token=body["refresh_token"],
        refresh_expires_at=now
        + timedelta(seconds=int(body.get("x_refresh_token_expires_in", 8_640_000))),
    )


def exchange_code(http: httpx.Client, settings: Settings, code: str) -> Tokens:
    return _token_request(
        http,
        settings,
        {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": settings.qbo_redirect_uri,
        },
    )


def refresh(http: httpx.Client, settings: Settings, refresh_token: str) -> Tokens:
    return _token_request(
        http, settings, {"grant_type": "refresh_token", "refresh_token": refresh_token}
    )


def revoke(http: httpx.Client, settings: Settings, refresh_token: str) -> bool:
    """Best effort: True if Intuit confirmed. Revoking the refresh token also revokes
    the access tokens issued with it."""
    try:
        resp = http.post(
            REVOKE_URL,
            json={"token": refresh_token},
            auth=(settings.qbo_client_id, settings.qbo_client_secret),
            headers={"Accept": "application/json"},
            timeout=TIMEOUT,
        )
    except httpx.TransportError:
        return False
    return resp.status_code == 200


def _json(resp: httpx.Response) -> dict:
    try:
        body = resp.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}
