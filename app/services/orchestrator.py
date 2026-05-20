from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
import logging
import re
from typing import Any, Iterable, Mapping, Sequence

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.models import (
    ChannelEnum,
    ChatMessage,
    ChatSession,
    Client,
    Lead,
    LeadFSMState,
    MessageRole,
)
from app.schemas.chat import ChatResponse
from app.services.analytics.processor import process_analytics_event
from app.services.control_router import route_control_message
from app.services.conversation_intelligence import (
    CTAEligibilityPolicy,
    ContextualCTAEngine,
    ConversationStageEngine,
    EmotionalIntelligenceEngine,
    TopicMemoryEngine,
    TrustEngine,
)
from app.services.fsm import FSMTransitionRequest, transition_fsm
from app.services.intent.history import update_intent_history
from app.services.lead_fsm.policies import NO_CONFIRMATIONS, YES_CONFIRMATIONS
from app.services.lead_fsm.responses import build_fsm_assistant_response
from app.services.lead_fsm.runtime import _handle_lead_fsm
from app.services.llm import complete, token_count
from app.services.orchestration.constants import SAFE_FALLBACK_MESSAGE
from app.services.orchestration.helpers.fsm_resume import is_fsm_resume_candidate
from app.services.orchestration.helpers.guards import (
    is_fsm_interrupting_question,
    is_greeting_only,
    is_soft_cta_consent_message,
)
from app.services.orchestration.helpers.normalization import (
    normalize_intent,
    normalize_phone,
    normalize_user_message,
)
from app.services.orchestration.helpers.response import empty_result_response
from app.services.orchestration.helpers.retrieval import (
    build_retrieval_query,
    is_weak_retrieval,
)
from app.services.orchestration.intent_pipeline import IntentPipeline
from app.services.orchestration.response_pipeline import ResponsePipeline
from app.services.orchestration.session_pipeline import SessionPipeline
from app.services.policies.intent_policy import apply_intent_correction
from app.services.policies.lead_policy import compute_lead_score
from app.services.prompting.builders import _build_prompt
from app.services.requirements.extraction import extract_structured_requirement
from app.services.response_validation import validate_response
from app.services.retriever import RetrievalRequest, retrieve_with_trace

logger = logging.getLogger(__name__)

__all__ = ["process_chat_message", "process_analytics_event"]

session_pipeline = SessionPipeline()
intent_pipeline = IntentPipeline()
response_pipeline = ResponsePipeline()
topic_memory_engine = TopicMemoryEngine()
emotional_engine = EmotionalIntelligenceEngine()
stage_engine = ConversationStageEngine()
trust_engine = TrustEngine()
cta_policy = CTAEligibilityPolicy()
contextual_cta_engine = ContextualCTAEngine()

_TRANSIENT_CONTEXT_KEYS = {"frustration_detected"}
_PROMPT_CONTEXT_KEYS = {
    "authoritative_language",
    "buying_readiness",
    "conversation_stage",
    "emotion_primary",
    "engagement_score",
    "interaction_depth",
    "language_lock",
    "last_intent",
    "lead_requirement",
    "lead_score",
    "lead_type",
    "objection_level",
    "requirement_profile",
    "script_type",
    "soft_cta_active",
    "soft_cta_prompt_text",
    "trust_score",
    "user_language",
}
_MAX_CONTEXT_STRING_CHARS = 600
_MAX_PROMPT_HISTORY_TOKENS = 900
_MAX_PROMPT_RETRIEVAL_CHARS = 2400
_MAX_RETRIEVAL_CHUNK_CHARS = 700


@dataclass(slots=True)
class OrchestrationState:
    session: ChatSession
    context_data: dict[str, Any]

    @classmethod
    def from_session(
        cls,
        session: ChatSession,
        context_data: Mapping[str, Any] | None = None,
    ) -> "OrchestrationState":
        data = dict(context_data if context_data is not None else session.context_data or {})
        data.setdefault("lead_data", {})
        if not isinstance(data["lead_data"], dict):
            data["lead_data"] = {}
        return cls(session=session, context_data=data)

    def replace(self, context_data: Mapping[str, Any] | None) -> dict[str, Any]:
        self.context_data = dict(context_data or {})
        self.context_data.setdefault("lead_data", {})
        if not isinstance(self.context_data["lead_data"], dict):
            self.context_data["lead_data"] = {}
        self.persist()
        return self.context_data

    def persist(self) -> None:
        self.session.context_data = self.context_data

    async def flush(self, db: AsyncSession) -> None:
        self.persist()
        await db.flush()


@dataclass(slots=True)
class FSMStageResult:
    lead_just_captured: bool
    fsm_paused_for_retrieval: bool
    returned_fsm_priority_response: bool = False


@dataclass(slots=True)
class RetrievalStageResult:
    chunks: list[dict[str, Any]]
    chunk_ids: list[int]
    trace_id: int | None
    weak: bool


@dataclass(slots=True)
class LeadCaptureResult:
    lead_id: int | None
    is_repeat: bool | None
    lead_row: Lead | None


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _is_fsm_pause_expired(context_data: Mapping[str, Any], timeout_minutes: int) -> bool:
    paused_at = _parse_datetime(str(context_data.get("fsm_paused_at") or ""))
    if not paused_at:
        return True
    age_seconds = (datetime.now(timezone.utc) - paused_at).total_seconds()
    return age_seconds > max(1, int(timeout_minutes or 30)) * 60


