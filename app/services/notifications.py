from app.core.logging import get_logger

logger = get_logger(__name__)


async def notify_new_lead(client_id: str, lead_data: dict[str, str]) -> None:
    logger.info('new_lead_notification', client_id=client_id, lead=lead_data)
