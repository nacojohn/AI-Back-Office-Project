import hmac
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from fastapi import Depends, Header, HTTPException, status

from app.config import Settings, get_settings

INTERNAL_SECRET_HEADER = "X-Internal-Secret"
USER_ID_HEADER = "X-User-Id"
USER_ACCESS_HEADER = "X-User-Access"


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


@dataclass(frozen=True)
class Caller:
    user_id: UUID
    access: Literal["admin", "staff"]

    @property
    def is_admin(self) -> bool:
        return self.access == "admin"


def get_caller(
    _: None = Depends(require_internal_secret),
    x_user_id: str | None = Header(default=None, alias=USER_ID_HEADER),
    x_user_access: str | None = Header(default=None, alias=USER_ACCESS_HEADER),
) -> Caller:
    """The signed-in user, as checked and forwarded by Next.js. Only trusted because
    the shared secret proves the call came from Next.js."""
    try:
        user_id = UUID(x_user_id or "")
    except ValueError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="Unauthorized") from None
    if x_user_access not in ("admin", "staff"):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="Unauthorized")
    return Caller(user_id=user_id, access=x_user_access)


def require_admin(caller: Caller = Depends(get_caller)) -> Caller:
    if not caller.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Admin access required")
    return caller
