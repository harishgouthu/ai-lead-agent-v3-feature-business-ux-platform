import asyncio
import httpx

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.db.session import AsyncSessionLocal
from app.db.models import TelegramIntegration
from app.core.encryption import encrypt_token
from app.core.config import get_settings


# 🔧 CONFIG (update these)
BOT_TOKEN = "8713437496:AAF7ImkkKeIfoa5YCS2flC5dGcSkfdI1LxE"
CLIENT_ID = "d7ae8450-e1ef-43c0-b5e9-235b22d7e6db"
BOT_USERNAME =  "raghava_realestate_bot"

BASE_URL = "https://ai-lead-agent-enhance-1.onrender.com"

async def main():
    settings = get_settings()

    async with AsyncSessionLocal() as db:  # type: AsyncSession

        # ── Step 1: Encrypt token ───────────────────────────────
        # encrypted = BOT_TOKEN
        encrypted = encrypt_token(BOT_TOKEN)

        # ── Step 2: Prevent duplicate bot ───────────────────────
        existing = await db.execute(
            select(TelegramIntegration).where(
                TelegramIntegration.bot_username == BOT_USERNAME
            )
        )
        if existing.scalar_one_or_none():
            print("❌ Bot already exists in DB")
            return

        # ── Step 3: Insert into DB ──────────────────────────────
        integration = TelegramIntegration(
            client_id=CLIENT_ID,
            encrypted_bot_token=encrypted,
            bot_username=BOT_USERNAME,
            is_active=True,
        )

        db.add(integration)
        await db.commit()
        await db.refresh(integration)

        integration_id = integration.id

        print(f"✅ Inserted integration_id = {integration_id}")

        # ── Step 4: Set webhook ─────────────────────────────────
        webhook_url = f"{BASE_URL}/api/v1/webhooks/telegram/{integration_id}"


        print(f"🔗 Setting webhook: {webhook_url}")

        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.get(
                f"https://api.telegram.org/bot{BOT_TOKEN}/setWebhook",
                params={"url": webhook_url},
            )

        data = resp.json()

        if not data.get("ok"):
            print("❌ Failed to set webhook:", data)
            return

        print("✅ Webhook set successfully")

        print("\n🚀 DONE!")
        print(f"Bot: https://t.me/{BOT_USERNAME}")
        print(f"Integration ID: {integration_id}")


if __name__ == "__main__":
    asyncio.run(main())