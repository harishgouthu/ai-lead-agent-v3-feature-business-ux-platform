from __future__ import annotations

import time
import asyncio
from collections import Counter
import uuid
from pathlib import Path
from contextlib import asynccontextmanager

import structlog
from alembic.config import Config as AlembicConfig
from alembic.script import ScriptDirectory
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import JSONResponse, Response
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
    telegram_webhook_router,
    business_templates_router,
    chat_flow_template_router,
    flow_builder_router,
    languages_router,
)

from app.rag.vector_store import vector_store

from app.services.intent import initialize_intent_embeddings




logger = structlog.get_logger(__name__)

MAX_REQUEST_BODY_BYTES = 1024 * 1024  # 1MB

_METRICS: Counter[str] = Counter()


def _metrics_response_text() -> str:
    lines = [
        '# HELP app_requests_total Total HTTP requests processed by app',
        '# TYPE app_requests_total counter',
        f'app_requests_total {_METRICS["requests_total"]}',
        '# HELP app_requests_errors_total Total HTTP requests with status >=500',
        '# TYPE app_requests_errors_total counter',
        f'app_requests_errors_total {_METRICS["requests_errors_total"]}',
    ]
    return "\n".join(lines) + "\n"


def _error_payload(message: str, code: str, details: dict | None = None) -> dict[str, object]:
    # Keep `detail` for backward compatibility while exposing unified `message`.
    return {
        "code": code,
        "message": message,
        "detail": message,
        "details": details or {},
    }

def _alembic_head_revision() -> str:
    repo_root = Path(__file__).resolve().parents[1]
    alembic_ini = repo_root.parent / "alembic.ini"
    cfg = AlembicConfig(str(alembic_ini))
    script = ScriptDirectory.from_config(cfg)
    return str(script.get_current_head())


async def _is_schema_at_head(session) -> bool:
    try:
        current = (await session.execute(text("SELECT version_num FROM alembic_version LIMIT 1"))).scalar_one_or_none()
    except Exception:
        return False
    if not current:
        return False
    try:
        return str(current).strip() == _alembic_head_revision().strip()
    except Exception:
        return False