def _clear_paused_fsm_context(context_data: dict[str, Any]) -> dict[str, Any]:
    context_data["fsm_paused"] = False
    context_data.pop("fsm_paused_state", None)
    context_data.pop("fsm_paused_next_field", None)
    context_data.pop("fsm_paused_at", None)
    context_data.pop("next_field", None)
    context_data.pop("validation_error", None)
    context_data.pop("retry_count", None)
    return context_data


def _append_once(text: str, addition: str) -> str:
    base = str(text or "").rstrip()
    suffix = str(addition or "").strip()
    if not suffix or suffix.lower() in base.lower():
        return base
    return f"{base}\n\n{suffix}" if base else suffix


def _redact_scalar(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float)):
        return value
    text = str(value)
    if re.fullmatch(r"\+?\d[\d\s().-]{6,}\d", text):
        digits = re.sub(r"\D+", "", text)
        return f"***{digits[-4:]}" if len(digits) >= 4 else "***"
    if "@" in text and re.search(r"[^@\s]+@[^@\s]+", text):
        return "[email]"
    if len(text) > 160:
        return f"{text[:157]}..."
    return text


def _log_extra(**values: Any) -> dict[str, Any]:
    return {key: _redact_scalar(value) for key, value in values.items()}


def _coerce_fsm_state(value: Any, default: LeadFSMState = LeadFSMState.collecting) -> LeadFSMState:
    if isinstance(value, LeadFSMState):
        return value
    try:
        return LeadFSMState(str(value))
    except ValueError:
        return default


def _truncate_text(text: Any, max_chars: int) -> str:
    normalized = " ".join(str(text or "").split()).strip()
    if len(normalized) <= max_chars:
        return normalized
    return normalized[: max(0, max_chars - 3)].rstrip() + "..."


def cleanup_transient_context(
    context_data: Mapping[str, Any],
    *,
    fsm_state: LeadFSMState | None,
) -> dict[str, Any]:
    cleaned = dict(context_data or {})
    is_active_fsm = fsm_state in {
        LeadFSMState.collecting,
        LeadFSMState.confirming,
        LeadFSMState.paused,
    }

    for key in _TRANSIENT_CONTEXT_KEYS:
        cleaned.pop(key, None)

    if not is_active_fsm:
        for key in (
            "validation_error",
            "retry_count",
            "fsm_paused_state",
            "fsm_paused_next_field",
            "fsm_paused_at",
        ):
            cleaned.pop(key, None)

    history = list(cleaned.get("retrieval_topic_history") or [])
    cleaned["retrieval_topic_history"] = history[-4:]

    topic_memory = dict(cleaned.get("topic_memory") or {})
    if topic_memory:
        topic_memory["recent_topics"] = list(topic_memory.get("recent_topics") or [])[-8:]
        topic_memory["recommendations"] = list(topic_memory.get("recommendations") or [])[-5:]
        graph = dict(topic_memory.get("graph") or {})
        topic_memory["graph"] = {
            key: list(value or [])[-6:]
            for key, value in list(graph.items())[-8:]
        }
        cleaned["topic_memory"] = topic_memory

    return cleaned


def _safe_context_for_prompt(context_data: Mapping[str, Any]) -> dict[str, Any]:
    safe: dict[str, Any] = {}
    for key in _PROMPT_CONTEXT_KEYS:
        if key not in context_data:
            continue
        value = context_data[key]
        if isinstance(value, str):
            safe[key] = _truncate_text(value, _MAX_CONTEXT_STRING_CHARS)
        elif isinstance(value, (int, float, bool)) or value is None:
            safe[key] = value
        elif isinstance(value, Mapping):
            safe[key] = {
                str(inner_key): _truncate_text(inner_value, 240)
                for inner_key, inner_value in list(value.items())[:12]
            }
        elif isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
            safe[key] = [_truncate_text(item, 180) for item in list(value)[:12]]
    if context_data.get("awaiting_soft_cta_consent"):
        safe["awaiting_soft_cta_consent"] = True
    return safe


def _budget_retrieved_chunks(chunks: Iterable[Mapping[str, Any] | str]) -> list[dict[str, Any]]:
    budgeted: list[dict[str, Any]] = []
    total_chars = 0
    for chunk in chunks:
        if isinstance(chunk, Mapping):
            text = _truncate_text(chunk.get("text", ""), _MAX_RETRIEVAL_CHUNK_CHARS)
            chunk_type = chunk.get("type")
        else:
            text = _truncate_text(chunk, _MAX_RETRIEVAL_CHUNK_CHARS)
            chunk_type = None
        if not text:
            continue
        remaining = _MAX_PROMPT_RETRIEVAL_CHARS - total_chars
        if remaining <= 0:
            break
        if len(text) > remaining:
            text = _truncate_text(text, remaining)
        budgeted.append({"text": text, "type": chunk_type})
        total_chars += len(text)
        if len(budgeted) >= 6:
            break
    return budgeted


