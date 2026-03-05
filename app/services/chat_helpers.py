# app/services/chat_helpers.py
from __future__ import annotations
import asyncio
import re
import logging
from typing import Optional

logger = logging.getLogger(__name__)

# ── Distributed Locks ──────────────────────────────────────────────────────────
# Prevent concurrent processing for the same session.

_distributed_locks: dict[str, asyncio.Lock] = {}


async def acquire_distributed_lock(key: str, ttl: int = 30) -> bool:
    """
    Acquire a lock for a specific key. Returns True if lock acquired, False otherwise.
    TTL is not enforced in this simple in-memory version; for distributed Redis locks, implement TTL there.
    """
    if key not in _distributed_locks:
        _distributed_locks[key] = asyncio.Lock()
    lock = _distributed_locks[key]
    result = await lock.acquire()
    return result


async def release_distributed_lock(key: str):
    """
    Release a previously acquired lock. Safe to call even if lock is not acquired.
    """
    lock = _distributed_locks.get(key)
    if lock and lock.locked():
        lock.release()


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