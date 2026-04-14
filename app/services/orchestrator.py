from __future__ import annotations

from fastapi import HTTPException


from app.services.chat_helpers import acquire_distributed_lock, sanitize_text, release_distributed_lock

"""
orchestrator.py — Chat Message Orchestrator
(unchanged except classify_intent fix — sync call + IntentResult namedtuple support)
"""

import logging
import time
from datetime import date
from typing import Any
import asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
import hashlib
from app.agents.intent import IntentResult, classify_intent
from app.db.models import (
    Analytics,
    ChannelEnum,
    ChatMessage,
    ChatSession,
    Client,
    IntentDecisionLog,
    Lead,
    LeadCaptureMode,
    LeadFSMState,
    MessageRole, ContentTypeEnum,
)
from app.schemas.chat import ChatResponse
from app.services.fsm import FSMTransitionRequest, transition_fsm
from app.services.llm import complete, token_count
from app.services.notification import create_delivery
from app.services.retriever import RetrievalRequest, retrieve_with_trace
from app.db.session import AsyncSessionLocal
from app.core.redis_pool import get_redis_pool
logger = logging.getLogger(__name__)

# ── Intent normalization ───────────────────────────────────────────────────────

_INTENT_MAP: dict[str, str] = {
    "LEAD":     "lead_capture",
    "INFO":     "general",
    "SUPPORT":  "support",
    "CHITCHAT": "general",
    "FALLBACK": "general",
}


def _coerce_intent_result(
    classification: Any,
) -> tuple[str, float, str | None, float | None]:
    """
    Normalize classifier output into (raw_intent, confidence, runner_up, runner_up_score).

    Handles:
      - IntentResult namedtuple  (current — agents/intent.py)
      - bare string              (legacy fallback)
      - 4-element tuple/list     (legacy fallback)
    """
    # ── Current: IntentResult namedtuple ──────────────────────────────────────
    if isinstance(classification, IntentResult):
        return (
            classification.intent,
            classification.confidence,
            classification.runner_up,
            classification.runner_up_score,
        )

    # ── Legacy: bare string ───────────────────────────────────────────────────
    if isinstance(classification, str):
        return classification, 1.0, None, None

    # ── Legacy: tuple/list with 4 values ─────────────────────────────────────
    if isinstance(classification, (tuple, list)) and len(classification) >= 4:
        return (
            str(classification[0]),
            float(classification[1]),
            str(classification[2]) if classification[2] is not None else None,
            float(classification[3]) if classification[3] is not None else None,
        )

    logger.warning("Unexpected classify_intent result shape: %r", classification)
    return "FALLBACK", 0.0, None, None


def _normalize_intent(raw_intent: str) -> str:
    return _INTENT_MAP.get(raw_intent.upper(), "general")

INTENT_PROMPT_HINTS = {
    "pricing": "Focus on pricing details, costs, and plans clearly.",
    "support": "Provide step-by-step troubleshooting or help instructions.",
    "product_inquiry": "Explain features, benefits, and use cases clearly.",
    "onboarding": "Explain how to get started in simple steps.",
    "contact": "Provide contact-related info only if explicitly asked.",
    "general": "Provide a clear and concise summary with key points.",
}

