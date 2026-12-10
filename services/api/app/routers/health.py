from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.security import Caller, get_caller, require_internal_secret

router = APIRouter(tags=["health"])


@router.get("/health")
def health() -> dict:
    """Liveness probe for Cloud Run. Public, reveals nothing."""
    return {"status": "ok"}


@router.get("/health/db", dependencies=[Depends(require_internal_secret)])
def health_db(db: Session = Depends(get_db)) -> dict:
    db.execute(text("SELECT 1"))
    return {"status": "ok", "database": "reachable"}


@router.get("/whoami")
def whoami(caller: Caller = Depends(get_caller)) -> dict:
    """Echoes the user Next.js forwarded. Used to check the proxy end to end."""
    return {"user_id": str(caller.user_id), "access": caller.access}
