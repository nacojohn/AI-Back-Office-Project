"""Connect QuickBooks (docs/upload.md, batch 2b). Admin only.

Next.js runs the browser side of OAuth: it makes the state, keeps it in a cookie,
sends the Admin to the URL from /qbo/authorize and, on the way back, checks the
state before passing the code to /qbo/connect."""

from datetime import datetime
from functools import lru_cache

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db.models import User
from app.db.session import get_db
from app.qbo import connection, oauth
from app.qbo.client import QboClient, QboError
from app.qbo.oauth import NotConfigured, OAuthError
from app.qbo.setup import SetupError, ensure_company
from app.security import Caller, require_admin, require_internal_secret

router = APIRouter(
    prefix="/qbo", tags=["quickbooks"], dependencies=[Depends(require_internal_secret)]
)


@lru_cache
def get_http() -> httpx.Client:
    """One pooled HTTP client for Intuit, shared by requests in this process."""
    return httpx.Client(follow_redirects=False)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def connection_status(db: Session, settings: Settings) -> dict:
    row = connection.load(db)
    if row is None:
        return {"connected": False, "environment": settings.qbo_environment}
    connected_by = (
        db.scalar(select(User.full_name).where(User.id == row.connected_by))
        if row.connected_by
        else None
    )
    return {
        "connected": True,
        "company_name": row.company_name,
        "realm_id": row.realm_id,
        "environment": row.environment,
        "connected_at": _iso(row.connected_at),
        "connected_by": connected_by or None,
        "refresh_token_expires_at": _iso(row.refresh_token_expires_at),
    }


@router.get("/status")
def get_status(
    _: Caller = Depends(require_admin),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    return connection_status(db, settings)


@router.get("/authorize")
def authorize(
    state: str = Query(min_length=16, max_length=128, pattern=r"^[A-Za-z0-9_-]+$"),
    _: Caller = Depends(require_admin),
    settings: Settings = Depends(get_settings),
) -> dict:
    """The Intuit sign-in URL for this state."""
    try:
        return {"url": oauth.authorize_url(settings, state)}
    except NotConfigured as e:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(e)) from None


class ConnectBody(BaseModel):
    code: str = Field(min_length=1, max_length=2000)
    realm_id: str = Field(pattern=r"^\d{1,32}$")


@router.post("/connect")
def connect(
    body: ConnectBody,
    caller: Caller = Depends(require_admin),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    http: httpx.Client = Depends(get_http),
) -> dict:
    """Swaps the code for tokens, reads the company's name, saves the connection and
    sets up the accounts and item. A setup failure leaves the connection in place."""
    try:
        connection.cipher(settings)
        tokens = oauth.exchange_code(http, settings, body.code)
    except NotConfigured as e:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(e)) from None
    except OAuthError:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail="QuickBooks did not accept the sign-in. Connect again.",
        ) from None

    client = QboClient(http, body.realm_id, settings.qbo_environment, lambda _: tokens.access_token)
    try:
        company = client.company_info()
    except QboError as e:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, detail=f"Could not read the QuickBooks company: {e}"
        ) from None

    connection.save(
        db,
        settings,
        realm_id=body.realm_id,
        company_name=str(company.get("CompanyName", "")),
        tokens=tokens,
        connected_by=caller.user_id,
    )
    db.commit()

    try:
        refs = ensure_company(client)
        setup = {"ok": True, "created": refs.created}
    except (SetupError, QboError) as e:
        setup = {"ok": False, "error": str(e)}
    return {**connection_status(db, settings), "setup": setup}


@router.post("/disconnect")
def disconnect(
    _: Caller = Depends(require_admin),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    http: httpx.Client = Depends(get_http),
) -> dict:
    """Revokes the tokens at Intuit (best effort) and forgets the connection."""
    revoked = False
    try:
        token = connection.refresh_token(db, settings)
        if token:
            revoked = oauth.revoke(http, settings, token)
    except (NotConfigured, connection.NotConnected):
        pass
    connection.remove(db)
    db.commit()
    return {"connected": False, "revoked": revoked}