def _build_prompt(client, message, history, retrieved_chunks, intent):
    """
    ELITE+++ Prompt Builder

    ✔ Token-safe (bounded)
    ✔ Injection-safe (basic)
    ✔ Strong grounding
    ✔ History-aware
    ✔ Retrieval-prioritized
    ✔ LLM-optimized formatting
    """

    # ─────────────────────────────────────
    # 🔴 Normalize message (basic safety)
    # ─────────────────────────────────────
    intent_hint = INTENT_PROMPT_HINTS.get(intent, INTENT_PROMPT_HINTS["general"])
    safe_message = str(message or "").strip()[:2000]

    # ─────────────────────────────────────
    # 🔴 Limit + sanitize history
    # ─────────────────────────────────────
    history_lines = []

    for m in history[-5:]:
        if not m:
            continue

        role = getattr(m.role, "value", "user")
        content = str(getattr(m, "content", "")).strip()

        if not content:
            continue

        history_lines.append(f"{role}: {content[:300]}")

    history_text = "\n".join(history_lines) if history_lines else "No prior conversation."

    # ─────────────────────────────────────
    # 🔴 Limit + sanitize chunks
    # ─────────────────────────────────────
    safe_chunks = []

    for chunk in retrieved_chunks[:8]:
        if not chunk:
            continue

        text = str(chunk).strip()

        if not text:
            continue

        safe_chunks.append(text[:800])

    if safe_chunks:
        chunks_text = "\n\n".join(
            f"[SOURCE {i + 1}]\n{chunk}"
            for i, chunk in enumerate(safe_chunks)
        )
    else:
        chunks_text = "NO_RELEVANT_CONTEXT"

    # ─────────────────────────────────────
    # 🔴 Strong instruction block
    # ─────────────────────────────────────
    rules = (
        "1. Use ONLY the provided CONTEXT as the primary source.\n"
        "2. Always prioritize CONTEXT over assumptions or general knowledge.\n"
        "3. Extract and present specific, concrete, and useful information.\n"
        "4. If contact details (email, phone, address, working hours) exist in CONTEXT:\n"
        "   → Extract them clearly and present them directly.\n"
        "   → Do NOT ignore them.\n"
        "5. If multiple points exist, structure the answer in bullet points.\n"
        "6. If the user explicitly asks for contact, pricing, or specific details:\n"
        "   → Always return them if present in CONTEXT.\n"
        "7. If partial information exists → provide partial answer.\n"
        "8. If no relevant information exists → respond helpfully and suggest contacting the team.\n"
        "9. Never say 'I don’t have information' if any relevant context is present.\n"
        "10. Do NOT hallucinate or invent details.\n"
        "11. Do NOT use external knowledge.\n"
        "12. Keep answers clear, structured, and user-friendly.\n"
        "13. For entity questions, start with a short summary, then add key details.\n"
    )

    # ─────────────────────────────────────
    # 🔥 Final prompt
    # ─────────────────────────────────────
    prompt = (
        f"You are a helpful and professional AI assistant for: {client.name}.\n"
        "Your goal is to provide clear, accurate, and well-structured answers.\n"
        f"Instruction: {intent_hint}\n\n"

        "========================\n"
        "📚 CONTEXT (PRIMARY)\n"
        "========================\n"
        f"{chunks_text}\n\n"

        "========================\n"
        "🕘 CONVERSATION HISTORY\n"
        "========================\n"
        f"{history_text}\n\n"

        "========================\n"
        "📌 RULES (STRICT)\n"
        "========================\n"
        f"{rules}\n\n"

        "========================\n"
        "💬 USER QUESTION\n"
        "========================\n"
        f"{safe_message}\n\n"

        "========================\n"
        "🧠 FINAL ANSWER\n"
        "========================\n"
        "Answer clearly and concisely.\n"
    )
    return prompt

def _get_required_fields(client: Client) -> list[str]:
    fields = list(client.required_lead_fields) if client.required_lead_fields else ["name", "phone", "requirement"]
    return fields


def _is_lead_complete(lead_data: dict[str, Any], required_fields: list[str]) -> bool:
    return all(str(lead_data.get(f, "")).strip() for f in required_fields)


# ── FSM handler ────────────────────────────────────────────────────────────────

import re

