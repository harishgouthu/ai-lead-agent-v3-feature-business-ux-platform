"""ARQ worker for cleanup tasks."""

from __future__ import annotations

from datetime import timedelta

from arq.connections import RedisSettings
from sqlalchemy import delete

from app.core.config import get_settings
from app.core.logging import get_logger
from app.db.models import ChatSession, utcnow
from app.db.session import AsyncSessionLocal

logger = get_logger(__name__)


async def cleanup_sessions(ctx: dict) -> int:
    """Delete stale chat sessions older than 30 days."""
    cutoff = utcnow() - timedelta(days=30)
    async with AsyncSessionLocal() as db:
        result = await db.execute(delete(ChatSession).where(ChatSession.last_active_at < cutoff))
        await db.commit()
        deleted = result.rowcount or 0
    logger.info("cleanup_sessions_complete", deleted=deleted)
    return deleted


class WorkerSettings:
    functions = [cleanup_sessions]
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
    max_tries = 3
