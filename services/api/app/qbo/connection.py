"""The stored QuickBooks connection: one `qbo_connection` row with encrypted tokens.
The refresh token rotates, so every refresh saves the newest one."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

import httpx
from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.db.models import QboConnection, QboTransaction
from app.qbo import oauth
from app.qbo.client import QboClient
from app.qbo.oauth import NotConfigured, OAuthError, Tokens

# Refresh this long before the access token (1 hour) runs out.
EARLY_REFRESH = timedelta(minutes=5)


def _fresh(expires_at: datetime) -> bool:
    if expires_at.tzinfo is None:  # SQLite (tests) drops the time zone; stored as UTC
        expires_at = expires_at.replace(tzinfo=UTC)
    return expires_at - EARLY_REFRESH > datetime.now(UTC)


class NotConnected(Exception):
    """No usable connection: the Admin must connect QuickBooks (again)."""


def cipher(settings: Settings) -> Fernet:
    try:
        return Fernet(settings.qbo_token_key.encode())
    except (ValueError, TypeError):
        raise NotConfigured("QBO_TOKEN_KEY is not a valid key (32 url-safe base64 bytes)") from None


def _decrypt(f: Fernet, value: str) -> str:
    try:
        return f.decrypt(value.encode()).decode()
    except InvalidToken:
        raise NotConnected(
            "The stored QuickBooks tokens can't be read with the current QBO_TOKEN_KEY. "
            "Connect QuickBooks again."
        ) from None


def _apply(row: QboConnection, f: Fernet, tokens: Tokens) -> None:
    row.access_token = f.encrypt(tokens.access_token.encode()).decode()
    row.access_token_expires_at = tokens.access_expires_at
    row.refresh_token = f.encrypt(tokens.refresh_token.encode()).decode()
    row.refresh_token_expires_at = tokens.refresh_expires_at


def load(db: Session) -> QboConnection | None:
    return db.get(QboConnection, 1)


def save(
    db: Session,
    settings: Settings,
    *,
    realm_id: str,
    company_name: str,
    tokens: Tokens,
    connected_by: UUID | None,
) -> QboConnection:
    """Replaces any earlier connection. The caller commits. The cached copy of
    QuickBooks is kept only when reconnecting to the same company without having
    disconnected; otherwise it may belong to another company, so it is cleared and
    the next sync is a full load."""
    row = db.get(QboConnection, 1, with_for_update=True)
    if row is None or row.realm_id != realm_id:
        db.execute(delete(QboTransaction))
        row = row or QboConnection(id=1)
        row.synced_through = None
    row.realm_id = realm_id
    row.company_name = company_name
    row.environment = settings.qbo_environment
    row.connected_by = connected_by
    row.connected_at = datetime.now(UTC)
    _apply(row, cipher(settings), tokens)
    db.add(row)
    return row


def remove(db: Session) -> None:
    db.execute(delete(QboConnection))


def refresh_token(db: Session, settings: Settings) -> str | None:
    row = load(db)
    return _decrypt(cipher(settings), row.refresh_token) if row else None


class TokenSource:
    """Hands the client a valid access token, refreshing it when it is close to expiry
    (or when QuickBooks answered 401). Refreshes are serialized with a row lock so two
    workers never spend the same refresh token."""

    def __init__(self, sessions: sessionmaker, settings: Settings, http: httpx.Client):
        self.sessions = sessions
        self.settings = settings
        self.http = http

    def __call__(self, force_refresh: bool = False) -> str:
        f = cipher(self.settings)
        if not force_refresh:
            with self.sessions() as db:
                row = load(db)
                if row is None:
                    raise NotConnected("QuickBooks is not connected.")
                if _fresh(row.access_token_expires_at):
                    return _decrypt(f, row.access_token)
        return self._refresh(f, force_refresh)

    def _refresh(self, f: Fernet, forced: bool) -> str:
        with self.sessions() as db, db.begin():
            row = db.execute(
                select(QboConnection).where(QboConnection.id == 1).with_for_update()
            ).scalar_one_or_none()
            if row is None:
                raise NotConnected("QuickBooks is not connected.")
            # Another worker may have refreshed while this one waited for the lock.
            fresh = _fresh(row.access_token_expires_at)
            if fresh and not forced:
                return _decrypt(f, row.access_token)
            try:
                tokens = oauth.refresh(self.http, self.settings, _decrypt(f, row.refresh_token))
            except OAuthError as e:
                if e.code == "invalid_grant":
                    raise NotConnected(
                        "QuickBooks access expired or was revoked. Connect QuickBooks again."
                    ) from None
                raise
            _apply(row, f, tokens)
            return tokens.access_token


def connected_client(sessions: sessionmaker, settings: Settings, http: httpx.Client) -> QboClient:
    """A client for the stored connection, refreshing tokens as needed."""
    with sessions() as db:
        row = load(db)
        if row is None:
            raise NotConnected("QuickBooks is not connected.")
        realm_id, environment = row.realm_id, row.environment
    if environment != settings.qbo_environment:
        raise NotConnected(
            f"The stored connection is to a {environment} company but QBO_ENVIRONMENT is "
            f"{settings.qbo_environment}. Connect QuickBooks again."
        )
    return QboClient(http, realm_id, environment, TokenSource(sessions, settings, http))
