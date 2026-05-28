from __future__ import annotations

from datetime import datetime, timezone
import logging
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    ChatSession,
    Client,
    LeadCaptureMode,
    LeadFSMState,
    LeadStatus,
    utcnow,
    Lead,
)

from app.services.intent.classifier  import IntentResult
from app.services.fsm import (
    FSMTransitionRequest,
    transition_fsm,
)

from app.services.lead_fsm import (
    LeadExtractionEngine,
    LeadFlowDecisionEngine,
    LeadFSMContext,
    LeadRecoveryEngine,
    LeadRetryEngine,
    LeadValidationEngine,
)

from app.services.lead_fsm.policies import (
    EXPLICIT_LEAD_PHRASES,
    INVALID_BARE_NAME_VALUES,
    LOW_QUALITY_REQUIREMENTS,
    INVALID_REQUIREMENTS,
    INVALID_FIELD_RESPONSES,
    NO_CONFIRMATIONS,
    YES_CONFIRMATIONS,
)
from app.services.orchestration.helpers.guards import is_fsm_interrupting_question
from app.services.orchestration.helpers.lead import get_required_fields, is_lead_complete, LeadCaptureResult
from app.services.orchestration.helpers.normalization import normalize_phone

from app.services.policies.lead_policy import should_trigger_lead_flow, looks_like_requirement_or_buying_signal
from app.services.utils.logging_utils import _coerce_fsm_state

logger = logging.getLogger(__name__)

flow_engine = LeadFlowDecisionEngine()
extraction_engine = LeadExtractionEngine()
validation_engine = LeadValidationEngine()
retry_engine = LeadRetryEngine()
recovery_engine = LeadRecoveryEngine()

def _has_value(
    lead_data: dict,
    field: str,
) -> bool:

    return bool(
        str(
            lead_data.get(field, "")
        ).strip()
    )
def _compute_missing_fields(
    lead_data: dict,
    required_fields: list[str],
) -> list[str]:

    return [
        field
        for field in required_fields
        if not _has_value(
            lead_data,
            field,
        )
    ]

def _compute_next_field(
    lead_data: dict,
    required_fields: list[str],
) -> str | None:

    missing = _compute_missing_fields(
        lead_data,
        required_fields,
    )

    return (
        missing[0]
        if missing
        else None
    )


def _reset_conversational_capture_state(
    context_data: dict[str, Any],
) -> dict[str, Any]:

    context_data["lead_data"] = {}

    context_data["next_field"] = "name"

    context_data["retry_count"] = 0

    context_data.pop(
        "validation_error",
        None,
    )

    context_data.pop(
        "last_invalid_value",
        None,
    )

    context_data.pop(
        "last_requested_field",
        None,
    )

    context_data.pop(
        "captured_lead_id",
        None,
    )
    context_data.pop(
        "captured_at",
        None,
    )
    context_data["fsm_started_at"] = (
        utcnow().isoformat()
    )

    return context_data
def _compute_conversational_missing_fields(
    lead_data: dict,
    required_fields: list[str],
) -> list[str]:

    conversation_order = [
        "name",
        "phone",
        "requirement",
    ]

    return [
        field
        for field in conversation_order
        if field in required_fields
        and not _has_value(
            lead_data,
            field,
        )
    ]
def _merge_requirement(existing: str | None, new_value: str | None, limit: int = 5) -> str | None:
    new_requirement = re.sub(r"\s+", " ", str(new_value or "")).strip()
    if not new_requirement:
        return str(existing or "").strip() or None

    parts: list[str] = []
    seen: set[str] = set()

    for raw_part in str(existing or "").split("|"):
        part = re.sub(r"\s+", " ", raw_part).strip()
        if not part:
            continue
        key = part.lower()
        if key not in seen:
            parts.append(part)
            seen.add(key)

    key = new_requirement.lower()
    if key not in seen:
        parts.append(new_requirement)

    return " | ".join(parts[-limit:])

def _extract_trigger_name(
    raw_value: str,
) -> str | None:

    raw = str(raw_value or "").strip()

    if not raw:
        return None

    normalized = (
        raw.casefold().strip()
    )

    # ---------------------------------------------------------
    # reject plain trigger phrases
    # ---------------------------------------------------------

    invalid_trigger_only = {
        "call me",
        "contact me",
        "callback",
        "call back",
        "reach me",
    }

    if normalized in invalid_trigger_only:
        return None

    # ---------------------------------------------------------
    # valid trigger + name pattern
    # Example:
    #   call me hareesh
    # ---------------------------------------------------------

    match = re.search(
        r"\b(?:call me|contact me|callback|call back)\s+([A-Za-z][A-Za-z' -]{1,48})\b",
        raw,
        flags=re.IGNORECASE,
    )

    if not match:
        return None

    candidate = (
        match.group(1)
        .strip(" .,!?")
    )

    candidate = re.sub(
        r"\b(?:today|tomorrow|morning|afternoon|evening|night|please|pls)\b.*$",
        "",
        candidate,
        flags=re.IGNORECASE,
    ).strip(" .,!?")

    if (
        not candidate
        or len(candidate.split()) > 3
    ):
        return None

    normalized_candidate = (
        candidate.casefold()
    )

    # ---------------------------------------------------------
    # reject invalid captures
    # ---------------------------------------------------------

    invalid_candidates = {
        "me",
        "call me",
        "contact me",
        "callback",
        "call back",
        "reach me",
    }

    if normalized_candidate in invalid_candidates:
        return None

    if not extraction_engine._is_valid_name_candidate(
        candidate
    ):
        return None

    return candidate.title()

