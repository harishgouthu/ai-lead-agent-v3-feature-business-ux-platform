from __future__ import annotations
import unicodedata
import asyncio
import hashlib
import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import logging
import re
from typing import Any, Iterable, Mapping, Sequence
import time
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.encryption import decrypt_token
from app.db.models import (
    ChannelEnum,
    ChatMessage,
    ChatSession,
    Client,
    Lead,
    LeadFSMState,
    MessageRole, TelegramIntegration,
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
from app.services.intent.history import update_intent_history
from app.services.lead_fsm.policies import NO_CONFIRMATIONS, YES_CONFIRMATIONS, EXPLICIT_LEAD_PHRASES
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
from app.services.orchestration.helpers.lead import get_required_fields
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
from app.services.policies.lead_policy import compute_lead_score, looks_like_requirement_or_buying_signal
from app.services.prompting.builders import _build_prompt
from app.services.requirements.extraction import extract_structured_requirement
from app.services.response_validation import validate_response
from app.services.retriever import RetrievalRequest, retrieve_with_trace
from app.services.fsm import (
    FSMTransitionRequest,
    transition_fsm,
    InvalidFSMTransitionError,
)
from app.services.telegram import get_telegram_service
from app.services.utils.logging_utils import (
    _redact_scalar,
    _log_extra,
    _coerce_fsm_state,
   )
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
_DEFAULT_REQUEST_REPLAY_WINDOW_SECONDS = 8
_DEFAULT_ASSISTANT_DEDUPE_WINDOW_SECONDS = 90
_DEFAULT_MAX_ASSISTANT_RESPONSE_CHARS = 12000
_INVALID_TEXT_RESPONSES = {"none", "null", "undefined"}
_FSM_PAUSE_CONTEXT_KEYS = (
    "fsm_paused",
    "fsm_paused_state",
    "fsm_paused_next_field",
    "fsm_paused_lead_data",
    "fsm_paused_at",
)
_ACTIVE_REQUIRED_CAPTURE_FIELDS = {
    "name",
    "phone",
    "requirement",
}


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

    def replace(
            self,
            context_data: Mapping[str, Any] | None,
    ) -> dict[str, Any]:

        """
        Production-safe orchestration context merge.

        FIXES:
        ✔ prevents stale FSM overwrites
        ✔ preserves lead progression
        ✔ preserves valid lead_data
        ✔ prevents repeated name/phone asking
        ✔ protects paused FSM metadata
        ✔ prevents retry corruption
        ✔ safe partial updates
        ✔ async-safe merge behavior
        ✔ allows dynamic FSM progression
        ✔ prevents frozen next_field loops
        ✔ restores old conversational FSM behavior
        ✔ prevents existing CRM lead auto-hydration
        """

        if context_data:

            incoming = dict(context_data)

            # -------------------------------------------------
            # EXISTING CONTEXT
            # -------------------------------------------------

            existing_context = dict(
                self.context_data or {}
            )

            existing_lead_data = dict(
                existing_context.get(
                    "lead_data"
                )
                or {}
            )

            incoming_lead_data = dict(
                incoming.get(
                    "lead_data"
                )
                or {}
            )

            # -------------------------------------------------
            # SAFE LEAD DATA MERGE
            # -------------------------------------------------

            safe_incoming_lead_data = {
                k: v
                for k, v in incoming_lead_data.items()
                if v not in (
                    None,
                    "",
                    [],
                    {},
                )
            }

            # -------------------------------------------------
            # IMPORTANT:
            # During active conversational capture,
            # never hydrate old CRM identity fields.
            #
            # Restores old conversational behavior:
            # always ask name + phone naturally.
            # -------------------------------------------------

            current_next_field = incoming.get(
                "next_field"
            )

            active_capture_fields = {
                "name",
                "phone",
            }

            if current_next_field in active_capture_fields:
                protected_existing = {
                    k: v
                    for k, v in existing_lead_data.items()
                    if k not in {
                        "name",
                        "phone",
                    }
                }

                existing_lead_data = (
                    protected_existing
                )

            # -------------------------------------------------
            # SAFE UPDATE
            # -------------------------------------------------

            existing_lead_data.update(
                safe_incoming_lead_data
            )

            incoming["lead_data"] = (
                existing_lead_data
            )

            # -------------------------------------------------
            # IMPORTANT:
            # ONLY PROTECT TRUE PAUSE METADATA
            #
            # DO NOT protect:
            # - next_field
            # - retry_count
            # - validation_error
            #
            # These MUST evolve dynamically.
            # -------------------------------------------------

            PROTECTED_KEYS = {
                "captured_at",
            }

            # -------------------------------------------------
            # SAFE CONTEXT MERGE
            # -------------------------------------------------

            for key, value in incoming.items():

                # ---------------------------------------------
                # PROTECTED FSM METADATA
                # ---------------------------------------------

                if key in PROTECTED_KEYS:

                    existing_value = (
                        existing_context.get(key)
                    )

                    if existing_value not in (
                            None,
                            "",
                            [],
                            {},
                    ):
                        continue

                self.context_data[key] = value

        # -------------------------------------------------
        # SAFETY:
        # ENSURE lead_data EXISTS
        # -------------------------------------------------

        self.context_data.setdefault(
            "lead_data",
            {},
        )

        # -------------------------------------------------
        # SAFETY:
        # ENSURE lead_data IS DICT
        # -------------------------------------------------

        if not isinstance(
                self.context_data["lead_data"],
                dict,
        ):
            self.context_data["lead_data"] = {}

        # -------------------------------------------------
        # SAFETY:
        # VALIDATE next_field
        # -------------------------------------------------

        valid_next_fields = {
            "name",
            "phone",
            "requirement",
            "confirm",
            None,
        }

        next_field = self.context_data.get(
            "next_field"
        )

        if next_field not in valid_next_fields:
            self.context_data["next_field"] = (
                None
            )

        # -------------------------------------------------
        # SAFETY:
        # VALIDATE retry_count
        # -------------------------------------------------

        retry_count = self.context_data.get(
            "retry_count",
            0,
        )

        try:
            retry_count = int(retry_count)

        except Exception:
            retry_count = 0

        self.context_data["retry_count"] = (
            max(
                0,
                min(retry_count, 5),
            )
        )

        # -------------------------------------------------
        # PERSIST
        # -------------------------------------------------

        self.persist()

        return self.context_data
    def persist(self) -> None:
        """
        Production-safe orchestration persistence.

        FIXES:
        ✔ prevents stale context overwrite
        ✔ preserves latest FSM progression
        ✔ prevents lead_data corruption
        ✔ prevents repeated name asking
        ✔ prevents repeated phone asking
        ✔ merge-safe persistence
        ✔ concurrent webhook safer
        ✔ async orchestration safe
        """

        # -------------------------------------------------
        # LATEST SESSION CONTEXT
        # -------------------------------------------------

        latest_context = dict(
            getattr(
                self.session,
                "context_data",
                {},
            )
            or {}
        )

        # -------------------------------------------------
        # CURRENT ORCHESTRATION CONTEXT
        # -------------------------------------------------

        current_context = dict(
            self.context_data or {}
        )

        # -------------------------------------------------
        # SAFE lead_data MERGE
        # -------------------------------------------------

        latest_lead_data = dict(
            latest_context.get(
                "lead_data"
            )
            or {}
        )

        current_lead_data = dict(
            current_context.get(
                "lead_data"
            )
            or {}
        )

        latest_lead_data.update(
            {
                k: v
                for k, v in current_lead_data.items()
                if v not in (
                None,
                "",
                [],
                {},
            )
            }
        )

        latest_context["lead_data"] = (
            latest_lead_data
        )

        if not bool(current_context.get("fsm_paused")):
            for key in _FSM_PAUSE_CONTEXT_KEYS:
                latest_context.pop(key, None)

            if "fsm_paused" in current_context:
                latest_context["fsm_paused"] = False

        if not current_context.get("validation_error"):
            for key in (
                "validation_error",
                "last_invalid_value",
                "last_requested_field",
            ):
                latest_context.pop(key, None)

        # -------------------------------------------------
        # SAFE CONTEXT MERGE
        #
        # IMPORTANT:
        # Current runtime state wins.
        # -------------------------------------------------

        for key, value in current_context.items():

            if key == "lead_data":
                continue

            latest_context[key] = value

        # -------------------------------------------------
        # FINAL ASSIGNMENT
        # -------------------------------------------------

        self.session.context_data = (
            latest_context
        )

        self.context_data = (
            latest_context
        )

    async def flush(
            self,
            db: AsyncSession,
    ) -> None:
        """
        Production-safe async flush.

        FIXES:
        ✔ prevents stale in-memory context
        ✔ keeps ORM/session synchronized
        ✔ safer async persistence
        ✔ safer webhook concurrency
        ✔ safer FSM progression persistence
        """

        # -------------------------------------------------
        # PERSIST LATEST CONTEXT
        # -------------------------------------------------

        self.persist()

        # -------------------------------------------------
        # DATABASE FLUSH
        # -------------------------------------------------

        await db.flush()

        # -------------------------------------------------
        # IMPORTANT:
        # RE-SYNC MEMORY STATE
        #
        # Prevent stale orchestration snapshots.
        # -------------------------------------------------

        self.context_data = dict(
            getattr(
                self.session,
                "context_data",
                {},
            )
            or {}
        )


@dataclass(slots=True)
class FSMStageResult:
    lead_just_captured: bool
    fsm_paused_for_retrieval: bool
    returned_fsm_priority_response: bool = False
    lead_capture_result: LeadCaptureResult | None = None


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


def _has_pause_metadata(
    context_data: Mapping[str, Any] | None,
) -> bool:
    data = context_data if isinstance(context_data, Mapping) else {}
    return any(bool(data.get(key)) for key in _FSM_PAUSE_CONTEXT_KEYS)


def _is_authoritatively_paused(
    state: OrchestrationState,
) -> bool:
    return (
        _coerce_fsm_state(state.session.lead_fsm_state)
        == LeadFSMState.paused
        and bool(state.context_data.get("fsm_paused"))
    )


def _clear_stale_pause_metadata(
    state: OrchestrationState,
    *,
    reason: str,
    client_id: str | None = None,
    session_id: str | None = None,
) -> bool:
    if not _has_pause_metadata(state.context_data):
        return False

    for key in _FSM_PAUSE_CONTEXT_KEYS:
        state.context_data.pop(key, None)

    state.context_data["fsm_paused"] = False
    state.persist()

    logger.warning(
        "fsm_stale_pause_metadata_cleared",
        extra=_log_extra(
            client_id=client_id,
            session_id=session_id,
            reason=reason,
            fsm_state=getattr(
                _coerce_fsm_state(state.session.lead_fsm_state),
                "value",
                state.session.lead_fsm_state,
            ),
            next_field=state.context_data.get("next_field"),
        ),
    )

    return True


def _clear_invalid_active_capture_validation(
    state: OrchestrationState,
    *,
    required_fields: Sequence[str] | None = None,
    client_id: str | None = None,
    session_id: str | None = None,
) -> bool:
    next_field = state.context_data.get("next_field")
    if next_field not in _ACTIVE_REQUIRED_CAPTURE_FIELDS:
        return False

    lead_data = state.context_data.get("lead_data")
    if not isinstance(lead_data, Mapping):
        return False

    if not str(lead_data.get(next_field, "") or "").strip():
        return False

    stale_error = state.context_data.get("validation_error")
    stale_retry_count = state.context_data.get("retry_count")

    state.context_data["retry_count"] = 0
    state.context_data.pop("validation_error", None)
    state.context_data.pop("last_invalid_value", None)
    state.context_data.pop("last_requested_field", None)
    # -------------------------------------------------
    # CONVERSATIONAL ORDER
    # IMPORTANT:
    # Preserve natural human sequencing
    # -------------------------------------------------

    conversation_order = [
        "name",
        "phone",
        "requirement",
    ]

    remaining_missing = [
        field
        for field in conversation_order
        if field in list(required_fields or [])
           and not str(
            lead_data.get(
                field,
                "",
            ) or ""
        ).strip()
    ]

    # -------------------------------------------------
    # SAFE CONVERSATIONAL RESTART
    # -------------------------------------------------

    state.context_data["next_field"] = (
        remaining_missing[0]
        if remaining_missing
        else "name"
    )

    logger.warning(
        "fsm_stale_validation_state_cleared",
        extra=_log_extra(
            client_id=client_id,
            session_id=session_id,
            field=next_field,
            validation_error=stale_error,
            retry_count=stale_retry_count,
        ),
    )

    return True


def _clear_paused_fsm_context(
    context_data: dict[str, Any],
) -> dict[str, Any]:

    context_data["fsm_paused"] = False

    for key in _FSM_PAUSE_CONTEXT_KEYS:
        if key != "fsm_paused":
            context_data.pop(key, None)

    context_data.pop(
        "next_field",
        None,
    )

    context_data.pop(
        "validation_error",
        None,
    )

    context_data.pop(
        "retry_count",
        None,
    )

    return context_data

def _append_once(
    text: str,
    addition: str,
) -> str:

    base = str(text or "").strip()
    suffix = str(addition or "").strip()

    # -------------------------------------------------
    # EMPTY SAFETY
    # -------------------------------------------------

    if not suffix:
        return base

    if not base:
        return suffix

    # -------------------------------------------------
    # NORMALIZATION
    # -------------------------------------------------

    def _normalize(value: str) -> str:

        normalized = re.sub(
            r"[^\w\s]",
            "",
            value.lower(),
        )

        normalized = re.sub(
            r"\s+",
            " ",
            normalized,
        ).strip()

        return normalized

    normalized_base = _normalize(base)
    normalized_suffix = _normalize(suffix)

    # -------------------------------------------------
    # EXACT / SEMANTIC DUPLICATE PROTECTION
    # -------------------------------------------------

    if (
        normalized_suffix
        and normalized_suffix in normalized_base
    ):
        return base

    # -------------------------------------------------
    # LAST LINE DUPLICATE PROTECTION
    # -------------------------------------------------

    base_lines = [
        line.strip()
        for line in base.splitlines()
        if line.strip()
    ]

    if base_lines:

        last_line = base_lines[-1]

        normalized_last_line = _normalize(
            last_line
        )

        if (
            normalized_suffix
            == normalized_last_line
        ):
            return base

    # -------------------------------------------------
    # CTA DUPLICATE PROTECTION
    # -------------------------------------------------

    cta_patterns = [
        r"connect.*immediately",
        r"talk.*sales",
        r"contact.*team",
        r"call.*us",
        r"reach.*out",
        r"sales.*team",
        r"connect.*team",
    ]

    suffix_has_cta = any(
        re.search(
            pattern,
            normalized_suffix,
        )
        for pattern in cta_patterns
    )

    base_has_cta = any(
        re.search(
            pattern,
            normalized_base,
        )
        for pattern in cta_patterns
    )

    # Prevent duplicate CTA append
    if suffix_has_cta and base_has_cta:
        return base

    # -------------------------------------------------
    # DUPLICATE ENDING PROTECTION
    # -------------------------------------------------

    normalized_base_tail = _normalize(
        base[-300:]
    )

    if (
        normalized_suffix
        and normalized_suffix
        in normalized_base_tail
    ):
        return base

    # -------------------------------------------------
    # WHITESPACE CLEANUP
    # -------------------------------------------------

    base = re.sub(
        r"\n{3,}",
        "\n\n",
        base,
    ).strip()

    suffix = re.sub(
        r"\n{3,}",
        "\n\n",
        suffix,
    ).strip()

    # -------------------------------------------------
    # SAFE APPEND
    # -------------------------------------------------

    combined = (
        f"{base}\n\n{suffix}"
    )

    combined = re.sub(
        r"\n{3,}",
        "\n\n",
        combined,
    ).strip()

    # -------------------------------------------------
    # FINAL DUPLICATE SAFETY
    # -------------------------------------------------

    combined_lines = [
        line.strip()
        for line in combined.splitlines()
        if line.strip()
    ]

    deduped_lines: list[str] = []

    seen_normalized: set[str] = set()

    for line in combined_lines:

        normalized_line = _normalize(
            line
        )

        if (
            normalized_line
            and normalized_line
            not in seen_normalized
        ):

            deduped_lines.append(
                line
            )

            seen_normalized.add(
                normalized_line
            )

    final_text = "\n".join(
        deduped_lines
    ).strip()

    return final_text

def _truncate_text(
    text: Any,
    max_chars: int,
) -> str:

    # -------------------------------------------------
    # TYPE SAFETY
    # -------------------------------------------------

    value = (
        ""
        if text is None
        else str(text)
    )

    # -------------------------------------------------
    # SAFE LIMIT
    # -------------------------------------------------

    safe_max_chars = max(
        16,
        int(max_chars or 0),
    )

    # -------------------------------------------------
    # PRESERVE MULTILINE FORMATTING
    # -------------------------------------------------

    value = re.sub(
        r"[ \t]+",
        " ",
        value,
    )

    value = re.sub(
        r"\n{3,}",
        "\n\n",
        value,
    ).strip()

    # -------------------------------------------------
    # SHORT ENOUGH
    # -------------------------------------------------

    if len(value) <= safe_max_chars:
        return value

    # -------------------------------------------------
    # SAFE TRUNCATION WINDOW
    # -------------------------------------------------

    truncate_limit = max(
        0,
        safe_max_chars - 3,
    )

    truncated = value[
        :truncate_limit
    ].rstrip()

    # -------------------------------------------------
    # AVOID MID-WORD CUTTING
    # -------------------------------------------------

    last_space = truncated.rfind(" ")

    if (
        last_space >= 40
        and (
            truncate_limit
            - last_space
        ) <= 20
    ):
        truncated = truncated[
            :last_space
        ].rstrip()

    # -------------------------------------------------
    # REMOVE BROKEN TRAILING SYMBOLS
    # -------------------------------------------------

    truncated = re.sub(
        r"[\s\-,:;|/\\]+$",
        "",
        truncated,
    ).rstrip()

    # -------------------------------------------------
    # FINAL SAFETY
    # -------------------------------------------------

    if not truncated:
        return "..."

    return truncated + "..."
def _stable_request_fingerprint(
    *,
    client_id: str,
    session_external_id: str,
    channel: ChannelEnum,
    clean_message: str,
    platform_message_id: str | None = None,
) -> str:
    """
    Production-safe conversational fingerprint.

    FIXES:
    ✔ prevents Telegram duplicate webhook issues
    ✔ preserves legitimate repeated FSM replies
    ✔ multilingual safe
    ✔ stable normalization
    ✔ avoids conversational deadlocks
    ✔ async-safe
    ✔ webhook retry safe
    ✔ prevents replay collisions
    ✔ avoids permanent message suppression
    ✔ prevents repeated name/phone loops
    ✔ preserves phone number formatting safety
    ✔ prevents stale replay bucket corruption
    """

    # -------------------------------------------------
    # TELEGRAM / PLATFORM MESSAGE ID PRIORITY
    #
    # IMPORTANT:
    # Platform IDs provide strongest replay safety.
    # -------------------------------------------------

    if platform_message_id:

        raw = "\x1f".join(
            [
                str(client_id or "")
                .strip()
                .casefold(),

                str(session_external_id or "")
                .strip()
                .casefold(),

                str(
                    getattr(
                        channel,
                        "value",
                        channel,
                    )
                    or ""
                )
                .strip()
                .casefold(),

                str(platform_message_id)
                .strip(),
            ]
        )

        return hashlib.sha256(
            raw.encode("utf-8")
        ).hexdigest()

    # -------------------------------------------------
    # RAW MESSAGE NORMALIZATION
    # -------------------------------------------------

    normalized_message = unicodedata.normalize(
        "NFKC",
        str(clean_message or ""),
    )

    normalized_message = (
        normalized_message.casefold()
    )

    # -------------------------------------------------
    # REMOVE CONTROL CHARACTERS
    # -------------------------------------------------

    normalized_message = "".join(
        ch
        for ch in normalized_message
        if (
            unicodedata.category(ch)[0]
            != "C"
            or ch in "\n\t "
        )
    )

    # -------------------------------------------------
    # NORMALIZE WHITESPACE
    # -------------------------------------------------

    normalized_message = re.sub(
        r"\s+",
        " ",
        normalized_message,
    ).strip()

    # -------------------------------------------------
    # IMPORTANT:
    # KEEP PHONE SYMBOLS
    #
    # Prevent:
    # +91 9912897433
    # 99128-97433
    # 99128 97433
    #
    # from collapsing incorrectly.
    # -------------------------------------------------

    normalized_message = re.sub(
        r"[^\w\s\+\-\(\)]",
        "",
        normalized_message,
    )

    # -------------------------------------------------
    # FINAL WHITESPACE NORMALIZATION
    # -------------------------------------------------

    normalized_message = re.sub(
        r"\s+",
        " ",
        normalized_message,
    ).strip()

    # -------------------------------------------------
    # EMPTY MESSAGE SAFETY
    # -------------------------------------------------

    if not normalized_message:

        normalized_message = (
            SAFE_FALLBACK_MESSAGE.casefold()
        )

    # -------------------------------------------------
    # NORMALIZED IDENTIFIERS
    # -------------------------------------------------

    normalized_client_id = str(
        client_id or ""
    ).strip().casefold()

    normalized_session_id = str(
        session_external_id or ""
    ).strip().casefold()

    normalized_channel = str(
        getattr(
            channel,
            "value",
            channel,
        )
        or ""
    ).strip().casefold()

    # -------------------------------------------------
    # IMPORTANT:
    # NO TIME BUCKETS
    #
    # Time buckets caused:
    # - repeated name asking
    # - repeated phone asking
    # - skipped FSM transitions
    # - replay collisions
    # - webhook dedupe corruption
    #
    # Message content itself is enough fallback.
    # -------------------------------------------------

    raw = "\x1f".join(
        [
            normalized_client_id,
            normalized_session_id,
            normalized_channel,
            normalized_message,
        ]
    )

    # -------------------------------------------------
    # FINAL HASH
    # -------------------------------------------------

    return hashlib.sha256(
        raw.encode("utf-8")
    ).hexdigest()

def _settings_int(name: str, default: int) -> int:
    try:
        configured = getattr(get_settings(), name, None)
        if configured is None:
            configured = os.environ.get(name)
        value = int(configured or default)
    except (TypeError, ValueError):
        return default
    return max(1, value)


def _is_replay_duplicate(
    *,
    context_data: Mapping[str, Any],
    request_fingerprint: str,
    replay_window_seconds: int,
    now: datetime,
) -> tuple[bool, float | None]:
    last_fingerprint = str(context_data.get("last_request_fingerprint") or "").strip()
    if not last_fingerprint or last_fingerprint != request_fingerprint:
        return False, None

    last_seen_at = _parse_datetime(
        str(context_data.get("last_request_fingerprint_at") or "")
    )
    if not last_seen_at:
        return False, None

    age_seconds = max(0.0, (now - last_seen_at).total_seconds())
    return age_seconds <= replay_window_seconds, age_seconds


def _coerce_valid_intent(value: Any, *, fallback: str = "general") -> str:
    if not isinstance(value, str):
        return fallback
    intent = value.strip()
    if not intent or intent.lower() in _INVALID_TEXT_RESPONSES:
        return fallback
    return intent


def _coerce_confidence(value: Any) -> float:
    try:
        return max(0.0, min(1.0, float(value or 0.0)))
    except (TypeError, ValueError):
        return 0.0

def _sanitize_assistant_text(
    value: Any,
    *,
    fallback: str,
    max_chars: int,
) -> str:

    # -------------------------------------------------
    # TYPE SAFETY
    # -------------------------------------------------

    if not isinstance(
        value,
        str,
    ):
        value = (
            ""
            if value is None
            else str(value)
        )

    text = value.strip()

    # -------------------------------------------------
    # UNICODE NORMALIZATION
    # -------------------------------------------------

    text = unicodedata.normalize(
        "NFKC",
        text,
    )

    # -------------------------------------------------
    # REMOVE INVISIBLE / CONTROL CHARS
    # -------------------------------------------------

    text = "".join(
        ch
        for ch in text
        if unicodedata.category(ch)[0]
        != "C"
        or ch in "\n\t"
    )

    # -------------------------------------------------
    # NORMALIZE WHITESPACE
    # Preserve multiline formatting
    # -------------------------------------------------

    text = re.sub(
        r"[ \t]+",
        " ",
        text,
    )

    text = re.sub(
        r"\n{3,}",
        "\n\n",
        text,
    ).strip()

    # -------------------------------------------------
    # REMOVE RUNAWAY PUNCTUATION
    # -------------------------------------------------

    text = re.sub(
        r"([!?.,])\1{3,}",
        r"\1\1",
        text,
    )

    # -------------------------------------------------
    # REMOVE REPEATED CTA FRAGMENTS
    # -------------------------------------------------

    repeated_cta_patterns = [
        r"(connect you immediately)(.*\1)+",
        r"(contact our team)(.*\1)+",
        r"(talk to sales)(.*\1)+",
    ]

    for pattern in repeated_cta_patterns:

        text = re.sub(
            pattern,
            r"\1",
            text,
            flags=re.IGNORECASE,
        )

    # -------------------------------------------------
    # EMPTY / INVALID SAFETY
    # -------------------------------------------------

    if (
        not text
        or text.lower()
        in _INVALID_TEXT_RESPONSES
    ):
        text = fallback

    # -------------------------------------------------
    # FINAL LENGTH PROTECTION
    # -------------------------------------------------

    text = _truncate_text(
        text,
        max_chars,
    ).strip()

    # -------------------------------------------------
    # FINAL FALLBACK SAFETY
    # -------------------------------------------------

    if not text:
        text = fallback

    return text

async def _commit_shielded(db: AsyncSession) -> None:
    await asyncio.shield(db.commit())


async def _rollback_shielded(db: AsyncSession) -> None:
    await asyncio.shield(db.rollback())

async def _add_assistant_message_once(
    db: AsyncSession,
    *,
    session_id: str,
    assistant_text: str,
    request_fingerprint: str,
    stage: str,
    dedupe_window_seconds: int,
    max_chars: int,
    allow_content_dedupe: bool = True,
) -> bool:
    """
    Production-safe assistant persistence.

    FIXES:
    ✔ prevents FSM prompt suppression
    ✔ preserves replay protection
    ✔ allows repeated FSM prompts
    ✔ prevents semantic duplicate corruption
    ✔ webhook replay safe
    ✔ retry-safe conversational flow
    ✔ multilingual safe
    ✔ async-safe persistence
    """

    # -------------------------------------------------
    # SANITIZATION
    # -------------------------------------------------

    sanitized_text = _sanitize_assistant_text(
        assistant_text,
        fallback=SAFE_FALLBACK_MESSAGE,
        max_chars=max_chars,
    )

    sanitized_text = re.sub(
        r"\n{3,}",
        "\n\n",
        sanitized_text,
    ).strip()

    normalized_text = re.sub(
        r"[^\w\s]",
        "",
        sanitized_text.lower(),
    )

    normalized_text = re.sub(
        r"\s+",
        " ",
        normalized_text,
    ).strip()

    normalized_fingerprint = re.sub(
        r"\s+",
        " ",
        str(
            request_fingerprint or ""
        ).strip().lower(),
    )

    normalized_stage = str(
        stage or "unknown"
    ).strip().lower()

    now = datetime.now(
        timezone.utc
    )

    cutoff = now - timedelta(
        seconds=dedupe_window_seconds
    )

    # -------------------------------------------------
    # IMPORTANT:
    # DISABLE CONTENT DEDUPE FOR FSM STAGES
    # -------------------------------------------------

    FSM_STAGES = {
        "fsm",
        "lead_fsm",
        "lead_capture",
        "fsm_collecting",
        "fsm_confirming",
    }

    if normalized_stage in FSM_STAGES:

        allow_content_dedupe = False

    # -------------------------------------------------
    # CONTENT HASH
    # -------------------------------------------------

    text_hash = hashlib.sha256(
        normalized_text.encode(
            "utf-8"
        )
    ).hexdigest()

    # -------------------------------------------------
    # IDEMPOTENCY KEY
    # -------------------------------------------------

    idempotency_source = "\x1f".join(
        [
            session_id,
            normalized_fingerprint,
            normalized_stage,
            text_hash,
        ]
    )

    idempotency_key = hashlib.sha256(
        idempotency_source.encode(
            "utf-8"
        )
    ).hexdigest()

    # -------------------------------------------------
    # PRIMARY IDEMPOTENCY CHECK
    # -------------------------------------------------

    existing_message_id = (
        await db.execute(
            select(ChatMessage.id)
            .where(
                ChatMessage.idempotency_key
                == idempotency_key
            )
            .limit(1),
            execution_options={
                "compiled_cache": None
            },
        )
    ).scalar_one_or_none()

    if existing_message_id is not None:

        logger.info(
            "assistant_message_duplicate_skipped",
            extra=_log_extra(
                session_id=session_id,
                stage=normalized_stage,
                fingerprint=(
                    normalized_fingerprint[:12]
                ),
            ),
        )

        return False

    # -------------------------------------------------
    # SECONDARY CONTENT DEDUPE
    #
    # NEVER RUN FOR FSM STAGES
    # -------------------------------------------------

    if allow_content_dedupe:

        recent_messages = (
            await db.execute(
                select(
                    ChatMessage.id,
                    ChatMessage.content,
                )
                .where(
                    ChatMessage.session_id
                    == session_id,
                    ChatMessage.role
                    == MessageRole.assistant,
                    ChatMessage.created_at
                    >= cutoff,
                )
                .order_by(
                    ChatMessage.id.desc()
                )
                .limit(10)
            )
        ).all()

        for (
            existing_id,
            existing_content,
        ) in recent_messages:

            existing_normalized = re.sub(
                r"[^\w\s]",
                "",
                str(
                    existing_content or ""
                ).lower(),
            )

            existing_normalized = re.sub(
                r"\s+",
                " ",
                existing_normalized,
            ).strip()

            # -----------------------------------------
            # EXACT DUPLICATE
            # -----------------------------------------

            if (
                existing_normalized
                == normalized_text
            ):

                logger.info(
                    "assistant_message_content_duplicate_skipped",
                    extra=_log_extra(
                        session_id=session_id,
                        stage=normalized_stage,
                        fingerprint=(
                            normalized_fingerprint[:12]
                        ),
                        existing_id=str(
                            existing_id
                        ),
                    ),
                )

                return False

            # -----------------------------------------
            # SEMANTIC CONTAINMENT
            # -----------------------------------------

            if (
                normalized_text
                and (
                    normalized_text
                    in existing_normalized
                    or existing_normalized
                    in normalized_text
                )
            ):

                logger.info(
                    "assistant_message_semantic_duplicate_skipped",
                    extra=_log_extra(
                        session_id=session_id,
                        stage=normalized_stage,
                        fingerprint=(
                            normalized_fingerprint[:12]
                        ),
                        existing_id=str(
                            existing_id
                        ),
                    ),
                )

                return False

    # -------------------------------------------------
    # DATABASE INSERT
    # -------------------------------------------------

    try:

        async with db.begin_nested():

            db.add(
                ChatMessage(
                    session_id=session_id,
                    role=MessageRole.assistant,
                    content=sanitized_text,
                    tokens_used=token_count(
                        sanitized_text
                    ),
                    created_at=now,
                    idempotency_key=(
                        idempotency_key
                    ),
                )
            )

            await db.flush()

    # -------------------------------------------------
    # RACE CONDITION SAFETY
    # -------------------------------------------------

    except IntegrityError as exc:

        logger.warning(
            "assistant_message_duplicate_blocked",
            extra=_log_extra(
                session_id=session_id,
                stage=normalized_stage,
                fingerprint=(
                    normalized_fingerprint[:12]
                ),
                error_type=type(
                    exc
                ).__name__,
            ),
        )

        return False

    # -------------------------------------------------
    # DATABASE FAILURE
    # -------------------------------------------------

    except SQLAlchemyError as exc:

        logger.exception(
            "assistant_message_persistence_failed",
            extra=_log_extra(
                session_id=session_id,
                stage=normalized_stage,
                fingerprint=(
                    normalized_fingerprint[:12]
                ),
                error_type=type(
                    exc
                ).__name__,
            ),
        )

        raise

    # -------------------------------------------------
    # SUCCESS LOGGING
    # -------------------------------------------------

    logger.info(
        "assistant_message_persisted",
        extra=_log_extra(
            session_id=session_id,
            stage=normalized_stage,
            fingerprint=(
                normalized_fingerprint[:12]
            ),
            idempotency_key=(
                idempotency_key[:16]
            ),
            allow_content_dedupe=(
                allow_content_dedupe
            ),
        ),
    )

    return True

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
            *_FSM_PAUSE_CONTEXT_KEYS,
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
    """
    Production-safe retrieval suppression.

    PURPOSE:
    Prevent retrieval/RAG execution ONLY during
    active lead collection states.

    IMPORTANT FIX:
    Retrieval MUST be allowed when FSM is paused
    for interruption handling.

    FIXES:
    ✔ allows retrieval during paused FSM interruption
    ✔ prevents mixed FSM + RAG responses
    ✔ prevents hallucinated continuation
    ✔ prevents query contamination
    ✔ stabilizes interruption handling
    ✔ preserves lead progression
    ✔ improves company/service information retrieval
    """

    logger.info(
        "retrieval_skip_decision_started",
        extra=_log_extra(
            is_noise_guard=is_noise_guard,
            final_intent=final_intent,
            current_fsm_state=getattr(
                current_fsm_state,
                "value",
                str(current_fsm_state),
            ),
            previous_fsm_state=getattr(
                previous_fsm_state,
                "value",
                str(previous_fsm_state),
            ),
            fsm_paused_for_retrieval=fsm_paused_for_retrieval,
        ),
    )

    # ---------------------------------------------------------
    # NOISE / DIRECT LEAD FLOW
    # ---------------------------------------------------------

    if (
        is_noise_guard
        or final_intent == "lead_capture"
    ):

        logger.info(
            "retrieval_skipped_noise_or_lead_capture",
            extra=_log_extra(
                final_intent=final_intent,
                is_noise_guard=is_noise_guard,
            ),
        )

        return True

    # ---------------------------------------------------------
    # ACTIVE FSM STATES
    # ---------------------------------------------------------
    # IMPORTANT:
    # DO NOT block paused state here.
    #
    # Paused FSM exists specifically to allow
    # retrieval interruptions.
    # ---------------------------------------------------------

    if current_fsm_state in {
        LeadFSMState.collecting,
        LeadFSMState.confirming,
    }:

        logger.info(
            "retrieval_skipped_active_fsm",
            extra=_log_extra(
                current_fsm_state=current_fsm_state.value,
            ),
        )

        return True

    # ---------------------------------------------------------
    # PREVIOUS FSM CONTINUITY GUARD
    # ---------------------------------------------------------
    # Prevent accidental retrieval continuation
    # unless explicitly paused for interruption.
    # ---------------------------------------------------------

    if previous_fsm_state in {
        LeadFSMState.collecting,
        LeadFSMState.confirming,
    }:

        if not fsm_paused_for_retrieval:

            logger.info(
                "retrieval_skipped_previous_fsm_continuity",
                extra=_log_extra(
                    previous_fsm_state=previous_fsm_state.value,
                    fsm_paused_for_retrieval=fsm_paused_for_retrieval,
                ),
            )

            return True

    # ---------------------------------------------------------
    # PAUSED FSM INTERRUPTION MODE
    # ---------------------------------------------------------
    # Explicitly ALLOW retrieval while paused.
    # ---------------------------------------------------------

    if (
        current_fsm_state == LeadFSMState.paused
        and fsm_paused_for_retrieval
    ):

        logger.info(
            "retrieval_allowed_paused_interruption",
            extra=_log_extra(
                current_fsm_state=current_fsm_state.value,
            ),
        )

        return False

    # ---------------------------------------------------------
    # DEFAULT
    # ---------------------------------------------------------

    logger.info(
        "retrieval_allowed",
        extra=_log_extra(
            final_intent=final_intent,
            current_fsm_state=getattr(
                current_fsm_state,
                "value",
                str(current_fsm_state),
            ),
        ),
    )

    return False

async def _persist_user_message(
    db: AsyncSession,
    *,
    session_id: str,
    clean_message: str,
    request_fingerprint: str,
) -> ChatMessage:
    """
    Production-safe user message persistence.

    FIXES:
    ✔ prevents duplicate webhook replay
    ✔ prevents repeated FSM execution
    ✔ preserves legitimate repeated conversations
    ✔ race-condition safe
    ✔ multilingual safe
    ✔ avoids repeated lead prompts
    ✔ async-safe persistence
    """

    # -------------------------------------------------
    # RAW INPUT
    # -------------------------------------------------

    raw_message = str(
        clean_message or ""
    ).strip()

    if not raw_message:
        raw_message = (
            SAFE_FALLBACK_MESSAGE
        )

    # -------------------------------------------------
    # NORMALIZATION
    # -------------------------------------------------

    normalized_message = unicodedata.normalize(
        "NFKC",
        raw_message,
    )

    normalized_message = re.sub(
        r"\s+",
        " ",
        normalized_message,
    ).strip()

    normalized_message = re.sub(
        r"[^\w\s]",
        "",
        normalized_message.lower(),
    )

    normalized_message = re.sub(
        r"\s+",
        " ",
        normalized_message,
    ).strip()

    normalized_fingerprint = re.sub(
        r"\s+",
        " ",
        str(
            request_fingerprint or ""
        ).strip().lower(),
    )

    # -------------------------------------------------
    # SAFE FALLBACK
    # -------------------------------------------------

    if not normalized_message:

        normalized_message = re.sub(
            r"[^\w\s]",
            "",
            SAFE_FALLBACK_MESSAGE.lower(),
        )

    # -------------------------------------------------
    # IDEMPOTENCY KEY
    # -------------------------------------------------

    idempotency_source = "\x1f".join(
        [
            "user_message",
            session_id,
            normalized_fingerprint,
        ]
    )

    idempotency_key = hashlib.sha256(
        idempotency_source.encode(
            "utf-8"
        )
    ).hexdigest()

    # -------------------------------------------------
    # PRIMARY DUPLICATE CHECK
    # -------------------------------------------------

    try:

        existing_message = (
            await db.execute(
                select(ChatMessage)
                .where(
                    ChatMessage.idempotency_key
                    == idempotency_key
                )
                .limit(1),
                execution_options={
                    "compiled_cache": None
                },
            )
        ).scalars().first()

    except SQLAlchemyError as exc:

        logger.exception(
            "user_message_lookup_failed",
            extra=_log_extra(
                session_id=session_id,
                error_type=type(
                    exc
                ).__name__,
            ),
        )

        raise

    # -------------------------------------------------
    # DUPLICATE REPLAY DETECTED
    # -------------------------------------------------

    if existing_message is not None:

        logger.info(
            "duplicate_user_message_allowed",
            extra=_log_extra(
                session_id=session_id,
                fingerprint=(
                    normalized_fingerprint[:12]
                ),
                existing_message_id=(
                    existing_message.id
                ),
            ),
        )

    else:

        logger.info(
            "user_message_new",
            extra=_log_extra(
                session_id=session_id,
                fingerprint=(
                    normalized_fingerprint[:12]
                ),
            ),
        )

    # -------------------------------------------------
    # DATABASE INSERT
    # -------------------------------------------------

    try:

        async with db.begin_nested():

            user_message = ChatMessage(
                session_id=session_id,
                role=MessageRole.user,
                content=raw_message,
                tokens_used=token_count(
                    raw_message
                ),
                created_at=datetime.now(
                    timezone.utc
                ),
                idempotency_key=(
                    idempotency_key
                ),
            )

            db.add(user_message)

            await db.flush()

            logger.info(
                "user_message_persisted",
                extra=_log_extra(
                    session_id=session_id,
                    message_id=user_message.id,
                    fingerprint=(
                        normalized_fingerprint[:12]
                    ),
                ),
            )

            return user_message

    # -------------------------------------------------
    # RACE CONDITION SAFETY
    # -------------------------------------------------

    except IntegrityError as exc:

        logger.warning(
            "duplicate_user_message_blocked",
            extra=_log_extra(
                session_id=session_id,
                fingerprint=(
                    normalized_fingerprint[:12]
                ),
                error_type=type(
                    exc
                ).__name__,
            ),
        )

        existing_message = (
            await db.execute(
                select(ChatMessage)
                .where(
                    ChatMessage.idempotency_key
                    == idempotency_key
                )
                .limit(1)
            )
        ).scalars().first()

        if existing_message:
            return existing_message

        raise

    # -------------------------------------------------
    # DATABASE FAILURE
    # -------------------------------------------------

    except SQLAlchemyError as exc:

        logger.exception(
            "user_message_persistence_failed",
            extra=_log_extra(
                session_id=session_id,
                fingerprint=(
                    normalized_fingerprint[:12]
                ),
                error_type=type(
                    exc
                ).__name__,
            ),
        )

        raise

async def _expire_paused_fsm_if_needed(
    db: AsyncSession,
    *,
    state: OrchestrationState,
    client_id: str,
    session_id: str,
) -> None:
    """
    Production-safe paused FSM expiration handler.

    FIXES:
    ✔ prevents MissingGreenlet
    ✔ avoids lazy-loading after rollback
    ✔ async-session safe
    ✔ FSM-safe state handling
    ✔ safe context reset
    ✔ rollback-safe logging
    ✔ preserves lead identity
    ✔ prevents repeated name asking
    ✔ prevents repeated phone asking
    ✔ CRM-safe pause expiration
    ✔ authoritative next_field recalculation
    """

    # -------------------------------------------------
    # SAFE FSM STATE EXTRACTION
    #
    # IMPORTANT:
    # Never repeatedly access ORM attributes
    # during async orchestration flow.
    # -------------------------------------------------

    try:

        current_fsm_state = _coerce_fsm_state(
            getattr(
                state.session,
                "lead_fsm_state",
                LeadFSMState.idle,
            )
        )

    except Exception as exc:

        logger.exception(
            "fsm_state_access_failed",
            extra=_log_extra(
                client_id=client_id,
                session_id=session_id,
                error_type=type(exc).__name__,
            ),
        )

        return

    # -------------------------------------------------
    # FAST EXIT
    # -------------------------------------------------

    if current_fsm_state != LeadFSMState.paused:
        return

    if not state.context_data.get(
        "fsm_paused"
    ):
        return

    # -------------------------------------------------
    # PAUSE EXPIRATION CHECK
    # -------------------------------------------------

    pause_timeout_minutes = getattr(
        get_settings(),
        "FSM_PAUSE_TIMEOUT_MINUTES",
        30,
    )

    if not _is_fsm_pause_expired(
        state.context_data,
        pause_timeout_minutes,
    ):
        return

    # -------------------------------------------------
    # CLEAR PAUSED CONTEXT
    # -------------------------------------------------

    try:

        # -------------------------------------------------
        # PRESERVE EXISTING LEAD IDENTITY
        #
        # IMPORTANT:
        # Avoid repeated name/phone asking
        # after pause expiration.
        # -------------------------------------------------

        existing_lead_data = dict(
            state.context_data.get(
                "lead_data"
            )
            or {}
        )

        PRESERVED_FIELDS = {
            "name",
            "phone",
            "email",
        }

        safe_preserved = {
            k: v
            for k, v in existing_lead_data.items()
            if (
                k in PRESERVED_FIELDS
                and v not in (
                    None,
                    "",
                    [],
                    {},
                )
            )
        }

        # -------------------------------------------------
        # CLEAR PAUSED METADATA
        # -------------------------------------------------

        _clear_paused_fsm_context(
            state.context_data
        )

        # -------------------------------------------------
        # RESTORE SAFE IDENTITY
        # -------------------------------------------------

        state.context_data[
            "lead_data"
        ] = safe_preserved

        # -------------------------------------------------
        # SAFE CONVERSATIONAL RESTART
        #
        # IMPORTANT:
        # Runtime FSM now owns progression sequencing.
        #
        # After pause expiration:
        # restart naturally from conversational flow.
        # -------------------------------------------------

        state.context_data[
            "next_field"
        ] = "name"

        # -------------------------------------------------
        # RESET FSM STATE
        # -------------------------------------------------

        state.session.lead_fsm_state = (
            LeadFSMState.idle
        )

        # -------------------------------------------------
        # CLEAR VALIDATION STATE
        # -------------------------------------------------

        for key in (
            "validation_error",
            "retry_count",
            "last_invalid_value",
            "last_requested_field",
        ):

            state.context_data.pop(
                key,
                None,
            )

        await state.flush(db)

        logger.info(
            "fsm_pause_expired",
            extra=_log_extra(
                client_id=client_id,
                session_id=session_id,
                preserved_fields=list(
                    safe_preserved.keys()
                ),
                next_field=(
                    state.context_data.get(
                        "next_field"
                    ),
                ),
            ),
        )

    # -------------------------------------------------
    # DATABASE FAILURE
    # -------------------------------------------------

    except SQLAlchemyError as exc:

        logger.exception(
            "fsm_pause_expiration_failed",
            extra=_log_extra(
                client_id=client_id,
                session_id=session_id,
                error_type=type(
                    exc
                ).__name__,
            ),
        )

        raise

    # -------------------------------------------------
    # UNKNOWN FAILURE SAFETY
    # -------------------------------------------------

    except Exception as exc:

        logger.exception(
            "fsm_pause_expiration_unexpected_error",
            extra=_log_extra(
                client_id=client_id,
                session_id=session_id,
                error_type=type(
                    exc
                ).__name__,
            ),
        )

        raise
async def _pause_fsm_for_interruption(
    db: AsyncSession,
    *,
    state: OrchestrationState,
    final_intent: str,
    clean_message: str,
    client_id: str,
    session_id: str,
) -> bool:
    """
    Production-safe FSM interruption pause handler.

    FIXES:
    ✔ prevents phone capture interruption
    ✔ prevents repeated phone asking
    ✔ prevents repeated name asking
    ✔ prevents stale pause snapshots
    ✔ async-safe FSM pausing
    ✔ prevents interruption corruption
    ✔ protects active field collection
    """

    # -------------------------------------------------
    # SAFE FSM STATE COERCION
    # -------------------------------------------------

    current_fsm_state = _coerce_fsm_state(
        state.session.lead_fsm_state
    )

    state.session.lead_fsm_state = (
        current_fsm_state
    )

    # -------------------------------------------------
    # ONLY ACTIVE FSM STATES CAN PAUSE
    # -------------------------------------------------

    if current_fsm_state not in {
        LeadFSMState.collecting,
        LeadFSMState.confirming,
    }:
        return False

    _clear_stale_pause_metadata(
        state,
        reason="active_fsm_state",
        client_id=client_id,
        session_id=session_id,
    )

    # -------------------------------------------------
    # IMPORTANT:
    # NEVER PAUSE DURING ACTIVE
    # CRITICAL FIELD CAPTURE
    #
    # Prevents:
    # - repeated phone asking
    # - repeated name asking
    # - skipped extraction
    # - stale validation loops
    # -------------------------------------------------

    current_next_field = (
        state.context_data.get(
            "next_field"
        )
    )

    if current_next_field in _ACTIVE_REQUIRED_CAPTURE_FIELDS:

        logger.info(
            "fsm_pause_blocked_during_active_capture",
            extra=_log_extra(
                client_id=client_id,
                session_id=session_id,
                next_field=current_next_field,
            ),
        )

        _clear_stale_pause_metadata(
            state,
            reason="pause_blocked_active_capture",
            client_id=client_id,
            session_id=session_id,
        )

        return False

    # -------------------------------------------------
    # INTERRUPTION DETECTION
    # -------------------------------------------------

    if not is_fsm_interrupting_question(
        final_intent,
        clean_message,
    ):
        return False

    # -------------------------------------------------
    # SAFE LEAD SNAPSHOT
    # -------------------------------------------------

    current_lead_data = dict(
        state.context_data.get(
            "lead_data"
        )
        or {}
    )

    # -------------------------------------------------
    # REMOVE EMPTY/CORRUPTED VALUES
    # -------------------------------------------------

    current_lead_data = {
        k: v
        for k, v in current_lead_data.items()
        if v not in (
            None,
            "",
            [],
            {},
        )
    }

    # -------------------------------------------------
    # SAFE TRANSITION
    # -------------------------------------------------

    new_state, _ = await transition_fsm(
        db,
        FSMTransitionRequest(
            session=state.session,
            from_state=current_fsm_state,
            to_state=LeadFSMState.paused,
            event_type=(
                "lead_flow_paused_user_interruption"
            ),
            payload={
                "intent": final_intent,
            },
        ),
    )

    # -------------------------------------------------
    # ONLY MUTATE AFTER SUCCESSFUL TRANSITION
    # -------------------------------------------------

    state.session.lead_fsm_state = (
        new_state
    )

    # -------------------------------------------------
    # SAFE PAUSE SNAPSHOT
    # -------------------------------------------------

    state.context_data[
        "fsm_paused_state"
    ] = current_fsm_state.value

    state.context_data[
        "fsm_paused_next_field"
    ] = (
        str(current_next_field).strip()
        if current_next_field
        else None
    )

    state.context_data[
        "fsm_paused_lead_data"
    ] = current_lead_data

    state.context_data[
        "fsm_paused"
    ] = True

    state.context_data[
        "fsm_paused_at"
    ] = _utcnow_iso()

    # -------------------------------------------------
    # FLUSH
    # -------------------------------------------------

    await state.flush(db)

    # -------------------------------------------------
    # LOGGING
    # -------------------------------------------------

    logger.info(
        "fsm_paused",
        extra=_log_extra(
            client_id=client_id,
            session_id=session_id,
            intent=final_intent,
            paused_state=state.context_data.get(
                "fsm_paused_state"
            ),
            next_field=state.context_data.get(
                "fsm_paused_next_field"
            ),
            lead_data_keys=list(
                current_lead_data.keys()
            ),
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

    # ---------------------------------------------------------
    # CURRENT FSM STATE
    # ---------------------------------------------------------

    current_fsm_state = _coerce_fsm_state(
        state.session.lead_fsm_state
    )

    state.session.lead_fsm_state = (
        current_fsm_state
    )

    # ---------------------------------------------------------
    # ONLY RESUME PAUSED FSM
    # ---------------------------------------------------------

    if current_fsm_state != LeadFSMState.paused:
        return False

    # ---------------------------------------------------------
    # RESUME CANDIDATE VALIDATION
    # ---------------------------------------------------------

    if (
        not clean_message
        or not is_fsm_resume_candidate(
            clean_message
        )
    ):
        return False

    # ---------------------------------------------------------
    # DO NOT RESUME IF USER IS STILL ASKING
    # INTERRUPTION QUESTION
    # ---------------------------------------------------------

    if is_fsm_interrupting_question(
        final_intent,
        clean_message,
    ):
        return False

    # ---------------------------------------------------------
    # SAFE PAUSED SNAPSHOT
    # ---------------------------------------------------------

    paused_next_field = (
        state.context_data.get(
            "fsm_paused_next_field"
        )
    )

    paused_lead_data = dict(
        state.context_data.get(
            "fsm_paused_lead_data"
        )
        or {}
    )

    # ---------------------------------------------------------
    # TARGET RESUME STATE
    # ---------------------------------------------------------

    raw_paused_state = state.context_data.get(
        "fsm_paused_state",
        LeadFSMState.collecting.value,
    )

    target_state = _coerce_fsm_state(
        raw_paused_state
    )

    # ---------------------------------------------------------
    # CORRUPTED STATE DETECTION
    # ---------------------------------------------------------

    if str(raw_paused_state) != target_state.value:

        logger.warning(
            "invalid_paused_fsm_state",
            extra=_log_extra(
                client_id=client_id,
                session_id=session_id,
                raw_state=raw_paused_state,
                resolved_state=target_state.value,
            ),
        )

    # ---------------------------------------------------------
    # FSM TRANSITION
    # ---------------------------------------------------------

    new_state, transition_meta = await transition_fsm(
        db,
        FSMTransitionRequest(
            session=state.session,
            from_state=LeadFSMState.paused,
            to_state=target_state,
            event_type="lead_flow_resumed",
            payload={
                "intent": final_intent,
            },
        ),
    )

    # ---------------------------------------------------------
    # DEFENSIVE VALIDATION
    # ---------------------------------------------------------

    if not isinstance(
        new_state,
        LeadFSMState,
    ):
        raise ValueError(
            f"Invalid FSM state returned "
            f"from transition_fsm: {new_state}"
        )

    state.session.lead_fsm_state = (
        new_state
    )

    # ---------------------------------------------------------
    # EXISTING LEAD DATA
    # ---------------------------------------------------------

    existing_lead_data = dict(
        state.context_data.get(
            "lead_data"
        )
        or {}
    )

    # ---------------------------------------------------------
    # DEBUG VISIBILITY
    # ---------------------------------------------------------

    logger.warning(
        "FSM_RESUME_DEBUG",
        extra=_log_extra(
            client_id=client_id,
            session_id=session_id,
            paused_next_field=paused_next_field,
            paused_lead_data=paused_lead_data,
            existing_lead_data=existing_lead_data,
        ),
    )

    # ---------------------------------------------------------
    # SAFE FIELD FILTERING
    # ---------------------------------------------------------

    SAFE_LEAD_FIELDS = {
        "name",
        "phone",
        "email",
        "requirement",
    }

    clean_paused_data = {
        k: v
        for k, v in paused_lead_data.items()
        if (
            k in SAFE_LEAD_FIELDS
            and v not in (
                None,
                "",
                [],
                {},
            )
        )
    }

    # ---------------------------------------------------------
    # SAFE RESTORE
    # ---------------------------------------------------------

    existing_lead_data.update(
        clean_paused_data
    )

    # ---------------------------------------------------------
    # REMOVE EMPTY/CORRUPTED VALUES
    # ---------------------------------------------------------

    existing_lead_data = {
        k: v
        for k, v in existing_lead_data.items()
        if v not in (
            None,
            "",
            [],
            {},
        )
    }

    state.context_data["lead_data"] = (
        existing_lead_data
    )

    # ---------------------------------------------------------
    # IMPORTANT:
    # Runtime FSM now owns conversational progression.
    #
    # Orchestrator should ONLY restore snapshot state,
    # NOT recompute next_field or progression.
    # ---------------------------------------------------------

    valid_next_fields = {
        "name",
        "phone",
        "requirement",
        "confirm",
        None,
    }

    restored_next_field = (
        paused_next_field
        if paused_next_field
        in valid_next_fields
        else "name"
    )

    state.context_data[
        "next_field"
    ] = restored_next_field

    # ---------------------------------------------------------
    # DEBUG RESTORED FIELDS
    # ---------------------------------------------------------

    logger.warning(
        "FSM_RESUME_RESTORE",
        extra=_log_extra(
            client_id=client_id,
            session_id=session_id,
            restored_fields=list(
                clean_paused_data.keys()
            ),
            restored_next_field=(
                restored_next_field
            ),
            final_lead_data=existing_lead_data,
        ),
    )

    # ---------------------------------------------------------
    # CLEAR PAUSED METADATA
    # ONLY AFTER SUCCESSFUL RESTORE
    # ---------------------------------------------------------

    for key in (
        "fsm_paused",
        "fsm_paused_state",
        "fsm_paused_next_field",
        "fsm_paused_lead_data",
        "fsm_paused_at",
    ):

        state.context_data.pop(
            key,
            None,
        )

    # ---------------------------------------------------------
    # FLUSH
    # ---------------------------------------------------------

    await state.flush(db)

    # ---------------------------------------------------------
    # SUCCESS LOG
    # ---------------------------------------------------------

    logger.info(
        "fsm_resumed",
        extra=_log_extra(
            client_id=client_id,
            session_id=session_id,
            intent=final_intent,
            resumed_state=(
                state.session.lead_fsm_state.value
            ),
            next_field=state.context_data.get(
                "next_field"
            ),
            lead_data_keys=list(
                existing_lead_data.keys()
            ),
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

    current_fsm_state = _coerce_fsm_state(
        state.session.lead_fsm_state
    )

    state.session.lead_fsm_state = current_fsm_state

    if (
        not _is_authoritatively_paused(state)
        and _has_pause_metadata(state.context_data)
    ):
        _clear_stale_pause_metadata(
            state,
            reason="non_authoritative_pause_before_fsm",
            client_id=client_id,
            session_id=session_id,
        )

    if (
        current_fsm_state == LeadFSMState.paused
        and not bool(state.context_data.get("fsm_paused"))
    ):
        recovered_state = (
            LeadFSMState.collecting
            if (
                state.context_data.get("next_field")
                or state.context_data.get("lead_data")
            )
            else LeadFSMState.idle
        )

        try:
            transitioned_state, _ = await transition_fsm(
                db,
                FSMTransitionRequest(
                    session=state.session,
                    from_state=LeadFSMState.paused,
                    to_state=recovered_state,
                    event_type="fsm_non_authoritative_pause_repaired",
                    payload={
                        "next_field": state.context_data.get("next_field"),
                        "lead_data_keys": list(
                            (
                                state.context_data.get("lead_data")
                                if isinstance(
                                    state.context_data.get("lead_data"),
                                    Mapping,
                                )
                                else {}
                            ).keys()
                        ),
                    },
                ),
            )
            state.session.lead_fsm_state = transitioned_state
        except InvalidFSMTransitionError:
            state.session.lead_fsm_state = recovered_state

        logger.warning(
            "fsm_non_authoritative_pause_state_repaired",
            extra=_log_extra(
                client_id=client_id,
                session_id=session_id,
                recovered_state=recovered_state.value,
                next_field=state.context_data.get("next_field"),
            ),
        )

    fsm_paused_for_retrieval = (
        await _pause_fsm_for_interruption(
            db,
            state=state,
            final_intent=final_intent,
            clean_message=clean_message,
            client_id=client_id,
            session_id=session_id,
        )
    )

    if not fsm_paused_for_retrieval:

        resumed = (
            await _resume_paused_fsm_if_applicable(
                db,
                state=state,
                final_intent=final_intent,
                clean_message=clean_message,
                client_id=client_id,
                session_id=session_id,
            )
        )

        fsm_paused_for_retrieval = (
            _is_authoritatively_paused(state)
            and not resumed
        )

    current_fsm_state = _coerce_fsm_state(
        state.session.lead_fsm_state
    )

    if (
        current_fsm_state in {
            LeadFSMState.collecting,
            LeadFSMState.confirming,
        }
        and state.context_data.get("next_field")
        in _ACTIVE_REQUIRED_CAPTURE_FIELDS
        and fsm_paused_for_retrieval
    ):
        _clear_stale_pause_metadata(
            state,
            reason="active_capture_runtime_required",
            client_id=client_id,
            session_id=session_id,
        )
        fsm_paused_for_retrieval = False

    # ---------------------------------------------------------
    # PAUSED RETRIEVAL PROTECTION
    # ---------------------------------------------------------

    if fsm_paused_for_retrieval:

        logger.info(
            "fsm_processing_skipped_during_pause",
            extra=_log_extra(
                client_id=client_id,
                session_id=session_id,
            ),
        )

        await state.flush(db)

        return FSMStageResult(
            lead_just_captured=False,
            fsm_paused_for_retrieval=True,
            lead_capture_result=None,
            returned_fsm_priority_response=False,
        )

    normalized_message = (
        clean_message.casefold().strip()
    )

    # ---------------------------------------------------------
    # SOFT CTA CONSENT BRIDGE
    # ---------------------------------------------------------

    awaiting_soft_cta_consent = bool(
        state.context_data.get(
            "awaiting_soft_cta_consent"
        )
    )

    if (
        awaiting_soft_cta_consent
        and normalized_message
        in YES_CONFIRMATIONS
    ):

        logger.info(
            "soft_cta_consent_accepted",
            extra=_log_extra(
                client_id=client_id,
                session_id=session_id,
            ),
        )

        state.context_data[
            "soft_cta_active"
        ] = True

        state.context_data.pop(
            "awaiting_soft_cta_consent",
            None,
        )

        state.context_data.pop(
            "soft_cta_triggered_at",
            None,
        )

    elif (
        awaiting_soft_cta_consent
        and normalized_message
        in NO_CONFIRMATIONS
    ):

        logger.info(
            "soft_cta_consent_rejected",
            extra=_log_extra(
                client_id=client_id,
                session_id=session_id,
            ),
        )

        state.context_data.pop(
            "awaiting_soft_cta_consent",
            None,
        )

        state.context_data.pop(
            "soft_cta_triggered_at",
            None,
        )

        await state.flush(db)

        return FSMStageResult(
            lead_just_captured=False,
            fsm_paused_for_retrieval=True,
            returned_fsm_priority_response=False,
            lead_capture_result=None,
        )

    existing_lead_data = dict(
        state.context_data.get(
            "lead_data"
        )
        or {}
    )

    # ---------------------------------------------------------
    # FORCE LEAD FLOW START AFTER CTA CONSENT
    # ---------------------------------------------------------

    effective_intent = final_intent

    if state.context_data.get(
        "soft_cta_active"
    ):

        effective_intent = (
            "lead_capture"
        )

        logger.info(
            "soft_cta_forced_lead_flow",
            extra=_log_extra(
                client_id=client_id,
                session_id=session_id,
            ),
        )

    # ---------------------------------------------------------
    # RUN FSM ENGINE
    # ---------------------------------------------------------

    (
        new_fsm_state,
        fsm_context,
        lead_capture_result,
    ) = await _handle_lead_fsm(
        db=db,
        session=state.session,
        message=clean_message,
        intent=effective_intent,
        intent_confidence=intent_confidence,
        client=client,
        is_low_intent=False,
        skip_llm_trigger=is_noise_guard,
    )

    # ---------------------------------------------------------
    # DEFENSIVE FSM STATE VALIDATION
    # ---------------------------------------------------------

    if not isinstance(
        new_fsm_state,
        LeadFSMState,
    ):
        raise ValueError(
            f"Invalid FSM state returned "
            f"from _handle_lead_fsm: "
            f"{new_fsm_state}"
        )

    # ---------------------------------------------------------
    # IMPORTANT:
    # USE COERCED FSM STATE
    #
    # FIX:
    # prevents stale enum/string mismatch
    # ---------------------------------------------------------

    current_fsm_state = _coerce_fsm_state(
        state.session.lead_fsm_state
    )

    if current_fsm_state != new_fsm_state:

        try:

            transitioned_state, _ = (
                await transition_fsm(
                    db,
                    FSMTransitionRequest(
                        session=state.session,
                        from_state=current_fsm_state,
                        to_state=new_fsm_state,
                        event_type="fsm_runtime_transition",
                        payload={
                            "intent": effective_intent,
                        },
                    ),
                )
            )

            state.session.lead_fsm_state = (
                transitioned_state
            )

        except InvalidFSMTransitionError:

            logger.warning(
                "fsm_transition_blocked",
                extra=_log_extra(
                    client_id=client_id,
                    session_id=session_id,
                    from_state=str(
                        current_fsm_state
                    ),
                    to_state=str(
                        new_fsm_state
                    ),
                ),
            )

            state.session.lead_fsm_state = (
                current_fsm_state
            )

            new_fsm_state = (
                current_fsm_state
            )

    # ---------------------------------------------------------
    # DEFENSIVE FSM CONTEXT VALIDATION
    # ---------------------------------------------------------

    if (
        fsm_context is not None
        and not isinstance(
            fsm_context,
            Mapping,
        )
    ):
        raise ValueError(
            f"Invalid FSM context returned "
            f"from _handle_lead_fsm: "
            f"{type(fsm_context)}"
        )

    merged_fsm_context = dict(
        fsm_context or {}
    )

    # ---------------------------------------------------------
    # CRITICAL FIX:
    # REMOVE INVALID SOURCE/CHANNEL CORRUPTION
    #
    # Prevent:
    # source='fsm'
    # channel='fsm'
    #
    # from propagating into DB insert.
    # ---------------------------------------------------------

    invalid_runtime_values = {
        "fsm",
        "lead_capture",
        "capture",
    }

    for field in (
        "source",
        "channel",
    ):

        field_value = str(
            merged_fsm_context.get(field, "")
        ).strip().casefold()

        if field_value in invalid_runtime_values:

            merged_fsm_context.pop(
                field,
                None,
            )

    # ---------------------------------------------------------
    # DEFENSIVE lead_data VALIDATION
    # ---------------------------------------------------------

    if not isinstance(
        merged_fsm_context.get(
            "lead_data",
            {},
        ),
        dict,
    ):
        merged_fsm_context["lead_data"] = {}

    incoming_lead_data = dict(
        merged_fsm_context.get(
            "lead_data"
        )
        or {}
    )

    # ---------------------------------------------------------
    # MERGE-SAFE LEAD DATA UPDATE
    # ---------------------------------------------------------

    existing_lead_data.update(
        {
            k: v
            for k, v in incoming_lead_data.items()
            if (
                v is not None
                and (
                    v.strip()
                    if isinstance(v, str)
                    else v
                )
                not in {
                    "",
                    "none",
                    "null",
                }
        )
        }
    )

    merged_fsm_context["lead_data"] = (
        existing_lead_data
    )

    # ---------------------------------------------------------
    # SAFE next_field VALIDATION
    # ---------------------------------------------------------

    valid_next_fields = {
        "name",
        "phone",
        "requirement",
        "confirm",
        None,
    }

    if (
        merged_fsm_context.get(
            "next_field"
        )
        not in valid_next_fields
    ):
        merged_fsm_context["next_field"] = (
            None
        )

    # ---------------------------------------------------------
    # SAFE retry_count VALIDATION
    # ---------------------------------------------------------

    retry_count = merged_fsm_context.get(
        "retry_count",
        0,
    )

    try:
        retry_count = int(retry_count)

    except Exception:
        retry_count = 0

    merged_fsm_context["retry_count"] = (
        max(
            0,
            min(retry_count, 5),
        )
    )

    # ---------------------------------------------------------
    # MERGE-SAFE ORCHESTRATION UPDATE
    # ---------------------------------------------------------

    state.replace(
        merged_fsm_context
    )

    if not merged_fsm_context.get("validation_error"):
        state.context_data.pop("validation_error", None)
        state.context_data.pop("last_invalid_value", None)
        state.context_data.pop("last_requested_field", None)

    _clear_invalid_active_capture_validation(
        state,
        required_fields=get_required_fields(client),
        client_id=client_id,
        session_id=session_id,
    )

    # ---------------------------------------------------------
    # DISABLE CTA DURING ACTIVE FSM
    # ---------------------------------------------------------

    if (
        state.context_data.get(
            "soft_cta_active"
        )
        and state.session.lead_fsm_state
        != LeadFSMState.idle
    ):

        state.context_data[
            "soft_cta_active"
        ] = False

        state.context_data.pop(
            "awaiting_soft_cta_consent",
            None,
        )

        state.context_data.pop(
            "soft_cta_triggered_at",
            None,
        )

    # ---------------------------------------------------------
    # PRESERVE ONLY VALID REQUIREMENTS
    # ---------------------------------------------------------

    if (
            not state.context_data.get(
                "lead_requirement"
            )
            and not is_noise_guard
            and looks_like_requirement_or_buying_signal(
        clean_message
    )
            and not any(
        re.search(
            rf"\b{re.escape(phrase)}\b",
            normalized_message,
            flags=re.IGNORECASE,
        )
        for phrase in EXPLICIT_LEAD_PHRASES
    )
    ):
        state.context_data["lead_requirement"] = (
            _truncate_text(
                clean_message,
                500,
            )
        )

    await state.flush(db)
    # ---------------------------------------------------------
    # FSM RESPONSE PRIORITY
    # IMPORTANT:
    # Active conversational FSM must override
    # retrieval + informational responses.
    # ---------------------------------------------------------

    logger.info(
        "fsm_runtime_result",
        extra=_log_extra(
            client_id=client_id,
            session_id=session_id,
            fsm_state=str(new_fsm_state),
            next_field=(
                state.context_data.get(
                    "next_field"
                )
            ),
        ),
    )

    if (
            state.session.lead_fsm_state
            == LeadFSMState.collecting
            and state.context_data.get(
        "next_field"
    ) in _ACTIVE_REQUIRED_CAPTURE_FIELDS
    ):
        logger.info(
            "fsm_priority_response_required",
            extra=_log_extra(
                client_id=client_id,
                session_id=session_id,
                next_field=(
                    state.context_data.get(
                        "next_field"
                    )
                ),
            ),
        )

        return FSMStageResult(
            lead_just_captured=False,
            fsm_paused_for_retrieval=False,
            returned_fsm_priority_response=True,
            lead_capture_result=lead_capture_result,
        )

    logger.info(
        "fsm_stage_completed",
        extra=_log_extra(
            client_id=client_id,
            session_id=session_id,
            final_state=state.session.lead_fsm_state.value,
            lead_data_keys=list(
                existing_lead_data.keys()
            ),
            paused=fsm_paused_for_retrieval,
            soft_cta_active=bool(
                state.context_data.get(
                    "soft_cta_active"
                )
            ),
        ),
    )

    return FSMStageResult(
        lead_just_captured=(
                previous_fsm_state
                != LeadFSMState.captured
                and state.session.lead_fsm_state
                == LeadFSMState.captured

        ),
        fsm_paused_for_retrieval=(
            fsm_paused_for_retrieval
        ),
        returned_fsm_priority_response=False,
        lead_capture_result=lead_capture_result,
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

    history_seed = list(
        state.context_data.get(
            "retrieval_topic_history"
        )
        or []
    )[-4:]

    state.context_data[
        "retrieval_topic_history"
    ] = history_seed

    if fsm_paused_for_retrieval:

        retrieval_query = clean_message

    elif state.context_data.get(
        "topic_memory"
    ):

        retrieval_query = (
            topic_memory_engine
            .build_retrieval_query(
                message=clean_message,
                requirement=requirement_context,
                topic_memory=state.context_data.get(
                    "topic_memory"
                ),
            )
        )

    else:

        retrieval_query = build_retrieval_query(
            clean_message,
            requirement_context,
            history_seed,
        )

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
                        fsm_state=(
                            state.session.lead_fsm_state.value
                            if state.session.lead_fsm_state
                            else None
                        ),
                        requirement_context=requirement_context,
                    ),
                ),
                timeout=float(
                    getattr(
                        get_settings(),
                        "RETRIEVAL_TIMEOUT",
                        8,
                    )
                    or 8
                ),
            )

            # 🔥 defensive retrieval validation
            if (
                retrieval is not None
                and not hasattr(
                    retrieval,
                    "chunks",
                )
            ):
                raise ValueError(
                    "Invalid retrieval response structure"
                )

            retrieval_trace_id = (
                getattr(
                    retrieval,
                    "trace_id",
                    None,
                )
                if retrieval
                else None
            )

            retrieval_chunks = list(
                getattr(
                    retrieval,
                    "chunks",
                    [],
                )
                or []
            )

            if retrieval_chunks:

                for chunk in retrieval_chunks:

                    # 🔥 defensive chunk validation
                    if chunk is None:
                        continue

                    text = getattr(
                        chunk,
                        "content",
                        None,
                    )

                    if (
                        text is not None
                        and not isinstance(
                            text,
                            str,
                        )
                    ):
                        text = str(text)

                    text = (
                        _truncate_text(
                            text,
                            _MAX_RETRIEVAL_CHUNK_CHARS,
                        )
                        if text
                        else ""
                    )

                    chunk_type = getattr(
                        chunk,
                        "content_type",
                        None,
                    )

                    if text:

                        retrieved_chunks.append(
                            {
                                "text": text,
                                "type": (
                                    str(chunk_type)
                                    if chunk_type
                                    else None
                                ),
                            }
                        )

                    chunk_id = getattr(
                        chunk,
                        "id",
                        None,
                    )

                    # 🔥 defensive chunk id validation
                    if chunk_id is not None:

                        try:
                            retrieved_chunk_ids.append(
                                int(chunk_id)
                            )
                        except (
                            TypeError,
                            ValueError,
                        ):
                            logger.warning(
                                "invalid_retrieval_chunk_id",
                                extra=_log_extra(
                                    client_id=client_id,
                                    session_id=session_id,
                                    chunk_id=chunk_id,
                                ),
                            )

            else:

                logger.info(
                    "retrieval_empty",
                    extra=_log_extra(
                        client_id=client_id,
                        session_id=session_id,
                        intent=final_intent,
                    ),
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
                    timeout_seconds=getattr(
                        get_settings(),
                        "RETRIEVAL_TIMEOUT",
                        8,
                    ),
                ),
            )

        except SQLAlchemyError:
            raise

        except Exception as exc:

            weak_retrieval = True

            logger.exception(
                "retrieval_failed",
                extra=_log_extra(
                    client_id=client_id,
                    session_id=session_id,
                    intent=final_intent,
                    error_type=type(exc).__name__,
                ),
            )

    if not weak_retrieval:

        weak_retrieval = (
            retrieval_timed_out
            or is_weak_retrieval(
                retrieved_chunks,
                final_intent,
            )
        )

    if weak_retrieval:

        logger.info(
            "weak_retrieval_detected",
            extra=_log_extra(
                client_id=client_id,
                session_id=session_id,
                intent=final_intent,
                chunk_count=len(
                    retrieved_chunks
                ),
            ),
        )

    return RetrievalStageResult(
        chunks=_budget_retrieved_chunks(
            retrieved_chunks
        ),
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

async def _notify_owner_about_captured_lead(
    db: AsyncSession,
    *,
    client: Client,
    session: ChatSession,
    lead: Lead,
    is_repeat: bool,
    channel: ChannelEnum,
) -> None:

    title = (
        "♻️ Existing Lead Updated"
        if is_repeat
        else "🆕 New Lead Captured"
    )

    lead_name = (
        str(lead.name or "Unknown").strip()
    )

    lead_phone = (
        str(lead.phone or "N/A").strip()
    )

    lead_requirement = (
        str(
            lead.requirement
            or "Not provided"
        ).strip()
    )

    owner_message = (
        f"{title}\n\n"
        f"👤 Name: {lead_name}\n"
        f"📞 Phone: {lead_phone}\n"
        f"📝 Requirement: {lead_requirement}\n\n"
        f"📍 Source: {channel.value}"
    )

    try:

        telegram_integration = await db.scalar(
            select(TelegramIntegration)
            .where(
                TelegramIntegration.client_id
                == client.id,
                TelegramIntegration.is_active.is_(True),
            )
            .limit(1)
        )

        if (
            telegram_integration
            and telegram_integration.owner_chat_id
            and telegram_integration.encrypted_bot_token
        ):

            token = decrypt_token(
                telegram_integration.encrypted_bot_token
            )

            telegram = get_telegram_service(
                token
            )

            await telegram.send_text(
                chat_id=str(
                    telegram_integration.owner_chat_id
                ),
                text=owner_message,
            )

            logger.info(
                "telegram_owner_notification_sent",
                extra=_log_extra(
                    client_id=str(client.id),
                    session_id=str(session.id),
                    lead_id=str(lead.id),
                    is_repeat=is_repeat,
                    owner_chat_id=str(
                        telegram_integration.owner_chat_id
                    ),
                ),
            )

        else:

            logger.warning(
                "telegram_owner_notification_skipped",
                extra=_log_extra(
                    client_id=str(client.id),
                    session_id=str(session.id),
                    lead_id=str(lead.id),
                    has_integration=bool(
                        telegram_integration
                    ),
                    has_owner_chat_id=bool(
                        getattr(
                            telegram_integration,
                            "owner_chat_id",
                            None,
                        )
                    ),
                ),
            )

    except Exception:

        logger.exception(
            "telegram_owner_notification_failed",
            extra=_log_extra(
                client_id=str(client.id),
                session_id=str(session.id),
                lead_id=str(lead.id),
            ),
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
    # -------------------------------------------------
    # SOFT CTA COOLDOWN PROTECTION
    # -------------------------------------------------

    now_ts = time.time()

    last_soft_cta_at = float(
        state.context_data.get(
            "soft_cta_last_shown_at",
            0,
        )
        or 0
    )

    soft_cta_prompt_count = int(
        state.context_data.get(
            "soft_cta_prompt_count",
            0,
        )
        or 0
    )

    soft_cta_cooldown_seconds = 300

    cooldown_active = (
            now_ts - last_soft_cta_at
            < soft_cta_cooldown_seconds
    )

    should_soft_cta = (
            should_soft_cta
            and not cooldown_active
            and soft_cta_prompt_count < 3
    )

    if should_soft_cta:
        state.context_data[
            "soft_cta_active"
        ] = True

        state.context_data[
            "awaiting_soft_cta_consent"
        ] = True

        state.context_data[
            "soft_cta_prompt_count"
        ] = (
                soft_cta_prompt_count + 1
        )

        state.context_data[
            "soft_cta_last_shown_at"
        ] = now_ts

        state.context_data[
            "soft_cta_prompt_text"
        ] = (
            contextual_cta_engine.compose(
                final_intent=final_intent,
                context_data=(
                    state.context_data
                ),
                emotion=emotion,
                trust=trust_metrics,
            )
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

    prompt_context = _safe_context_for_prompt(
        state.context_data
    )

    response_result = await response_pipeline.run(
        weak_retrieval=weak_retrieval,
        assistant_text="",
        final_intent=final_intent,
        retrieved_chunks=retrieved_chunks,
        empty_result_response=empty_result_response(
            "contact",
            client_name,
        ),
        context_data=prompt_context,
        client=client,
        client_name=client_name,
        formatted_history=formatted_history,
        clean_message=clean_message,
        requirement_context=requirement_context,
        fsm_state=(
            state.session.lead_fsm_state.value
            if state.session.lead_fsm_state
            else None
        ),
    )

    # 🔥 defensive response extraction
    assistant_text = str(
        getattr(
            response_result,
            "assistant_text",
            "",
        ) or ""
    ).strip()

    llm_skipped = bool(
        getattr(
            response_result,
            "llm_skipped",
            False,
        )
    )

    # 🔥 reject malformed placeholder responses
    invalid_responses = {
        "none",
        "null",
        "undefined",
    }

    if assistant_text.lower() in invalid_responses:
        assistant_text = ""

    # 🔥 fallback to LLM generation if pipeline produced nothing useful
    if not assistant_text:

        prompt = _build_prompt(
            client,
            clean_message,
            history=formatted_history,
            retrieved_chunks=retrieved_chunks,
            intent=final_intent,
            fsm_state=(
                state.session.lead_fsm_state.value
                if state.session.lead_fsm_state
                else None
            ),
            requirement_context=requirement_context,
            context_data=prompt_context,
        )

        try:

            llm_response = await complete(
                prompt,
                fallback_message=empty_result_response(
                    final_intent,
                    client_name,
                ),
            )

            assistant_text = str(
                llm_response or ""
            ).strip()

        except Exception as exc:

            logger.exception(
                "llm_generation_failed",
                extra=_log_extra(
                    error_type=type(exc).__name__,
                    intent=final_intent,
                ),
            )

            assistant_text = empty_result_response(
                final_intent,
                client_name,
            )

        llm_skipped = False

    # 🔥 final defensive fallback
    if (
        not assistant_text
        or assistant_text.lower()
        in invalid_responses
    ):
        assistant_text = empty_result_response(
            final_intent,
            client_name,
        )

    # 🔥 prevent oversized assistant responses
    assistant_text = _truncate_text(
        assistant_text,
        12000,
    )

    return (
        assistant_text,
        llm_skipped,
    )

async def _legacy_process_chat_message(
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
            request_fingerprint = _stable_request_fingerprint(
                client_id=client_id,
                session_external_id=session_external_id,
                channel=channel,
                clean_message=clean_message,
            )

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
            last_request_fingerprint = str(
                state.context_data.get(
                    "last_request_fingerprint"
                )
                or ""
            ).strip()

            if (
                    last_request_fingerprint
                    == request_fingerprint
            ):
                logger.warning(
                    "duplicate_request_detected",
                    extra=_log_extra(
                        client_id=client_id,
                        session_id=session_result.session_id,
                    ),
                )

                return ChatResponse(
                    session_id=session_result.session_id,
                    message=SAFE_FALLBACK_MESSAGE,
                    intent="general",
                    lead_fsm_state=(
                        state.session.lead_fsm_state
                    ),
                    retrieved_chunk_ids=[],
                    retrieval_trace_id=None,
                    suggestions=[],
                )

            state.context_data[
                "last_request_fingerprint"
            ] = request_fingerprint

            state.persist()
            session_id = session_result.session_id
            previous_fsm_state = state.session.lead_fsm_state
            safe_fsm_state = _coerce_fsm_state(
                getattr(
                    state.session,
                    "lead_fsm_state",
                    LeadFSMState.idle,
                )
            )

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
                request_fingerprint=request_fingerprint,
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


            if state.session.lead_fsm_state in {
                LeadFSMState.collecting,
                LeadFSMState.confirming,
            }:

                latest_context_data = (
                        state.session.context_data
                        or state.context_data
                )

                assistant_text = (
                        build_fsm_assistant_response(
                            client_name,
                            state.session.lead_fsm_state,
                            latest_context_data,
                        )
                        or "Please share your name and phone number."
                )

                assistant_inserted = (
                    await _add_assistant_message_once(
                        db,
                        session_id=session_id,
                        assistant_text=assistant_text,
                        request_fingerprint=request_fingerprint,
                        stage="legacy_fsm_collecting",
                        dedupe_window_seconds=_settings_int(
                            "CHAT_REQUEST_REPLAY_WINDOW_SECONDS",
                            _DEFAULT_REQUEST_REPLAY_WINDOW_SECONDS,
                        ),
                        max_chars=_settings_int(
                            "CHAT_MAX_ASSISTANT_RESPONSE_CHARS",
                            _DEFAULT_MAX_ASSISTANT_RESPONSE_CHARS,
                        ),
                    )
                )

                if not assistant_inserted:
                    logger.info(
                        "duplicate_assistant_transport_blocked",
                        extra=_log_extra(
                            session_id=session_id,
                        ),
                    )

                    return ChatResponse(
                        session_id=session_id,
                        message="",
                        intent=final_intent,
                        lead_fsm_state=state.session.lead_fsm_state,
                        retrieved_chunk_ids=[],
                        retrieval_trace_id=None,
                        suggestions=[],
                    )

                return ChatResponse(
                    session_id=session_id,
                    message=assistant_text,
                    intent=final_intent,
                    lead_fsm_state=state.session.lead_fsm_state,
                    retrieved_chunk_ids=[],
                    retrieval_trace_id=None,
                    suggestions=[],
                    is_lead_captured=False,
                    lead_data=state.context_data.get(
                        "lead_data",
                        {},
                    ),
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
                    and safe_fsm_state == LeadFSMState.idle
                    and state.context_data.get("lead_score", 0) >= 60
                    and not state.context_data.get("awaiting_soft_cta_consent")
            ):
                state.context_data[
                    "awaiting_soft_cta_consent"
                ] = True

                state.context_data[
                    "soft_cta_triggered_at"
                ] = datetime.now(
                    timezone.utc
                ).isoformat()

                assistant_text = _append_once(
                    assistant_text,
                    "Would you like our team to contact you with the best options?",
                )

                logger.info(
                    "soft_cta_armed",
                    extra=_log_extra(
                        client_id=client_id,
                        session_id=session_id,
                        stage=stage,
                        lead_score=state.context_data.get(
                            "lead_score"
                        ),
                        intent=final_intent,
                    ),
                )
            # -------------------------------------------------
            # HOT LEAD CTA
            # Only allowed while FSM is idle
            # -------------------------------------------------

            if (
                    state.context_data.get("lead_type") == "HOT"
                    and state.session.lead_fsm_state
                    == LeadFSMState.idle
            ):
                assistant_text = _append_once(
                    assistant_text,
                    (
                        "We can connect you "
                        "immediately if you'd like."
                    ),
                )

            # -------------------------------------------------
            # FINAL POST-APPEND VALIDATION
            # Prevent append layer from bypassing validator
            # -------------------------------------------------

            post_append_validation = (
                validate_response(
                    candidate_text=assistant_text,
                    user_language=str(
                        state.context_data.get(
                            "user_language",
                            "en",
                        )
                    ),
                    retrieved_chunks=(
                        retrieval_result.chunks
                    ),
                    empty_result_fallback=(
                        empty_result_response(
                            final_intent,
                            client_name,
                        )
                    ),
                    intent=final_intent,
                    fsm_state=(
                        state.session.lead_fsm_state
                    ),
                )
            )

            assistant_text = (
                post_append_validation.text
            )

            if (
                    post_append_validation.blocked_reason
            ):
                logger.warning(
                    "post_append_validation_blocked",
                    extra=_log_extra(
                        session_id=session_id,
                        reason=(
                            post_append_validation
                            .blocked_reason
                        ),
                        intent=final_intent,
                    ),
                )

            assistant_inserted = (
                await _add_assistant_message_once(
                    db,
                    session_id=session_id,
                    assistant_text=assistant_text,
                    request_fingerprint=request_fingerprint,
                    stage="legacy_final_response",
                    dedupe_window_seconds=_settings_int(
                        "CHAT_ASSISTANT_DEDUPE_WINDOW_SECONDS",
                        _DEFAULT_ASSISTANT_DEDUPE_WINDOW_SECONDS,
                    ),
                    max_chars=_settings_int(
                        "CHAT_MAX_ASSISTANT_RESPONSE_CHARS",
                        _DEFAULT_MAX_ASSISTANT_RESPONSE_CHARS,
                    ),
                )
            )

            if not assistant_inserted:
                logger.info(
                    "duplicate_final_response_blocked",
                    extra=_log_extra(
                        session_id=session_id,
                    ),
                )

                return ChatResponse(
                    session_id=session_id,
                    message="",
                    intent=final_intent,
                    lead_fsm_state=(
                        state.session.lead_fsm_state
                    ),
                    retrieved_chunk_ids=[],
                    retrieval_trace_id=None,
                    suggestions=[],
                )

            state.context_data = (
                cleanup_transient_context(
                    state.context_data,
                    fsm_state=(
                        state.session.lead_fsm_state
                    ),
                )
            )

            state.persist()

            await _commit_shielded(db)

            return ChatResponse(
                session_id=session_id,
                message=assistant_text,
                intent=final_intent,
                lead_fsm_state=(
                    state.session.lead_fsm_state
                ),
                retrieved_chunk_ids=(
                    retrieval_result.chunk_ids
                ),
                retrieval_trace_id=(
                    retrieval_result.trace_id
                ),
                suggestions=[],
                is_lead_captured=False,
                lead_data=state.context_data.get(
                    "lead_data",
                    {},
                ),
            )
    except asyncio.TimeoutError:
        await _rollback_shielded(db)
        logger.exception(
            "chat_timeout",
            extra=_log_extra(client_id=client_id, session_external_id=session_external_id),
        )
    except SQLAlchemyError:
        await _rollback_shielded(db)
        logger.exception(
            "chat_database_failed",
            extra=_log_extra(client_id=client_id, session_external_id=session_external_id),
        )
    except Exception:
        await _rollback_shielded(db)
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

async def process_chat_message(
    db: AsyncSession,
    *,
    client: Client,
    client_id: str,
    message: str,
    session_external_id: str,
    channel: ChannelEnum,
    platform_message_id: str | None = None,
) -> ChatResponse:
    client_name = str(getattr(client, "name", "") or "Our team")
    session_id_for_logs = str(session_external_id)
    stage = "request_initialization"
    max_response_chars = _settings_int(
        "CHAT_MAX_ASSISTANT_RESPONSE_CHARS",
        _DEFAULT_MAX_ASSISTANT_RESPONSE_CHARS,
    )
    replay_window_seconds = _settings_int(
        "CHAT_REQUEST_REPLAY_WINDOW_SECONDS",
        _DEFAULT_REQUEST_REPLAY_WINDOW_SECONDS,
    )
    assistant_dedupe_window_seconds = _settings_int(
        "CHAT_ASSISTANT_DEDUPE_WINDOW_SECONDS",
        _DEFAULT_ASSISTANT_DEDUPE_WINDOW_SECONDS,
    )

    def log_stage(event: str, **metadata: Any) -> None:
        logger.info(
            event,
            extra=_log_extra(
                client_id=client_id,
                session_id=session_id_for_logs,
                stage=stage,
                **metadata,
            ),
        )

    try:
        async with asyncio.timeout(60):
            started_at = datetime.now(timezone.utc)
            clean_message, clean_message_lower = normalize_user_message(message or "")
            request_fingerprint = _stable_request_fingerprint(
                client_id=client_id,
                session_external_id=session_external_id,
                channel=channel,
                clean_message=clean_message,
                platform_message_id=platform_message_id,
            )
            fingerprint_prefix = request_fingerprint[:12]

            if not clean_message.strip():
                log_stage("chat_empty_message_rejected")
                return ChatResponse(
                    session_id=str(session_external_id),
                    message=SAFE_FALLBACK_MESSAGE,
                    intent="general",
                    lead_fsm_state=LeadFSMState.idle,
                    retrieved_chunk_ids=[],
                    retrieval_trace_id=None,
                    suggestions=[],
                )

            stage = "session_resolution"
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
            safe_fsm_state = _coerce_fsm_state(
                getattr(
                    state.session,
                    "lead_fsm_state",
                    LeadFSMState.idle,
                )
            )
            session_id = session_result.session_id
            session_id_for_logs = session_id

            is_duplicate, replay_age_seconds = _is_replay_duplicate(
                context_data=state.context_data,
                request_fingerprint=request_fingerprint,
                replay_window_seconds=replay_window_seconds,
                now=started_at,
            )
            if is_duplicate:

                await _rollback_shielded(db)

                logger.warning(
                    "duplicate_request_detected",
                    extra=_log_extra(
                        client_id=client_id,
                        session_id=session_id,
                        stage=stage,
                        fingerprint=fingerprint_prefix,
                        replay_age_seconds=replay_age_seconds,
                        replay_window_seconds=replay_window_seconds,
                    ),
                )

                latest_assistant_message = (
                    await db.execute(
                        select(ChatMessage)
                        .where(
                            ChatMessage.session_id
                            == session_id,
                            ChatMessage.role
                            == MessageRole.assistant,
                        )
                        .order_by(
                            ChatMessage.id.desc()
                        )
                        .limit(1)
                    )
                ).scalars().first()

                if latest_assistant_message:

                    replay_message = (
                        _sanitize_assistant_text(
                            latest_assistant_message.content,
                            fallback=SAFE_FALLBACK_MESSAGE,
                            max_chars=max_response_chars,
                        )
                    )

                else:

                    replay_message = (
                        SAFE_FALLBACK_MESSAGE
                    )

                return ChatResponse(
                    session_id=session_id,
                    message=replay_message,
                    intent=_coerce_valid_intent(
                        state.context_data.get(
                            "last_intent"
                        ),
                        fallback="general",
                    ),
                    lead_fsm_state=safe_fsm_state,
                    retrieved_chunk_ids=[],
                    retrieval_trace_id=None,
                    suggestions=[],
                )

            state.context_data["last_request_fingerprint"] = request_fingerprint
            state.context_data["last_request_fingerprint_at"] = started_at.isoformat()
            await state.flush(db)
            previous_fsm_state = safe_fsm_state
            log_stage(
                "chat_session_resolved",
                language=state.context_data.get("user_language"),
                language_lock=bool(state.context_data.get("language_lock")),
                control_action=control_decision.action,
                previous_fsm_state=getattr(previous_fsm_state, "value", previous_fsm_state),
                fingerprint=fingerprint_prefix,
            )

            stage = "user_message_persistence"
            user_message = await _persist_user_message(
                db,
                session_id=session_id,
                clean_message=clean_message,
                request_fingerprint=request_fingerprint,
            )
            if user_message and user_message.id:
                log_stage("chat_user_message_persisted", message_id=int(user_message.id))

            stage = "intent_stage"
            intent_result = await intent_pipeline.run(
                context_data=state.context_data,
                clean_message=clean_message,
                control_decision=control_decision,
                normalize_intent=normalize_intent,
                apply_intent_correction=apply_intent_correction,
            )
            if not isinstance(getattr(intent_result, "context_data", None), Mapping):
                raise ValueError("Intent pipeline returned invalid context_data")

            state.replace(intent_result.context_data)
            final_intent = _coerce_valid_intent(
                getattr(intent_result, "final_intent", None),
                fallback="general",
            )
            intent_confidence = _coerce_confidence(
                getattr(intent_result, "intent_confidence", 0.0)
            )
            is_noise_guard = bool(getattr(intent_result, "is_noise_guard", False))
            intent_lead_score = int(getattr(intent_result, "lead_score", 0) or 0)
            log_stage(
                "intent_resolved",
                final_intent=final_intent,
                intent_confidence=intent_confidence,
                is_noise_guard=is_noise_guard,
            )

            stage = "intelligence_stage"
            final_intent, intent_confidence = _apply_intelligence_stage(
                client=client,
                state=state,
                clean_message=clean_message,
                clean_message_lower=clean_message_lower,
                final_intent=final_intent,
                intent_confidence=intent_confidence,
                intent_lead_score=intent_lead_score,
                is_noise_guard=is_noise_guard,
                control_action=control_decision.action,
                client_id=client_id,
                session_id=session_id,
            )
            final_intent = _coerce_valid_intent(final_intent, fallback="general")
            intent_confidence = _coerce_confidence(intent_confidence)
            await state.flush(db)
            log_stage(
                "intelligence_stage_completed",
                final_intent=final_intent,
                lead_score=state.context_data.get("lead_score"),
                lead_type=state.context_data.get("lead_type"),
                conversation_stage=state.context_data.get("conversation_stage"),
            )

            stage = "fsm_stage"

            try:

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

                if not isinstance(
                        fsm_result,
                        FSMStageResult,
                ):
                    raise ValueError(
                        "FSM stage returned invalid result"
                    )

            except Exception:

                logger.exception(
                    "fsm_stage_failed",
                    extra=_log_extra(
                        client_id=client_id,
                        session_id=session_id,
                        stage=stage,
                    ),
                )

                fsm_result = FSMStageResult(
                    lead_just_captured=False,
                    fsm_paused_for_retrieval=False,
                    returned_fsm_priority_response=False,
                    lead_capture_result=None,
                )

                state.session.lead_fsm_state = (
                    LeadFSMState.idle
                )
            safe_fsm_state = _coerce_fsm_state(
                getattr(
                    state.session,
                    "lead_fsm_state",
                    LeadFSMState.idle,
                )
            )
            log_stage(
                "fsm_stage_completed",
                fsm_state=getattr(
                    safe_fsm_state,
                    "value",
                    safe_fsm_state,
                ),
                lead_just_captured=fsm_result.lead_just_captured,
                fsm_paused_for_retrieval=fsm_result.fsm_paused_for_retrieval,
            )


            if (
                    fsm_result.returned_fsm_priority_response
            ):

                stage = "fsm_response_persistence"

                state.context_data.pop(
                    "awaiting_soft_cta_consent",
                    None,
                )

                state.context_data.pop(
                    "soft_cta_triggered_at",
                    None,
                )
                assistant_text = build_fsm_assistant_response(
                    client_name,
                    safe_fsm_state,
                    state.context_data,
                )

                if not assistant_text:

                    next_field = state.context_data.get(
                        "next_field"
                    )

                    if next_field == "name":

                        assistant_text = (
                            "May I know your name?"
                        )

                    elif next_field == "phone":

                        assistant_text = (
                            "Please share your phone number."
                        )

                    elif next_field == "requirement":

                        assistant_text = (
                            "Please share your requirement."
                        )

                    else:

                        assistant_text = (
                            "Please share your details."
                        )

                assistant_text = _sanitize_assistant_text(
                    assistant_text,
                    fallback="Please share your details.",
                    max_chars=max_response_chars,
                )
                assistant_inserted = await _add_assistant_message_once(
                    db,
                    session_id=session_id,
                    assistant_text=assistant_text,
                    request_fingerprint=request_fingerprint,
                    stage="fsm_collecting",
                    dedupe_window_seconds=assistant_dedupe_window_seconds,
                    max_chars=max_response_chars,
                    allow_content_dedupe=False,
                )
                if not assistant_inserted:
                    log_stage(
                        "fsm_response_not_persisted",
                        response_chars=len(assistant_text),
                    )
                transport_message = (
                    assistant_text
                    if assistant_inserted
                    else ""
                )
                state.context_data = cleanup_transient_context(
                    state.context_data,
                    fsm_state=safe_fsm_state,
                )
                state.persist()
                await _commit_shielded(db)
                log_stage(
                    "fsm_response_persisted",
                    assistant_inserted=assistant_inserted,
                    response_chars=len(assistant_text),
                )
                return ChatResponse(
                    session_id=session_id,
                    message=(
                            transport_message
                            or assistant_text
                    ),
                    intent="lead_capture",
                    lead_fsm_state=safe_fsm_state,
                    retrieved_chunk_ids=[],
                    retrieval_trace_id=None,
                    suggestions=[],
                    is_lead_captured=False,
                    lead_data=state.context_data.get("lead_data", {}),
                )

            if (
                    safe_fsm_state == LeadFSMState.captured
                    and fsm_result.lead_just_captured
            ):

                stage = "lead_capture_finalization"

                log_stage(
                    "lead_capture_finalization_started"
                )

                captured_lead_id = (
                    state.context_data.get(
                        "captured_lead_id"
                    )
                )

                lead_capture_result = getattr(
                    fsm_result,
                    "lead_capture_result",
                    None,
                )

                lead_row = None
                is_repeat = False

                if lead_capture_result:
                    lead_row = getattr(
                        lead_capture_result,
                        "lead_row",
                        None,
                    )

                    is_repeat = bool(
                        getattr(
                            lead_capture_result,
                            "is_repeat",
                            False,
                        )
                    )



                # -------------------------------------------------
                # SUCCESS RESPONSE
                # -------------------------------------------------

                assistant_text = _sanitize_assistant_text(
                    (
                        f"Thanks for sharing your details. "
                        f"{client_name} will contact you shortly."
                    ),
                    fallback=SAFE_FALLBACK_MESSAGE,
                    max_chars=max_response_chars,
                )

                assistant_inserted = (
                    await _add_assistant_message_once(
                        db,
                        session_id=session_id,
                        assistant_text=assistant_text,
                        request_fingerprint=request_fingerprint,
                        stage="lead_captured",
                        dedupe_window_seconds=assistant_dedupe_window_seconds,
                        max_chars=max_response_chars,
                        allow_content_dedupe=False,
                    )
                )

                transport_message = assistant_text

                state.context_data = (
                    cleanup_transient_context(
                        state.context_data,
                        fsm_state=safe_fsm_state,
                    )
                )

                state.persist()

                await _commit_shielded(db)

                log_stage(
                    "lead_capture_finalization_completed",
                    lead_id=str(captured_lead_id),
                    is_repeat=is_repeat,
                    assistant_inserted=assistant_inserted,
                )
                # -------------------------------------------------
                # OWNER NOTIFICATION
                # -------------------------------------------------

                if lead_row:

                    try:

                        await _notify_owner_about_captured_lead(
                            db=db,
                            client=client,
                            session=state.session,
                            lead=lead_row,
                            is_repeat=is_repeat,
                            channel=channel,
                        )

                    except Exception:

                        logger.exception(
                            "owner_notification_failed",
                            extra=_log_extra(
                                client_id=client_id,
                                session_id=session_id,
                                lead_id=str(
                                    captured_lead_id
                                ),
                            ),
                        )

                return ChatResponse(
                    session_id=session_id,
                    message=transport_message,
                    intent=final_intent,
                    lead_fsm_state=safe_fsm_state,
                    retrieved_chunk_ids=[],
                    retrieval_trace_id=None,
                    suggestions=[],
                    is_lead_captured=True,
                    lead_data=state.context_data.get(
                        "lead_data",
                        {},
                    ),
                )

            stage = "retrieval_stage"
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
            if not isinstance(retrieval_result, RetrievalStageResult):
                raise ValueError("Retrieval stage returned invalid result")
            log_stage(
                "retrieval_stage_completed",
                weak_retrieval=retrieval_result.weak,
                retrieved_chunks=len(retrieval_result.chunks),
                retrieved_chunk_ids=len(retrieval_result.chunk_ids),
                retrieval_trace_id=retrieval_result.trace_id,
            )

            stage = "response_generation_stage"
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
            assistant_text = _sanitize_assistant_text(
                assistant_text,
                fallback=empty_result_response(final_intent, client_name),
                max_chars=max_response_chars,
            )
            log_stage(
                "response_pipeline_completed",
                intent=final_intent,
                llm_skipped=llm_skipped,
                weak_retrieval=retrieval_result.weak,
                retrieved_chunks=len(retrieval_result.chunks),
                response_chars=len(assistant_text),
            )

            stage = "validation_stage"
            validation = validate_response(
                candidate_text=assistant_text,
                user_language=str(state.context_data.get("user_language", "en")),
                retrieved_chunks=retrieval_result.chunks,
                empty_result_fallback=empty_result_response(final_intent, client_name),
                intent=final_intent,
            )
            blocked_reason = str(getattr(validation, "blocked_reason", "") or "").strip()
            if blocked_reason:
                logger.warning(
                    "response_validation_blocked",
                    extra=_log_extra(
                        session_id=session_id,
                        stage=stage,
                        reason=blocked_reason,
                        intent=final_intent,
                    ),
                )
            assistant_text = _sanitize_assistant_text(
                getattr(validation, "text", None),
                fallback=empty_result_response(final_intent, client_name),
                max_chars=max_response_chars,
            )
            log_stage(
                "response_validation_completed",
                blocked_reason=blocked_reason,
                response_chars=len(assistant_text),
            )

            stage = "final_response_stage"
            if (
                    final_intent == "product_inquiry"
                    and safe_fsm_state == LeadFSMState.idle
                    and state.context_data.get("lead_score", 0) >= 60
                    and not state.context_data.get(
                "awaiting_soft_cta_consent"
            )
            ):
                state.context_data[
                    "awaiting_soft_cta_consent"
                ] = True

                state.context_data[
                    "soft_cta_triggered_at"
                ] = datetime.now(
                    timezone.utc
                ).isoformat()

                assistant_text = _append_once(
                    assistant_text,
                    "Would you like our team to contact you with the best options?",
                )

                log_stage(
                    "soft_cta_armed",
                    lead_score=state.context_data.get(
                        "lead_score"
                    ),
                    intent=final_intent,
                )

            if (
                    state.context_data.get("lead_type") == "HOT"
                    and safe_fsm_state == LeadFSMState.idle
            ):
                assistant_text = _append_once(
                    assistant_text,
                    "We can connect you immediately if you'd like.",
                )

            assistant_text = _sanitize_assistant_text(
                assistant_text,
                fallback=empty_result_response(final_intent, client_name),
                max_chars=max_response_chars,
            )

            stage = "persistence_stage"
            assistant_inserted = await _add_assistant_message_once(
                db,
                session_id=session_id,
                assistant_text=assistant_text,
                request_fingerprint=request_fingerprint,
                stage="final_response",
                dedupe_window_seconds=assistant_dedupe_window_seconds,
                max_chars=max_response_chars,
            )
            state.context_data = cleanup_transient_context(
                state.context_data,
                fsm_state=safe_fsm_state,
            )
            state.persist()
            await _commit_shielded(db)
            log_stage(
                "chat_response_persisted",
                assistant_inserted=assistant_inserted,
                response_chars=len(assistant_text),
                total_latency_ms=int(
                    (datetime.now(timezone.utc) - started_at).total_seconds() * 1000
                ),
            )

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

    except asyncio.TimeoutError as exc:
        await _rollback_shielded(db)
        logger.exception(
            "chat_timeout",
            extra=_log_extra(
                client_id=client_id,
                session_external_id=session_external_id,
                session_id=session_id_for_logs,
                stage=stage,
                error_type=type(exc).__name__,
            ),
        )
    except SQLAlchemyError as exc:
        await _rollback_shielded(db)
        logger.exception(
            "chat_database_failed",
            extra=_log_extra(
                client_id=client_id,
                session_external_id=session_external_id,
                session_id=session_id_for_logs,
                stage=stage,
                error_type=type(exc).__name__,
            ),
        )
    except Exception as exc:
        await _rollback_shielded(db)
        logger.exception(
            "chat_failed",
            extra=_log_extra(
                client_id=client_id,
                session_external_id=session_external_id,
                session_id=session_id_for_logs,
                stage=stage,
                error_type=type(exc).__name__,
            ),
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
