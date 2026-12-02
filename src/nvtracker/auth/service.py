import hashlib
import hmac
import secrets
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from nvtracker.config import settings
from nvtracker.db.models import APIKey, Customer


def hash_api_key(raw_key: str) -> str:
    """Compute an HMAC-SHA256 digest of the raw API key."""
    return hmac.new(
        settings.api_key_hmac_secret.encode("utf-8"),
        raw_key.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def generate_raw_api_key() -> tuple[str, str]:
    """Generate a new API key and its display prefix. Returns (raw_key, prefix)."""
    token = secrets.token_urlsafe(32)
    raw_key = f"nvt_live_{token}"
    prefix = raw_key[:16]
    return raw_key, prefix


async def create_customer(db: AsyncSession, name: str) -> Customer:
    customer = Customer(name=name)
    db.add(customer)
    await db.commit()
    await db.refresh(customer)
    return customer


async def create_api_key(
    db: AsyncSession, customer_id: uuid.UUID, name: str = "default"
) -> tuple[APIKey, str]:
    """Create a hashed API key record and return (model, plaintext_key_once)."""
    raw_key, prefix = generate_raw_api_key()
    api_key = APIKey(
        customer_id=customer_id,
        name=name,
        key_prefix=prefix,
        key_hash=hash_api_key(raw_key),
    )
    db.add(api_key)
    await db.commit()
    await db.refresh(api_key)
    return api_key, raw_key


async def authenticate_api_key(db: AsyncSession, raw_key: str) -> tuple[Customer, APIKey] | None:
    """Resolve an active customer and API key from a bearer token."""
    key_hash = hash_api_key(raw_key)
    stmt = (
        select(APIKey, Customer)
        .join(Customer, APIKey.customer_id == Customer.id)
        .where(
            APIKey.key_hash == key_hash,
            APIKey.is_active.is_(True),
            APIKey.revoked_at.is_(None),
            Customer.is_active.is_(True),
        )
    )
    result = await db.execute(stmt)
    row = result.first()
    if row is None:
        return None
    return row[1], row[0]
