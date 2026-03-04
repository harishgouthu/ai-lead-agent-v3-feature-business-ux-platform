# """ARQ worker for document ingestion."""
#
# from __future__ import annotations
#
# from arq.connections import RedisSettings
#
# from app.core.config import get_settings
# from app.core.logging import get_logger
# from app.rag.ingestion import ingest_document
#
# logger = get_logger(__name__)
#
#
# async def process_document(ctx: dict, document_id: int, client_id: str) -> int:
#     """Process one document ingestion job."""
#     try:
#         return await ingest_document(document_id, client_id)
#     except Exception as exc:
#         logger.exception("ingestion_failed", client_id=client_id, document_id=document_id, error=str(exc))
#         raise
#
#
# class WorkerSettings:
#     functions = [process_document]
#     redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
#     max_tries = 3

from __future__ import annotations

"""
workers/ingestion_worker.py — ARQ Document Ingestion Worker

Processes document ingestion jobs enqueued by the upload endpoint.

Pipeline (delegated to services/ingestion.py):
  queued → chunking → embedding → indexing → done | failed

Run with:
    arq app.workers.ingestion_worker.WorkerSettings

Enqueue a job from FastAPI:
    from arq import create_pool
    redis = await create_pool(RedisSettings.from_dsn(settings.redis_url))
    await redis.enqueue_job("process_document", document_id=doc.id, client_id=client_id)

Required env:
    REDIS_URL    — ARQ job queue and result backend
    DATABASE_URL — Async PostgreSQL connection string
"""

import logging

from arq.connections import RedisSettings

from app.core.config import get_settings
from app.db.session import AsyncSessionLocal
from app.services.ingestion import run_ingestion_job

logger = logging.getLogger(__name__)


# ── Task ───────────────────────────────────────────────────────────────────────

async def process_document(ctx: dict, job_id: str, client_id: str) -> dict:
    """
    Execute a single document ingestion job.

    Args:
        ctx:       ARQ worker context (contains redis pool, job metadata)
        job_id:    IngestionJob.id — identifies the job row to run
        client_id: Tenant scope — used for logging and sanity-checking

    Returns:
        dict with job result for ARQ result storage:
          { "job_id", "status", "client_id", "chunks" }

    ARQ retry behaviour:
        On unhandled exception, ARQ re-enqueues up to max_tries times.
        run_ingestion_job() handles its own retry tracking (job.attempt,
        job.max_attempts) — so ARQ retries and service retries are independent.
        Set max_tries=1 here to rely solely on service-level retry logic.
    """
    attempt = ctx.get("job_try", 1)
    logger.info(
        "Ingestion job starting: job_id=%s client_id=%s arq_attempt=%d",
        job_id, client_id, attempt,
    )

    async with AsyncSessionLocal() as db:
        try:
            job = await run_ingestion_job(job_id=job_id, db=db)
            await db.commit()

            result = {
                "job_id":    str(job.id),
                "status":    job.status.value,
                "client_id": client_id,
                "chunks":    job.processed_chunks or 0,
            }

            if job.status.value == "done":
                logger.info(
                    "Ingestion job complete: job_id=%s client_id=%s chunks=%d",
                    job_id, client_id, job.processed_chunks or 0,
                )
            else:
                logger.warning(
                    "Ingestion job finished with non-done status: "
                    "job_id=%s client_id=%s status=%s error=%s",
                    job_id, client_id, job.status.value, job.last_error,
                )

            return result

        except Exception as exc:
            await db.rollback()
            logger.exception(
                "Ingestion job unhandled error: job_id=%s client_id=%s "
                "arq_attempt=%d error=%s",
                job_id, client_id, attempt, exc,
            )
            # Re-raise so ARQ marks this attempt as failed and applies retry logic
            raise


# ── Worker settings ────────────────────────────────────────────────────────────

class WorkerSettings:
    functions = [process_document]

    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)

    # Let service-level retry logic (job.attempt / job.max_attempts) handle retries.
    # ARQ will attempt once — if it raises, ARQ retries up to max_tries.
    # Combined: ARQ max_tries × service max_attempts = total possible runs.
    max_tries = 3

    # Ingestion can be slow for large PDFs — allow up to 10 minutes
    job_timeout = 600

    # Keep job results for 48 hours (longer than cleanup worker — ingestion is auditable)
    keep_result = 172_800

    # Health check interval
    poll_delay = 0.5