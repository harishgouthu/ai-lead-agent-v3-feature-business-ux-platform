# app/core/redis_pool.py

import asyncio
import logging
from typing import Optional

from arq.connections import create_pool
from app.core.redis import get_redis_settings

logger = logging.getLogger(__name__)

_redis_pool: Optional = None
_pool_lock = asyncio.Lock()

async def get_redis_pool():
    """
    ELITE+++ Redis pool manager

    ✔ Singleton (race-safe)
    ✔ Retry-safe
    ✔ Timeout protected
    ✔ Auto-reconnect capable (FIXED)
    """

    global _redis_pool

    # ─────────────────────────────────────
    # 🔴 Fast path + HEALTH CHECK (NEW)
    # ─────────────────────────────────────
    if _redis_pool is not None:
        try:
            await asyncio.wait_for(_redis_pool.ping(), timeout=2)
            return _redis_pool
        except Exception:
            logger.warning("redis_pool_stale_reconnecting")
            _redis_pool = None  # force recreate

    # ─────────────────────────────────────
    # 🔴 Lock to prevent race condition
    # ─────────────────────────────────────
    async with _pool_lock:
        if _redis_pool is not None:
            return _redis_pool

        # ─────────────────────────────────
        # 🔁 Retry logic
        # ─────────────────────────────────
        for attempt in range(3):
            try:
                _redis_pool = await asyncio.wait_for(
                    create_pool(get_redis_settings()),
                    timeout=5,
                )

                # 🔥 verify immediately
                await _redis_pool.ping()

                logger.info("Redis pool created successfully")
                return _redis_pool

            except Exception as exc:
                logger.error(
                    "redis_pool_creation_failed",
                    extra={"attempt": attempt + 1, "error": str(exc)},
                )

                await asyncio.sleep(1 * (attempt + 1))

        raise RuntimeError("Failed to create Redis pool after retries")

async def close_redis_pool():
    """
    Gracefully close Redis pool (use on app shutdown).
    """

    global _redis_pool

    if _redis_pool:
        try:
            await asyncio.wait_for(_redis_pool.aclose(), timeout=5)
            logger.info("Redis pool closed")
        except Exception:
            logger.exception("redis_pool_close_failed")

        _redis_pool = None