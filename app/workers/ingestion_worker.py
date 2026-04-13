from __future__ import annotations

"""
workers/ingestion_worker.py — ELITE+++ Production Ingestion Worker (FINAL FIXED)
"""

import asyncio
import logging
import os
import json
from time import perf_counter
from datetime import timedelta

from sentence_transformers import CrossEncoder
from sqlalchemy import select
from app.services.orchestrator import process_analytics_event
from app.core.redis import get_redis_settings
from app.core.redis_pool import get_redis_pool, close_redis_pool
from app.db.session import AsyncSessionLocal
from app.services.ingestion import run_ingestion_job
from app.db.models import (
    IngestionJob,
    FailedJob,
    IngestionStatus,
    utcnow,
)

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
# 🔥 LAZY MODEL
# =========================================================
_reranker = None


async def get_reranker():
    global _reranker
    if _reranker is None:
        loop = asyncio.get_event_loop()
        _reranker = await loop.run_in_executor(
            None,
            lambda: CrossEncoder(MODEL_NAME, device="cpu")
        )
        logger.info("reranker_loaded model=%s", MODEL_NAME)
    return _reranker


# =========================================================
# 🔥 STARTUP / SHUTDOWN
# =========================================================
async def startup(ctx: dict):
    ctx["redis"] = await get_redis_pool()
    ctx["reranker"] = None
    logger.info("worker_started")


async def shutdown(ctx: dict):
    await close_redis_pool()
    logger.info("worker_shutdown")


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


async def _handle_failure(db, job: IngestionJob | None, client_id: str, error: str):
    try:
        if job:
            db.add(FailedJob(
                job_id=job.id,
                client_id=client_id,
                error=error[:2000],
                retry_count=job.attempt,
            ))
        await db.commit()
    except Exception:
        job_id_safe = job.id if job else "unknown"
        logger.exception("failed_job_insert_failed job_id=%s", job_id_safe)


async def _schedule_retry(db, job: IngestionJob | None):
    if not job:
        return

    job.attempt += 1

    if job.attempt >= job.max_attempts:
        job.status = IngestionStatus.failed
        logger.error("job_max_retries_exceeded job_id=%s", job.id)
    else:
        delay = 30 * job.attempt
        job.next_retry_at = utcnow() + timedelta(seconds=delay)
        job.status = IngestionStatus.queued

    await db.commit()

# =========================================================
# 🔹 MAIN JOB (FINAL FIXED)
# =========================================================
async def process_document(ctx: dict, job_id: str, client_id: str) -> dict:
    started = perf_counter()
    attempt = ctx.get("job_try", 1)

    redis = ctx.get("redis")
    reranker = await get_reranker()

    logger.info(
        "ingestion_start job_id=%s client_id=%s attempt=%d",
        job_id, client_id, attempt
    )

    async with INGESTION_SEMAPHORE:
        async with AsyncSessionLocal() as db:
            job = None

            try:
                # 🔒 Lock job
                job = await _acquire_job_lock(db, job_id)

                if not job:
                    raise ValueError("Job not found")

                # ✅ Already done
                if job.status == IngestionStatus.done:
                    return {
                        "job_id": job_id,
                        "status": "skipped",
                        "chunks": job.processed_chunks or 0,
                    }

                # ✅ Cancelled
                if job.status == IngestionStatus.cancelled:
                    return {"job_id": job_id, "status": "cancelled"}

                # ✅ FIX: proper enum (no "processing")
                job.status = IngestionStatus.chunking
                job.worker_id = os.getenv("HOSTNAME", "worker")

                await db.commit()

                await _set_status(redis, job_id, {
                    "status": IngestionStatus.chunking.value,
                    "attempt": attempt,
                }, attempt)

                # 🔥 RUN ingestion pipeline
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

                # ✅ SAFE handling (NO None crash)
                chunks = job.processed_chunks if job else 0
                status = job.status.value if job else "failed"
                job_id_safe = str(job.id) if job else job_id

                logger.info(
                    "ingestion_complete job_id=%s chunks=%d latency_ms=%d",
                    job_id_safe,
                    chunks,
                    duration,
                )

                await _set_status(redis, job_id_safe, {
                    "status": status,
                    "chunks": chunks,
                    "latency_ms": duration,
                }, attempt)

                return {
                    "job_id": job_id_safe,
                    "status": status,
                    "client_id": client_id,
                    "chunks": chunks,
                    "latency_ms": duration,
                }

            except asyncio.TimeoutError:
                job_id_safe = job.id if job else job_id

                await db.rollback()

                logger.error("ingestion_timeout job_id=%s", job_id_safe)

                await _set_status(redis, job_id_safe, {"status": "timeout"}, attempt)

                await _handle_failure(db, job, client_id, "timeout")
                await _schedule_retry(db, job)

                raise

            except Exception as exc:
                job_id_safe = job.id if job else job_id

                await db.rollback()

                logger.exception(
                    "ingestion_failed job_id=%s attempt=%d",
                    job_id_safe, attempt
                )

                await _set_status(redis, job_id_safe, {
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
    functions = [process_document, process_analytics_event,]
    redis_settings = get_redis_settings()

    on_startup = startup
    on_shutdown = shutdown

    retry_jobs = True
    max_tries = 3
    job_timeout = 300
    keep_result = 172800
    poll_delay = 0.5
    max_jobs = int(os.getenv("ARQ_MAX_JOBS", 5))