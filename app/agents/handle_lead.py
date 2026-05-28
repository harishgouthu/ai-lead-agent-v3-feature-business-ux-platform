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

def _normalize_phone(raw: str) -> str | None:
    digits = re.sub(r"\D", "", str(raw or ""))
    if digits.isdigit() and 10 <= len(digits) <= 13:
        return digits
    return None


def _get_required_fields(client: Client) -> list[str]:
    """
    FINAL PRODUCTION VERSION

    ✔ Only contact fields handled by FSM
    ✔ Removes qualification fields (handled earlier)
    ✔ Prevents bad conversation flow
    ✔ Supports client customization safely
    """

    fields = getattr(client, "required_lead_fields", None)

    # 🔥 Default safe fields (ONLY contact)
    default_fields = ["name", "phone"]

    if not fields:
        return default_fields

    # 🔥 Normalize + clean
    cleaned = [
        str(f).strip().lower()
        for f in fields
        if f and str(f).strip()
    ]

    # 🔥 Remove qualification fields (handled before FSM)
    EXCLUDED_FIELDS = {
        "budget",
        "location",
        "timeline",
        "requirement",
        "intent",
        "query",
    }

    filtered = [f for f in cleaned if f not in EXCLUDED_FIELDS]

    # 🔥 Ensure minimum required fields exist
    if "name" not in filtered:
        filtered.insert(0, "name")

    if "phone" not in filtered:
        filtered.append("phone")

    return filtered