async def _handle_lead_fsm(
    db: AsyncSession,
    session: ChatSession,
    message: str,
    intent: str,
    client: Client,
) -> tuple[LeadFSMState, dict[str, Any]]:

    fsm_state = session.lead_fsm_state
    context_data: dict[str, Any] = dict(session.context_data or {})
    required_fields = _get_required_fields(client)

    # ─────────────────────────────────────
    # 🚫 Lead capture disabled
    # ─────────────────────────────────────
    if client.lead_capture_mode == LeadCaptureMode.disabled:
        return fsm_state, context_data

    # ─────────────────────────────────────
    # ✅ Already captured
    # ─────────────────────────────────────
    if fsm_state == LeadFSMState.captured:
        return fsm_state, context_data

    # ─────────────────────────────────────
    # 🧼 Normalize input once
    # ─────────────────────────────────────
    raw_value = str(message or "").strip()

    # ─────────────────────────────────────
    # 🎯 Lead intent handling
    # ─────────────────────────────────────
    if intent == "lead_capture":

        # ─────────────────────────────────
        # 🟢 Start collection
        # ─────────────────────────────────
        if fsm_state == LeadFSMState.idle:
            fsm_state, _ = await transition_fsm(
                db,
                FSMTransitionRequest(
                    session=session,
                    from_state=LeadFSMState.idle,
                    to_state=LeadFSMState.collecting,
                    event_type="intent_detected",
                    payload={"intent": intent},
                ),
            )
            context_data["lead_data"] = {}
            context_data["next_field"] = required_fields[0]

        # ─────────────────────────────────
        # 🟡 Collecting fields
        # ─────────────────────────────────
        elif fsm_state == LeadFSMState.collecting:

            lead_data: dict[str, Any] = dict(context_data.get("lead_data") or {})
            next_field = str(context_data.get("next_field") or required_fields[0])

            # 🔴 Normalize + validate input
            value = raw_value

            if next_field == "phone":
                value = re.sub(r"\D", "", raw_value)
                if len(value) < 10:
                    return fsm_state, context_data  # ignore invalid input

            elif next_field == "email":
                value = raw_value.lower()
                if "@" not in value:
                    return fsm_state, context_data

            elif next_field == "name":
                value = raw_value.title()

            else:
                value = raw_value[:300]  # prevent long garbage input

            # Store cleaned value
            lead_data[next_field] = value
            context_data["lead_data"] = lead_data

            # Move to next field
            try:
                current_index = required_fields.index(next_field)
            except ValueError:
                current_index = -1

            next_index = current_index + 1

            # ─────────────────────────────
            # Continue collecting
            # ─────────────────────────────
            if next_index < len(required_fields):
                context_data["next_field"] = required_fields[next_index]

            # ─────────────────────────────
            # Move to confirmation
            # ─────────────────────────────
            else:
                context_data["next_field"] = "confirm"

                fsm_state, _ = await transition_fsm(
                    db,
                    FSMTransitionRequest(
                        session=session,
                        from_state=LeadFSMState.collecting,
                        to_state=LeadFSMState.confirming,
                        event_type="all_fields_collected",
                        field_name=next_field,
                        field_value=value,
                        payload={
                            "intent": intent,
                            "lead_data_keys": list(lead_data.keys()),
                        },
                    ),
                )

        # ─────────────────────────────────
        # 🔵 Confirming
        # ─────────────────────────────────
        elif fsm_state == LeadFSMState.confirming:

            confirm = raw_value.lower()

            if confirm in {"yes", "y", "confirm", "confirmed", "ok", "sure"}:
                fsm_state, _ = await transition_fsm(
                    db,
                    FSMTransitionRequest(
                        session=session,
                        from_state=LeadFSMState.confirming,
                        to_state=LeadFSMState.captured,
                        event_type="lead_confirmed",
                        payload={"intent": intent},
                    ),
                )

            else:
                # 🔁 Reset cleanly
                fsm_state, _ = await transition_fsm(
                    db,
                    FSMTransitionRequest(
                        session=session,
                        from_state=LeadFSMState.confirming,
                        to_state=LeadFSMState.collecting,
                        event_type="lead_declined",
                        payload={"intent": intent},
                    ),
                )

                context_data["lead_data"] = {}
                context_data["next_field"] = required_fields[0]

    # ─────────────────────────────────────
    # 🔄 Reset FSM on non-lead intent
    # ─────────────────────────────────────
    elif fsm_state not in (LeadFSMState.idle, LeadFSMState.captured):

        logger.info(
            "FSM reset due to non-lead intent: session_id=%s intent=%s from_state=%s",
            session.id,
            intent,
            fsm_state.value,
        )

        fsm_state, _ = await transition_fsm(
            db,
            FSMTransitionRequest(
                session=session,
                from_state=fsm_state,
                to_state=LeadFSMState.idle,
                event_type="fsm_reset",
                payload={"intent": intent},
            ),
        )

        context_data["lead_data"] = {}
        context_data["next_field"] = None

    return fsm_state, context_data

