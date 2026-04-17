import asyncio
import logging

from app.core.redis_pool import get_redis_pool
from app.services.ingestion import recover_failed_chunks

logger = logging.getLogger(__name__)


async def recovery_loop():
    redis = await get_redis_pool()

    logger.info("recovery_worker_started")

    while True:
        try:
            recovered = await recover_failed_chunks(redis)

            logger.info(
                "recovery_cycle_complete",
                extra={"recovered": recovered}
            )

        except Exception:
            logger.exception("recovery_loop_failed")

        await asyncio.sleep(30)  # every 30 sec