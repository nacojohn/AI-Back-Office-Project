from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.security import require_internal_secret

router = APIRouter(tags=["health"])


@router.get("/health")
def health() -> dict:
    """Liveness probe for Cloud Run. Public, reveals nothing."""
    return {"status": "ok"}


@router.get("/health/db", dependencies=[Depends(require_internal_secret)])
def health_db(db: Session = Depends(get_db)) -> dict:
    db.execute(text("SELECT 1"))
    return {"status": "ok", "database": "reachable"}