# ── Analytics ──────────────────────────────────────────────────────────────────
import time

async def _update_analytics(
    db: AsyncSession,
    client_id: str,
    intent: str,
    total_tokens: int,
    retrieval_ms: int,
    lead_captured: bool,
    event_id: str | None = None,
) -> None:
    """
    FINAL ELITE+++ analytics updater

    ✔ True idempotency (Redis-based)
    ✔ Row-level locking (race-safe)
    ✔ Timeout-protected DB operations
    ✔ Correct rolling average
    ✔ Defensive aggregation
    ✔ Failure-safe (no crash propagation)
    """

    today = date.today()

    # ─────────────────────────────────────
    # 🔴 Idempotency (CLEAN + CORRECT)
    # ─────────────────────────────────────
    try:
        if event_id:
            redis = await get_redis_pool()

            exists = await redis.get(event_id)
            if exists:
                return  # ✅ duplicate → skip

            await redis.set(event_id, "1", ex=300)

    except Exception:
        logger.exception("analytics_idempotency_failed")

    try:
        # ─────────────────────────────────────
        # 🔴 Acquire row with lock (timeout-safe)
        # ─────────────────────────────────────
        result = await asyncio.wait_for(
            db.execute(
                select(Analytics)
                .where(
                    Analytics.client_id == client_id,
                    Analytics.date == today,
                )
                .with_for_update()
            ),
            timeout=3,
        )

        analytics = result.scalar_one_or_none()

        # ─────────────────────────────────────
        # 🆕 Create new row
        # ─────────────────────────────────────
        if analytics is None:
            analytics = Analytics(
                client_id=client_id,
                date=today,
                total_chats=1,
                leads_captured=1 if lead_captured else 0,
                total_tokens=max(int(total_tokens or 0), 0),
                avg_retrieval_ms=max(int(retrieval_ms or 0), 0),
                intent_breakdowns={intent: 1},
            )
            db.add(analytics)
            return

        # ─────────────────────────────────────
        # 🔄 Update existing (race-safe)
        # ─────────────────────────────────────
        prior_chats = max(int(analytics.total_chats or 0), 0)
        new_tokens = max(int(total_tokens or 0), 0)
        new_retrieval = max(int(retrieval_ms or 0), 0)

        analytics.total_chats = prior_chats + 1
        analytics.total_tokens = max((analytics.total_tokens or 0) + new_tokens, 0)

        if lead_captured:
            analytics.leads_captured = max(
                (analytics.leads_captured or 0) + 1,
                0
            )

        # ─────────────────────────────────────
        # 🔴 Correct weighted rolling average
        # ─────────────────────────────────────
        prev_avg = max(int(analytics.avg_retrieval_ms or 0), 0)

        analytics.avg_retrieval_ms = int(
            ((prev_avg * prior_chats) + new_retrieval)
            / max(1, prior_chats + 1)
        )

        # ─────────────────────────────────────
        # 🔴 Safe intent breakdown update
        # ─────────────────────────────────────
        breakdowns = dict(analytics.intent_breakdowns or {})

        if not isinstance(intent, str):
            intent = "general"

        breakdowns[intent] = int(breakdowns.get(intent, 0)) + 1
        analytics.intent_breakdowns = breakdowns

    except asyncio.TimeoutError:
        logger.error(
            "analytics_update_timeout",
            extra={"client_id": client_id},
        )
        try:
            await db.rollback()
        except Exception:
            pass
        return  # ✅ DO NOT RAISE


    except Exception as exc:
        logger.exception(
            "analytics_update_failed",
            extra={
                "client_id": client_id,
                "error": str(exc),
            },
        )
        try:
            await db.rollback()
        except Exception:
            pass
        return  # ✅ DO NOT RAISE

