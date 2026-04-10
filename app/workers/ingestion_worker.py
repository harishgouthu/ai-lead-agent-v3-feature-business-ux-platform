from __future__ import annotations

"""
workers/ingestion_worker.py — ARQ Document Ingestion Worker (FINAL FIXED)
"""

import logging
import os

from huggingface_hub import login
from sentence_transformers import CrossEncoder

from app.core.redis import get_redis_settings
from app.core.redis_pool import get_redis_pool, close_redis_pool
from app.db.session import AsyncSessionLocal
from app.services.ingestion import run_ingestion_job

logger = logging.getLogger(__name__)

# 🔥 Redis TTL (prevents memory leak)
REDIS_JOB_TTL = 86400  # 1 day


# =========================================================
# 🔥 STARTUP
# =========================================================
async def startup(ctx: dict):
    # -------------------------------
    # 🔑 HuggingFace Auth (CLEANED)
    # -------------------------------
    token = os.getenv("HF_TOKEN")

    if token:
        try:
            login(token=token)
            logger.info("✅ HuggingFace authenticated")
        except Exception as e:
            logger.exception("❌ HF login failed: %s", e)
    else:
        # ✅ FIX: not warning anymore
        logger.info("HF_TOKEN not set — using anonymous access")

    # -------------------------------
    # 🔴 Redis Pool
    # -------------------------------
    try:
        redis = await get_redis_pool()
        ctx["redis"] = redis
        logger.info("✅ Redis pool initialized")
    except Exception as e:
        logger.exception("❌ Redis pool init failed: %s", e)
        raise

    # -------------------------------
    # 🧠 Load Cross-Encoder
    # -------------------------------
    try:
        ctx["reranker"] = CrossEncoder(
            "cross-encoder/ms-marco-MiniLM-L-6-v2",
            device="cpu",
        )
        logger.info("✅ Cross-encoder loaded")
    except Exception as e:
        logger.exception("❌ Model load failed: %s", e)
        raise


# =========================================================
# 🛑 SHUTDOWN
# =========================================================
async def shutdown(ctx: dict):
    try:
        await close_redis_pool()
        logger.info("🛑 Redis pool closed")
    except Exception as e:
        logger.exception("❌ Error closing Redis pool: %s", e)


# =========================================================
# 🔹 MAIN JOB
# =========================================================
async def process_document(ctx: dict, job_id: str, client_id: str) -> dict:
    attempt = ctx.get("job_try", 1)
    redis = ctx.get("redis")
    reranker = ctx.get("reranker")

    logger.info(
        "🚀 Ingestion start: job_id=%s client_id=%s attempt=%d",
        job_id,
        client_id,
        attempt,
    )

    # ---------------------------------
    # 🔄 Redis progress (FIX: TTL added)
    # ---------------------------------
    if redis:
        try:
            await redis.set(
                f"job:{job_id}:status",
                "processing",
                ex=REDIS_JOB_TTL,
            )
        except Exception:
            logger.warning("⚠️ Redis write failed (non-blocking)")

    async with AsyncSessionLocal() as db:
        try:
            # ✅ FIX: safe reranker usage
            if not reranker:
                logger.warning("⚠️ Reranker not available, proceeding without it")

            job = await run_ingestion_job(
                job_id=job_id,
                db=db,
                reranker=reranker,
            )

            await db.commit()

            result = {
                "job_id": str(job.id),
                "status": job.status.value,
                "client_id": client_id,
                "chunks": job.processed_chunks or 0,
            }

            # ---------------------------------
            # Logs
            # ---------------------------------
            if job.status.value == "done":
                logger.info(
                    "✅ Ingestion complete: job_id=%s chunks=%d",
                    job_id,
                    job.processed_chunks or 0,
                )
            else:
                logger.warning(
                    "⚠️ Ingestion not done: job_id=%s status=%s error=%s",
                    job_id,
                    job.status.value,
                    job.last_error,
                )

            # ---------------------------------
            # 🔄 Redis update (FIX: TTL added)
            # ---------------------------------
            if redis:
                try:
                    await redis.set(
                        f"job:{job_id}:status",
                        job.status.value,
                        ex=REDIS_JOB_TTL,
                    )
                except Exception:
                    logger.warning("⚠️ Redis update failed")

            return result

        except Exception as exc:
            await db.rollback()

            logger.exception(
                "❌ Ingestion error: job_id=%s attempt=%d error=%s",
                job_id,
                attempt,
                exc,
            )

            # ---------------------------------
            # ❌ Redis failure (FIX: TTL added)
            # ---------------------------------
            if redis:
                try:
                    await redis.set(
                        f"job:{job_id}:status",
                        "failed",
                        ex=REDIS_JOB_TTL,
                    )
                except Exception:
                    logger.warning("⚠️ Redis failure update failed")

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
    job_timeout = 600
    keep_result = 172_800
    poll_delay = 0.5