def _trim_history_by_tokens(history: list[str], max_tokens: int = _MAX_PROMPT_HISTORY_TOKENS) -> list[str]:
    selected: list[str] = []
    used = 0
    for item in reversed(history):
        compact = _truncate_text(item, 260)
        if not compact:
            continue
        item_tokens = max(1, token_count(compact))
        if selected and used + item_tokens > max_tokens:
            break
        selected.append(compact)
        used += item_tokens
    return list(reversed(selected))


def _should_skip_retrieval(
    *,
    is_noise_guard: bool,
    final_intent: str,
    current_fsm_state: LeadFSMState,
    previous_fsm_state: LeadFSMState,
    fsm_paused_for_retrieval: bool,
) -> bool:
    if is_noise_guard or final_intent == "lead_capture":
        return True
    if current_fsm_state in {LeadFSMState.collecting, LeadFSMState.confirming}:
        return True
    if (
        previous_fsm_state in {LeadFSMState.collecting, LeadFSMState.confirming}
        and not fsm_paused_for_retrieval
    ):
        return True
    return False


async def _persist_user_message(
    db: AsyncSession,
    *,
    session_id: str,
    clean_message: str,
) -> ChatMessage:
    user_message = ChatMessage(
        session_id=session_id,
        role=MessageRole.user,
        content=clean_message,
        tokens_used=token_count(clean_message),
    )
    db.add(user_message)
    await db.flush()
    return user_message


def _add_assistant_message(db: AsyncSession, *, session_id: str, assistant_text: str) -> None:
    db.add(
        ChatMessage(
            session_id=session_id,
            role=MessageRole.assistant,
            content=assistant_text,
            tokens_used=token_count(assistant_text),
        )
    )


async def _expire_paused_fsm_if_needed(
    db: AsyncSession,
    *,
    state: OrchestrationState,
    client_id: str,
    session_id: str,
) -> None:
    if not (
        state.session.lead_fsm_state == LeadFSMState.paused
        and state.context_data.get("fsm_paused")
        and _is_fsm_pause_expired(
            state.context_data,
            getattr(get_settings(), "FSM_PAUSE_TIMEOUT_MINUTES", 30),
        )
    ):
        return

    _clear_paused_fsm_context(state.context_data)
    state.context_data["lead_data"] = {}
    state.session.lead_fsm_state = LeadFSMState.idle
    await state.flush(db)
    logger.info(
        "fsm_pause_expired",
        extra=_log_extra(client_id=client_id, session_id=session_id),
    )


async def _pause_fsm_for_interruption(
    db: AsyncSession,
    *,
    state: OrchestrationState,
    final_intent: str,
    clean_message: str,
    client_id: str,
    session_id: str,
) -> bool:
    if state.session.lead_fsm_state not in {LeadFSMState.collecting, LeadFSMState.confirming}:
        return False
    if not is_fsm_interrupting_question(final_intent, clean_message):
        return False

    state.context_data["fsm_paused_state"] = state.session.lead_fsm_state.value
    state.context_data["fsm_paused_next_field"] = state.context_data.get("next_field")
    state.context_data["fsm_paused"] = True
    state.context_data["fsm_paused_at"] = _utcnow_iso()
    state.persist()

    state.session.lead_fsm_state, _ = await transition_fsm(
        db,
        FSMTransitionRequest(
            session=state.session,
            from_state=state.session.lead_fsm_state,
            to_state=LeadFSMState.paused,
            event_type="lead_flow_paused_user_interruption",
            payload={"intent": final_intent},
        ),
    )
    await state.flush(db)
    logger.info(
        "fsm_paused",
        extra=_log_extra(
            client_id=client_id,
            session_id=session_id,
            intent=final_intent,
            paused_state=state.context_data.get("fsm_paused_state"),
            next_field=state.context_data.get("fsm_paused_next_field"),
        ),
    )
    return True


async def _resume_paused_fsm_if_applicable(
    db: AsyncSession,
    *,
    state: OrchestrationState,
    final_intent: str,
    clean_message: str,
    client_id: str,
    session_id: str,
) -> bool:
    if state.session.lead_fsm_state != LeadFSMState.paused:
        return False
    if not clean_message or not is_fsm_resume_candidate(clean_message):
        return False
    if is_fsm_interrupting_question(final_intent, clean_message):
        return False

    paused_next_field = state.context_data.get("fsm_paused_next_field") or state.context_data.get("next_field")
    target_state = _coerce_fsm_state(
        state.context_data.get("fsm_paused_state", LeadFSMState.collecting.value)
    )

    state.session.lead_fsm_state, _ = await transition_fsm(
        db,
        FSMTransitionRequest(
            session=state.session,
            from_state=LeadFSMState.paused,
            to_state=target_state,
            event_type="lead_flow_resumed",
            payload={"intent": final_intent},
        ),
    )

    if paused_next_field:
        state.context_data["next_field"] = paused_next_field
    for key in ("fsm_paused", "fsm_paused_state", "fsm_paused_next_field", "fsm_paused_at"):
        state.context_data.pop(key, None)

    await state.flush(db)
    logger.info(
        "fsm_resumed",
        extra=_log_extra(
            client_id=client_id,
            session_id=session_id,
            intent=final_intent,
            resumed_state=state.session.lead_fsm_state.value,
            next_field=state.context_data.get("next_field"),
        ),
    )
    return True


