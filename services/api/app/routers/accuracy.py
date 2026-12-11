"""The accuracy report (docs/detection.md, batch 3d). Admin only, like the answer key it
reads. Reads only the app's database, never QuickBooks."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.detection.accuracy import report
from app.security import Caller, require_admin, require_internal_secret

router = APIRouter(
    prefix="/accuracy", tags=["accuracy"], dependencies=[Depends(require_internal_secret)]
)


@router.get("")
def get_accuracy(_: Caller = Depends(require_admin), db: Session = Depends(get_db)) -> dict:
    """The saved flags scored against the saved answer key, by anomaly type, on months 1
    to 12 (tuning) and 13 on (test), with the decoys left alone."""
    return report(db)