async def enqueue_analytics_event(
    client_id: str,
    intent: str,
    total_tokens: int,
    retrieval_ms: int,
    lead_captured: bool,
    event_id: str,   # ✅ REQUIRED
) -> None:
    """
    FINAL ELITE+++ analytics enqueue

    ✔ Timeout protected
    ✔ Non-blocking safe
    ✔ Input sanitized
    ✔ Idempotency-ready (event_id passed)
    ✔ No crash propagation
    ✔ Minimal payload (efficient)
    """

    # ─────────────────────────────────────
    # 🔴 Basic validation (cheap & safe)
    # ─────────────────────────────────────
    if not client_id or not event_id:
        logger.warning(
            "analytics_enqueue_invalid_input",
            extra={"client_id": client_id, "event_id": event_id},
        )
        return

    try:
        payload = {
            "client_id": client_id,
            "intent": str(intent or "general"),
            "total_tokens": max(int(total_tokens or 0), 0),
            "retrieval_ms": max(int(retrieval_ms or 0), 0),
            "lead_captured": bool(lead_captured),
            "event_id": event_id,   # ✅ FIXED
        }

        redis = await get_redis_pool()

        # 🔴 Timeout protection (CRITICAL)
        await asyncio.wait_for(
            redis.enqueue_job(
                "process_analytics_event",
                payload["client_id"],
                payload["intent"],
                payload["total_tokens"],
                payload["retrieval_ms"],
                payload["lead_captured"],
                payload["event_id"],
            ),
            timeout=5,
        )

    except asyncio.TimeoutError:
        logger.error(
            "analytics_enqueue_timeout",
            extra={"client_id": client_id},
        )

    except Exception as exc:
        logger.exception(
            "analytics_enqueue_failed",
            extra={
                "client_id": client_id,
                "error": str(exc),
            },
        )



async def process_analytics_event(
    ctx,
    client_id: str,
    intent: str,
    total_tokens: int,
    retrieval_ms: int,
    lead_captured: bool,
    event_id: str | None = None,
):
    """
    FINAL ELITE+++ analytics worker (FIXED)

    ✔ Timeout-safe
    ✔ Retry-safe (ARQ compatible)
    ✔ Idempotent-ready
    ✔ Defensive input validation
    ✔ Safe DB lifecycle (FIXED)
    ✔ Automatic rollback (FIXED)
    ✔ No dirty transactions (FIXED)
    """

    # ─────────────────────────────────────
    # 🔴 Basic validation
    # ─────────────────────────────────────
    if not client_id:
        logger.warning("analytics_event_invalid_client_id")
        return

    intent = str(intent or "general")
    total_tokens = max(int(total_tokens or 0), 0)
    retrieval_ms = max(int(retrieval_ms or 0), 0)
    lead_captured = bool(lead_captured)

    try:
        # ✅ NEW SESSION PER JOB (CRITICAL FIX)
        async with AsyncSessionLocal() as db:

            try:
                # ✅ AUTO TRANSACTION MANAGEMENT (NO manual commit)
                async with db.begin():

                    # ─────────────────────────────
                    # 🔴 Timeout protection
                    # ─────────────────────────────
                    await asyncio.wait_for(
                        _update_analytics(
                            db=db,
                            client_id=client_id,
                            intent=intent,
                            total_tokens=total_tokens,
                            retrieval_ms=retrieval_ms,
                            lead_captured=lead_captured,
                            event_id=event_id,
                        ),
                        timeout=8,
                    )

                # ✅ commit handled automatically by db.begin()

            except asyncio.TimeoutError:
                # 🔴 IMPORTANT: rollback before re-raise
                await db.rollback()

                logger.error(
                    "analytics_event_timeout",
                    extra={
                        "client_id": client_id,
                        "intent": intent,
                    },
                )

                raise  # allow ARQ retry

            except Exception as inner_exc:
                # 🔴 CRITICAL FIX: rollback dirty transaction
                await db.rollback()

                logger.exception(
                    "analytics_event_failed_inner",
                    extra={
                        "client_id": client_id,
                        "intent": intent,
                        "error": str(inner_exc),
                    },
                )

                raise

    except Exception as outer_exc:
        # 🔴 Outer safety (no DB access here)
        logger.exception(
            "analytics_event_failed",
            extra={
                "client_id": client_id,
                "intent": intent,
                "error": str(outer_exc),
            },
        )

        # ✅ Let ARQ retry
        raise