async def _run_fsm_stage(
    db: AsyncSession,
    *,
    state: OrchestrationState,
    client: Client,
    client_id: str,
    session_id: str,
    clean_message: str,
    final_intent: str,
    intent_confidence: float,
    is_noise_guard: bool,
    previous_fsm_state: LeadFSMState,
) -> FSMStageResult:
    await _expire_paused_fsm_if_needed(
        db,
        state=state,
        client_id=client_id,
        session_id=session_id,
    )

    fsm_paused_for_retrieval = await _pause_fsm_for_interruption(
        db,
        state=state,
        final_intent=final_intent,
        clean_message=clean_message,
        client_id=client_id,
        session_id=session_id,
    )

    if not fsm_paused_for_retrieval:
        resumed = await _resume_paused_fsm_if_applicable(
            db,
            state=state,
            final_intent=final_intent,
            clean_message=clean_message,
            client_id=client_id,
            session_id=session_id,
        )
        fsm_paused_for_retrieval = bool(state.context_data.get("fsm_paused")) and not resumed

    state.session.lead_fsm_state, fsm_context = await _handle_lead_fsm(
        db=db,
        session=state.session,
        message=clean_message,
        intent=final_intent,
        intent_confidence=intent_confidence,
        client=client,
        is_low_intent=False,
        skip_llm_trigger=is_noise_guard,
    )
    state.replace(fsm_context)

    if state.context_data.get("soft_cta_active") and state.session.lead_fsm_state != LeadFSMState.idle:
        state.context_data["soft_cta_active"] = False

    if (
        not state.context_data.get("lead_requirement")
        and not is_noise_guard
        and len(clean_message.split()) >= 3
    ):
        state.context_data["lead_requirement"] = clean_message

    await state.flush(db)

    return FSMStageResult(
        lead_just_captured=(
            previous_fsm_state != LeadFSMState.captured
            and state.session.lead_fsm_state == LeadFSMState.captured
        ),
        fsm_paused_for_retrieval=fsm_paused_for_retrieval,
    )


async def _load_formatted_history(db: AsyncSession, *, session_id: str) -> list[str]:
    history_rows = (
        await db.execute(
            select(ChatMessage)
            .where(ChatMessage.session_id == session_id)
            .order_by(ChatMessage.id.desc())
            .limit(8)
        )
    ).scalars().all()

    formatted: list[str] = []
    for msg in reversed(history_rows):
        role = getattr(msg.role, "value", "user")
        content = _truncate_text(getattr(msg, "content", ""), 260)
        if len(content) < 2:
            continue
        formatted.append(f"{role}: {content}")
    return _trim_history_by_tokens(formatted)


def _resolve_requirement_context(
    *,
    context_data: Mapping[str, Any],
    captured_lead_data: Mapping[str, Any] | None = None,
) -> str:
    canonical_lead_data = (
        context_data.get("last_captured_lead")
        or captured_lead_data
        or context_data.get("lead_data")
        or {}
    )
    lead_data = dict(canonical_lead_data) if isinstance(canonical_lead_data, Mapping) else {}
    return _truncate_text(lead_data.get("requirement") or context_data.get("lead_requirement") or "", 500)


async def _run_retrieval_stage(
    db: AsyncSession,
    *,
    state: OrchestrationState,
    client_id: str,
    session_id: str,
    message_id: int,
    clean_message: str,
    final_intent: str,
    is_noise_guard: bool,
    previous_fsm_state: LeadFSMState,
    fsm_paused_for_retrieval: bool,
    requirement_context: str,
) -> RetrievalStageResult:
    skip_retrieval = _should_skip_retrieval(
        is_noise_guard=is_noise_guard,
        final_intent=final_intent,
        current_fsm_state=state.session.lead_fsm_state,
        previous_fsm_state=previous_fsm_state,
        fsm_paused_for_retrieval=fsm_paused_for_retrieval,
    )

    retrieved_chunks: list[dict[str, Any]] = []
    retrieved_chunk_ids: list[int] = []
    retrieval_trace_id: int | None = None
    retrieval_timed_out = False
    weak_retrieval = False

    history_seed = list(state.context_data.get("retrieval_topic_history") or [])[-4:]
    state.context_data["retrieval_topic_history"] = history_seed

    if fsm_paused_for_retrieval:
        retrieval_query = clean_message
    elif state.context_data.get("topic_memory"):
        retrieval_query = topic_memory_engine.build_retrieval_query(
            message=clean_message,
            requirement=requirement_context,
            topic_memory=state.context_data.get("topic_memory"),
        )
    else:
        retrieval_query = build_retrieval_query(clean_message, requirement_context, history_seed)

    if not skip_retrieval:
        try:
            retrieval = await asyncio.wait_for(
                retrieve_with_trace(
                    db,
                    RetrievalRequest(
                        query=retrieval_query,
                        client_id=client_id,
                        session_id=session_id,
                        message_id=message_id,
                        intent=final_intent,
                        fsm_state=state.session.lead_fsm_state.value,
                        requirement_context=requirement_context,
                    ),
                ),
                timeout=float(getattr(get_settings(), "RETRIEVAL_TIMEOUT", 8) or 8),
            )

            retrieval_trace_id = retrieval.trace_id if retrieval else None
            if retrieval and retrieval.chunks:
                for chunk in retrieval.chunks:
                    text = getattr(chunk, "content", None)
                    if text:
                        retrieved_chunks.append(
                            {
                                "text": _truncate_text(text, _MAX_RETRIEVAL_CHUNK_CHARS),
                                "type": getattr(chunk, "content_type", None),
                            }
                        )
                    chunk_id = getattr(chunk, "id", None)
                    if chunk_id:
                        retrieved_chunk_ids.append(int(chunk_id))
            else:
                logger.info(
                    "retrieval_empty",
                    extra=_log_extra(client_id=client_id, session_id=session_id, intent=final_intent),
                )
        except asyncio.TimeoutError:
            retrieval_timed_out = True
            weak_retrieval = True
            logger.warning(
                "retrieval_timeout",
                extra=_log_extra(
                    client_id=client_id,
                    session_id=session_id,
                    intent=final_intent,
                    timeout_seconds=getattr(get_settings(), "RETRIEVAL_TIMEOUT", 8),
                ),
            )
        except SQLAlchemyError:
            raise
        except Exception:
            logger.exception(
                "retrieval_failed",
                extra=_log_extra(client_id=client_id, session_id=session_id, intent=final_intent),
            )

    if not weak_retrieval:
        weak_retrieval = retrieval_timed_out or is_weak_retrieval(retrieved_chunks, final_intent)

    if weak_retrieval:
        logger.info(
            "weak_retrieval_detected",
            extra=_log_extra(
                client_id=client_id,
                session_id=session_id,
                intent=final_intent,
                chunk_count=len(retrieved_chunks),
            ),
        )

    return RetrievalStageResult(
        chunks=_budget_retrieved_chunks(retrieved_chunks),
        chunk_ids=retrieved_chunk_ids,
        trace_id=retrieval_trace_id,
        weak=weak_retrieval,
    )


