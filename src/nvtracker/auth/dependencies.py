import secrets
from dataclasses import dataclass

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from nvtracker.auth.service import authenticate_api_key
from nvtracker.config import settings
from nvtracker.db.models import APIKey, Customer
from nvtracker.db.session import get_db


@dataclass(frozen=True)
class AuthContext:
    customer: Customer
    api_key: APIKey


async def get_auth_context(
    authorization: str | None = Header(default=None),
    db: AsyncSession = Depends(get_db),
) -> AuthContext:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid Authorization header",
        )
    raw_key = authorization.removeprefix("Bearer ").strip()
    if not raw_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Empty API key",
        )
    resolved = await authenticate_api_key(db, raw_key)
    if resolved is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or revoked API key",
        )
    customer, api_key = resolved
    return AuthContext(customer=customer, api_key=api_key)


async def require_admin(x_admin_secret: str | None = Header(default=None)) -> None:
    if not x_admin_secret or not secrets.compare_digest(x_admin_secret, settings.admin_secret):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden",
        )
