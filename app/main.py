from fastapi import FastAPI

from app.api.v1 import analytics, auth, chat, clients, documents, health, leads, webhooks
from app.core.logging import configure_logging


def create_app() -> FastAPI:
    configure_logging()
    app = FastAPI(title='AI Lead Conversion Platform')
    app.include_router(health.router)
    app.include_router(auth.router, prefix='/api/v1/auth', tags=['auth'])
    app.include_router(clients.router, prefix='/api/v1/clients', tags=['clients'])
    app.include_router(chat.router, prefix='/api/v1', tags=['chat'])
    app.include_router(documents.router, prefix='/api/v1/documents', tags=['documents'])
    app.include_router(leads.router, prefix='/api/v1/leads', tags=['leads'])
    app.include_router(analytics.router, prefix='/api/v1/analytics', tags=['analytics'])
    app.include_router(webhooks.router, prefix='/api/v1/webhooks', tags=['webhooks'])
    return app


app = create_app()
