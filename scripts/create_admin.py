from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.exc import NotSupportedError

# Allow running as: python -m scripts.create_admin
BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from app.core.config import get_settings
from app.core.security import hash_password
from app.db.models import RoleEnum, User
from app.db.session import AsyncSessionLocal, init_db


def _is_cached_statement_error(exc: NotSupportedError) -> bool:
    return "InvalidCachedStatementError" in str(exc)


async def _get_existing_admin(db, email: str):
    try:
        result = await db.execute(select(User).where(User.email == email))
        return result.scalar_one_or_none()
    except NotSupportedError as exc:
        if not _is_cached_statement_error(exc):
            raise
        # Retry once after SQLAlchemy/asyncpg invalidates stale caches.
        await db.rollback()
        result = await db.execute(select(User).where(User.email == email))
        return result.scalar_one_or_none()


async def main() -> None:
    settings = get_settings()
    await init_db()

    async with AsyncSessionLocal() as db:
        existing_user = await _get_existing_admin(db, settings.admin_email)

        if existing_user:
            print("✅ Admin already exists")
            return

        user = User(
            email=settings.admin_email,
            hashed_password=hash_password(settings.admin_password),
            role=RoleEnum.admin,
        )

        db.add(user)
        await db.commit()

        print("✅ Admin user created successfully")


if __name__ == "__main__":
    asyncio.run(main())