async def _upsert_captured_lead(
    db: AsyncSession,
    *,
    client_id: str,
    session_id: str,
    channel: ChannelEnum,
    lead_data: Mapping[str, Any],
    requirement: str,
    context_data: Mapping[str, Any],
) -> LeadCaptureResult:
    phone = normalize_phone(lead_data.get("phone") or "")
    name = str(lead_data.get("name") or "").strip()
    if not phone or not name:
        return LeadCaptureResult(lead_id=None, is_repeat=None, lead_row=None)

    stmt = insert(Lead).values(
        client_id=client_id,
        session_id=session_id,
        name=name,
        phone=phone,
        requirement=requirement,
        source=channel,
        is_repeat=False,
        last_message=requirement,
        lead_type=context_data.get("lead_type"),
        lead_score=context_data.get("lead_score"),
    )
    stmt = stmt.on_conflict_do_update(
        index_elements=["client_id", "phone"],
        set_={
            "session_id": session_id,
            "name": name,
            "requirement": requirement or Lead.requirement,
            "last_message": requirement,
            "is_repeat": True,
            "updated_at": func.now(),
            "lead_type": context_data.get("lead_type"),
            "lead_score": context_data.get("lead_score"),
        },
    ).returning(Lead.id, Lead.is_repeat)

    row = (await db.execute(stmt)).one()
    row_data = row._mapping
    lead_id = int(row_data["id"])
    lead_row = (
        await db.execute(select(Lead).where(Lead.id == lead_id))
    ).scalars().first()
    return LeadCaptureResult(
        lead_id=lead_id,
        is_repeat=bool(row_data["is_repeat"]),
        lead_row=lead_row,
    )


async def _handle_captured_lead(
    db: AsyncSession,
    *,
    state: OrchestrationState,
    client_id: str,
    session_id: str,
    channel: ChannelEnum,
    clean_message: str,
    final_intent: str,
    client_name: str,
) -> ChatResponse:
    captured_lead_data = dict(state.context_data.get("lead_data") or {})
    display_name = str(captured_lead_data.get("name") or "there").strip() or "there"
    assistant_text = (
        f"Thanks {display_name}! Our team will contact you shortly.\n\n"
        "You can also ask about pricing, services, or availability."
    )
    requirement = (
        str(captured_lead_data.get("requirement") or "").strip()
        or str(state.context_data.get("lead_requirement") or "").strip()
        or clean_message
    )

    state.context_data["lead_capture_completed"] = True
    capture_result = await _upsert_captured_lead(
        db,
        client_id=client_id,
        session_id=session_id,
        channel=channel,
        lead_data=captured_lead_data,
        requirement=requirement,
        context_data=state.context_data,
    )

    if capture_result.lead_id is not None:
        state.context_data["captured_lead_id"] = capture_result.lead_id
        state.context_data["last_known_phone"] = normalize_phone(captured_lead_data.get("phone") or "")
        state.context_data["last_known_name"] = str(captured_lead_data.get("name") or "").strip()

    state.context_data["last_captured_lead"] = captured_lead_data
    state.context_data["lead_data"] = {}
    state.context_data.pop("next_field", None)
    state.context_data.pop("validation_error", None)
    state.session.lead_fsm_state = LeadFSMState.idle
    state.context_data = cleanup_transient_context(
        state.context_data,
        fsm_state=state.session.lead_fsm_state,
    )
    state.persist()

    _add_assistant_message(db, session_id=session_id, assistant_text=assistant_text)
    await db.commit()

    logger.info(
        "lead_capture_completed",
        extra=_log_extra(
            client_id=client_id,
            session_id=session_id,
            lead_id=capture_result.lead_id,
            lead_type=state.context_data.get("lead_type"),
            lead_score=state.context_data.get("lead_score"),
            is_repeat=capture_result.is_repeat,
        ),
    )

    if capture_result.lead_row:
        try:
            from app.services.notification import notify_lead_captured

            await notify_lead_captured(client_id, capture_result.lead_row)
        except Exception:
            logger.exception(
                "lead_capture_notification_failed",
                extra=_log_extra(client_id=client_id, session_id=session_id, lead_id=capture_result.lead_id),
            )

    return ChatResponse(
        session_id=session_id,
        message=assistant_text,
        intent=final_intent,
        lead_fsm_state=state.session.lead_fsm_state,
        retrieved_chunk_ids=[],
        retrieval_trace_id=None,
        suggestions=[],
        is_lead_captured=True,
        lead_data={},
    )


