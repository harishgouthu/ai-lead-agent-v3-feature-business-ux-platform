from __future__ import annotations

"""
workers/ingestion_worker.py — ARQ Document Ingestion Worker

Run with:
    arq app.workers.ingestion_worker.WorkerSettings
"""

import logging

from app.core.redis import get_redis_settings
from app.db.session import AsyncSessionLocal
from app.services.ingestion import run_ingestion_job

logger = logging.getLogger(__name__)


async def process_document(ctx: dict, job_id: str, client_id: str) -> dict:
    attempt = ctx.get("job_try", 1)

    logger.info(
        "Ingestion job starting: job_id=%s client_id=%s arq_attempt=%d",
        job_id,
        client_id,
        attempt,
    )

    async with AsyncSessionLocal() as db:
        try:
            job = await run_ingestion_job(job_id=job_id, db=db)
            await db.commit()

            result = {
                "job_id": str(job.id),
                "status": job.status.value,
                "client_id": client_id,
                "chunks": job.processed_chunks or 0,
            }

            if job.status.value == "done":
                logger.info(
                    "Ingestion complete: job_id=%s client_id=%s chunks=%d",
                    job_id,
                    client_id,
                    job.processed_chunks or 0,
                )
            else:
                logger.warning(
                    "Ingestion non-done: job_id=%s status=%s error=%s",
                    job_id,
                    job.status.value,
                    job.last_error,
                )

            return result

        except Exception as exc:
            await db.rollback()
            logger.exception(
                "Ingestion unhandled error: job_id=%s arq_attempt=%d error=%s",
                job_id,
                attempt,
                exc,
            )
            raise


class WorkerSettings:
    functions = [process_document]
    redis_settings = get_redis_settings()
    max_tries = 3
    job_timeout = 600          # 10 minutes
    keep_result = 172_800      # 2 days
    poll_delay = 0.5