async def _handle_lead_fsm(
    db: AsyncSession,
    session: ChatSession,
    message: str,
    intent: str,
    client: Client,
    is_low_intent: bool = False,
    skip_llm_trigger: bool = False,
) -> tuple[LeadFSMState, dict[str, Any]]:

    fsm_state = session.lead_fsm_state
    context_data_raw = session.context_data if isinstance(session.context_data, dict) else {}
    context_data: dict[str, Any] = dict(context_data_raw)
    required_fields = _get_required_fields(client)

    if client.lead_capture_mode == LeadCaptureMode.disabled:
        return fsm_state, context_data

    raw_value = str(message or "").strip()

    if fsm_state == LeadFSMState.captured:

        if any(
                phrase in raw_value.lower()
                for phrase in EXPLICIT_LEAD_PHRASES
        ):

            existing_lead = dict(
                context_data.get("lead_data", {})
            )

            # if existing details available
            if (
                    existing_lead.get("name")
                    and existing_lead.get("phone")
            ):
                context_data["callback_requested"] = True

                context_data["reconfirm_existing_lead"] = True

                context_data["next_field"] = "reuse_confirmation"

                fsm_state, _ = await transition_fsm(
                    db,
                    FSMTransitionRequest(
                        session=session,
                        from_state=LeadFSMState.captured,
                        to_state=LeadFSMState.confirming,
                        event_type="lead_reconfirmation_started",
                    ),
                )

                return fsm_state, context_data

            # fallback if old details missing
            context_data["lead_data"] = {}
            context_data["next_field"] = "name"

            fsm_state, _ = await transition_fsm(
                db,
                FSMTransitionRequest(
                    session=session,
                    from_state=LeadFSMState.captured,
                    to_state=LeadFSMState.collecting,
                    event_type="lead_reopened",
                ),
            )

            return fsm_state, context_data
        return fsm_state, context_data



    # ─────────────────────────────
    # 🔥 INIT
    # ─────────────────────────────
    context_data.setdefault("lead_data", {})
    if not isinstance(context_data["lead_data"], dict):
        logger.warning("fsm_lead_data_corruption_detected", extra={"session_id": str(session.id)})
        context_data["lead_data"] = {}
    lead_data: dict[str, Any] = dict(context_data["lead_data"])
    retry_count = int(context_data.get("retry_count", 0) or 0)

    should_start_flow = False
    lead_trigger_source = "fallback"
    llm_skipped_reason = None
    if not is_low_intent:
        if intent == "lead_capture":
            should_start_flow = True
            lead_trigger_source = "intent"
            llm_skipped_reason = "intent"

        elif intent == "contact":
            should_start_flow = False
            lead_trigger_source = "contact_info_intent"
            llm_skipped_reason = "contact_info_intent"

        elif len(raw_value.split()) <= 2 and intent not in {"lead_capture", "contact"}:
            should_start_flow = False
            lead_trigger_source = "short_message_guard"
            llm_skipped_reason = "intent"
        elif intent == "product_inquiry":

            if any(
                    phrase in raw_value.lower()
                    for phrase in EXPLICIT_LEAD_PHRASES
            ):
                should_start_flow = True
                lead_trigger_source = "explicit_callback"
            else:
                should_start_flow = False
                lead_trigger_source = "product_first_flow"
        elif skip_llm_trigger:
            should_start_flow = False
            lead_trigger_source = "noise_guard"
            llm_skipped_reason = "intent"
        else:
            should_start_flow = await should_trigger_lead_flow(raw_value, intent)
            lead_trigger_source = "llm"
    else:
        llm_skipped_reason = "intent"


    if (
            not should_start_flow
            and fsm_state == LeadFSMState.idle
            and any(phrase in raw_value.lower() for phrase in EXPLICIT_LEAD_PHRASES)
    ):
        should_start_flow = True
        lead_trigger_source = "fallback"

    logger.info(
        "fsm_lead_trigger_evaluated",
        extra={
            "session_id": str(session.id),
            "intent": intent,
            "is_low_intent": is_low_intent,
            "should_start_flow": should_start_flow,
            "lead_trigger_source": lead_trigger_source,
            "llm_skipped_reason": llm_skipped_reason,
        },
    )
    # ─────────────────────────────
    # 🟢 START FLOW
    # ─────────────────────────────
    # Final safety guard: do not start lead flow for informational intents unless explicit lead phrase exists
    if intent in {"general", "services", "pricing", "documents"}:
        if not any(p in raw_value.lower() for p in EXPLICIT_LEAD_PHRASES):
            should_start_flow = False
    if fsm_state == LeadFSMState.idle and should_start_flow:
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
            extra={"session_id": str(session.id), "from_state": "idle", "to_state": "collecting", "event": "lead_flow_started"},
        )

        context_data["lead_data"] = {}
        context_data["next_field"] = required_fields[0]
        return fsm_state, context_data

    # ─────────────────────────────
    # 🟡 COLLECTING
    # ─────────────────────────────
    if fsm_state == LeadFSMState.collecting:

        # 🔥 ONLY reset if no data collected AND bot is not actively waiting for a field
        QUESTION_INTENTS = {
            "general",
            "pricing",
            "services",
            "contact",
            "product_inquiry",
        }

        if intent in QUESTION_INTENTS and not lead_data and not should_start_flow:
            if context_data.get("next_field"):
                # Bot asked a question and is waiting for user input (name/phone)
                # Do NOT reset — fall through to extraction below
                pass
            else:
                if fsm_state != LeadFSMState.idle:
                    fsm_state, _ = await transition_fsm(
                        db,
                        FSMTransitionRequest(
                            session=session,
                            from_state=LeadFSMState.collecting,
                            to_state=LeadFSMState.idle,
                            event_type="lead_flow_reset_non_lead_intent",
                            payload={"intent": intent},
                        ),
                    )
                return fsm_state, {
                    "lead_data": {},
                    "next_field": None,
                }

        # ─────────────────────────
        # 🔥 MULTI-FIELD EXTRACTION
        # ─────────────────────────

        text = raw_value.lower()

        # phone
        phone_match = _normalize_phone(text)
        if phone_match:
            lead_data["phone"] = phone_match

        # name
        # name
        if "name" not in lead_data:

            INVALID_NAME_PATTERNS = [
                r"^what is\s+",
                r"^who is\s+",
                r"^tell me about\s+",
                r"^about\s+",
                r"^explain\s+",
                r"^price",
                r"^pricing",
                r"^services",
                r"^contact",
            ]

            def is_valid_name(value: str) -> bool:
                val = value.lower().strip()

                if any(re.search(p, val) for p in INVALID_NAME_PATTERNS):
                    return False

                if any(char.isdigit() for char in val):
                    return False

                if len(val.split()) > 4:
                    return False

                return True

            name_match = re.search(
                r"\b(?:my name is|i am|this is)\s+([A-Za-z][A-Za-z\-' ]{0,48})\b",
                raw_value,
                flags=re.IGNORECASE,
            )

            if name_match:
                extracted_name = name_match.group(1).strip(" .,!?")

                if extracted_name and is_valid_name(extracted_name):
                    lead_data["name"] = extracted_name.title()

            else:
                words = raw_value.split()

                # Handle: "hareesh 9912897433"
                if len(words) >= 1:
                    possible_name = words[0]

                    if (
                            len(possible_name) > 2
                            and possible_name.isalpha()
                            and is_valid_name(possible_name)
                            and not _normalize_phone(possible_name)
                    ):
                        lead_data["name"] = possible_name.title()
        # requirement
        if (
            len(raw_value.strip()) > 5
            and (
                intent in {"product_inquiry", "lead_capture", "pricing"}
                or _looks_like_requirement_or_buying_signal(raw_value)
            )
        ):
            lead_data["requirement"] = raw_value

        context_data["lead_data"] = lead_data

        has_name = bool(str(lead_data.get("name", "")).strip())
        has_phone = bool(str(lead_data.get("phone", "")).strip())
        if has_name and not has_phone:
            context_data["next_field"] = "phone"
            context_data["retry_count"] = retry_count
            return fsm_state, context_data
        if has_phone and not has_name:
            context_data["next_field"] = "name"
            context_data["retry_count"] = retry_count
            return fsm_state, context_data

        # ─────────────────────────
        # 🔥 AUTO COMPLETE
        # ─────────────────────────
        if _is_lead_complete(lead_data, required_fields):

            context_data["next_field"] = "confirm"

            fsm_state, _ = await transition_fsm(
                db,
                FSMTransitionRequest(
                    session=session,
                    from_state=LeadFSMState.collecting,
                    to_state=LeadFSMState.confirming,
                    event_type="all_fields_collected",
                    payload={"lead_keys": list(lead_data.keys())},
                ),
            )
            logger.info(
                "fsm_transition",
                extra={"session_id": str(session.id), "from_state": "collecting", "to_state": "confirming", "event": "all_fields_collected"},
            )
            context_data["retry_count"] = 0
            return fsm_state, context_data

        # ─────────────────────────
        # 🔁 NORMAL FIELD FLOW
        # ─────────────────────────

        next_field = context_data.get("next_field") or required_fields[0]
        value = raw_value

        # VALIDATION
        if next_field == "phone":
            value = _normalize_phone(raw_value) or ""
            if not value:
                context_data["validation_error"] = "invalid_phone"
                retry_count += 1
                context_data["retry_count"] = retry_count
                if retry_count > 3:
                    logger.warning("fsm_retry_limit_reached", extra={"session_id": str(session.id), "state": fsm_state.value})
                    context_data["retry_count"] = 0
                    context_data["next_field"] = required_fields[0]
                    context_data["lead_data"] = {}
                    fsm_state, _ = await transition_fsm(
                        db,
                        FSMTransitionRequest(
                            session=session,
                            from_state=LeadFSMState.collecting,
                            to_state=LeadFSMState.idle,
                            event_type="lead_flow_reset_retry_limit",
                            payload={"field": "phone"},
                        ),
                    )
                    return fsm_state, context_data
                return fsm_state, context_data

        elif next_field == "name":
            value = raw_value.strip().title()

            INVALID_NAME_PATTERNS = [
                r"^what is\s+",
                r"^who is\s+",
                r"^tell me about\s+",
                r"^about\s+",
                r"^pricing",
                r"^services",
                r"^contact",
                r"^explain",
            ]

            if (
                    len(value) < 2
                    or any(
                re.search(pattern, raw_value.lower())
                for pattern in INVALID_NAME_PATTERNS
            )
                    or any(char.isdigit() for char in raw_value)
            ):
                context_data["validation_error"] = "invalid_name"
                retry_count += 1
                context_data["retry_count"] = retry_count

                if retry_count > 3:
                    logger.warning(
                        "fsm_retry_limit_reached",
                        extra={
                            "session_id": str(session.id),
                            "state": fsm_state.value
                        }
                    )

                    context_data["retry_count"] = 0
                    context_data["next_field"] = required_fields[0]
                    context_data["lead_data"] = {}

                    fsm_state, _ = await transition_fsm(
                        db,
                        FSMTransitionRequest(
                            session=session,
                            from_state=LeadFSMState.collecting,
                            to_state=LeadFSMState.idle,
                            event_type="lead_flow_reset_retry_limit",
                            payload={"field": "name"},
                        ),
                    )

                    return fsm_state, context_data

                return fsm_state, context_data
        context_data.pop("validation_error", None)
        context_data["retry_count"] = 0

        lead_data[next_field] = value
        context_data["lead_data"] = lead_data

        try:
            idx = required_fields.index(next_field)
        except ValueError:
            idx = -1

        next_index = idx + 1

        if next_index < len(required_fields):
            context_data["next_field"] = required_fields[next_index]
            return fsm_state, context_data

        # move to confirm
        context_data["next_field"] = "confirm"

        fsm_state, _ = await transition_fsm(
            db,
            FSMTransitionRequest(
                session=session,
                from_state=LeadFSMState.collecting,
                to_state=LeadFSMState.confirming,
                event_type="all_fields_collected",
                payload={"lead_keys": list(lead_data.keys())},
            ),
        )
        logger.info(
            "fsm_transition",
            extra={"session_id": str(session.id), "from_state": "collecting", "to_state": "confirming", "event": "all_fields_collected"},
        )
        context_data["retry_count"] = 0
        return fsm_state, context_data

    # ─────────────────────────────
    # 🔵 CONFIRMING
    # ─────────────────────────────
    if fsm_state == LeadFSMState.confirming:

        confirm = raw_value.lower()
        if context_data.get("next_field") == "reuse_confirmation":

            # user wants existing details
            if confirm in {
                "yes",
                "y",
                "continue",
                "same",
                "ok",
            }:

                context_data["lead_recaptured"] = True
                # 🔥 IMPORTANT
                context_data["update_existing_lead"] = True

                context_data["new_lead_source"] = "existing_reconfirmation"

                fsm_state, _ = await transition_fsm(
                    db,
                    FSMTransitionRequest(
                        session=session,
                        from_state=LeadFSMState.confirming,
                        to_state=LeadFSMState.captured,
                        event_type="existing_lead_reconfirmed",
                    ),
                )

                return fsm_state, context_data

            # user wants new details
            elif confirm in {
                "new",
                "change",
                "update",
                "edit",
                "no",
                "n",
            }:
                context_data["force_new_lead"] = True

                context_data["lead_data"] = {}

                context_data["next_field"] = "name"

                context_data["retry_count"] = 0

                fsm_state, _ = await transition_fsm(
                    db,
                    FSMTransitionRequest(
                        session=session,
                        from_state=LeadFSMState.confirming,
                        to_state=LeadFSMState.collecting,
                        event_type="collect_new_lead_details",
                    ),
                )

                return fsm_state, context_data

        if confirm in {"yes", "y", "confirm", "ok", "sure"}:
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
            logger.info(
                "fsm_transition",
                extra={"session_id": str(session.id), "from_state": "confirming", "to_state": "captured", "event": "lead_confirmed"},
            )
            return fsm_state, context_data

        elif confirm in {"no", "n", "edit", "change"}:
            context_data["lead_data"] = {}
            context_data["next_field"] = required_fields[0]

            fsm_state, _ = await transition_fsm(
                db,
                FSMTransitionRequest(
                    session=session,
                    from_state=LeadFSMState.confirming,
                    to_state=LeadFSMState.collecting,
                    event_type="lead_declined",
                ),
            )
            logger.info(
                "fsm_transition",
                extra={"session_id": str(session.id), "from_state": "confirming", "to_state": "collecting", "event": "lead_declined"},
            )
            return fsm_state, context_data

        context_data["validation_error"] = "confirm_unclear"
        retry_count += 1
        context_data["retry_count"] = retry_count
        if retry_count > 3:
            logger.warning("fsm_confirm_retry_limit_reached", extra={"session_id": str(session.id)})
            context_data["lead_data"] = {}
            context_data["next_field"] = required_fields[0]
            context_data["retry_count"] = 0
            fsm_state, _ = await transition_fsm(
                db,
                FSMTransitionRequest(
                    session=session,
                    from_state=LeadFSMState.confirming,
                    to_state=LeadFSMState.collecting,
                    event_type="lead_confirm_retry_reset",
                ),
            )
            return fsm_state, context_data
        return fsm_state, context_data

    # ─────────────────────────────
    # ⚠️ SAFE RESET
    # ─────────────────────────────
    return fsm_state, context_data