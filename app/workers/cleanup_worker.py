from arq.connections import RedisSettings

from app.core.config import get_settings
from app.core.logging import get_logger

logger = get_logger(__name__)


async def cleanup_indexes(ctx: dict) -> None:
    try:
        logger.info('cleanup_started')
    except Exception as exc:
        logger.exception('cleanup_failed', error=str(exc))
        raise


class WorkerSettings:
    functions = [cleanup_indexes]
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
    max_tries = 3