def _apply_intelligence_stage(
    *,
    client: Client,
    state: OrchestrationState,
    clean_message: str,
    clean_message_lower: str,
    final_intent: str,
    intent_confidence: float,
    intent_lead_score: int,
    is_noise_guard: bool,
    control_action: str,
    client_id: str,
    session_id: str,
) -> tuple[str, float]:
    lead_keywords = getattr(client, "lead_keywords", None)
    if lead_keywords:
        normalized_keywords = [
            str(keyword).strip().lower()
            for keyword in lead_keywords
            if str(keyword).strip()
        ]

        def has_lead_keyword_match() -> bool:
            return any(
                re.search(rf"\b{re.escape(keyword)}\b", clean_message_lower)
                for keyword in normalized_keywords
            )

        if has_lead_keyword_match() and final_intent not in {"lead_capture", "contact"}:
            original_intent = final_intent
            final_intent = "product_inquiry"
            logger.info(
                "intent_override_applied",
                extra=_log_extra(
                    client_id=client_id,
                    session_id=session_id,
                    original_intent=original_intent,
                    final_intent=final_intent,
                    reason="lead_keyword_match",
                ),
            )

    if final_intent in {"product_inquiry", "lead_capture"} and not is_noise_guard:
        state.context_data["lead_requirement"] = clean_message

    intent_history = update_intent_history(state.context_data, final_intent)
    state.context_data["requirement_profile"] = extract_structured_requirement(clean_message)
    state.context_data = topic_memory_engine.update(
        context_data=state.context_data,
        message=clean_message,
        intent=final_intent,
        requirement_profile=state.context_data.get("requirement_profile"),
    )

    scoring_message = state.context_data.get("lead_requirement") or clean_message
    lead_score = compute_lead_score(
        scoring_message,
        final_intent,
        intent_history,
        intent_confidence,
    )
    lead_score = max(lead_score, intent_lead_score)
    if final_intent in {"product_inquiry", "lead_capture", "pricing"} and intent_confidence >= 0.85:
        lead_score = max(lead_score, 80)

    state.context_data["lead_score"] = lead_score
    if lead_score >= 80:
        state.context_data["lead_type"] = "HOT"
    elif lead_score >= 50:
        state.context_data["lead_type"] = "WARM"
    else:
        state.context_data["lead_type"] = "COLD"
    state.context_data["last_intent"] = final_intent

    emotion = emotional_engine.analyze(clean_message)
    state.context_data["emotion_primary"] = emotion.primary
    if emotion.frustration:
        state.context_data["frustration_detected"] = True
        state.context_data["awaiting_soft_cta_consent"] = False
        state.context_data["soft_cta_active"] = False

    if state.context_data.get("awaiting_soft_cta_consent") and is_soft_cta_consent_message(clean_message):
        if clean_message_lower in YES_CONFIRMATIONS:
            final_intent = "lead_capture"
            state.context_data["soft_cta_consent_granted"] = True
        elif clean_message_lower in NO_CONFIRMATIONS:
            state.context_data["soft_cta_consent_granted"] = False
        state.context_data["awaiting_soft_cta_consent"] = False

    trust_metrics = trust_engine.compute(
        lead_score=lead_score,
        intent_history=intent_history,
        emotion=emotion,
        retrieved_chunks=0,
    )
    state.context_data["trust_score"] = round(trust_metrics.trust_score, 2)
    state.context_data["engagement_score"] = round(trust_metrics.engagement_score, 2)
    state.context_data["buying_readiness"] = round(trust_metrics.buying_readiness, 2)
    state.context_data["conversational_quality"] = round(trust_metrics.conversational_quality, 2)
    state.context_data["interaction_depth"] = trust_metrics.interaction_depth
    state.context_data["objection_level"] = round(trust_metrics.objection_level, 2)

    should_soft_cta = cta_policy.should_offer_soft_cta(
        threshold=getattr(client, "lead_score_threshold", 70),
        lead_score=lead_score,
        final_intent=final_intent,
        fsm_state=state.session.lead_fsm_state,
        is_greeting=is_greeting_only(clean_message),
        emotion=emotion,
        context_data=state.context_data,
        trust=trust_metrics,
    )
    if should_soft_cta:
        state.context_data["soft_cta_active"] = True
        state.context_data["awaiting_soft_cta_consent"] = True
        state.context_data["soft_cta_prompt_count"] = (
            int(state.context_data.get("soft_cta_prompt_count", 0) or 0) + 1
        )
        state.context_data["soft_cta_prompt_text"] = contextual_cta_engine.compose(
            final_intent=final_intent,
            context_data=state.context_data,
            emotion=emotion,
            trust=trust_metrics,
        )

    state.context_data["conversation_stage"] = stage_engine.resolve(
        intent=final_intent,
        context_data=state.context_data,
        lead_score=lead_score,
        lead_fsm_state=state.session.lead_fsm_state,
        emotion=emotion,
        trust=trust_metrics,
    )
    state.context_data["control_action"] = control_action
    state.persist()
    return final_intent, intent_confidence