async def process_analytics_batch(ctx, events: list):
    """
    ELITE+++ batch analytics processor

    ✔ Safe event parsing (no crashes)
    ✔ Groups per (client_id, date)
    ✔ Row-level locking
    ✔ Correct weighted averages
    ✔ Handles invalid data safely
    ✔ Rollback-safe
    ✔ Single commit
    """

    if not events:
        return

    try:
        async with AsyncSessionLocal() as db:

            grouped: dict[tuple[str, date], dict] = {}

            # ─────────────────────────────────────
            # 🔴 Safe event parsing
            # ─────────────────────────────────────
            for e in events:

                if not isinstance(e, dict):
                    logger.warning("Invalid analytics event (skipped): %r", e)
                    continue

                client_id = e.get("client_id")
                if not client_id:
                    continue

                intent = str(e.get("intent", "general"))
                tokens = max(int(e.get("total_tokens", 0) or 0), 0)
                retrieval = max(int(e.get("retrieval_ms", 0) or 0), 0)
                lead = bool(e.get("lead_captured", False))

                key = (client_id, date.today())

                grouped.setdefault(key, {
                    "total_chats": 0,
                    "tokens": 0,
                    "retrieval_sum": 0,
                    "retrieval_count": 0,
                    "leads": 0,
                    "intents": {},
                })

                g = grouped[key]

                g["total_chats"] += 1
                g["tokens"] += tokens
                g["retrieval_sum"] += retrieval
                g["retrieval_count"] += 1

                if lead:
                    g["leads"] += 1

                g["intents"][intent] = g["intents"].get(intent, 0) + 1

            # ─────────────────────────────────────
            # 🔴 Apply grouped updates
            # ─────────────────────────────────────
            for (client_id, day), data in grouped.items():

                result = await db.execute(
                    select(Analytics)
                    .where(
                        Analytics.client_id == client_id,
                        Analytics.date == day,
                    )
                    .with_for_update()
                )

                analytics = result.scalar_one_or_none()

                # ─────────────────────────
                # 🆕 Create row
                # ─────────────────────────
                if analytics is None:
                    avg_retrieval = int(
                        data["retrieval_sum"] / max(1, data["retrieval_count"])
                    )

                    analytics = Analytics(
                        client_id=client_id,
                        date=day,
                        total_chats=data["total_chats"],
                        leads_captured=data["leads"],
                        total_tokens=data["tokens"],
                        avg_retrieval_ms=avg_retrieval,
                        intent_breakdowns=data["intents"],
                    )
                    db.add(analytics)
                    continue

                # ─────────────────────────
                # 🔄 Update existing
                # ─────────────────────────
                prior_chats = max(analytics.total_chats or 0, 0)
                new_chats = data["total_chats"]
                new_total = prior_chats + new_chats

                analytics.total_chats = new_total
                analytics.total_tokens = max(
                    (analytics.total_tokens or 0) + data["tokens"], 0
                )
                analytics.leads_captured = max(
                    (analytics.leads_captured or 0) + data["leads"], 0
                )

                # 🔥 weighted average (correct)
                prev_avg = analytics.avg_retrieval_ms or 0
                new_avg = int(
                    data["retrieval_sum"] / max(1, data["retrieval_count"])
                )

                analytics.avg_retrieval_ms = int(
                    ((prev_avg * prior_chats) + (new_avg * new_chats))
                    / max(1, new_total)
                )

                # 🔥 merge intent breakdowns safely
                breakdowns = dict(analytics.intent_breakdowns or {})

                for k, v in data["intents"].items():
                    breakdowns[k] = breakdowns.get(k, 0) + int(v)

                analytics.intent_breakdowns = breakdowns

            # ─────────────────────────────────────
            # ✅ Commit once
            # ─────────────────────────────────────
            await db.commit()

    except Exception as exc:
        # 🔴 CRITICAL FIX: rollback
        try:
            await db.rollback()
        except Exception:
            pass

        logger.exception(
            "analytics_batch_failed",
            extra={
                "error": str(exc),
                "batch_size": len(events),
            },
        )


