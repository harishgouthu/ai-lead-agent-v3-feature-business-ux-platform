from __future__ import annotations

import time
import uuid
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import select, text

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.models import Client
from app.db.session import sessionmanager
from app.routers import (
    analytics_router,
    auth_router,
    chat_router,
    clients_router,
    documents_router,
    leads_router,
    notifications_router,
    sessions_router,
    webhooks_router,
)
from app.rag.vector_store import vector_store

logger = structlog.get_logger(__name__)


def _error_payload(detail: str, code: str) -> dict[str, str]:
    return {"detail": detail, "code": code}


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    logger.info("startup_begin", app_name=settings.app_name, environment=settings.environment)

    # verify DB
    async with sessionmanager.session() as session:
        await session.execute(text("SELECT 1"))
        active_client_ids = (
            await session.execute(select(Client.id).where(Client.is_active.is_(True)).limit(25))
        ).scalars().all()

    # verify FAISS index loads (sample active clients)
    for client_id in active_client_ids:
        await vector_store.load_index(client_id)

    logger.info("startup_complete", active_clients_checked=len(active_client_ids))
    yield
    await sessionmanager.close()


def create_app() -> FastAPI:
    configure_logging()
    settings = get_settings()

    app = FastAPI(
        title=settings.app_name,
        version="1.0.0",
        docs_url="/docs" if settings.environment == "development" else None,
        redoc_url="/redoc" if settings.environment == "development" else None,
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.trusted_hosts)

    @app.middleware("http")
    async def dynamic_client_cors(request: Request, call_next):
        response = await call_next(request)
        origin = request.headers.get("origin")
        if not origin:
            return response

        client_id = request.path_params.get("client_id")
        if not client_id:
            return response

        try:
            async with sessionmanager.session() as session:
                client = (
                    await session.execute(
                        select(Client).where(Client.id == client_id, Client.is_active.is_(True))
                    )
                ).scalar_one_or_none()
            if client and isinstance(client.allowed_origins, list) and origin in client.allowed_origins:
                response.headers["Access-Control-Allow-Origin"] = origin
                response.headers["Vary"] = "Origin"
        except Exception:
            pass
        return response

    @app.middleware("http")
    async def request_logging(request: Request, call_next):
        request_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))
        start = time.perf_counter()
        with structlog.contextvars.bound_contextvars(request_id=request_id):
            response = await call_next(request)
            duration_ms = int((time.perf_counter() - start) * 1000)
            logger.info(
                "request",
                method=request.method,
                path=request.url.path,
                status_code=response.status_code,
                duration_ms=duration_ms,
            )
            response.headers["X-Request-ID"] = request_id
            return response

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        return response

    @app.exception_handler(HTTPException)
    async def http_exception_handler(_: Request, exc: HTTPException):
        detail = exc.detail
        if isinstance(detail, dict):
            return JSONResponse(status_code=exc.status_code, content={
                "detail": str(detail.get("message") or detail.get("detail") or "Request failed"),
                "code": str(detail.get("code") or "HTTP_ERROR"),
            })
        return JSONResponse(status_code=exc.status_code, content=_error_payload(str(detail), "HTTP_ERROR"))

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception):
        logger.error("unhandled_exception", path=request.url.path, method=request.method, error=str(exc), exc_info=True)
        return JSONResponse(status_code=500, content=_error_payload("Internal server error", "INTERNAL_SERVER_ERROR"))

    @app.get("/health", tags=["Health"])
    async def health_check() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/ready", tags=["Health"])
    async def readiness_check() -> dict[str, str]:
        try:
            async with sessionmanager.session() as session:
                await session.execute(text("SELECT 1"))
        except Exception as exc:
            logger.error("readiness_db_check_failed", error=str(exc), exc_info=True)
            raise HTTPException(status_code=503, detail={"code": "NOT_READY", "message": "Database not ready."})

        return {"status": "ready"}

    app.include_router(auth_router, prefix="/api/v1")
    app.include_router(chat_router, prefix="/api/v1")
    app.include_router(clients_router, prefix="/api/v1/clients", tags=["Clients"])
    app.include_router(documents_router, prefix="/api/v1")
    app.include_router(leads_router, prefix="/api/v1")
    app.include_router(analytics_router, prefix="/api/v1")
    app.include_router(notifications_router, prefix="/api/v1")
    app.include_router(sessions_router, prefix="/api/v1")
    app.include_router(webhooks_router, prefix="/api/v1")

    return app


app = create_app()
