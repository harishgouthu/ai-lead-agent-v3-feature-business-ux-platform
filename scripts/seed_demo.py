"""
Seed script — creates a demo client and admin user.
Run once after migrations:
    python scripts/seed_demo.py
"""
from __future__ import annotations

import sys
from pathlib import Path
import asyncio
import secrets

# ✅ Fix imports (add project root)
BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from app.core.security import hash_api_key, hash_password
from app.db.models import Client, RoleEnum, User
from app.db.session import AsyncSessionLocal


async def main() -> None:
    # generate a real random API key
    raw_api_key = f"sk-demo-{secrets.token_hex(16)}"

    async with AsyncSessionLocal() as db:
        # ── check if demo client already exists ───────────────────────────
        from sqlalchemy import select
        existing = await db.execute(
            select(Client).where(Client.slug == "demo-clinic")
        )
        existing_client = existing.scalar_one_or_none()

        if existing_client:
            print("\n⚠️  Demo client already exists.")
            print(f"Client ID : {existing_client.id}")
            print("API Key   : cannot recover — generate a new one via API")
            return

        # ── create demo client ────────────────────────────────────────────
        client = Client(
            name="Demo Dental Clinic",
            slug="demo-clinic",
            api_key_hash=hash_api_key(raw_api_key),
            bot_tone="professional",
            lead_capture_mode="intent",
            fallback_message="Thank you for contacting us. Our team will reach you shortly.",
            language="en",
            system_prompt="You are a helpful assistant for Demo Dental Clinic.",
            notification_config={
                "email": "admin@demo-clinic.com"
            },
            required_lead_fields=["name", "phone", "requirement"],
            working_hours={
                "monday": "9am-7pm",
                "tuesday": "9am-7pm",
                "wednesday": "9am-7pm",
                "thursday": "9am-7pm",
                "friday": "9am-7pm",
                "saturday": "9am-5pm",
                "sunday": "closed"
            },
        )
        db.add(client)
        await db.flush()  # get client.id before committing

        # ── create admin user ─────────────────────────────────────────────
        existing_user = await db.execute(
            select(User).where(User.email == "admin@example.com")
        )
        if not existing_user.scalar_one_or_none():
            db.add(User(
                email="admin@example.com",
                hashed_password=hash_password("admin1234"),
                role=RoleEnum.admin,
                client_id=client.id,
                is_active=True,
            ))

        await db.commit()

        # ── print results ─────────────────────────────────────────────────
        print("\n" + "="*55)
        print("✅  Demo client created successfully!")
        print("="*55)
        print(f"Client ID  : {client.id}")
        print(f"Client Name: {client.name}")
        print(f"API Key    : {raw_api_key}")
        print(f"Admin Email: admin@example.com")
        print(f"Admin Pass : admin1234")
        print("="*55)
        print("\n⚠️  Save the API Key now — it cannot be recovered later!")
        print("\n📋 Test chat with this curl command:")
        print(f"""
curl -X POST http://localhost:8000/api/v1/chat/{client.id} \\
  -H "X-API-Key: {raw_api_key}" \\
  -H "Content-Type: application/json" \\
  -d '{{"message": "hello", "channel": "web"}}'
        """)
        print("="*55 + "\n")


if __name__ == "__main__":
    asyncio.run(main())