async def _generate_response_text(
    *,
    client: Client,
    client_name: str,
    state: OrchestrationState,
    clean_message: str,
    final_intent: str,
    retrieved_chunks: list[dict[str, Any]],
    formatted_history: list[str],
    requirement_context: str,
    weak_retrieval: bool,
) -> tuple[str, bool]:
    prompt_context = _safe_context_for_prompt(state.context_data)
    response_result = await response_pipeline.run(
        weak_retrieval=weak_retrieval,
        assistant_text="",
        final_intent=final_intent,
        retrieved_chunks=retrieved_chunks,
        empty_result_response=empty_result_response("contact", client_name),
        context_data=prompt_context,
        client=client,
        client_name=client_name,
        formatted_history=formatted_history,
        clean_message=clean_message,
        requirement_context=requirement_context,
        fsm_state=state.session.lead_fsm_state.value if state.session.lead_fsm_state else None,
    )

    assistant_text = response_result.assistant_text
    llm_skipped = response_result.llm_skipped

    if not assistant_text:
        prompt = _build_prompt(
            client,
            clean_message,
            history=formatted_history,
            retrieved_chunks=retrieved_chunks,
            intent=final_intent,
            fsm_state=state.session.lead_fsm_state.value if state.session.lead_fsm_state else None,
            requirement_context=requirement_context,
            context_data=prompt_context,
        )
        try:
            assistant_text = await complete(
                prompt,
                fallback_message=empty_result_response(final_intent, client_name),
            )
        except Exception:
            logger.exception("llm_generation_failed")
            assistant_text = empty_result_response(final_intent, client_name)
        llm_skipped = False

    if not assistant_text:
        assistant_text = empty_result_response(final_intent, client_name)

    return assistant_text, llm_skipped


