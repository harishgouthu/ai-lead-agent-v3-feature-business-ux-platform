
import asyncio
import httpx

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.db.session import AsyncSessionLocal
from app.db.models import TelegramIntegration
from app.core.encryption import encrypt_token


# 🔥 CONFIG
BOT_TOKEN = "8713437496:AAF7ImkkKeIfoa5YCS2flC5dGcSkfdI1LxE"

CLIENT_ID = "0b54addd-e306-4005-952c-c3ac4d7f75a3"

BOT_USERNAME = "AcmeRealEstateBot"

# Hugging Face URL
# BASE_URL = "https://harishgouth-ai-lead-agent.hf.space"
BASE_URL = "https://ai-lead-agent-v3-feature-business-ux.onrender.com"

async def main():
    async with AsyncSessionLocal() as db:  # type: AsyncSession

        # ── Step 1: Encrypt token ─────────────────────────────
        encrypted = encrypt_token(BOT_TOKEN)

        # ── Step 2: Check existing bot ───────────────────────
        result = await db.execute(
            select(TelegramIntegration).where(
                TelegramIntegration.bot_username == BOT_USERNAME
            )
        )

        integration = result.scalar_one_or_none()

        # ── Step 3A: Update existing integration ─────────────
        if integration:
            print("ℹ️ Existing bot found")

            integration.encrypted_bot_token = encrypted
            integration.is_active = True

            await db.commit()
            await db.refresh(integration)

            print("✅ Existing bot updated")

        # ── Step 3B: Create new integration ──────────────────
        else:
            print("ℹ️ Creating new bot integration")

            integration = TelegramIntegration(
                client_id=CLIENT_ID,
                encrypted_bot_token=encrypted,
                bot_username=BOT_USERNAME,
                is_active=True,
            )

            db.add(integration)

            await db.commit()
            await db.refresh(integration)

            print("✅ New bot integration created")

        # ── Step 4: Get integration ID ───────────────────────
        integration_id = integration.id

        print(f"📌 Integration ID: {integration_id}")

        # ── Step 5: Set webhook ──────────────────────────────
        webhook_url = (
            f"{BASE_URL}/api/v1/webhooks/telegram/{integration_id}"
        )

        print(f"🔗 Setting webhook:")
        print(webhook_url)

        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.get(
                f"https://api.telegram.org/bot{BOT_TOKEN}/setWebhook",
                params={"url": webhook_url},
            )

        data = resp.json()

        if not data.get("ok"):
            print("❌ Failed to set webhook")
            print(data)
            return

        print("✅ Webhook set successfully")

        # ── Step 6: Verify webhook ───────────────────────────
        async with httpx.AsyncClient(timeout=15) as client:
            verify = await client.get(
                f"https://api.telegram.org/bot{BOT_TOKEN}/getWebhookInfo"
            )

        print("\n📡 Webhook Info:")
        print(verify.json())

        print("\n🚀 DONE!")
        print(f"🤖 Bot: https://t.me/{BOT_USERNAME}")
        print("🌐 Connected to Hugging Face")


if __name__ == "__main__":
    asyncio.run(main())

