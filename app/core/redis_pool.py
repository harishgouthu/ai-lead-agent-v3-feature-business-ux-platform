# app/core/redis_pool.py

from typing import Optional
from arq.connections import create_pool
from app.core.redis import get_redis_settings

_redis_pool: Optional = None


async def get_redis_pool():
    """
    Returns a shared Redis pool (singleton).
    """
    global _redis_pool

    if _redis_pool is None:
        _redis_pool = await create_pool(get_redis_settings())

    return _redis_pool


async def close_redis_pool():
    """
    Gracefully close Redis pool (use on app shutdown).
    """
    global _redis_pool

    if _redis_pool:
        await _redis_pool.aclose()
        _redis_pool = None