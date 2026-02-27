"""ARQ worker for document ingestion."""

from __future__ import annotations

from arq.connections import RedisSettings

from app.core.config import get_settings
from app.core.logging import get_logger
from app.rag.ingestion import ingest_document

logger = get_logger(__name__)


async def process_document(ctx: dict, document_id: int, client_id: str) -> int:
    """Process one document ingestion job."""
    try:
        return await ingest_document(document_id, client_id)
    except Exception as exc:
        logger.exception("ingestion_failed", client_id=client_id, document_id=document_id, error=str(exc))
        raise


class WorkerSettings:
    functions = [process_document]
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
    max_tries = 3
