from app.routers.analytics import router as analytics_router
from app.routers.auth import router as auth_router
from app.routers.chat import router as chat_router
from app.routers.clients import router as clients_router
from app.routers.documents import router as documents_router
from app.routers.leads import router as leads_router
from app.routers.notifications import router as notifications_router
from app.routers.sessions import router as sessions_router
from app.routers.webhooks import router as webhooks_router
from app.routers.telegram_webhook import router as telegram_webhook_router
from app.routers.business_templates import router as business_templates_router
from app.routers.languages import router as languages_router
from app.routers.chat_flow_template import router as chat_flow_template_router
from app.routers.flow_builder import router as flow_builder_router
__all__ = [
    "analytics_router",
    "auth_router",
    "chat_router",
    "clients_router",
    "documents_router",
    "leads_router",
    "notifications_router",
    "sessions_router",
    "webhooks_router",
    "telegram_webhook_router",
    "business_templates_router",
    "languages_router",
    "chat_flow_template_router",
    "flow_builder_router",
]
