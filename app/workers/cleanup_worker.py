from __future__ import annotations

"""
workers/cleanup_worker.py — ELITE++ Background Cleanup Worker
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
BATCH_SIZE = 500  # 🔥 prevents large delete locks


# =========================================================
# 🔹 CLEANUP STALE SESSIONS
# =========================================================
async def cleanup_stale_sessions(ctx: dict) -> dict:
    """
    Soft-delete ChatSessions idle for > SESSION_TTL_DAYS.
    Batched to avoid large DB locks.
    """
    cutoff = utcnow() - timedelta(days=SESSION_TTL_DAYS)
    now = utcnow()

    total_deleted = 0

    async with AsyncSessionLocal() as db:
        while True:
            result = await db.execute(
                select(ChatSession.id)
                .where(
                    ChatSession.last_active_at < cutoff,
                    ChatSession.deleted_at.is_(None),
                )
                .limit(BATCH_SIZE)
            )
            session_ids = result.scalars().all()

            if not session_ids:
                break

            await db.execute(
                update(ChatSession)
                .where(ChatSession.id.in_(session_ids))
                .values(deleted_at=now)
            )

            await db.commit()
            total_deleted += len(session_ids)

    logger.info(
        "cleanup_stale_sessions complete: deleted=%d cutoff=%s",
        total_deleted, cutoff.isoformat(),
    )

    return {"deleted_sessions": total_deleted}


# =========================================================
# 🔹 CLEANUP ORPHAN CHUNKS
# =========================================================
async def cleanup_orphan_chunks(ctx: dict) -> dict:
    """
    Hard-delete DocumentChunks whose parent Document was soft-deleted
    > CHUNK_ORPHAN_GRACE_DAYS ago.
    Uses batching to avoid large deletes.
    """
    cutoff = utcnow() - timedelta(days=CHUNK_ORPHAN_GRACE_DAYS)

    total_deleted = 0
    total_docs = 0

    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(Document.id).where(
                Document.deleted_at.is_not(None),
                Document.deleted_at < cutoff,
            )
        )
        orphan_doc_ids = result.scalars().all()
        total_docs = len(orphan_doc_ids)

        if not orphan_doc_ids:
            return {"deleted_chunks": 0, "orphan_documents": 0}

        # 🔥 Batch deletion
        for i in range(0, len(orphan_doc_ids), BATCH_SIZE):
            batch = orphan_doc_ids[i:i + BATCH_SIZE]

            result = await db.execute(
                delete(DocumentChunk).where(
                    DocumentChunk.document_id.in_(batch)
                )
            )

            total_deleted += result.rowcount or 0
            await db.commit()

    logger.info(
        "cleanup_orphan_chunks complete: orphan_docs=%d deleted_chunks=%d",
        total_docs,
        total_deleted,
    )

    return {
        "deleted_chunks": total_deleted,
        "orphan_documents": total_docs,
    }


# =========================================================
# 🔹 CLEANUP TTL DATA (NEW — VERY IMPORTANT)
# =========================================================
async def cleanup_expired_data(ctx: dict) -> dict:
    """
    Deletes expired rows from:
    - ChatMessage
    - RetrievalTrace
    - IntentDecisionLog
    """
    from app.db.models import ChatMessage, RetrievalTrace, IntentDecisionLog

    now = utcnow()
    deleted_total = 0

    async with AsyncSessionLocal() as db:
        for model in [ChatMessage, RetrievalTrace, IntentDecisionLog]:
            result = await db.execute(
                delete(model).where(
                    model.expires_at.is_not(None),
                    model.expires_at < now
                )
            )
            deleted_total += result.rowcount or 0

        await db.commit()

    logger.info("cleanup_expired_data complete: deleted=%d", deleted_total)

    return {"deleted_records": deleted_total}


# =========================================================
# ⚙️ WORKER SETTINGS
# =========================================================
class WorkerSettings:
    functions = [
        cleanup_stale_sessions,
        cleanup_orphan_chunks,
        cleanup_expired_data,  # 🔥 NEW
    ]

    redis_settings = get_redis_settings()

    max_tries = 3
    job_timeout = 600
    keep_result = 86_400

    cron_jobs = [
        {"coroutine": cleanup_stale_sessions, "hour": {2}, "minute": {0}},
        {"coroutine": cleanup_orphan_chunks, "hour": {2}, "minute": {30}},
        {"coroutine": cleanup_expired_data, "hour": {3}, "minute": {0}},  # 🔥 NEW
    ]