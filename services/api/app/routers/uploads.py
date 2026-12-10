"""Upload checks and preview (docs/upload.md, batch 2a). The file is read into memory,
checked and discarded: nothing is written to disk, the database or QuickBooks."""

import hashlib

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from app.security import Caller, require_admin, require_internal_secret
from app.uploads.checks import check
from app.uploads.parse import FileProblem, file_type, read_rows
from app.uploads.template import MAX_BYTES

router = APIRouter(
    prefix="/uploads", tags=["uploads"], dependencies=[Depends(require_internal_secret)]
)

TOO_LARGE = f"The file is over {MAX_BYTES // (1024 * 1024)} MB."


async def read_body(request: Request) -> bytes:
    """The raw request body, refused as soon as it passes MAX_BYTES. Read in memory:
    UploadFile would spill files over 1 MB to a temporary file on disk."""
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, detail=TOO_LARGE)
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > MAX_BYTES:
            raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, detail=TOO_LARGE)
    if not data:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="The file is empty.")
    return bytes(data)


@router.post("/check")
async def check_upload(
    request: Request,
    name: str = Query(min_length=1, max_length=255, description="The file's name"),
    _: Caller = Depends(require_admin),
) -> dict:
    """Checks every row and returns the preview. The body is the file itself."""
    try:
        file_type(name)
    except FileProblem as e:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, detail=str(e)) from None
    data = await read_body(request)
    try:
        rows = read_rows(data, name)
    except FileProblem as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(e)) from None
    report = check(rows)
    return {
        "file": {"name": name, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()},
        **report.preview(),
    }