async def process_chat_message(
    db: AsyncSession,
    *,
    client: Client,
    client_id: str,
    message: str,
    session_external_id: str,
    channel: ChannelEnum,
) -> ChatResponse:
    client_name = str(getattr(client, "name", "") or "Our team")

    try:
        async with asyncio.timeout(60):
            clean_message, clean_message_lower = normalize_user_message(message or "")
            if not clean_message.strip():
                return ChatResponse(
                    session_id=str(session_external_id),
                    message=SAFE_FALLBACK_MESSAGE,
                    intent="general",
                    lead_fsm_state=LeadFSMState.idle,
                    retrieved_chunk_ids=[],
                    retrieval_trace_id=None,
                    suggestions=[],
                )

            control_decision = route_control_message(clean_message)
            session_result = await session_pipeline.run(
                db,
                client_id=client_id,
                session_external_id=session_external_id,
                channel=channel,
                clean_message=clean_message,
                control_decision=control_decision,
            )
            state = OrchestrationState.from_session(
                session_result.session,
                session_result.context_data,
            )
            session_id = session_result.session_id
            previous_fsm_state = state.session.lead_fsm_state

            logger.info(
                "language_state_resolved",
                extra=_log_extra(
                    client_id=client_id,
                    session_id=session_id,
                    language=state.context_data.get("user_language"),
                    language_lock=bool(state.context_data.get("language_lock")),
                    control_action=control_decision.action,
                ),
            )

            user_message = await _persist_user_message(
                db,
                session_id=session_id,
                clean_message=clean_message,
            )
            logger.info(
                "chat_user_message_persisted",
                extra=_log_extra(
                    client_id=client_id,
                    session_id=session_id,
                    message_id=int(user_message.id),
                ),
            )

            intent_result = await intent_pipeline.run(
                context_data=state.context_data,
                clean_message=clean_message,
                control_decision=control_decision,
                normalize_intent=normalize_intent,
                apply_intent_correction=apply_intent_correction,
            )
            state.replace(intent_result.context_data)
            final_intent = intent_result.final_intent
            intent_confidence = intent_result.intent_confidence
            is_noise_guard = intent_result.is_noise_guard

            logger.info(
                "intent_resolved",
                extra=_log_extra(
                    client_id=client_id,
                    session_id=session_id,
                    final_intent=final_intent,
                    intent_confidence=intent_confidence,
                ),
            )

            final_intent, intent_confidence = _apply_intelligence_stage(
                client=client,
                state=state,
                clean_message=clean_message,
                clean_message_lower=clean_message_lower,
                final_intent=final_intent,
                intent_confidence=intent_confidence,
                intent_lead_score=intent_result.lead_score,
                is_noise_guard=is_noise_guard,
                control_action=control_decision.action,
                client_id=client_id,
                session_id=session_id,
            )
            await state.flush(db)

            fsm_result = await _run_fsm_stage(
                db,
                state=state,
                client=client,
                client_id=client_id,
                session_id=session_id,
                clean_message=clean_message,
                final_intent=final_intent,
                intent_confidence=intent_confidence,
                is_noise_guard=is_noise_guard,
                previous_fsm_state=previous_fsm_state,
            )

            if state.session.lead_fsm_state in {LeadFSMState.collecting, LeadFSMState.confirming}:
                assistant_text = (
                    build_fsm_assistant_response(
                        client_name,
                        state.session.lead_fsm_state,
                        state.context_data,
                    )
                    or "Please share your name and phone number."
                )
                _add_assistant_message(db, session_id=session_id, assistant_text=assistant_text)
                state.context_data = cleanup_transient_context(
                    state.context_data,
                    fsm_state=state.session.lead_fsm_state,
                )
                state.persist()
                await db.commit()
                return ChatResponse(
                    session_id=session_id,
                    message=assistant_text,
                    intent=final_intent,
                    lead_fsm_state=state.session.lead_fsm_state,
                    retrieved_chunk_ids=[],
                    retrieval_trace_id=None,
                    suggestions=[],
                    is_lead_captured=False,
                    lead_data=state.context_data.get("lead_data", {}),
                )

            if state.session.lead_fsm_state == LeadFSMState.captured and fsm_result.lead_just_captured:
                return await _handle_captured_lead(
                    db,
                    state=state,
                    client_id=client_id,
                    session_id=session_id,
                    channel=channel,
                    clean_message=clean_message,
                    final_intent=final_intent,
                    client_name=client_name,
                )

            requirement_context = _resolve_requirement_context(context_data=state.context_data)
            retrieval_result = await _run_retrieval_stage(
                db,
                state=state,
                client_id=client_id,
                session_id=session_id,
                message_id=int(user_message.id),
                clean_message=clean_message,
                final_intent=final_intent,
                is_noise_guard=is_noise_guard,
                previous_fsm_state=previous_fsm_state,
                fsm_paused_for_retrieval=fsm_result.fsm_paused_for_retrieval,
                requirement_context=requirement_context,
            )

            formatted_history = await _load_formatted_history(db, session_id=session_id)
            assistant_text, llm_skipped = await _generate_response_text(
                client=client,
                client_name=client_name,
                state=state,
                clean_message=clean_message,
                final_intent=final_intent,
                retrieved_chunks=retrieval_result.chunks,
                formatted_history=formatted_history,
                requirement_context=requirement_context,
                weak_retrieval=retrieval_result.weak,
            )

            logger.info(
                "response_pipeline_completed",
                extra=_log_extra(
                    client_id=client_id,
                    session_id=session_id,
                    intent=final_intent,
                    llm_skipped=llm_skipped,
                    weak_retrieval=retrieval_result.weak,
                    retrieved_chunks=len(retrieval_result.chunks),
                ),
            )

            validation = validate_response(
                candidate_text=assistant_text,
                user_language=str(state.context_data.get("user_language", "en")),
                retrieved_chunks=retrieval_result.chunks,
                empty_result_fallback=empty_result_response(final_intent, client_name),
                intent=final_intent,
            )
            if validation.blocked_reason:
                logger.warning(
                    "response_validation_blocked",
                    extra=_log_extra(
                        session_id=session_id,
                        reason=validation.blocked_reason,
                        intent=final_intent,
                    ),
                )
            assistant_text = validation.text

            if (
                final_intent == "product_inquiry"
                and state.session.lead_fsm_state == LeadFSMState.idle
                and state.context_data.get("lead_score", 0) >= 60
                and not state.context_data.get("awaiting_soft_cta_consent")
            ):
                assistant_text = _append_once(
                    assistant_text,
                    "Would you like our team to contact you with the best options?",
                )

            if state.context_data.get("lead_type") == "HOT":
                assistant_text = _append_once(
                    assistant_text,
                    "We can connect you immediately if you'd like.",
                )

            _add_assistant_message(db, session_id=session_id, assistant_text=assistant_text)
            state.context_data = cleanup_transient_context(
                state.context_data,
                fsm_state=state.session.lead_fsm_state,
            )
            state.persist()
            await db.commit()

            return ChatResponse(
                session_id=session_id,
                message=assistant_text,
                intent=final_intent,
                lead_fsm_state=state.session.lead_fsm_state,
                retrieved_chunk_ids=retrieval_result.chunk_ids,
                retrieval_trace_id=retrieval_result.trace_id,
                suggestions=[],
                is_lead_captured=False,
                lead_data=state.context_data.get("lead_data", {}),
            )

    except asyncio.TimeoutError:
        await db.rollback()
        logger.exception(
            "chat_timeout",
            extra=_log_extra(client_id=client_id, session_external_id=session_external_id),
        )
    except SQLAlchemyError:
        await db.rollback()
        logger.exception(
            "chat_database_failed",
            extra=_log_extra(client_id=client_id, session_external_id=session_external_id),
        )
    except Exception:
        await db.rollback()
        logger.exception(
            "chat_failed",
            extra=_log_extra(client_id=client_id, session_external_id=session_external_id),
        )

    return ChatResponse(
        session_id=str(session_external_id),
        message=f"{client_name} can assist you further.",
        intent="general",
        lead_fsm_state=LeadFSMState.idle,
        retrieved_chunk_ids=[],
        retrieval_trace_id=None,
        suggestions=[],
    )
