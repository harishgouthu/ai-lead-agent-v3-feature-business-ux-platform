# app/services/chat_helpers.py
from __future__ import annotations
import contextvars
import re
import logging
import secrets
from typing import Optional

from redis.asyncio import Redis

from app.core.config import get_settings
logger = logging.getLogger(__name__)

# ── Distributed Locks ──────────────────────────────────────────────────────────
# Prevent concurrent processing for the same session.

_lock_tokens_ctx: contextvars.ContextVar[dict[str, str] | None] = contextvars.ContextVar(
    "distributed_lock_tokens",
    default=None,
)
_redis_client: Redis | None = None
_LOCK_RELEASE_SCRIPT = """
if redis.call("GET", KEYS[1]) == ARGV[1] then
    return redis.call("DEL", KEYS[1])
else
    return 0
end
"""


def _get_redis_client() -> Redis:
    global _redis_client
    if _redis_client is None:
        _redis_client = Redis.from_url(
            get_settings().redis_url,
            encoding="utf-8",
            decode_responses=True,
        )
    return _redis_client


def _get_lock_tokens() -> dict[str, str]:
    tokens = _lock_tokens_ctx.get()
    return dict(tokens) if tokens else {}


async def acquire_distributed_lock(key: str, ttl: int = 30) -> bool:
    """
    Acquire a Redis distributed lock using SET key value NX PX <ttl>.
    Returns True if lock acquired, False otherwise.
    """
    lock_token = secrets.token_hex(16)
    ttl_ms = max(1, ttl) * 1000
    try:
        acquired = await _get_redis_client().set(key, lock_token, nx=True, px=ttl_ms)
    except Exception as exc:
        logger.error("redis_lock_acquire_failed key=%s error=%s", key, exc)
        return False

    if acquired:
        tokens = _get_lock_tokens()
        tokens[key] = lock_token
        _lock_tokens_ctx.set(tokens)
        return True
    return False


async def release_distributed_lock(key: str):
    """
    Release lock safely only if caller owns it.
    """
    tokens = _get_lock_tokens()
    lock_token = tokens.get(key)
    if not lock_token:
        return
    try:
        await _get_redis_client().eval(_LOCK_RELEASE_SCRIPT, 1, key, lock_token)
    except Exception as exc:
        logger.error("redis_lock_release_failed key=%s error=%s", key, exc)
    finally:
        tokens.pop(key, None)
        _lock_tokens_ctx.set(tokens)


# ── Input Sanitization ─────────────────────────────────────────────────────────
# Clean user input, remove control characters, enforce max length.


def sanitize_text(text: Optional[str], max_len: int = 4000) -> str:
    if not text:
        return ""
    # Remove ASCII control characters
    text = re.sub(r"[\x00-\x1f\x7f-\x9f]", "", text)
    return text.strip()[:max_len]


# ── Lead Capture Check ─────────────────────────────────────────────────────────
# Simplifies checking FSM state for metrics / logging


def is_lead_captured(fsm_state) -> bool:
    """
    Returns True if the lead FSM state indicates a completed/captured lead.
    """
    from app.db.models import LeadFSMState  # lazy import to avoid circular dependency
    return fsm_state == LeadFSMState.captured


# ── Metrics Recorder ──────────────────────────────────────────────────────────
# Logs metrics; can be extended to push to Prometheus, StatsD, etc.


def record_metrics(
    client_id: str,
    session_id: str,
    latency_ms: int,
    message_length: int,
    intent: str,
    lead_captured: bool,
):
    logger.info(
        "Metrics | client=%s session=%s latency_ms=%d message_len=%d intent=%s lead_captured=%s",
        client_id,
        session_id,
        latency_ms,
        message_length,
        intent,
        lead_captured,
    )
    # Optional: integrate with your monitoring stack here