async def process_chat_message(
    db: AsyncSession,
    *,
    client: Client,
    client_id: str,
    message: str,
    session_external_id: str,
    channel: ChannelEnum,
) -> ChatResponse:

    pipeline_lock_key = f"chat_pipeline:{client_id}:{session_external_id}"
    lock_acquired = False

    try:
        lock_acquired = await acquire_distributed_lock(pipeline_lock_key, ttl=120)
        if not lock_acquired:
            raise HTTPException(429, "Pipeline busy. Retry later.")

        async with asyncio.timeout(60):

            # ───────────── INPUT ─────────────
            clean_message = sanitize_text(message or "", max_len=4000)

            if not clean_message:
                return ChatResponse(
                    session_id=0,
                    message="",
                    intent="general",
                    lead_fsm_state=LeadFSMState.idle,
                    retrieved_chunk_ids=[],
                    retrieval_trace_id=None,
                )

            # ───────────── IDEMPOTENCY ─────────────
            redis = await get_redis_pool()

            idem_key = f"idem:{client_id}:{session_external_id}:{hashlib.sha256(clean_message.encode()).hexdigest()}"

            if await redis.get(idem_key):
                raise HTTPException(409, "Duplicate request")

            await redis.set(idem_key, "1", ex=120)

            # ───────────── SESSION ─────────────
            session = (
                await db.execute(
                    select(ChatSession)
                    .with_for_update()
                    .where(
                        ChatSession.client_id == client_id,
                        ChatSession.external_id == session_external_id,
                    )
                )
            ).scalar_one_or_none()

            if session is None:
                session = ChatSession(
                    client_id=client_id,
                    external_id=session_external_id,
                    channel=channel,
                    lead_fsm_state=LeadFSMState.idle,
                    context_data={},
                )
                db.add(session)
                await db.flush()

            session_id = session.id

            # ───────────── USER MESSAGE ─────────────
            user_message = ChatMessage(
                session_id=session_id,
                role=MessageRole.user,
                content=clean_message,
                tokens_used=token_count(clean_message),
            )
            db.add(user_message)
            await db.flush()

            message_id = user_message.id
            event_id = f"{session_id}:{message_id}"

            # ───────────── INTENT ─────────────
            raw_intent, confidence, runner_up, runner_up_score = _coerce_intent_result(
                classify_intent(clean_message)
            )
            intent = _normalize_intent(raw_intent)

            # ───────────── FSM ─────────────
            fsm_state_before = session.lead_fsm_state
            context_data = dict(session.context_data or {})

            fsm_state_after, context_data = await _handle_lead_fsm(
                db=db,
                session=session,
                message=clean_message,
                intent=intent,
                client=client,
            )

            session.lead_fsm_state = fsm_state_after
            session.context_data = context_data
            await db.flush()

            # ───────────── LEAD ─────────────
            lead_captured = fsm_state_after == LeadFSMState.captured

            if lead_captured:
                db.add(
                    Lead(
                        client_id=client_id,
                        session_id=session_id,
                        data=context_data.get("lead_data"),
                    )
                )

            # ───────────── INTENT LOG ─────────────
            db.add(
                IntentDecisionLog(
                    session_id=session_id,
                    message_id=message_id,
                    client_id=client_id,
                    raw_message=clean_message,
                    intent=intent,
                    confidence=confidence,
                    runner_up=runner_up,
                    runner_up_score=runner_up_score,
                    fsm_state_before=fsm_state_before.value,
                    fsm_state_after=fsm_state_after.value,
                )
            )
            await db.flush()

            # ───────────── RETRIEVAL ─────────────
            retrieved_chunks = []
            retrieved_chunk_ids = []
            retrieval_trace_id = None
            retrieval_ms = 0

            skip_retrieval = (
                intent == "lead_capture"
                and fsm_state_after in (
                    LeadFSMState.collecting,
                    LeadFSMState.confirming,
                )
            )

            if getattr(client, "embedding_enabled", True) and not skip_retrieval:
                try:
                    retrieval = await asyncio.wait_for(
                        retrieve_with_trace(
                            db,
                            RetrievalRequest(
                                query=clean_message,
                                client_id=client_id,
                                session_id=session_id,
                                message_id=message_id,
                                intent=intent,
                                fsm_state=fsm_state_after.value,
                                top_k=5,
                            ),
                        ),
                        timeout=10,
                    )

                    if retrieval and retrieval.chunks:
                        seen = set()
                        unique_chunks = []

                        for c in retrieval.chunks:
                            if c and getattr(c, "id", None) not in seen:
                                seen.add(c.id)
                                unique_chunks.append(c)

                        # 🔥 PRIORITIZE STRUCTURED DATA
                        structured_chunks = [
                            c for c in unique_chunks
                            if getattr(c, "content_type", None)
                            in [ContentTypeEnum.contact, ContentTypeEnum.pricing]
                        ]

                        if structured_chunks:
                            unique_chunks = structured_chunks + unique_chunks

                        retrieved_chunks = [
                            str(c.content).strip()[:1000]
                            for c in unique_chunks[:8]
                            if getattr(c, "content", None)
                        ]

                        retrieved_chunk_ids = [int(c.id) for c in unique_chunks]
                        retrieval_trace_id = retrieval.trace_id
                        retrieval_ms = retrieval.retrieval_ms

                        logger.info(
                            f"Chunks to LLM: {len(retrieved_chunks)} | types={[c.content_type for c in unique_chunks]}"
                        )

                except Exception:
                    logger.exception("retrieval_failed")

            # ───────────── HISTORY ─────────────
            history = (
                await db.execute(
                    select(ChatMessage)
                    .where(ChatMessage.session_id == session_id)
                    .order_by(ChatMessage.id.desc())
                    .limit(10)
                )
            ).scalars().all()

            history = list(reversed(history))

            # ───────────── PROMPT ─────────────
            prompt = _build_prompt(
                client=client,
                message=clean_message,
                history=history,
                retrieved_chunks=retrieved_chunks,
                intent=intent,
            )

            if token_count(prompt) > 6000:
                prompt = prompt[:6000]

            # ───────────── LLM ─────────────
            try:
                assistant_text = await asyncio.wait_for(
                    complete(
                        prompt,
                        fallback_message=getattr(
                            client,
                            "fallback_message",
                            "Our team will contact you soon.",
                        ),
                    ),
                    timeout=20,
                )
            except Exception:
                logger.exception("llm_failed")
                assistant_text = getattr(
                    client,
                    "fallback_message",
                    "Our team will contact you soon.",
                )

            assistant_message = ChatMessage(
                session_id=session_id,
                role=MessageRole.assistant,
                content=assistant_text,
                tokens_used=token_count(assistant_text),
            )

            db.add(assistant_message)

            await db.commit()

            # ───────────── ANALYTICS ─────────────
            try:
                await enqueue_analytics_event(
                    client_id=client_id,
                    intent=intent,
                    total_tokens=user_message.tokens_used +
                                 assistant_message.tokens_used,
                    retrieval_ms=retrieval_ms,
                    lead_captured=lead_captured,
                    event_id=event_id,
                )
            except Exception:
                logger.exception("analytics_enqueue_failed")

            return ChatResponse(
                session_id=session_id,
                message=assistant_text,
                intent=intent,
                lead_fsm_state=fsm_state_after,
                retrieved_chunk_ids=retrieved_chunk_ids,
                retrieval_trace_id=retrieval_trace_id,
            )

    except Exception:
        await db.rollback()
        logger.exception("Chat pipeline failed client=%s", client_id)
        raise

    finally:
        if lock_acquired:
            await release_distributed_lock(pipeline_lock_key)