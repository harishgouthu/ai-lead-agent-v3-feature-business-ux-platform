from __future__ import annotations

import logging
import re
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    ChatSession,
    Client,
    LeadCaptureMode,
    LeadFSMState,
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
    NO_CONFIRMATIONS,
    YES_CONFIRMATIONS,
)
from app.services.orchestration.helpers.lead import get_required_fields, is_lead_complete
from app.services.orchestration.helpers.normalization import normalize_phone
from app.services.policies.lead_policy import should_trigger_lead_flow, looks_like_requirement_or_buying_signal

logger = logging.getLogger(__name__)

flow_engine = LeadFlowDecisionEngine()
extraction_engine = LeadExtractionEngine()
validation_engine = LeadValidationEngine()
retry_engine = LeadRetryEngine()
recovery_engine = LeadRecoveryEngine()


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


def _extract_trigger_name(raw_value: str) -> str | None:
    match = re.search(
        r"\b(?:call me|contact me|callback|call back)\s+([A-Za-z][A-Za-z' -]{1,48})\b",
        str(raw_value or ""),
        flags=re.IGNORECASE,
    )
    if not match:
        return None

    candidate = match.group(1).strip(" .,!?")
    candidate = re.sub(
        r"\b(?:today|tomorrow|morning|afternoon|evening|night|please|pls)\b.*$",
        "",
        candidate,
        flags=re.IGNORECASE,
    ).strip(" .,!?")

    if not candidate or len(candidate.split()) > 3:
        return None

    if not extraction_engine._is_valid_name_candidate(candidate):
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
) -> tuple[LeadFSMState, dict[str, Any]]:

    # -------------------------------------------------------------------------
    # INITIAL STATE
    # -------------------------------------------------------------------------

    fsm_state = session.lead_fsm_state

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

    consent_granted = bool(
        context_data.get(
            "soft_cta_consent_granted"
        )
    )

    required_fields = get_required_fields(
        client
    )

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

        return fsm_state, context_data
    # -------------------------------------------------------------------------
    # EARLY EXIT
    # -------------------------------------------------------------------------

    if (
            client.lead_capture_mode
            == LeadCaptureMode.disabled
    ):
        session.context_data = context_data
        session.lead_fsm_state = fsm_state

        return fsm_state, context_data

    if fsm_state == LeadFSMState.captured:
        session.context_data = context_data
        session.lead_fsm_state = fsm_state

        return fsm_state, context_data

    raw_value = str(
        message or ""
    ).strip()

    normalized_message = re.sub(
        r"\s+",
        " ",
        raw_value.lower(),
    ).strip()

    if not normalized_message:
        session.context_data = context_data
        session.lead_fsm_state = fsm_state

        return fsm_state, context_data

    # -------------------------------------------------------------------------
    # SAFE GREETING HANDLING
    # -------------------------------------------------------------------------

    if flow_engine.is_pure_greeting_only(
        raw_value
    ):

        if (
            fsm_state
            == LeadFSMState.collecting
            and not context_data.get(
                "lead_data"
            )
            and not context_data.get(
                "next_field"
            )
        ):

            logger.info(
                "fsm_reset_from_empty_greeting",
                extra={
                    "session_id": str(session.id),
                },
            )

            fsm_state = LeadFSMState.idle

            context_data["lead_data"] = {}

            context_data["next_field"] = None

        session.context_data = context_data
        session.lead_fsm_state = fsm_state

        return fsm_state, context_data

    # -------------------------------------------------------------------------
    # INIT
    # -------------------------------------------------------------------------

    context_data.setdefault(
        "lead_data",
        {},
    )

    if not isinstance(
        context_data["lead_data"],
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

    # -------------------------------------------------------------------------
    # SAFE NEXT FIELD VALIDATION
    # -------------------------------------------------------------------------

    next_field = context_data.get(
        "next_field"
    )

    if (
        next_field
        and next_field
        not in required_fields
        and next_field != "confirm"
    ):

        logger.warning(
            "fsm_invalid_next_field_detected",
            extra={
                "next_field": next_field,
                "session_id": str(session.id),
            },
        )

        context_data["next_field"] = (
            required_fields[0]
        )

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
        is_low_intent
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
        and any(
            phrase in normalized_message
            for phrase in EXPLICIT_LEAD_PHRASES
        )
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
        intent in {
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
            first_word
            in INFORMATIONAL_PREFIXES
            and not any(
                p in normalized_message
                for p in EXPLICIT_LEAD_PHRASES
            )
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

    # -------------------------------------------------------------------------
    # START FLOW
    # -------------------------------------------------------------------------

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
                payload={"intent": intent},
            ),
        )

        logger.info(
            "fsm_transition",
            extra={
                "session_id": str(session.id),
                "from_state": LeadFSMState.idle.value,
                "to_state": LeadFSMState.collecting.value,
            },
        )

        initial_field = next(
            (
                field
                for field in required_fields
                if not context_data.get(
                "lead_data",
                {}
            ).get(field)
            ),
            required_fields[0],
        )

        # IMPORTANT:
        # Do NOT reset full context here.
        # Reset destroys already extracted
        # conversational entities.

        context_data.setdefault(
            "lead_data",
            {}
        )

        context_data["next_field"] = (
            initial_field
        )

        context_data["retry_count"] = 0

        context_data.pop(
            "validation_error",
            None,
        )

        lead_data = context_data["lead_data"]

        retry_count = 0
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
            "fsm_extraction_debug",
            extra={
                "raw_value": raw_value,
                "extracted_name": extracted.name,
                "extracted_phone": extracted.phone,
                "lead_data_before": lead_data,
            },
        )

        # ---------------------------------------------------------------------
        # SAFE ENTITY MERGE
        # ---------------------------------------------------------------------

        current_next_field = context_data.get(
            "next_field"
        )

        # ---------------------------------------------------------------------
        # PHONE EXTRACTION
        # ---------------------------------------------------------------------

        if (
                extracted.phone
                and current_next_field in {
            "phone",
            None,
        }
        ):

            normalized_phone = normalize_phone(
                extracted.phone
            )

            if normalized_phone:
                lead_data["phone"] = (
                    normalized_phone
                )

                context_data["retry_count"] = 0

                context_data.pop(
                    "validation_error",
                    None,
                )

        # ---------------------------------------------------------------------
        # INVALID NAME FILTERS
        # ---------------------------------------------------------------------

        INVALID_NAME_VALUES = {
            "yes",
            "no",
            "ok",
            "okay",
            "confirm",
            "confirmed",
            "contact",
            "call me",
            "callback",
            "call back",
            "services",
            "service",
            "details",
        }

        # ---------------------------------------------------------------------
        # NAME EXTRACTION
        # ---------------------------------------------------------------------

        if (
                extracted.name
                and current_next_field in {
            "name",
            None,
        }
        ):

            cleaned_name = (
                str(extracted.name)
                .strip()
            )

            normalized_name = (
                cleaned_name.lower()
            )

            is_numeric = bool(
                re.fullmatch(
                    r"\d+",
                    cleaned_name,
                )
            )

            if (
                    len(cleaned_name) >= 2
                    and normalized_name
                    not in INVALID_NAME_VALUES
                    and not is_numeric
            ):

                lead_data["name"] = (
                    cleaned_name.title()
                )

                context_data["retry_count"] = 0

                context_data.pop(
                    "validation_error",
                    None,
                )

            else:

                logger.warning(
                    "invalid_name_rejected",
                    extra={
                        "session_id": str(session.id),
                        "candidate": cleaned_name,
                    },
                )

        # ---------------------------------------------------------------------
        # TRIGGER NAME FALLBACK
        # ---------------------------------------------------------------------

        if (
                not lead_data.get("name")
                and current_next_field in {
            "name",
            None,
        }
        ):

            trigger_name = _extract_trigger_name(
                raw_value
            )

            if trigger_name:
                lead_data["name"] = (
                    trigger_name
                )

        # ---------------------------------------------------------------------
        # REQUIREMENT EXTRACTION
        # ---------------------------------------------------------------------

        requirement_candidate = (
            str(
                extracted.requirements
                or ""
            ).strip()
        )

        normalized_requirement = (
            requirement_candidate.lower()
        )

        INVALID_REQUIREMENTS = {
            "yes",
            "no",
            "ok",
            "okay",
        }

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
        ).strip().lower()
        )

        if (
                requirement_candidate
                and normalized_requirement
                not in INVALID_REQUIREMENTS
                and not is_phone_like
                and not is_same_as_name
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

            # -----------------------------------------------------------------
            # Prefer latest meaningful requirement
            # -----------------------------------------------------------------

            if (
                    not existing_requirement
                    or new_word_count >= existing_word_count
            ):

                lead_data["requirement"] = (
                    requirement_candidate
                )

            else:

                logger.info(
                    "fsm_requirement_preserved",
                    extra={
                        "session_id": str(session.id),
                        "existing_requirement": existing_requirement,
                        "new_requirement": requirement_candidate,
                    },
                )

        else:

            logger.info(
                "invalid_requirement_rejected",
                extra={
                    "session_id": str(session.id),
                    "candidate": requirement_candidate,
                },
            )

        # ---------------------------------------------------------------------
        # UPDATED LEAD DATA
        # ---------------------------------------------------------------------

        context_data["lead_data"] = lead_data

        has_name = bool(
            str(
                lead_data.get(
                    "name",
                    "",
                )
            ).strip()
        )

        has_phone = bool(
            str(
                lead_data.get(
                    "phone",
                    "",
                )
            ).strip()
        )

        # ---------------------------------------------------------------------
        # DETERMINISTIC FIELD ADVANCE
        # ---------------------------------------------------------------------

        current_next_field = context_data.get(
            "next_field"
        )

        # -------------------------------------------------------------
        # If currently asking NAME and name captured
        # -------------------------------------------------------------

        if (
                current_next_field == "name"
                and has_name
        ):

            remaining_field = next(
                (
                    field
                    for field in required_fields
                    if (
                        field != "name"
                        and not lead_data.get(field)
                )
                ),
                None,
            )

            context_data["next_field"] = (
                remaining_field
            )

        # -------------------------------------------------------------
        # If currently asking PHONE and phone captured
        # -------------------------------------------------------------

        elif (
                current_next_field == "phone"
                and has_phone
        ):

            if is_lead_complete(
                    lead_data,
                    required_fields,
            ):

                context_data["next_field"] = None

            else:

                remaining_field = next(
                    (
                        field
                        for field in required_fields
                        if not lead_data.get(field)
                    ),
                    None,
                )

                context_data["next_field"] = (
                    remaining_field
                )

        # -------------------------------------------------------------
        # Fallback recovery:
        # name exists but phone missing
        # -------------------------------------------------------------

        elif (
                current_next_field is None
                and has_name
                and not has_phone
        ):

            remaining_field = next(
                (
                    field
                    for field in required_fields
                    if not lead_data.get(field)
                ),
                "phone",
            )

            context_data["next_field"] = (
                remaining_field
            )

        # -------------------------------------------------------------
        # Fallback recovery:
        # phone exists but name missing
        # -------------------------------------------------------------

        elif (
                current_next_field is None
                and has_phone
                and not has_name
        ):

            remaining_field = next(
                (
                    field
                    for field in required_fields
                    if not lead_data.get(field)
                ),
                "name",
            )

            context_data["next_field"] = (
                remaining_field
            )

        # -------------------------------------------------------------
        # Fully completed
        # -------------------------------------------------------------

        elif has_name and has_phone:

            context_data["next_field"] = None

        # ---------------------------------------------------------------------
        # PERSIST UPDATED LEAD DATA
        # ---------------------------------------------------------------------

        context_data["lead_data"] = lead_data

        session.context_data = context_data

        logger.info(
            "fsm_field_progression",
            extra={
                "session_id": str(session.id),
                "lead_data": lead_data,
                "next_field": context_data.get(
                    "next_field"
                ),
                "has_name": has_name,
                "has_phone": has_phone,
            },
        )

        # ---------------------------------------------------------------------
        # AUTO CAPTURE
        # ---------------------------------------------------------------------

        if is_lead_complete(
                lead_data,
                required_fields,
        ):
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

            logger.info(
                "fsm_auto_capture_completed",
                extra={
                    "session_id": str(session.id),
                    "lead_data": lead_data,
                },
            )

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

            return fsm_state, context_data

    # -------------------------------------------------------------------------
    # FINAL METHOD RETURN
    # -------------------------------------------------------------------------

    session.context_data = context_data

    session.lead_fsm_state = fsm_state

    return fsm_state, context_data
