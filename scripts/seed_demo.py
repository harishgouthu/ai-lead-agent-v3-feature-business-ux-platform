import asyncio

from app.core.security import hash_api_key, hash_password
from app.db.models import Client, RoleEnum, User
from app.db.session import AsyncSessionLocal, init_db


async def main() -> None:
    await init_db()
    async with AsyncSessionLocal() as db:
        client = Client(name='Demo Clinic', slug='demo-clinic', api_key_hash=hash_api_key('demo-key'))
        db.add(client)
        await db.flush()
        db.add(User(email='admin@example.com', hashed_password=hash_password('admin1234'), role=RoleEnum.admin))
        await db.commit()


if __name__ == '__main__':
    asyncio.run(main())
