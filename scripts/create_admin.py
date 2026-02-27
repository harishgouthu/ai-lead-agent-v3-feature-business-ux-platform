import asyncio

from app.core.config import get_settings
from app.core.security import hash_password
from app.db.models import RoleEnum, User
from app.db.session import AsyncSessionLocal, init_db


async def main() -> None:
    settings = get_settings()
    await init_db()
    async with AsyncSessionLocal() as db:
        user = User(email=settings.admin_email, hashed_password=hash_password(settings.admin_password), role=RoleEnum.admin)
        db.add(user)
        await db.commit()


if __name__ == '__main__':
    asyncio.run(main())
