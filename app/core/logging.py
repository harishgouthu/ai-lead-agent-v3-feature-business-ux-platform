# import logging
# import sys
#
# import structlog
#
#
# def configure_logging() -> None:
#     logging.basicConfig(level=logging.INFO, format='%(message)s', stream=sys.stdout)
#     structlog.configure(
#         processors=[
#             structlog.contextvars.merge_contextvars,
#             structlog.processors.add_log_level,
#             structlog.processors.TimeStamper(fmt='iso'),
#             structlog.processors.dict_tracebacks,
#             structlog.processors.JSONRenderer(),
#         ],
#         logger_factory=structlog.stdlib.LoggerFactory(),
#         cache_logger_on_first_use=True,
#     )
#
#
# def get_logger(name: str):
#     return structlog.get_logger(name)




from __future__ import annotations

"""
core/logging.py — Logging Configuration

Configures Python standard logging for the application.
Called once at startup in main.py lifespan.

Output format:
  development — human-readable with color (if colorlog installed), else plain text
  production  — structured JSON (one log line per record, machine-parseable)

Usage:
    # main.py
    from app.core.logging import configure_logging
    configure_logging()

    # anywhere else
    import logging
    logger = logging.getLogger(__name__)
    logger.info("Something happened: key=%s", value)

Structured JSON log line example (production):
    {
      "timestamp": "2024-01-15T10:30:00.123Z",
      "level": "INFO",
      "logger": "app.services.orchestrator",
      "message": "Lead captured: lead_id=42 session_id=abc client_id=xyz"
    }
"""

import json
import logging
import logging.config
import sys
from datetime import datetime, timezone


# ── JSON formatter ─────────────────────────────────────────────────────────────

class JsonFormatter(logging.Formatter):
    """
    Formats log records as single-line JSON objects.
    Used in production for log aggregation (Datadog, CloudWatch, Loki, etc.)

    Output fields:
      timestamp — ISO 8601 UTC with milliseconds
      level     — DEBUG / INFO / WARNING / ERROR / CRITICAL
      logger    — dotted module path (e.g. "app.services.llm")
      message   — formatted log message
      exc_info  — exception traceback (only when an exception is attached)
    """

    def format(self, record: logging.LogRecord) -> str:
        payload: dict = {
            "timestamp": datetime.fromtimestamp(
                record.created, tz=timezone.utc
            ).strftime("%Y-%m-%dT%H:%M:%S.") + f"{record.msecs:03.0f}Z",
            "level":   record.levelname,
            "logger":  record.name,
            "message": record.getMessage(),
        }

        if record.exc_info:
            payload["exc_info"] = self.formatException(record.exc_info)

        if record.stack_info:
            payload["stack_info"] = self.formatStack(record.stack_info)

        return json.dumps(payload, ensure_ascii=False)


# ── Plain text formatter ───────────────────────────────────────────────────────

_PLAIN_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
_PLAIN_DATEFMT = "%Y-%m-%d %H:%M:%S"


# ── Configuration ──────────────────────────────────────────────────────────────

def configure_logging(environment: str = "development", level: str = "INFO") -> None:
    """
    Configure application-wide logging.

    Args:
        environment: "production" → JSON output
                     anything else → plain text to stdout
        level:       Minimum log level (default: "INFO")

    Call once at application startup:
        configure_logging(
            environment=settings.environment,
            level=settings.log_level,
        )
    """
    log_level = getattr(logging, level.upper(), logging.INFO)

    handler = logging.StreamHandler(sys.stdout)

    if environment == "production":
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(
            logging.Formatter(fmt=_PLAIN_FORMAT, datefmt=_PLAIN_DATEFMT)
        )

    # Configure root logger — all app.* loggers inherit from this
    root = logging.getLogger()
    root.setLevel(log_level)

    # Remove any existing handlers to avoid duplicate output
    root.handlers.clear()
    root.addHandler(handler)

    # Suppress noisy third-party loggers
    logging.getLogger("sqlalchemy.engine").setLevel(
        logging.INFO if environment == "development" else logging.WARNING
    )
    logging.getLogger("sqlalchemy.pool").setLevel(logging.WARNING)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    logging.getLogger("groq").setLevel(logging.WARNING)
    logging.getLogger("arq").setLevel(logging.INFO)
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)

    logging.getLogger(__name__).info(
        "Logging configured: environment=%s level=%s format=%s",
        environment, level, "json" if environment == "production" else "text",
    )