@asynccontextmanager
async def lifespan(app: FastAPI):

    settings = get_settings()

    logger.info(
        "startup_begin",
        app_name=settings.app_name,
        environment=settings.environment,
    )

    # ---------------------------------------------------
    # Startup readiness flags
    # ---------------------------------------------------

    app.state.semantic_ready = False
    app.state.fasttext_ready = False
    app.state.vector_ready = False

    active_client_ids: list[str] = []

    # ---------------------------------------------------
    # Database startup validation
    # ---------------------------------------------------

    try:

        db_start = time.perf_counter()

        async with asyncio.timeout(30):

            async with sessionmanager.session() as session:

                await session.execute(
                    text("SELECT 1")
                )

                active_client_ids = (
                    await session.execute(
                        select(Client.id)
                        .where(
                            Client.is_active.is_(True)
                        )
                        .limit(25)
                    )
                ).scalars().all()

        logger.info(
            "startup_db_check_complete",
            duration_ms=int(
                (time.perf_counter() - db_start) * 1000
            ),
            active_clients=len(active_client_ids),
        )

    except Exception:

        logger.exception(
            "startup_db_check_failed"
        )

    # ---------------------------------------------------
    # FastText preload (FAST + lightweight)
    # ---------------------------------------------------

    # ---------------------------------------------------
    # FastText preload
    # ---------------------------------------------------

    try:

        fasttext_start = time.perf_counter()

        logger.info(
            "fasttext_language_model_init_begin"
        )

        from app.services.orchestration.helpers.language_detector import (
            get_language_detector,
        )

        detector = get_language_detector()

        if detector is not None:

            app.state.fasttext_ready = True

            logger.info(
                "fasttext_language_model_init_complete",
                duration_ms=int(
                    (time.perf_counter() - fasttext_start) * 1000
                ),
            )

        else:

            logger.warning(
                "fasttext_language_model_not_loaded"
            )

    except Exception:

        logger.exception(
            "fasttext_language_model_init_failed"
        )
    # ---------------------------------------------------
    # Background vector preload
    # ---------------------------------------------------

    async def preload_vectors():

        if settings.environment != "production":
            return

        try:

            vector_start = time.perf_counter()

            logger.info(
                "vector_preload_begin",
                client_count=len(active_client_ids),
            )

            results = await asyncio.gather(
                *[
                    vector_store.load_index(client_id)
                    for client_id in active_client_ids
                ],
                return_exceptions=True,
            )

            failed_clients = 0

            for idx, result in enumerate(results):

                if isinstance(result, Exception):

                    failed_clients += 1

                    logger.exception(
                        "vector_index_load_failed",
                        client_id=active_client_ids[idx],
                    )

            app.state.vector_ready = True

            logger.info(
                "vector_preload_complete",
                duration_ms=int(
                    (time.perf_counter() - vector_start) * 1000
                ),
                total_clients=len(active_client_ids),
                failed_clients=failed_clients,
            )

        except Exception:

            logger.exception(
                "vector_preload_background_failed"
            )

    # ---------------------------------------------------
    # Background semantic preload
    # ---------------------------------------------------

    async def preload_semantic_intents():

        try:

            semantic_start = time.perf_counter()

            logger.info(
                "semantic_intent_preload_begin"
            )

            await asyncio.wait_for(
                initialize_intent_embeddings(),
                timeout=180,
            )

            app.state.semantic_ready = True

            logger.info(
                "semantic_intent_preload_complete",
                duration_ms=int(
                    (time.perf_counter() - semantic_start) * 1000
                ),
            )

        except asyncio.TimeoutError:

            logger.error(
                "semantic_intent_preload_timeout"
            )

        except Exception:

            logger.exception(
                "semantic_intent_preload_failed"
            )

    # ---------------------------------------------------
    # Start background preload tasks
    # ---------------------------------------------------

    asyncio.create_task(
        preload_vectors()
    )

    asyncio.create_task(
        preload_semantic_intents()
    )

    # ---------------------------------------------------
    # Startup complete
    # ---------------------------------------------------

    logger.info(
        "startup_complete",
        active_clients_checked=len(
            active_client_ids
        ),
        semantic_ready=app.state.semantic_ready,
        vector_ready=app.state.vector_ready,
        fasttext_ready=app.state.fasttext_ready,
    )

    yield

    # ---------------------------------------------------
    # Graceful shutdown
    # ---------------------------------------------------

    logger.info(
        "shutdown_begin"
    )

    await sessionmanager.close()

    logger.info(
        "shutdown_complete"
    )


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
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        # allow_headers=["Authorization", "Content-Type", "X-API-Key", "X-Chat-Token", "X-Request-ID"],
        allow_headers=["*"],
    )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.trusted_hosts)

    @app.middleware("http")
    async def request_size_guard(
            request: Request,
            call_next,
    ):
        content_length = request.headers.get("content-length")

        if content_length is not None:
            try:
                if int(content_length) > MAX_REQUEST_BODY_BYTES:
                    return JSONResponse(
                        status_code=413,
                        content=_error_payload(
                            "Request payload too large.",
                            "REQUEST_TOO_LARGE",
                        ),
                    )

            except ValueError:
                logger.warning(
                    "invalid_content_length_header",
                    content_length=content_length,
                )

        return await call_next(request)

    @app.middleware("http")
    async def dynamic_client_cors(request: Request, call_next):

        if request.method == "OPTIONS":
            return await call_next(request)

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
                        select(Client).where(
                            Client.id == client_id,
                            Client.is_active.is_(True),
                        )
                    )
                ).scalar_one_or_none()

            if (
                    client
                    and isinstance(client.allowed_origins, list)
                    and origin in client.allowed_origins
            ):
                response.headers["Access-Control-Allow-Origin"] = origin
                response.headers["Vary"] = "Origin"

        except Exception as exc:
            logger.warning(
                "dynamic_client_cors_failed",
                error=str(exc),
            )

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
            _METRICS["requests_total"] += 1
            if response.status_code >= 500:
                _METRICS["requests_errors_total"] += 1
            response.headers["X-Request-ID"] = request_id
            return response

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        response.headers.setdefault("X-Permitted-Cross-Domain-Policies", "none")
        response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        response.headers.setdefault("Cross-Origin-Resource-Policy", "same-origin")
        if settings.environment == "production":
            response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        return response

    @app.exception_handler(HTTPException)
    async def http_exception_handler(_: Request, exc: HTTPException):
        detail = exc.detail
        if isinstance(detail, dict):
            message = str(detail.get("message") or detail.get("detail") or "Request failed")
            return JSONResponse(status_code=exc.status_code, content={
                "code": str(detail.get("code") or "HTTP_ERROR"),
                "message": message,
                "detail": message,
                "details": detail.get("details") or {},
            })
        return JSONResponse(
            status_code=exc.status_code,
            content=_error_payload(str(detail), "HTTP_ERROR"),
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception):
        logger.error("unhandled_exception", path=request.url.path, method=request.method, error=str(exc), exc_info=True)
        return JSONResponse(status_code=500, content=_error_payload("Internal server error", "INTERNAL_SERVER_ERROR"))

    @app.get("/health", tags=["Health"])
    async def health_check() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/metrics", tags=["Observability"])
    async def metrics() -> Response:
        return Response(content=_metrics_response_text(), media_type="text/plain; version=0.0.4")

    @app.get("/ready", tags=["Health"])
    async def readiness_check() -> dict[str, str]:
        try:
            async with sessionmanager.session() as session:
                await session.execute(text("SELECT 1"))
                if settings.environment == "production" and not await _is_schema_at_head(session):
                    raise RuntimeError("schema_not_at_head")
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
    app.include_router(telegram_webhook_router, prefix="/api/v1")
    app.include_router(business_templates_router, prefix="/api/v1")
    app.include_router(languages_router, prefix="/api/v1")
    app.include_router(chat_flow_template_router, prefix="/api/v1")
    app.include_router(flow_builder_router, prefix="/api/v1")

    return app


app = create_app()
