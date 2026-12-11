"""The answer key upload (batch 2d); see docs/upload.md. The file is read in memory
and discarded; only the labels found in QuickBooks are saved."""

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings, get_settings
from app.db.session import get_db, get_sessions
from app.qbo import connection
from app.qbo.client import QboError, get_http
from app.qbo.connection import NotConnected, connected_client
from app.qbo.oauth import NotConfigured, OAuthError
from app.routers.uploads import read_body
from app.security import Caller, require_admin, require_internal_secret
from app.uploads.job import active_upload
from app.uploads.labels import (
    KEY_COLUMNS,
    LAYOUT,
    check_key,
    find_in_quickbooks,
    save_labels,
    summary,
)
from app.uploads.parse import FileProblem, file_type, read_rows

router = APIRouter(
    prefix="/labels", tags=["labels"], dependencies=[Depends(require_internal_secret)]
)


@router.get("")
def get_labels(_: Caller = Depends(require_admin), db: Session = Depends(get_db)) -> dict:
    """What the saved answer key holds."""
    return summary(db)


@router.post("")
async def upload_labels(
    request: Request,
    name: str = Query(min_length=1, max_length=255, description="The file's name"),
    _: Caller = Depends(require_admin),
    db: Session = Depends(get_db),
    sessions: sessionmaker = Depends(get_sessions),
    settings: Settings = Depends(get_settings),
    http: httpx.Client = Depends(get_http),
) -> dict:
    """Checks the answer key, finds its rows in QuickBooks and replaces the saved
    labels. The body is the file itself (.csv or .xlsx)."""
    try:
        file_type(name, LAYOUT)
    except FileProblem as e:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, detail=str(e)) from None
    data = await read_body(request)
    try:
        rows = read_rows(data, name, KEY_COLUMNS, LAYOUT, noun="labels")
    except FileProblem as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(e)) from None
    checked = check_key(rows)
    if checked.errors:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=checked.refusal())
    if connection.load(db) is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="Connect QuickBooks on the Admin page first."
        )
    if active_upload(db):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail="An upload is still running. Upload the answer key when it has finished.",
        )

    try:
        client = connected_client(sessions, settings, http)
        found = find_in_quickbooks(client)
    except (NotConnected, OAuthError) as e:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(e)) from None
    except NotConfigured as e:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(e)) from None
    except QboError as e:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, detail=f"Could not read QuickBooks: {e}"
        ) from None

    result = save_labels(db, checked.rows, found)
    db.commit()
    return {"file": {"name": name, "size": len(data)}, **result, "summary": summary(db)}
