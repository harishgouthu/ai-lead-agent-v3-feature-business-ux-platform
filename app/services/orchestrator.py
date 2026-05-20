from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import logging
import re

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.config import get_settings
from app.db.models import (
    ChannelEnum,
    ChatMessage,
    Client,
    Lead,
    LeadFSMState,
    MessageRole,
)
from app.schemas.chat import ChatResponse
from app.services.intent.history import update_intent_history
from app.services.lead_fsm.responses import build_fsm_assistant_response
from app.services.orchestration.constants import SAFE_FALLBACK_MESSAGE
from app.services.orchestration.helpers.guards import (
    is_soft_cta_consent_message,
    is_greeting_only,
    is_fsm_interrupting_question,
)
from app.services.orchestration.helpers.fsm_resume import is_fsm_resume_candidate
from app.services.orchestration.helpers.normalization import normalize_phone, normalize_intent, \
    normalize_user_message
from app.services.orchestration.helpers.response import empty_result_response
from app.services.orchestration.helpers.retrieval import build_retrieval_query, is_weak_retrieval
from app.services.policies.intent_policy import apply_intent_correction
from app.services.policies.lead_policy import compute_lead_score
from app.services.fsm import FSMTransitionRequest, transition_fsm
from app.services.llm import complete, token_count
from app.services.prompting.builders import _build_prompt
from app.services.requirements.extraction import extract_structured_requirement
from app.services.retriever import RetrievalRequest, retrieve_with_trace
from app.services.conversation_intelligence import (
    CTAEligibilityPolicy,
    ContextualCTAEngine,
    ConversationStageEngine,
    EmotionalIntelligenceEngine,
    TopicMemoryEngine,
    TrustEngine,
)
from app.services.lead_fsm.policies import NO_CONFIRMATIONS, YES_CONFIRMATIONS

from app.services.control_router import route_control_message
from app.services.response_validation import validate_response
from app.services.orchestration.session_pipeline import (
    SessionPipeline,
)
from app.services.orchestration.intent_pipeline import (
    IntentPipeline,
)
from app.services.orchestration.response_pipeline import (
    ResponsePipeline,
)
from app.services.lead_fsm.runtime import (
    _handle_lead_fsm,
)

logger = logging.getLogger(__name__)

session_pipeline = SessionPipeline()
intent_pipeline = IntentPipeline()
response_pipeline = ResponsePipeline()
topic_memory_engine = TopicMemoryEngine()
emotional_engine = EmotionalIntelligenceEngine()
stage_engine = ConversationStageEngine()
trust_engine = TrustEngine()
cta_policy = CTAEligibilityPolicy()
contextual_cta_engine = ContextualCTAEngine()

_TRANSIENT_CONTEXT_KEYS = {
    "frustration_detected",
}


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


def _is_fsm_pause_expired(context_data: dict, timeout_minutes: int) -> bool:
    paused_at = _parse_datetime(context_data.get("fsm_paused_at"))
    if not paused_at:
        return True
    age_seconds = (datetime.now(timezone.utc) - paused_at).total_seconds()
    return age_seconds > max(1, int(timeout_minutes or 30)) * 60


def _clear_paused_fsm_context(context_data: dict) -> dict:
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


