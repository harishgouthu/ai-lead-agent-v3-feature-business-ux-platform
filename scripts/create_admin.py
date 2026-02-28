from __future__ import annotations

import sys
from pathlib import Path
import asyncio
import sys
from pathlib import Path

# Allow running as: python scripts/create_admin.py
BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

# ✅ Add project root to PYTHONPATH
BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from app.core.config import get_settings
from app.core.security import hash_password
from app.db.models import RoleEnum, User
from app.db.session import AsyncSessionLocal, init_db


from sqlalchemy import select


async def main() -> None:
    settings = get_settings()
    await init_db()

    async with AsyncSessionLocal() as db:

        # ✅ check existing admin
        result = await db.execute(
            select(User).where(User.email == settings.admin_email)
        )
        existing_user = result.scalar_one_or_none()

        if existing_user:
            print("✅ Admin already exists")
            return

        # ✅ create admin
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