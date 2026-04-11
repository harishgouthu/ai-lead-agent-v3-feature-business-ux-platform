from __future__ import annotations

"""
workers/ingestion_worker.py — ELITE+++ Production Ingestion Worker (FINAL)
"""

import asyncio
import logging
import os
import json
from time import perf_counter
from datetime import timedelta

from sentence_transformers import CrossEncoder
from sqlalchemy import select

from app.core.redis import get_redis_settings
from app.core.redis_pool import get_redis_pool, close_redis_pool
from app.db.session import AsyncSessionLocal
from app.services.ingestion import run_ingestion_job
from app.db.models import IngestionJob, FailedJob
from app.db.models import utcnow  # make sure this exists

logger = logging.getLogger(__name__)

# =========================================================
# ⚙️ CONFIG
# =========================================================
REDIS_JOB_TTL = int(os.getenv("REDIS_JOB_TTL", 86400))
INGESTION_TIMEOUT = int(os.getenv("INGESTION_TIMEOUT", 600))
MAX_CONCURRENT_JOBS = int(os.getenv("MAX_CONCURRENT_JOBS", 5))
MODEL_NAME = os.getenv(
    "RERANK_MODEL",
    "cross-encoder/ms-marco-MiniLM-L-6-v2"
)

INGESTION_SEMAPHORE = asyncio.Semaphore(MAX_CONCURRENT_JOBS)


# =========================================================
# 🔥 STARTUP
# =========================================================
async def startup(ctx: dict):
    try:
        ctx["redis"] = await get_redis_pool()
        logger.info("redis_connected=true")
    except Exception:
        logger.exception("redis_init_failed")
        raise

    try:
        ctx["reranker"] = CrossEncoder(MODEL_NAME, device="cpu")
        logger.info("reranker_loaded model=%s", MODEL_NAME)
    except Exception:
        logger.exception("reranker_load_failed")
        ctx["reranker"] = None


# =========================================================
# 🛑 SHUTDOWN
# =========================================================
async def shutdown(ctx: dict):
    try:
        await close_redis_pool()
        logger.info("redis_closed=true")
    except Exception:
        logger.exception("redis_close_failed")


# =========================================================
# 🧠 HELPERS
# =========================================================

async def _set_status(redis, job_id: str, payload: dict, attempt: int):
    if not redis:
        return
    try:
        await redis.set(
            f"ingestion:job:{job_id}:{attempt}",
            json.dumps(payload),
            ex=REDIS_JOB_TTL,
        )
    except Exception:
        logger.warning("redis_write_failed job_id=%s", job_id)


async def _acquire_job_lock(db, job_id: str):
    result = await db.execute(
        select(IngestionJob)
        .where(IngestionJob.id == job_id)
        .with_for_update(skip_locked=True)
    )
    return result.scalar_one_or_none()


async def _handle_failure(db, job: IngestionJob, client_id: str, error: str):
    try:
        db.add(FailedJob(
            job_id=job.id,
            client_id=client_id,
            error=error[:2000],
            retry_count=job.attempt
        ))
        await db.commit()
    except Exception:
        logger.exception("failed_job_insert_failed job_id=%s", job.id)


async def _schedule_retry(db, job: IngestionJob):
    job.attempt += 1

    if job.attempt >= job.max_attempts:
        job.status = "failed"
        logger.error("job_max_retries_exceeded job_id=%s", job.id)
    else:
        delay = 30 * job.attempt  # exponential-ish backoff
        job.next_retry_at = utcnow() + timedelta(seconds=delay)
        job.status = "queued"

    await db.commit()


# =========================================================
# 🔹 MAIN JOB
# =========================================================
async def process_document(ctx: dict, job_id: str, client_id: str) -> dict:
    started = perf_counter()
    attempt = ctx.get("job_try", 1)

    redis = ctx.get("redis")
    reranker = ctx.get("reranker")

    logger.info(
        "ingestion_start job_id=%s client_id=%s attempt=%d",
        job_id, client_id, attempt
    )

    async with INGESTION_SEMAPHORE:
        async with AsyncSessionLocal() as db:
            try:
                # 🔒 Lock job
                job = await _acquire_job_lock(db, job_id)

                if not job:
                    raise ValueError("Job not found")

                if job.status.value == "done":
                    return {
                        "job_id": job_id,
                        "status": "skipped",
                        "client_id": client_id,
                        "chunks": job.processed_chunks or 0,
                    }

                if job.status.value == "cancelled":
                    return {"job_id": job_id, "status": "cancelled"}

                # ✅ Update DB status
                job.status = "processing"
                job.worker_id = os.getenv("HOSTNAME", "worker")
                await db.commit()

                await _set_status(redis, job_id, {
                    "status": "processing",
                    "attempt": attempt,
                }, attempt)

                # ⏱ Run ingestion
                job = await asyncio.wait_for(
                    run_ingestion_job(
                        job_id=job_id,
                        db=db,
                        reranker=reranker,
                    ),
                    timeout=INGESTION_TIMEOUT,
                )

                await db.commit()

                duration = int((perf_counter() - started) * 1000)

                logger.info(
                    "ingestion_complete job_id=%s chunks=%d latency_ms=%d",
                    job_id,
                    job.processed_chunks or 0,
                    duration,
                )

                await _set_status(redis, job_id, {
                    "status": job.status.value,
                    "chunks": job.processed_chunks or 0,
                    "latency_ms": duration,
                }, attempt)

                return {
                    "job_id": str(job.id),
                    "status": job.status.value,
                    "client_id": client_id,
                    "chunks": job.processed_chunks or 0,
                    "latency_ms": duration,
                }

            except asyncio.TimeoutError:
                await db.rollback()

                logger.error("ingestion_timeout job_id=%s", job_id)

                await _set_status(redis, job_id, {"status": "timeout"}, attempt)

                await _handle_failure(db, job, client_id, "timeout")
                await _schedule_retry(db, job)

                raise

            except Exception as exc:
                await db.rollback()

                logger.exception(
                    "ingestion_failed job_id=%s attempt=%d",
                    job_id, attempt
                )

                await _set_status(redis, job_id, {
                    "status": "failed",
                    "error": str(exc)[:300],
                }, attempt)

                await _handle_failure(db, job, client_id, str(exc))
                await _schedule_retry(db, job)

                raise


# =========================================================
# ⚙️ WORKER SETTINGS
# =========================================================
class WorkerSettings:
    functions = [process_document]
    redis_settings = get_redis_settings()

    on_startup = startup
    on_shutdown = shutdown

    max_tries = 3
    job_timeout = 900
    keep_result = 172800
    poll_delay = 0.5
    max_jobs = int(os.getenv("ARQ_MAX_JOBS", 5))