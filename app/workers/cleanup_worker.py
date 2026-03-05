from __future__ import annotations

"""
workers/cleanup_worker.py — ARQ Background Cleanup Worker

Run with:
    arq app.workers.cleanup_worker.WorkerSettings
"""

import logging
from datetime import timedelta

from sqlalchemy import delete, select, update

from app.core.redis import get_redis_settings
from app.db.models import ChatSession, Document, DocumentChunk, utcnow
from app.db.session import AsyncSessionLocal

logger = logging.getLogger(__name__)

SESSION_TTL_DAYS = 30
CHUNK_ORPHAN_GRACE_DAYS = 7


async def cleanup_stale_sessions(ctx: dict) -> dict:
    """Soft-delete ChatSessions idle for > SESSION_TTL_DAYS."""
    cutoff = utcnow() - timedelta(days=SESSION_TTL_DAYS)
    now = utcnow()

    async with AsyncSessionLocal() as db:
        result = await db.execute(
            update(ChatSession)
            .where(
                ChatSession.last_active_at < cutoff,
                ChatSession.deleted_at.is_(None),
            )
            .values(deleted_at=now)
        )
        await db.commit()
        deleted = result.rowcount or 0

    logger.info(
        "cleanup_stale_sessions complete: deleted=%d cutoff=%s",
        deleted, cutoff.isoformat(),
    )
    return {"deleted_sessions": deleted}


async def cleanup_orphan_chunks(ctx: dict) -> dict:
    """Hard-delete DocumentChunks whose parent Document was soft-deleted
    > CHUNK_ORPHAN_GRACE_DAYS ago.
    """
    cutoff = utcnow() - timedelta(days=CHUNK_ORPHAN_GRACE_DAYS)

    async with AsyncSessionLocal() as db:
        orphan_doc_ids = (
            await db.execute(
                select(Document.id).where(
                    Document.deleted_at.is_not(None),
                    Document.deleted_at < cutoff,
                )
            )
        ).scalars().all()

        deleted = 0
        if orphan_doc_ids:
            result = await db.execute(
                delete(DocumentChunk).where(
                    DocumentChunk.document_id.in_(orphan_doc_ids)
                )
            )
            deleted = result.rowcount or 0

        await db.commit()

    logger.info(
        "cleanup_orphan_chunks complete: orphan_docs=%d deleted_chunks=%d",
        len(orphan_doc_ids) if orphan_doc_ids else 0,
        deleted,
    )
    return {
        "deleted_chunks": deleted,
        "orphan_documents": len(orphan_doc_ids) if orphan_doc_ids else 0,
    }


class WorkerSettings:
    functions = [cleanup_stale_sessions, cleanup_orphan_chunks]
    redis_settings = get_redis_settings()
    max_tries = 3
    job_timeout = 300
    keep_result = 86_400  # 1 day
    cron_jobs = [
        {"coroutine": cleanup_stale_sessions, "hour": {2}, "minute": {0}},
        {"coroutine": cleanup_orphan_chunks, "hour": {2}, "minute": {30}},
    ]