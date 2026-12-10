import hmac

from fastapi import Depends, Header, HTTPException, status

from app.config import Settings, get_settings

INTERNAL_SECRET_HEADER = "X-Internal-Secret"


def require_internal_secret(
    x_internal_secret: str | None = Header(default=None, alias=INTERNAL_SECRET_HEADER),
    settings: Settings = Depends(get_settings),
) -> None:
    """Reject any call that does not carry the shared secret held only by Next.js."""
    expected = settings.internal_secret
    if (
        not expected
        or not x_internal_secret
        or not hmac.compare_digest(x_internal_secret, expected)
    ):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Unauthorized")