def cleanup_transient_context(context_data: dict, *, fsm_state: LeadFSMState | None) -> dict:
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

            control_decision = route_control_message(
                clean_message
            )

            session_result = await session_pipeline.run(
                db,
                client_id=client_id,
                session_external_id=session_external_id,
                channel=channel,
                clean_message=clean_message,
                control_decision=control_decision,
            )

            # ---------------- SESSION ----------------

            session = (
                session_result.session
            )

            session_id = (
                session_result.session_id
            )

            context_data = (
                session_result.context_data
            )

            logger.info(
                "language_state_resolved",
                extra={
                    "client_id": client_id,
                    "session_id": session_id,
                    "language": context_data.get(
                        "user_language"
                    ),
                    "language_lock": bool(
                        context_data.get(
                            "language_lock"
                        )
                    ),
                    "control_action": (
                        control_decision.action
                    ),
                },
            )

            prev_fsm_state = (
                session.lead_fsm_state
            )

            user_message = ChatMessage(
                session_id=session_id,
                role=MessageRole.user,
                content=clean_message,
                tokens_used=token_count(
                    clean_message
                ),
            )

            db.add(user_message)

            await db.flush()

            logger.info(
                "chat_user_message_persisted",
                extra={
                    "client_id": client_id,
                    "session_id": session_id,
                    "message_id": int(
                        user_message.id
                    ),
                },
            )
            # ---------------- INTENT ----------------
            intent_result = await intent_pipeline.run(
                context_data=context_data,
                clean_message=clean_message,
                control_decision=control_decision,
                normalize_intent= normalize_intent,
                apply_intent_correction= apply_intent_correction,
            )

            final_intent = (
                intent_result.final_intent
            )

            intent_confidence = (
                intent_result.intent_confidence
            )

            context_data = (
                intent_result.context_data
            )

            is_noise_guard = (
                intent_result.is_noise_guard
            )
            logger.info(
                "intent_resolved",
                extra={
                    "client_id": client_id,
                    "session_id": session_id,
                    "final_intent": final_intent,
                    "intent_confidence": intent_confidence,
                },
            )

            lead_keywords = getattr(client, "lead_keywords", None)

            if lead_keywords:
                lead_keywords = [
                    str(k).strip().lower()
                    for k in lead_keywords
                    if str(k).strip()
                ]

                def has_lead_keyword_match() -> bool:
                    for keyword in lead_keywords:
                        pattern = rf"\b{re.escape(keyword)}\b"
                        if re.search(pattern, clean_message_lower):
                            return True
                    return False

                if has_lead_keyword_match():
                    if final_intent not in {"lead_capture", "contact"}:
                        original_intent = final_intent
                        final_intent = "product_inquiry"
                        logger.info(
                            "intent_override_applied",
                            extra={
                                "client_id": client_id,
                                "session_id": session_id,
                                "original_intent": original_intent,
                                "final_intent": "product_inquiry",
                                "reason": "lead_keyword_match",
                            },
                        )

            if final_intent in {"product_inquiry", "lead_capture"} and not is_noise_guard:
                # 🔥 FIX: always override with latest meaningful message
                context_data["lead_requirement"] = clean_message

            intent_history = update_intent_history(context_data, final_intent)
            context_data["requirement_profile"] = extract_structured_requirement(clean_message)
            context_data = topic_memory_engine.update(
                context_data=context_data,
                message=clean_message,
                intent=final_intent,
                requirement_profile=context_data.get("requirement_profile"),
            )
            scoring_message = (
                context_data.get("lead_requirement")
                or clean_message
            )

            lead_score = compute_lead_score(
                scoring_message,
                final_intent,
                intent_history,
                intent_confidence,
            )
            lead_score = max(
                lead_score,
                intent_result.lead_score,
            )

            # 🔥 FIX: boost high intent phrases
            if (
                    final_intent in {
                "product_inquiry",
                "lead_capture",
                "pricing",
            }
                    and intent_confidence >= 0.85
            ):
                lead_score = max(lead_score, 80)


            context_data["lead_score"] = lead_score

            if lead_score >= 80:
                context_data["lead_type"] = "HOT"
            elif lead_score >= 50:
                context_data["lead_type"] = "WARM"
            else:
                context_data["lead_type"] = "COLD"

            # 🔥 OPTIONAL (helps analytics later)
            context_data["last_intent"] = final_intent

            emotion = emotional_engine.analyze(clean_message)
            frustration_detected = emotion.frustration
            context_data["emotion_primary"] = emotion.primary
            if frustration_detected:
                context_data["frustration_detected"] = True
                context_data["awaiting_soft_cta_consent"] = False
                context_data["soft_cta_active"] = False

            # Consent response handling for soft CTA
            if context_data.get("awaiting_soft_cta_consent") and is_soft_cta_consent_message(clean_message):
                if clean_message_lower in YES_CONFIRMATIONS:
                    final_intent = "lead_capture"
                    context_data["soft_cta_consent_granted"] = True
                elif clean_message_lower in NO_CONFIRMATIONS:
                    context_data["soft_cta_consent_granted"] = False
                context_data["awaiting_soft_cta_consent"] = False

            trust_metrics = trust_engine.compute(
                lead_score=lead_score,
                intent_history=intent_history,
                emotion=emotion,
                retrieved_chunks=0,
            )
            context_data["trust_score"] = round(trust_metrics.trust_score, 2)
            context_data["engagement_score"] = round(trust_metrics.engagement_score, 2)
            context_data["buying_readiness"] = round(trust_metrics.buying_readiness, 2)
            context_data["conversational_quality"] = round(trust_metrics.conversational_quality, 2)
            context_data["interaction_depth"] = trust_metrics.interaction_depth
            context_data["objection_level"] = round(trust_metrics.objection_level, 2)

            threshold = getattr(client, "lead_score_threshold", 70)
            should_soft_cta = cta_policy.should_offer_soft_cta(
                threshold=threshold,
                lead_score=lead_score,
                final_intent=final_intent,
                fsm_state=session.lead_fsm_state,
                is_greeting= is_greeting_only(clean_message),
                emotion=emotion,
                context_data=context_data,
                trust=trust_metrics,
            )
            if should_soft_cta:
                context_data["soft_cta_active"] = True
                context_data["awaiting_soft_cta_consent"] = True
                context_data["soft_cta_prompt_count"] = int(context_data.get("soft_cta_prompt_count", 0) or 0) + 1
                context_data["soft_cta_prompt_text"] = contextual_cta_engine.compose(
                    final_intent=final_intent,
                    context_data=context_data,
                    emotion=emotion,
                    trust=trust_metrics,
                )

            context_data["conversation_stage"] = stage_engine.resolve(
                intent=final_intent,
                context_data=context_data,
                lead_score=lead_score,
                lead_fsm_state=session.lead_fsm_state,
                emotion=emotion,
                trust=trust_metrics,
            )
            session.context_data = context_data
            # ---------------- FSM ----------------

            context_data = dict(session.context_data or {})
            context_data.setdefault("lead_data", {})

            if (
                session.lead_fsm_state == LeadFSMState.paused
                and context_data.get("fsm_paused")
                and _is_fsm_pause_expired(
                    context_data,
                    getattr(get_settings(), "FSM_PAUSE_TIMEOUT_MINUTES", 30),
                )
            ):
                context_data = _clear_paused_fsm_context(context_data)
                context_data["lead_data"] = {}
                session.lead_fsm_state = LeadFSMState.idle
                session.context_data = context_data
                await db.flush()
                logger.info(
                    "fsm_pause_expired",
                    extra={
                        "client_id": client_id,
                        "session_id": session_id,
                    },
                )

            # 🔥 FSM INTERRUPTION HANDLING
            if (
                    session.lead_fsm_state
                    in {
                LeadFSMState.collecting,
                LeadFSMState.confirming,
            }
                    and is_fsm_interrupting_question(
                final_intent,
                clean_message,
            )
            ):

                # save current FSM state
                context_data["fsm_paused_state"] = (
                    session.lead_fsm_state.value
                )

                # save current next field
                context_data["fsm_paused_next_field"] = (
                    context_data.get("next_field")
                )

                # mark paused
                context_data["fsm_paused"] = True
                context_data["fsm_paused_at"] = _utcnow_iso()

                session.context_data = context_data

                # 🔥 IMPORTANT:
                # move to paused instead of idle
                session.lead_fsm_state, _ = (
                    await transition_fsm(
                        db,
                        FSMTransitionRequest(
                            session=session,
                            from_state=session.lead_fsm_state,
                            to_state=LeadFSMState.paused,
                            event_type="lead_flow_paused_user_interruption",
                            payload={
                                "intent": final_intent,
                                "message": clean_message,
                            },
                        ),
                    )
                )

                await db.flush()

            # 🔥 FSM RESUME HANDLING
                logger.info(
                    "fsm_paused",
                    extra={
                        "client_id": client_id,
                        "session_id": session_id,
                        "intent": final_intent,
                        "paused_state": context_data.get("fsm_paused_state"),
                        "next_field": context_data.get("fsm_paused_next_field"),
                    },
                )

            elif (
                    session.lead_fsm_state
                    == LeadFSMState.paused
                    and clean_message
                    and is_fsm_resume_candidate(
                clean_message
            )
                    and not is_fsm_interrupting_question(
                final_intent,
                clean_message,
            )
            ):

                paused_state = context_data.get(
                    "fsm_paused_state",
                    LeadFSMState.collecting.value,
                )

                paused_next_field = context_data.get(
                    "fsm_paused_next_field",
                    "phone",
                )

                try:
                    target_state = LeadFSMState(paused_state)
                except Exception:
                    target_state = LeadFSMState.collecting

                session.lead_fsm_state, _ = await transition_fsm(
                    db,
                    FSMTransitionRequest(
                        session=session,
                        from_state=LeadFSMState.paused,
                        to_state=target_state,
                        event_type="lead_flow_resumed",
                        payload={
                            "intent": final_intent,
                        },
                    ),
                )

            context_data["next_field"] = (
                paused_next_field
            )

            context_data.pop(
                "fsm_paused",
                None,
            )

            context_data.pop(
                "fsm_paused_state",
                None,
            )

            context_data.pop(
                "fsm_paused_next_field",
                None,
            )

            context_data.pop(
                "fsm_paused_at",
                None,
            )

            session.context_data = context_data

            await db.flush()

            # 🔥 MAIN FSM HANDLER
            logger.info(
                "fsm_resumed",
                extra={
                    "client_id": client_id,
                    "session_id": session_id,
                    "intent": final_intent,
                    "resumed_state": session.lead_fsm_state.value,
                    "next_field": context_data.get("next_field"),
                },
            )
            session.lead_fsm_state, context_data = (
                await _handle_lead_fsm(
                    db=db,
                    session=session,
                    message=clean_message,
                    intent=final_intent,
                    intent_confidence=intent_confidence,
                    client=client,
                    is_low_intent=False,
                    skip_llm_trigger=is_noise_guard,
                )
            )

            context_data = dict(context_data or {})
            context_data.setdefault("lead_data", {})

            # disable soft CTA during FSM
            if (
                    context_data.get("soft_cta_active")
                    and session.lead_fsm_state
                    != LeadFSMState.idle
            ):
                context_data["soft_cta_active"] = False

            # 🔥 prevent noisy requirement overwrite
            if (
                    not context_data.get("lead_requirement")
                    and not is_noise_guard
                    and len(clean_message.split()) >= 3
            ):
                context_data["lead_requirement"] = (
                    clean_message
                )

            session.context_data = context_data

            await db.flush()

            # ---------------- FSM PRIORITY GUARD ----------------

            if session.lead_fsm_state in {
                LeadFSMState.collecting,
                LeadFSMState.confirming,
            }:
                assistant_text = (
                        build_fsm_assistant_response(
                            client_name,
                            session.lead_fsm_state,
                            context_data,
                        )
                        or "Please share your name and phone number."
                )

                db.add(
                    ChatMessage(
                        session_id=session_id,
                        role=MessageRole.assistant,
                        content=assistant_text,
                        tokens_used=token_count(
                            assistant_text
                        ),
                    )
                )

                await db.commit()

                return ChatResponse(
                    session_id=session_id,
                    message=assistant_text,
                    intent=final_intent,
                    lead_fsm_state=session.lead_fsm_state,
                    retrieved_chunk_ids=[],
                    retrieval_trace_id=None,
                    suggestions=[],
                    is_lead_captured=False,
                    lead_data=context_data.get(
                        "lead_data",
                        {},
                    ),
                )

            # ---------------- RESPONSE INIT ----------------
            assistant_text = ""
            llm_skipped = False
            captured_lead_data = {}

            lead_just_captured = (
                    prev_fsm_state != LeadFSMState.captured
                    and session.lead_fsm_state == LeadFSMState.captured
            )

            retrieval_trace_id: int | None = None

            # ---------------- CAPTURE PREP ----------------
            if (
                session.lead_fsm_state == LeadFSMState.captured
                and lead_just_captured
            ):
                captured_lead_data = context_data.get("lead_data", {}).copy()
                name = captured_lead_data.get("name") or "there"
                assistant_text = (
                    f"Thanks {name}! Our team will contact you shortly.\n\n"
                    f"You can also ask about pricing, services, or availability."
                )
                phone = normalize_phone(captured_lead_data.get("phone") or "")
                name = str(captured_lead_data.get("name") or "").strip()
                requirement = (
                    str(captured_lead_data.get("requirement") or "").strip()
                    or str(context_data.get("lead_requirement") or "").strip()
                    or clean_message
                )
                context_data["lead_capture_completed"] = True

                lead_row_for_notification = None
                if phone and name:
                    existing_lead = (
                        await db.execute(
                            select(Lead).where(
                                Lead.client_id == client_id,
                                Lead.phone == phone,
                            )
                        )
                    ).scalars().first()

                    stmt = insert(Lead).values(
                        client_id=client_id,
                        session_id=session_id,
                        name=name,
                        phone=phone,
                        requirement=requirement,
                        source=channel,
                        is_repeat=bool(existing_lead),
                        last_message=requirement,
                        lead_type=context_data.get("lead_type"),
                        lead_score=context_data.get("lead_score"),
                    )
                    stmt = stmt.on_conflict_do_update(
                        index_elements=["client_id", "phone"],
                        set_={
                            "name": name,
                            "requirement": requirement if requirement else Lead.requirement,
                            "last_message": requirement,
                            "is_repeat": True,
                            "updated_at": func.now(),
                            "lead_type": context_data.get("lead_type"),
                            "lead_score": context_data.get("lead_score"),
                        },
                    ).returning(Lead.id)
                    lead_id = (await db.execute(stmt)).scalar_one()
                    context_data["captured_lead_id"] = int(lead_id)
                    context_data["last_known_phone"] = phone
                    context_data["last_known_name"] = name

                    lead_row_for_notification = (
                        await db.execute(select(Lead).where(Lead.id == lead_id))
                    ).scalars().first()

                context_data["last_captured_lead"] = captured_lead_data
                context_data["lead_data"] = {}
                context_data.pop("next_field", None)
                context_data.pop("validation_error", None)
                session.lead_fsm_state = LeadFSMState.idle
                context_data = cleanup_transient_context(
                    context_data,
                    fsm_state=session.lead_fsm_state,
                )
                session.context_data = context_data

                db.add(
                    ChatMessage(
                        session_id=session_id,
                        role=MessageRole.assistant,
                        content=assistant_text,
                        tokens_used=token_count(assistant_text),
                    )
                )
                await db.commit()

                logger.info(
                    "lead_capture_completed",
                    extra={
                        "client_id": client_id,
                        "session_id": session_id,
                        "lead_id": context_data.get("captured_lead_id"),
                        "lead_type": context_data.get("lead_type"),
                        "lead_score": context_data.get("lead_score"),
                        "is_repeat": bool(existing_lead) if phone and name else None,
                    },
                )

                if lead_row_for_notification:
                    try:
                        from app.services.notification import notify_lead_captured
                        await notify_lead_captured(client_id, lead_row_for_notification)
                    except Exception:
                        logger.exception("lead_capture_notification_failed")

                return ChatResponse(
                    session_id=session_id,
                    message=assistant_text,
                    intent=final_intent,
                    lead_fsm_state=session.lead_fsm_state,
                    retrieved_chunk_ids=[],
                    retrieval_trace_id=None,
                    suggestions=[],
                    is_lead_captured=True,
                    lead_data={},
                )
            # ---------------- RETRIEVAL CONTROL ----------------
            # 🔥 FIX: unified skip_retrieval block
            fsm_paused_for_retrieval = bool(context_data.get("fsm_paused"))
            skip_retrieval = (
                    is_noise_guard
                    or final_intent in {"lead_capture"}
                    or session.lead_fsm_state in (
                        LeadFSMState.collecting,
                        LeadFSMState.confirming,
                    )
                    or (
                        prev_fsm_state in (
                            LeadFSMState.collecting,
                            LeadFSMState.confirming,
                        )
                        and not fsm_paused_for_retrieval
                    )
            )

            # ---------------- RETRIEVAL ----------------

            retrieved_chunks = []
            retrieved_chunk_ids = []
            retrieval_timeout = float(
                getattr(get_settings(), "RETRIEVAL_TIMEOUT", 8) or 8
            )
            retrieval_timed_out = False
            weak_retrieval = False

            # Extract requirement context (single source of truth)
            canonical_lead_data = (
                context_data.get("last_captured_lead")
                or captured_lead_data
                or (session.context_data or {}).get("lead_data", {})
            )
            lead_data = dict(canonical_lead_data)
            requirement_context = str(lead_data.get("requirement") or "").strip()

            history_seed = list(context_data.get("retrieval_topic_history") or [])[-4:]
            context_data["retrieval_topic_history"] = history_seed
            if fsm_paused_for_retrieval:
                retrieval_query = clean_message
            else:
                retrieval_query = topic_memory_engine.build_retrieval_query(
                    message=clean_message,
                    requirement=requirement_context,
                    topic_memory=context_data.get("topic_memory"),
                ) if context_data.get("topic_memory") else build_retrieval_query(clean_message, requirement_context, history_seed)

            if not skip_retrieval:
                try:
                    retrieval = await asyncio.wait_for(
                        retrieve_with_trace(
                            db,
                            RetrievalRequest(
                                query=retrieval_query,
                                client_id=client_id,
                                session_id=session_id,
                                message_id=int(user_message.id),
                                intent=final_intent,
                                fsm_state=session.lead_fsm_state.value,
                                requirement_context=requirement_context,
                            ),
                        ),
                        timeout=retrieval_timeout,
                    )

                    retrieval_trace_id = retrieval.trace_id if retrieval else None

                    # ✅ FINAL FIX: use retriever output directly (NO double filtering)
                    if retrieval and retrieval.chunks:
                        filtered_chunks = retrieval.chunks

                        for c in filtered_chunks:
                            if getattr(c, "content", None):
                                retrieved_chunks.append({
                                    "text": c.content,
                                    "type": getattr(c, "content_type", None),
                                })

                            if getattr(c, "id", None):
                                retrieved_chunk_ids.append(int(c.id))
                    else:
                        logger.info(
                            "retrieval_empty",
                            extra={
                                "client_id": client_id,
                                "session_id": session_id,
                                "intent": final_intent,
                            },
                        )

                except asyncio.TimeoutError:
                    retrieved_chunks = []
                    retrieved_chunk_ids = []
                    retrieval_timed_out = True
                    weak_retrieval = True
                    logger.exception(
                        "retrieval_timeout",
                        extra={
                            "client_id": client_id,
                            "session_id": session_id,
                            "intent": final_intent,
                            "timeout_seconds": retrieval_timeout,
                            "query": retrieval_query,
                        },
                    )
                except Exception:
                    logger.exception(
                        "retrieval_failed",
                        extra={
                            "client_id": client_id,
                            "session_id": session_id,
                            "intent": final_intent,
                        },
                    )

            if not weak_retrieval:
                weak_retrieval = retrieval_timed_out or is_weak_retrieval(
                    retrieved_chunks,
                    final_intent,
                )

            # 🔥 FETCH LAST MESSAGES FOR CONTEXT (FIX)
            history = (
                await db.execute(
                    select(ChatMessage)
                    .where(ChatMessage.session_id == session_id)
                    .order_by(ChatMessage.id.desc())
                    .limit(5)
                )
            ).scalars().all()

            # 🔥 FORMAT HISTORY FOR LLM (FINAL FIX)
            formatted_history = []

            for msg in reversed(history):
                role = getattr(msg.role, "value", "user")
                content = str(getattr(msg, "content", "")).strip()

                if not content or len(content) < 2:
                    continue  # skip noise

                formatted_history.append(f"{role}: {content[:200]}")

            if weak_retrieval:
                logger.info(
                    "weak_retrieval_detected",
                    extra={
                        "client_id": client_id,
                        "session_id": session_id,
                        "intent": final_intent,
                        "chunk_count": len(retrieved_chunks),
                    },
                )

            response_result = await response_pipeline.run(
                weak_retrieval=weak_retrieval,
                assistant_text=assistant_text,
                final_intent=final_intent,
                retrieved_chunks=retrieved_chunks,
                empty_result_response=empty_result_response(
                    "contact",
                    client_name,
                ),
                context_data=context_data,
                client=client,
                client_name=client_name,
                formatted_history=formatted_history,
                clean_message=clean_message,
                requirement_context=requirement_context,
                fsm_state=(
                    session.lead_fsm_state.value
                    if session.lead_fsm_state
                    else None
                ),
            )

            assistant_text = (
                response_result.assistant_text
            )

            llm_skipped = (
                response_result.llm_skipped
            )

            logger.info(
                "response_pipeline_completed",
                extra={
                    "client_id": client_id,
                    "session_id": session_id,
                    "intent": final_intent,
                    "llm_skipped": llm_skipped,
                    "weak_retrieval": response_result.weak_retrieval,
                    "retrieved_chunks": len(retrieved_chunks),
                },
            )




            # 🔥 FINAL RESPONSE GUARANTEE (PRODUCTION HYBRID AI + RETRIEVAL)
            if not assistant_text:

                # 🟢 If retrieval is strong → use it + LLM rewrite (multilingual + natural)


                # 🔵 Else → full LLM response (AI reasoning + multilingual)
                if not assistant_text:

                    prompt = _build_prompt(
                        client,
                        clean_message,
                        history=formatted_history,  # ✅ important for context awareness
                        retrieved_chunks=retrieved_chunks,
                        intent=final_intent,
                        fsm_state=session.lead_fsm_state.value if session.lead_fsm_state else None,
                        requirement_context=requirement_context,
                        context_data=context_data,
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

                # ---------------- SAFETY (FINAL GUARD) ----------------
                if not assistant_text:
                    assistant_text = empty_result_response(final_intent, client_name)

            validation = validate_response(
                candidate_text=assistant_text,
                user_language=str(context_data.get("user_language", "en")),
                retrieved_chunks=retrieved_chunks,
                empty_result_fallback=empty_result_response(final_intent, client_name),
                intent=final_intent,
            )
            if validation.blocked_reason:
                logger.warning(
                    "response_validation_blocked",
                    extra={"session_id": session_id, "reason": validation.blocked_reason, "intent": final_intent},
                )
            assistant_text = validation.text

            if (
                final_intent == "product_inquiry"
                and session.lead_fsm_state == LeadFSMState.idle
                and context_data.get("lead_score", 0) >= 60
                and not context_data.get("awaiting_soft_cta_consent")
            ):
                assistant_text = _append_once(
                    assistant_text,
                    "Would you like our team to contact you with the best options?",
                )

            if context_data.get("lead_type") == "HOT":
                assistant_text = _append_once(
                    assistant_text,
                    "We can connect you immediately if you'd like.",
                )

            # ---------------- SAVE ----------------
            db.add(
                ChatMessage(
                    session_id=session_id,
                    role=MessageRole.assistant,
                    content=assistant_text,
                    tokens_used=token_count(assistant_text),
                )
            )

            # ---------------- CONTEXT PERSISTENCE ----------------
            context_data = cleanup_transient_context(
                context_data,
                fsm_state=session.lead_fsm_state,
            )
            session.context_data = context_data
            await db.commit()

            return ChatResponse(
                session_id=session_id,
                message=assistant_text,
                intent=final_intent,
                lead_fsm_state=session.lead_fsm_state,
                retrieved_chunk_ids=retrieved_chunk_ids,
                retrieval_trace_id=retrieval_trace_id,
                suggestions=[],
                is_lead_captured=lead_just_captured,
                lead_data=context_data.get("lead_data", {})
                )

    except Exception:
            await db.rollback()
            logger.exception("chat_failed")

            return ChatResponse(
                session_id=str(session_external_id),
                message=f"{client_name} can assist you further.",
                intent="general",
                lead_fsm_state=LeadFSMState.idle,
                retrieved_chunk_ids=[],
                retrieval_trace_id=None,
                suggestions=[],
            )
