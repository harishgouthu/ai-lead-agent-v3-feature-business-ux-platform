from __future__ import annotations

import uuid
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.v1 import (
    analytics,
    auth,
    chat,
    clients,
    documents,
    health,
    leads,
    webhooks,
)
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.session import sessionmanager

logger = structlog.get_logger(__name__)


# ── lifespan ──────────────────────────────────────────────────────────────────
@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup and shutdown events."""

    # ── startup ───────────────────────────────────────────────────────────────
    settings = get_settings()
    logger.info(
        "starting_up",
        app_name=settings.app_name,
        environment=settings.environment,
    )

    # verify DB connection on startup
    try:
        async with sessionmanager.session() as session:
            await session.execute(__import__("sqlalchemy").text("SELECT 1"))
        logger.info("database_connected")
    except Exception as e:
        logger.error("database_connection_failed", error=str(e))
        raise

    logger.info("startup_complete")

    yield

    # ── shutdown ──────────────────────────────────────────────────────────────
    logger.info("shutting_down")
    await sessionmanager.close()
    logger.info("shutdown_complete")


# ── app factory ───────────────────────────────────────────────────────────────
def create_app() -> FastAPI:
    configure_logging()
    settings = get_settings()

    app = FastAPI(
        title="AI Lead Conversion Platform",
        description="Multi-tenant AI Lead Conversion + Customer Support Agent",
        version="1.0.0",
        docs_url="/docs" if settings.environment == "development" else None,
        redoc_url="/redoc" if settings.environment == "development" else None,
        lifespan=lifespan,
    )

    # ── CORS middleware ───────────────────────────────────────────────────────
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],   # tightened per-client in chat endpoint
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # ── request ID middleware ─────────────────────────────────────────────────
    @app.middleware("http")
    async def request_id_middleware(request: Request, call_next):
        request_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))
        with structlog.contextvars.bound_contextvars(request_id=request_id):
            response = await call_next(request)
            response.headers["X-Request-ID"] = request_id
            return response

    # ── global exception handler ──────────────────────────────────────────────
    @app.exception_handler(Exception)
    async def global_exception_handler(request: Request, exc: Exception):
        logger.error(
            "unhandled_exception",
            path=request.url.path,
            method=request.method,
            error=str(exc),
            exc_info=True,
        )
        return JSONResponse(
            status_code=500,
            content={"detail": "An internal error occurred. Please try again."},
        )

    # ── routers ───────────────────────────────────────────────────────────────
    app.include_router(health.router)
    app.include_router(auth.router,      prefix="/api/v1/auth",      tags=["auth"])
    app.include_router(clients.router,   prefix="/api/v1/clients",   tags=["clients"])
    app.include_router(chat.router,      prefix="/api/v1",           tags=["chat"])
    app.include_router(documents.router, prefix="/api/v1/documents", tags=["documents"])
    app.include_router(leads.router,     prefix="/api/v1/leads",     tags=["leads"])
    app.include_router(analytics.router, prefix="/api/v1/analytics", tags=["analytics"])
    app.include_router(webhooks.router,  prefix="/api/v1/webhooks",  tags=["webhooks"])

    return app


app = create_app()