def _has_initial_lead_detail(raw_value: str) -> bool:
    return bool(
        extraction_engine.extract_phone(raw_value, normalize_phone)
        or extraction_engine.extract_email(raw_value)
        or re.search(
            r"\b(?:my name is|i am|this is|naa peru|mera naam|en peyar|nanna hesaru)\s+",
            str(raw_value or ""),
            flags=re.IGNORECASE,
        )
    )


async def _handle_lead_fsm(
    db: AsyncSession,
    session: ChatSession,
    message: str,
    intent: str,
    intent_confidence: float,
    client: Client,
    is_low_intent: bool = False,
    skip_llm_trigger: bool = False,
) -> tuple[LeadFSMState, dict[str, Any], LeadCaptureResult | None,]:

    # -------------------------------------------------------------------------
    # INITIAL STATE
    # -------------------------------------------------------------------------

    fsm_state = _coerce_fsm_state(
        session.lead_fsm_state
    )

    context_data_raw = (
        session.context_data
        if isinstance(session.context_data, dict)
        else {}
    )

    context = LeadFSMContext.from_dict(
        context_data_raw
    )

    context_data: dict[str, Any] = (
        context.to_dict()
    )
    lead_capture_result = None
    prestart_requirement = ""

    consent_granted = bool(
        context_data.get(
            "soft_cta_consent_granted"
        )
    )

    required_fields = get_required_fields(
        client
    )

    if "requirement" not in required_fields:
        required_fields = [
            *required_fields,
            "requirement",
        ]

    # -------------------------------------------------------------------------
    # SAFETY: EMPTY CONFIG PROTECTION
    # -------------------------------------------------------------------------

    if not required_fields:

        logger.error(
            "fsm_required_fields_empty",
            extra={
                "session_id": str(session.id),
            },
        )

        session.context_data = context_data
        session.lead_fsm_state = fsm_state

        return (
            fsm_state,
            context_data,
            lead_capture_result,
        )

    # -------------------------------------------------------------------------
    # EARLY EXIT
    # -------------------------------------------------------------------------

    if (
        client.lead_capture_mode
        == LeadCaptureMode.disabled
    ):

        session.context_data = context_data
        session.lead_fsm_state = fsm_state

        return (
            fsm_state,
            context_data,
            lead_capture_result,
        )

        # DON'T return — fall through to collecting
    raw_value = str(message or "").strip()

    normalized_message = re.sub(
        r"\s+",
        " ",
        raw_value.lower(),
    ).strip()

    if not normalized_message:

        session.context_data = context_data
        session.lead_fsm_state = fsm_state

        return (
            fsm_state,
            context_data,
            lead_capture_result,
        )
    # ---------------------------------------------------------
    # HARD OVERRIDE:
    # Explicit lead phrases ALWAYS start FSM
    #
    # Restores old deterministic lead behavior.
    # ---------------------------------------------------------

    has_explicit_lead_phrase = any(
        re.search(
            rf"\b{re.escape(phrase)}\b",
            normalized_message,
            flags=re.IGNORECASE,
        )
        for phrase in EXPLICIT_LEAD_PHRASES
    )

    should_start_flow = (
        has_explicit_lead_phrase
    )
    # -------------------------------------------------------------------------
    # SAFE GREETING HANDLING
    # IMPORTANT:
    # Do NOT suppress explicit lead phrases.
    #
    # Restores old conversational behavior:
    # - "hi call me"
    # - "hello callback"
    # - "hey contact me"
    # should still trigger lead flow.
    # -------------------------------------------------------------------------

    if (
            flow_engine.is_pure_greeting_only(
                raw_value
            )
            and not has_explicit_lead_phrase
    ):

        if (
                fsm_state == LeadFSMState.collecting
                and not context_data.get("lead_data")
                and not context_data.get("next_field")
                and not context_data.get("captured_lead_id")
        ):
            logger.info(
                "fsm_reset_from_empty_greeting",
                extra={
                    "session_id": str(session.id),
                },
            )

            fsm_state = LeadFSMState.idle

        session.context_data = context_data
        session.lead_fsm_state = fsm_state

        return (
            fsm_state,
            context_data,
            lead_capture_result,
        )
    # -------------------------------------------------------------------------
    # SAFE CONTEXT INITIALIZATION
    # -------------------------------------------------------------------------

    if not isinstance(
            context_data.get("lead_data"),
            dict,
    ):
        logger.warning(
            "fsm_lead_data_corruption_detected",
            extra={
                "session_id": str(session.id),
            },
        )

        context_data["lead_data"] = {}
    # -------------------------------------------------------------------------
    # RECOVERY ENGINE
    # -------------------------------------------------------------------------

    context_data = (
        recovery_engine.repair_context(
            context_data
        )
    )

    lead_data: dict[str, Any] = (
        context_data.setdefault(
            "lead_data",
            {}
        )
    )

    retry_count = int(
        context_data.get(
            "retry_count",
            0,
        ) or 0
    )

    # ---------------------------------------------------------
    # FSM TIMEOUT RECOVERY
    # ---------------------------------------------------------

    fsm_started_at = str(
        context_data.get(
            "fsm_started_at"
        )
        or ""
    ).strip()

    if (
            fsm_state == LeadFSMState.collecting
            and fsm_started_at
    ):

        try:

            started_dt = datetime.fromisoformat(
                fsm_started_at
            )

            elapsed_seconds = (
                    utcnow() - started_dt
            ).total_seconds()

            # 60 minutes timeout

            if (
                    elapsed_seconds > 3600
                    and not has_explicit_lead_phrase
                    and not lead_data
            ):
                logger.warning(
                    "fsm_timeout_reset",
                    extra={
                        "session_id": str(session.id),
                        "elapsed_seconds": elapsed_seconds,
                    },
                )

                context_data = (
                    _reset_conversational_capture_state(
                        context_data
                    )
                )
                lead_data = context_data["lead_data"]

                context_data.pop(
                    "fsm_started_at",
                    None,
                )

                session.lead_fsm_state = (
                    LeadFSMState.idle
                )

                fsm_state = (
                    LeadFSMState.idle
                )

        except Exception:

            logger.exception(
                "fsm_timeout_parse_failed"
            )

    # -------------------------------------------------------------------------
    # SAFE NEXT FIELD VALIDATION
    # -------------------------------------------------------------------------

    next_field = context_data.get(
        "next_field"
    )

    if (
        next_field
        and next_field not in required_fields
        and next_field != "confirm"
    ):

        logger.warning(
            "fsm_invalid_next_field_detected",
            extra={
                "next_field": next_field,
                "session_id": str(session.id),
            },
        )

        context_data["next_field"] = None

    # -------------------------------------------------------------------------
    # LLM ROUTING
    # -------------------------------------------------------------------------

    llm_decision = False

    llm_used = False

    LLM_BYPASS_INTENTS = {
        "lead_capture",
        "contact",
        "affirmative",
        "negative",
        "pricing",
        "product_inquiry",
        "services",
        "faq",
    }

    if not (
            has_explicit_lead_phrase
            or fsm_state == LeadFSMState.collecting
            or is_low_intent
            or skip_llm_trigger
            or intent in LLM_BYPASS_INTENTS
    ):

        llm_used = True

        llm_decision = (
            await should_trigger_lead_flow(
                raw_value,
                intent,
                intent_confidence,
            )
        )

    # ---------------------------------------------------------
    # IMPORTANT:
    # Explicit lead phrases MUST ALWAYS
    # deterministically start conversational FSM.
    #
    # NEVER allow classifier/LLM routing
    # to suppress old lead behavior.
    # ---------------------------------------------------------

    if has_explicit_lead_phrase:

        should_start_flow = True

    else:

        should_start_flow = (
            flow_engine.should_start_lead_flow(
                message=raw_value,
                intent=intent,
                intent_confidence=intent_confidence,
                is_low_intent=is_low_intent,
                skip_llm_trigger=skip_llm_trigger,
                consent_granted=consent_granted,
                llm_decision=llm_decision,
            )
        )

    lead_trigger_source = (
        flow_engine.classify_trigger_source(
            message=raw_value,
            intent=intent,
            llm_used=llm_used,
            started=should_start_flow,
        )
    )

    # -------------------------------------------------------------------------
    # EXPLICIT FALLBACK RECOVERY
    # -------------------------------------------------------------------------

    if (
        not should_start_flow
        and fsm_state == LeadFSMState.idle
        and _has_initial_lead_detail(raw_value)
    ):

        should_start_flow = True
        lead_trigger_source = "initial_lead_detail"

    if (
        not should_start_flow
        and fsm_state == LeadFSMState.idle
        and has_explicit_lead_phrase
    ):

        should_start_flow = True
        lead_trigger_source = "fallback"

    # -------------------------------------------------------------------------
    # INFORMATIONAL SAFETY GUARD
    # -------------------------------------------------------------------------

    INFORMATIONAL_PREFIXES = {
        "what",
        "who",
        "how",
        "when",
        "where",
        "why",
        "explain",
        "difference",
        "compare",
    }

    if (
            not has_explicit_lead_phrase
            and intent in {
        "general",
        "documents",
    }
        and intent_confidence < 0.75
    ):

        first_word = (
            normalized_message.split()[0]
            if normalized_message.split()
            else ""
        )

        if (
            first_word in INFORMATIONAL_PREFIXES
            and not has_explicit_lead_phrase
        ):

            should_start_flow = False

    logger.info(
        "fsm_lead_trigger_evaluated",
        extra={
            "session_id": str(session.id),
            "intent": intent,
            "should_start_flow": should_start_flow,
            "lead_trigger_source": lead_trigger_source,
            "llm_used": llm_used,
        },
    )
    if (
            has_explicit_lead_phrase
            and fsm_state != LeadFSMState.idle
    ):
        previous_fsm_state = fsm_state

        if fsm_state != LeadFSMState.collecting:
            fsm_state, _ = await transition_fsm(
                db,
                FSMTransitionRequest(
                    session=session,
                    from_state=fsm_state,
                    to_state=LeadFSMState.collecting,
                    event_type="lead_flow_restarted_explicit",
                    payload={
                        "intent": intent,
                        "trigger_source": lead_trigger_source,
                    },
                ),
            )
        else:
            fsm_state = LeadFSMState.collecting

        context_data = (
            _reset_conversational_capture_state(
                context_data
            )
        )
        lead_data = context_data["lead_data"]

        context_data.pop(
            "captured_at",
            None,
        )

        logger.info(
            "fsm_explicit_lead_restart",
            extra={
                "session_id": str(session.id),
                "from_state": previous_fsm_state.value,
                "to_state": LeadFSMState.collecting.value,
            },
        )

        session.context_data = context_data
        session.lead_fsm_state = fsm_state
    elif (
            fsm_state == LeadFSMState.captured
            and should_start_flow
    ):
        fsm_state = LeadFSMState.collecting

        context_data = (
            _reset_conversational_capture_state(
                context_data
            )
        )
        lead_data = context_data["lead_data"]

        context_data.pop(
            "captured_at",
            None,
        )

        logger.info(
            "fsm_returning_lead_restart",
            extra={
                "session_id": str(session.id),
            },
        )

        session.context_data = context_data
        session.lead_fsm_state = fsm_state

    # -------------------------------------------------------------------------
    # START FLOW
    # -------------------------------------------------------------------------

    logger.info(
        "fsm_start_flow_decision",
        extra={
            "session_id": str(session.id),
            "should_start_flow": should_start_flow,
            "has_explicit_lead_phrase": (
                has_explicit_lead_phrase
            ),
            "intent": intent,
            "normalized_message": normalized_message,
        },
    )

    if (
            fsm_state == LeadFSMState.idle
            and should_start_flow
    ):

        fsm_state, _ = await transition_fsm(
            db,
            FSMTransitionRequest(
                session=session,
                from_state=LeadFSMState.idle,
                to_state=LeadFSMState.collecting,
                event_type="lead_flow_started",
                payload={
                    "intent": intent,
                    "trigger_source": lead_trigger_source,
                },
            ),
        )

        logger.info(
            "fsm_transition",
            extra={
                "session_id": str(session.id),
                "from_state": LeadFSMState.idle.value,
                "to_state": LeadFSMState.collecting.value,
                "trigger_source": lead_trigger_source,
            },
        )

        # ---------------------------------------------------------------------
        # SAFE STATE INITIALIZATION
        # ---------------------------------------------------------------------

        context_data = (
            _reset_conversational_capture_state(
                context_data
            )
        )

        lead_data = context_data["lead_data"]
        # ---------------------------------------------------------------------
        # PRE-START ENTITY EXTRACTION
        # IMPORTANT:
        # Extract entities BEFORE conversational progression.
        #
        # BUT:
        # Do NOT immediately persist requirement into lead_data.
        #
        # Old conversational flow behavior:
        # interest → name → phone → requirement
        #
        # So we temporarily store requirement candidate
        # and persist later after conversational progression.
        # ---------------------------------------------------------------------

        prestart_extracted = (
            extraction_engine.extract_entities(
                raw_value,
                intent,
                normalize_phone,
                looks_like_requirement_or_buying_signal,
            )
        )

        prestart_requirement = str(
            prestart_extracted.requirements or ""
        ).strip()

        if prestart_requirement:
            context_data[
                "prestart_requirement"
            ] = prestart_requirement

        # ---------------------------------------------------------------------
        # DETERMINE INITIAL NEXT FIELD
        # ---------------------------------------------------------------------

        # IMPORTANT:
        # Always start conversationally with name first,
        # even for existing leads.
        # This restores old smooth conversational flow.

        context_data["next_field"] = "name"

        initial_missing_fields = (
            _compute_missing_fields(
                lead_data,
                required_fields,
            )
        )

        initial_next_field = "name"

        logger.info(
            "fsm_start_flow_initialized",
            extra={
                "session_id": str(session.id),
                "required_fields": required_fields,
                "initial_missing_fields": initial_missing_fields,
                "initial_next_field": initial_next_field,
                "existing_lead_keys": list(
                    lead_data.keys()
                ),
            },
        )

        context_data["fsm_started_at"] = (
            utcnow().isoformat()
        )
        # ---------------------------------------------------------------------
        # IMMEDIATE PARTIAL STATE PERSIST
        # ---------------------------------------------------------------------

        context_data["lead_data"] = lead_data

        session.context_data = context_data
        session.lead_fsm_state = fsm_state

        logger.info(
            "fsm_start_flow_state_persisted",
            extra={
                "session_id": str(session.id),
                "fsm_state": fsm_state.value,
                "next_field": context_data.get(
                    "next_field"
                ),
                "lead_keys": list(
                    lead_data.keys()
                ),
            },
        )

    # -------------------------------------------------------------------------
    # COLLECTING
    # -------------------------------------------------------------------------

    if fsm_state == LeadFSMState.collecting:

        extracted = (
            extraction_engine.extract_entities(
                raw_value,
                intent,
                normalize_phone,
                looks_like_requirement_or_buying_signal,
            )
        )

        logger.info(
            "fsm_entities_extracted",
            extra={
                "session_id": str(session.id),
                "extracted_name": extracted.name,
                "extracted_phone": extracted.phone,
                "extracted_requirements": extracted.requirements,
                "current_next_field": context_data.get(
                    "next_field"
                ),
            },
        )
        # ---------------------------------------------------------------------
        # INVALID RESPONSE DETECTION + RETRY MANAGEMENT
        # ---------------------------------------------------------------------

        MAX_RETRIES_PER_FIELD = 3

        normalized_response = (
            normalized_message.casefold()
        )

        has_meaningful_capture = any(
            [
                extracted.phone,
                extracted.name,
                extracted.requirements,
            ]
        )

        if (
                context_data.get("next_field") in {
                    "name",
                    "phone",
                }
                and normalized_response
                in INVALID_FIELD_RESPONSES
                and not has_meaningful_capture
        ):

            retry_count += 1

            context_data["retry_count"] = (
                retry_count
            )

            context_data["validation_error"] = (
                f"invalid_{context_data.get('next_field')}"
            )


            context_data["last_invalid_value"] = (
                raw_value
            )

            context_data["last_requested_field"] = (
                context_data.get("next_field")
            )

            logger.warning(
                "fsm_invalid_field_response",
                extra={
                    "session_id": str(session.id),
                    "current_next_field": context_data.get("next_field"),
                    "retry_count": retry_count,
                    "user_response": raw_value,
                },
            )

            # -------------------------------------------------------------
            # RETRY LIMIT EXCEEDED
            # -------------------------------------------------------------

            if retry_count >= MAX_RETRIES_PER_FIELD:
                logger.warning(
                    "fsm_retry_limit_reached",
                    extra={
                        "session_id": str(session.id),
                        "field": context_data.get("next_field"),
                        "retry_count": retry_count,
                    },
                )

                context_data["retry_count"] = 0

                context_data.pop(
                    "validation_error",
                    None,
                )

                context_data.pop(
                    "last_invalid_value",
                    None,
                )

                context_data.pop(
                    "last_requested_field",
                    None,
                )

            session.context_data = context_data
            session.lead_fsm_state = fsm_state

            return (
                fsm_state,
                context_data,
                lead_capture_result,
            )

        # ---------------------------------------------------------------------
        # RESET RETRIES AFTER VALID CAPTURE
        # ---------------------------------------------------------------------

        if has_meaningful_capture:
            context_data["retry_count"] = 0

            context_data.pop(
                "validation_error",
                None,
            )

            context_data.pop(
                "last_invalid_value",
                None,
            )

            context_data.pop(
                "last_requested_field",
                None,
            )

        # ---------------------------------------------------------------------
        # PHONE EXTRACTION
        # ---------------------------------------------------------------------

        if extracted.phone:

            normalized_phone = normalize_phone(
                extracted.phone
            )

            if normalized_phone:
                previous_phone = lead_data.get(
                    "phone"
                )

                lead_data["phone"] = (
                    normalized_phone
                )

                context_data["retry_count"] = 0

                context_data.pop(
                    "validation_error",
                    None,
                )

                context_data.pop(
                    "last_invalid_value",
                    None,
                )

                context_data.pop(
                    "last_requested_field",
                    None,
                )

                logger.info(
                    "fsm_phone_captured",
                    extra={
                        "session_id": str(session.id),
                        "previous_phone": previous_phone,
                        "new_phone": normalized_phone,
                    },
                )
        # -------------------------------------------------------------
        # INVALID PHONE RESPONSE
        # -------------------------------------------------------------

        normalized_candidate_phone = None

        if extracted.phone:
            normalized_candidate_phone = normalize_phone(
                extracted.phone
            )

        if (
                context_data.get("next_field") == "phone"
                and raw_value.strip()
                and re.search(r"\d", raw_value)
                and len(re.findall(r"\d", raw_value)) >= 5
                and not normalized_candidate_phone
                and not extracted.name
                and not is_fsm_interrupting_question(
            intent,
            raw_value,
        )
        ):

            retry_count += 1

            context_data["retry_count"] = (
                retry_count
            )

            context_data["validation_error"] = (
                "invalid_phone"
            )

            context_data["last_invalid_value"] = (
                raw_value
            )

            context_data["last_requested_field"] = (
                context_data.get("next_field")
            )

            logger.warning(
                "fsm_invalid_phone_detected",
                extra={
                    "session_id": str(session.id),
                    "raw_value": raw_value,
                    "retry_count": retry_count,
                },
            )

            if retry_count >= MAX_RETRIES_PER_FIELD:
                logger.warning(
                    "fsm_phone_retry_limit_reached",
                    extra={
                        "session_id": str(session.id),
                        "retry_count": retry_count,
                    },
                )

                context_data["retry_count"] = 0

                context_data.pop(
                    "validation_error",
                    None,
                )

                context_data.pop(
                    "last_invalid_value",
                    None,
                )

                context_data.pop(
                    "last_requested_field",
                    None,
                )

            session.context_data = context_data
            session.lead_fsm_state = fsm_state

            return (
                fsm_state,
                context_data,
                lead_capture_result,
            )


        # ---------------------------------------------------------------------
        # NAME EXTRACTION
        # ---------------------------------------------------------------------

        extracted_name = ""

        if has_explicit_lead_phrase:
            trigger_name = _extract_trigger_name(
                raw_value
            )

            if trigger_name:
                logger.info(
                    "fsm_trigger_name_fallback",
                    extra={
                        "session_id": str(session.id),
                        "trigger_name": trigger_name,
                    },
                )

                extracted_name = (
                    str(trigger_name).strip()
                )
        else:
            extracted_name = (
                str(extracted.name or "").strip()
            )

        # -------------------------------------------------------------
        # BARE NAME FALLBACK
        # IMPORTANT:
        # Must be OUTSIDE trigger_name block
        # -------------------------------------------------------------

        normalized_raw = (
            raw_value.strip().casefold()
        )

        if (
                not extracted_name
                and context_data.get("next_field") == "name"
                and not has_explicit_lead_phrase
                and len(raw_value.split()) <= 4
                and re.fullmatch(r"[A-Za-z][A-Za-z\s\.]{1,40}", raw_value.strip(),)
                and len(raw_value.strip()) >= 2
                and normalized_raw
                not in INVALID_BARE_NAME_VALUES
        ):
            extracted_name = raw_value.strip().title()

            logger.info(
                "fsm_bare_name_fallback",
                extra={
                    "session_id": str(session.id),
                    "extracted_name": extracted_name,
                },
            )

        # -------------------------------------------------------------
        # FINAL VALIDATION + CAPTURE
        # IMPORTANT:
        # Must be OUTSIDE trigger_name block
        # -------------------------------------------------------------

        if extracted_name:

            normalized_name = (
                extracted_name.casefold()
            )

            is_numeric = bool(
                re.fullmatch(
                    r"\d+",
                    extracted_name,
                    flags=re.UNICODE,
                )
            )

            has_letters = any(
                ch.isalpha()
                for ch in extracted_name
            )

            if (
                    len(extracted_name.strip()) >= 3
                    and normalized_name
                    not in INVALID_BARE_NAME_VALUES
                    and has_letters
                    and not is_numeric
            ):

                previous_name = lead_data.get(
                    "name"
                )

                lead_data["name"] = (
                    extracted_name
                )

                context_data["retry_count"] = 0

                context_data.pop(
                    "validation_error",
                    None,
                )

                context_data.pop(
                    "last_invalid_value",
                    None,
                )

                context_data.pop(
                    "last_requested_field",
                    None,
                )

                logger.info(
                    "fsm_name_captured",
                    extra={
                        "session_id": str(session.id),
                        "previous_name": previous_name,
                        "new_name": extracted_name,
                    },
                )

            else:

                logger.warning(
                    "fsm_invalid_name_rejected",
                    extra={
                        "session_id": str(session.id),
                        "candidate": extracted_name,
                    },
                )
        # ---------------------------------------------------------------------
        # SAFE PRESTART REQUIREMENT PERSIST
        # IMPORTANT:
        # Preserve initial buying signal ONLY during
        # early conversational collection flow.
        #
        # Prevent stale requirement carryover during
        # later collecting cycles.
        # ---------------------------------------------------------------------

        stored_prestart_requirement = str(
            context_data.get(
                "prestart_requirement",
                ""
            )
        ).strip()

        if (
                context_data.get("next_field") == "requirement"
                and stored_prestart_requirement
                and not lead_data.get("requirement")
        ):
            lead_data["requirement"] = (
                stored_prestart_requirement
            )

            context_data.pop(
                "prestart_requirement",
                None,
            )

            logger.info(
                "fsm_prestart_requirement_preserved",
                extra={
                    "session_id": str(session.id),
                    "requirement": stored_prestart_requirement,
                },
            )
        # ---------------------------------------------------------------------
        # REQUIREMENT EXTRACTION
        # ---------------------------------------------------------------------

        requirement_candidate = (
            str(
                extracted.requirements or ""
            ).strip()
        )



        if (
                not requirement_candidate
                and context_data.get("next_field") == "requirement"
        ):
            fallback_requirement = raw_value.strip()

            normalized_fallback_requirement = (
                fallback_requirement.casefold()
            )

            fallback_phone_like = bool(
                re.fullmatch(
                    r"[\d\s\-\+\(\)]+",
                    fallback_requirement,
                )
            )

            fallback_looks_informational = bool(
                "?" in fallback_requirement
                or re.match(
                    r"^\s*(?:what|who|how|when|where|why|explain|difference|compare)\b",
                    fallback_requirement,
                    flags=re.IGNORECASE,
                )
            )

            if (
                    len(fallback_requirement.split()) >= 3
                    and normalized_fallback_requirement
                    not in INVALID_REQUIREMENTS
                    and not fallback_phone_like
                    and not fallback_looks_informational
            ):
                requirement_candidate = fallback_requirement

        normalized_requirement = (
            requirement_candidate.casefold()
        )

        is_phone_like = bool(
            re.fullmatch(
                r"[\d\s\-\+\(\)]+",
                requirement_candidate,
            )
        )

        is_same_as_name = (
            normalized_requirement
            == str(
                lead_data.get(
                    "name",
                    "",
                )
            ).strip().casefold()
        )

        if (
                requirement_candidate
                and context_data.get("next_field") == "requirement"
                and normalized_requirement
                not in INVALID_REQUIREMENTS
                and not is_phone_like
                and not is_same_as_name
                and (
                len(requirement_candidate.split()) >= 3
                or looks_like_requirement_or_buying_signal(
            requirement_candidate)
        )
        ):

            existing_requirement = str(
                lead_data.get(
                    "requirement",
                    "",
                )
            ).strip()

            existing_word_count = len(
                existing_requirement.split()
            )

            new_word_count = len(
                requirement_candidate.split()
            )


            normalized_candidate = (
                requirement_candidate.casefold()
            )


            is_low_quality = (
                    normalized_candidate
                    in LOW_QUALITY_REQUIREMENTS
            )

            should_replace_requirement = False

            if not existing_requirement:

                should_replace_requirement = (
                    not is_low_quality
                )


            elif (
                    new_word_count
                    > existing_word_count):

                should_replace_requirement = True

            if should_replace_requirement:
                lead_data["requirement"] = (
                    requirement_candidate
                )

                logger.info(
                    "fsm_requirement_captured",
                    extra={
                        "session_id": str(session.id),
                        "requirement": requirement_candidate,
                        "replaced_existing": bool(
                            existing_requirement
                        ),
                    },
                )

        # ---------------------------------------------------------------------
        # PERSIST STATE IMMEDIATELY
        # ---------------------------------------------------------------------

        context_data["lead_data"] = lead_data

        session.context_data = context_data

        logger.info(
            "fsm_partial_state_persisted",
            extra={
                "session_id": str(session.id),
                "lead_keys": list(
                    lead_data.keys()
                ),
            },
        )

        # ---------------------------------------------------------------------
        # DETERMINISTIC FSM PROGRESSION
        # ---------------------------------------------------------------------

        missing_fields = (
            _compute_missing_fields(
                lead_data,
                required_fields,
            )
        )


        logger.info(
            "fsm_progression_evaluation",
            extra={
                "session_id": str(session.id),
                "required_fields": required_fields,
                "missing_fields": missing_fields,
                "lead_data": lead_data,
            },
        )


        # ---------------------------------------------------------
        # REQUIRED CONVERSATIONAL CONFIRMATION
        # IMPORTANT:
        # Existing DB values must NOT skip asking
        # ---------------------------------------------------------

        is_conversation_complete = (
            not _compute_conversational_missing_fields(
                lead_data,
                required_fields,
            )
        )

        existing_lead = None

        captured_phone = str(
            lead_data.get("phone", "")
        ).strip()



        if captured_phone:
            existing_lead = await db.scalar(
                select(Lead).where(
                    Lead.client_id == client.id,
                    Lead.phone == captured_phone,
                )
            )
        # ---------------------------------------------------------
        # FORCE FULL CONVERSATIONAL RE-CAPTURE
        # FOR EXPLICIT LEAD RESTARTS
        # ---------------------------------------------------------

        if has_explicit_lead_phrase:

            conversational_missing = []

            if not context_data.get("name_collected"):
                conversational_missing.append("name")

            if not context_data.get("phone_collected"):
                conversational_missing.append("phone")

            if not context_data.get("requirement_collected"):
                conversational_missing.append("requirement")

            is_conversation_complete = (
                    len(conversational_missing) == 0
            )

        if is_conversation_complete:

            if existing_lead:

                existing_lead.name = lead_data.get(
                    "name",
                    existing_lead.name,
                )

                existing_lead.phone = lead_data.get(
                    "phone",
                    existing_lead.phone,
                )

                new_requirement = str(
                    lead_data.get(
                        "requirement",
                        "",
                    )
                ).strip()

                if new_requirement:
                    existing_lead.requirement = (
                        _merge_requirement(
                            existing_lead.requirement,
                            new_requirement,
                        )
                    )

                existing_lead.session_id = session.id

                existing_lead.source = (
                    session.channel
                )

                existing_lead.updated_at = utcnow()

                await db.flush()
                await db.refresh(existing_lead)

                context_data["captured_lead_id"] = (
                    str(existing_lead.id)
                )

                logger.info(
                    "fsm_existing_lead_updated",
                    extra={
                        "session_id": str(session.id),
                        "lead_id": str(existing_lead.id),
                        "phone": captured_phone,
                    },
                )
                lead_capture_result = LeadCaptureResult(
                    lead_id=existing_lead.id,
                    is_repeat=True,
                    lead_row=existing_lead,
                )

            # -------------------------------------------------------
            # CREATE NEW LEAD
            # -------------------------------------------------------

            else:

                new_lead = Lead(
                    client_id=client.id,
                    session_id=session.id,
                    name=lead_data.get("name"),
                    phone=lead_data.get("phone"),
                    requirement=lead_data.get(
                        "requirement"
                    ),

                    # IMPORTANT:
                    # Use REAL transport channel
                    source=session.channel,

                    # IMPORTANT:
                    # Use ENUM not raw string
                    status=LeadStatus.new,
                )

                db.add(new_lead)

                await db.flush()
                await db.refresh(new_lead)

                context_data["captured_lead_id"] = (
                    str(new_lead.id)
                )

                logger.info(
                    "fsm_new_lead_created",
                    extra={
                        "session_id": str(session.id),
                        "lead_id": str(new_lead.id),
                        "phone": captured_phone,
                    },
                )
                lead_capture_result = LeadCaptureResult(
                    lead_id=new_lead.id,
                    is_repeat=False,
                    lead_row=new_lead,
                )

            # -------------------------------------------------------
            # RESET VALIDATION STATE
            # -------------------------------------------------------

            context_data["next_field"] = None

            context_data["retry_count"] = 0

            context_data.pop(
                "validation_error",
                None,
            )

            context_data.pop(
                "last_invalid_value",
                None,
            )

            context_data.pop(
                "last_requested_field",
                None,
            )
            context_data.pop(
                "fsm_started_at",
                None,
            )

            logger.info(
                "fsm_auto_capture_completed",
                extra={
                    "session_id": str(session.id),
                    "lead_data": lead_data,
                },
            )

            # -------------------------------------------------------
            # FSM TRANSITION
            # -------------------------------------------------------

            fsm_state, _ = await transition_fsm(
                db,
                FSMTransitionRequest(
                    session=session,
                    from_state=LeadFSMState.collecting,
                    to_state=LeadFSMState.captured,
                    event_type="lead_auto_captured",
                    payload={
                        "lead_keys": list(
                            lead_data.keys()
                        )
                    },
                ),
            )

            session.context_data = context_data
            session.lead_fsm_state = fsm_state

            return (
                fsm_state,
                context_data,
                lead_capture_result,
            )
    # ---------------------------------------------------------------------
    # NEXT FIELD DETERMINATION
    # ---------------------------------------------------------------------

        if fsm_state == LeadFSMState.collecting:
            # -------------------------------------------------------------
            # CONVERSATIONAL FIELD ORDER
            # IMPORTANT:
            # Preserve natural human conversational sequence
            # -------------------------------------------------------------


            remaining_missing = (
                _compute_conversational_missing_fields(
                    lead_data,
                    required_fields,
                )
            )

            context_data["next_field"] = (
                remaining_missing[0]
                if remaining_missing
                else None
            )

            logger.info(
                "fsm_next_field_updated",
                extra={
                    "session_id": str(session.id),
                    "new_next_field": context_data.get(
                        "next_field"
                    ),
                    "remaining_missing": remaining_missing,
                },
            )


    # -------------------------------------------------------------------------
    # FINAL PERSIST
    # -------------------------------------------------------------------------

    session.context_data = context_data
    session.lead_fsm_state = fsm_state

    logger.info(
        "fsm_state_persisted",
        extra={
            "session_id": str(session.id),
            "fsm_state": fsm_state.value,
            "next_field": context_data.get(
                "next_field"
            ),
            "lead_keys": list(
                context_data.get(
                    "lead_data",
                    {}
                ).keys()
            ),
        },
    )

    return (
        fsm_state,
        context_data,
        lead_capture_result,
    )
