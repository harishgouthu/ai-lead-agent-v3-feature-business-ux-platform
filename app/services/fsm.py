# from __future__ import annotations
#
# from dataclasses import dataclass
#
# from fastapi import HTTPException, status
# from sqlalchemy import select
# from sqlalchemy.ext.asyncio import AsyncSession
#
# from app.db.models import ChatSession, LeadFlowEvent, LeadFSMState
#
#
# VALID_STATE_TRANSITIONS: dict[LeadFSMState, set[LeadFSMState]] = {
#     LeadFSMState.idle: {LeadFSMState.collecting},
#     LeadFSMState.collecting: {LeadFSMState.confirming, LeadFSMState.idle},
#     LeadFSMState.confirming: {LeadFSMState.captured, LeadFSMState.collecting, LeadFSMState.idle},
#     LeadFSMState.captured: {LeadFSMState.idle},
# }
#
#
# @dataclass(slots=True)
# class FSMTransitionRequest:
#     session: ChatSession
#     to_state: LeadFSMState
#     event_type: str
#     lead_id: int | None = None
#     field_name: str | None = None
#     field_value: str | None = None
#     payload: dict | None = None
#     from_state: LeadFSMState | None = None
#
#
# def mask_pii(value: str | None, field_name: str | None = None) -> str | None:
#     """Mask PII values for event logging.
#
#     - phone: keep only last 3 visible digits => "****567"
#     - email: keep first char of local/domain and preserve TLD => "j***@g***.com"
#     """
#     if value is None:
#         return None
#
#     text = value.strip()
#     if not text:
#         return text
#
#     if field_name == "phone":
#         digits = "".join(ch for ch in text if ch.isdigit())
#         if not digits:
#             return "****"
#         return f"****{digits[-3:]}"
#
#     if field_name == "email" or "@" in text:
#         local, _, domain = text.partition("@")
#         if not local or not domain:
#             return "***"
#
#         domain_name, dot, suffix = domain.rpartition(".")
#         if not dot:
#             domain_name, suffix = domain, ""
#
#         local_masked = f"{local[0]}***"
#         domain_masked = f"{(domain_name[0] if domain_name else domain[0])}***"
#         return f"{local_masked}@{domain_masked}{'.' + suffix if suffix else ''}"
#
#     # best-effort generic masking for unknown PII
#     if len(text) <= 3:
#         return "***"
#     return f"***{text[-3:]}"
#
#
# async def _resolve_current_state(db: AsyncSession, request: FSMTransitionRequest) -> LeadFSMState:
#     """Resolve current FSM state from append-only event history first."""
#     if request.from_state is not None:
#         return request.from_state
#
#     latest_event = (
#         await db.execute(
#             select(LeadFlowEvent)
#             .where(
#                 LeadFlowEvent.session_id == request.session.id,
#                 LeadFlowEvent.client_id == request.session.client_id,
#             )
#             .order_by(LeadFlowEvent.created_at.desc(), LeadFlowEvent.id.desc())
#             .limit(1)
#         )
#     ).scalar_one_or_none()
#
#     if latest_event is None:
#         return LeadFSMState.idle
#
#     try:
#         return LeadFSMState(latest_event.to_state)
#     except ValueError:
#         return LeadFSMState.idle
#
#
# async def transition_fsm(
#     db: AsyncSession,
#     request: FSMTransitionRequest,
# ) -> tuple[LeadFSMState, LeadFlowEvent]:
#     """Write LeadFlowEvent append-only record and then update ChatSession cache.
#
#     Raises:
#         HTTPException(422): INVALID_FSM_TRANSITION when state jump is illegal.
#     """
#     current_state = await _resolve_current_state(db, request)
#     allowed_next = VALID_STATE_TRANSITIONS.get(current_state, set())
#
#     if request.to_state not in allowed_next:
#         raise HTTPException(
#             status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
#             detail={
#                 "code": "INVALID_FSM_TRANSITION",
#                 "message": f"Invalid transition: {current_state.value} -> {request.to_state.value}",
#             },
#         )
#
#     event = LeadFlowEvent(
#         session_id=request.session.id,
#         client_id=request.session.client_id,
#         lead_id=request.lead_id,
#         event_type=request.event_type,
#         from_state=current_state.value,
#         to_state=request.to_state.value,
#         field_name=request.field_name,
#         field_value=mask_pii(request.field_value, request.field_name),
#         payload=request.payload or {},
#     )
#     db.add(event)
#
#     # Update denormalized cache strictly AFTER writing event.
#     request.session.lead_fsm_state = request.to_state
#
#     await db.flush()
#     return request.to_state, event



from __future__ import annotations

"""
fsm.py — Lead Capture Finite State Machine

Manages state transitions for the lead capture conversation flow.
Every transition is written as an append-only LeadFlowEvent record.
The ChatSession.lead_fsm_state column is a denormalized cache — always
updated AFTER the event is persisted.

Valid transitions:
  IDLE       → COLLECTING
  COLLECTING → CONFIRMING | IDLE (reset)
  CONFIRMING → CAPTURED | COLLECTING (declined) | IDLE (reset)
  CAPTURED   → (terminal — no further transitions allowed)

PII masking:
  field_value is masked before insert so the event log never stores
  raw phone numbers or email addresses.
"""

import logging
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import ChatSession, LeadFlowEvent, LeadFSMState

logger = logging.getLogger(__name__)


# ── FSM transition table ───────────────────────────────────────────────────────

VALID_STATE_TRANSITIONS: dict[LeadFSMState, set[LeadFSMState]] = {
    LeadFSMState.idle: {
        LeadFSMState.collecting,
    },
    LeadFSMState.collecting: {
        LeadFSMState.confirming,
        LeadFSMState.idle,         # reset on non-lead intent
    },
    LeadFSMState.confirming: {
        LeadFSMState.captured,     # user confirmed
        LeadFSMState.collecting,   # user declined → re-collect
        LeadFSMState.idle,         # reset on non-lead intent
    },
    LeadFSMState.captured: set(),  # terminal — no further transitions
}


# ── Domain exception ───────────────────────────────────────────────────────────

class InvalidFSMTransitionError(Exception):
    """
    Raised when a requested FSM transition is not allowed.
    Service layer raises domain exceptions — routers translate to HTTP.
    """
    def __init__(self, from_state: LeadFSMState, to_state: LeadFSMState) -> None:
        self.from_state = from_state
        self.to_state = to_state
        super().__init__(
            f"Invalid FSM transition: {from_state.value} → {to_state.value}"
        )


# ── Request dataclass ──────────────────────────────────────────────────────────

@dataclass(slots=True)
class FSMTransitionRequest:
    session:     ChatSession
    to_state:    LeadFSMState
    event_type:  str
    from_state:  LeadFSMState | None        = None
    lead_id:     int | None                 = None
    field_name:  str | None                 = None
    field_value: str | None                 = None
    payload:     dict[str, Any]             = field(default_factory=dict)


# ── PII masking ────────────────────────────────────────────────────────────────

def mask_pii(value: str | None, field_name: str | None = None) -> str | None:
    """
    Mask PII field values before writing to the event log.

    Rules:
      phone → keep last 3 digits only:  "+91987654****" → "****321"
      email → mask local + domain:      "john@gmail.com" → "j***@g***.com"
      other → keep last 3 chars:        "Some value" → "***lue"
    """
    if value is None:
        return None

    text = value.strip()
    if not text:
        return text

    if field_name == "phone":
        digits = "".join(ch for ch in text if ch.isdigit())
        if not digits:
            return "****"
        return f"****{digits[-3:]}"

    if field_name == "email" or "@" in text:
        local, _, domain = text.partition("@")
        if not local or not domain:
            return "***"
        domain_name, dot, suffix = domain.rpartition(".")
        if not dot:
            domain_name, suffix = domain, ""
        local_masked = f"{local[0]}***"
        domain_masked = f"{(domain_name[0] if domain_name else domain[0])}***"
        return f"{local_masked}@{domain_masked}{'.' + suffix if suffix else ''}"

    # Generic best-effort masking for any other PII field
    if len(text) <= 3:
        return "***"
    return f"***{text[-3:]}"


# ── State resolution ───────────────────────────────────────────────────────────

async def _resolve_current_state(
    db: AsyncSession,
    request: FSMTransitionRequest,
) -> LeadFSMState:
    """
    Resolve the authoritative current FSM state.

    Primary source: request.from_state (passed by orchestrator from session cache).
    Fallback: latest LeadFlowEvent from the append-only event log.

    The fallback exists as a safety net for callers that don't pass from_state,
    and as a consistency check if the session cache is ever out of sync.
    """
    if request.from_state is not None:
        return request.from_state

    # Fallback: query event log (should rarely hit in normal operation)
    logger.debug(
        "FSM: resolving state from event log (from_state not provided): session_id=%s",
        request.session.id,
    )

    latest_event = (
        await db.execute(
            select(LeadFlowEvent)
            .where(
                LeadFlowEvent.session_id == request.session.id,
                LeadFlowEvent.client_id == request.session.client_id,
            )
            .order_by(LeadFlowEvent.created_at.desc(), LeadFlowEvent.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()

    if latest_event is None:
        return LeadFSMState.idle

    try:
        return LeadFSMState(latest_event.to_state)
    except ValueError:
        logger.warning(
            "FSM: unrecognized state in event log '%s' for session_id=%s — defaulting to IDLE",
            latest_event.to_state,
            request.session.id,
        )
        return LeadFSMState.idle


# ── Transition ─────────────────────────────────────────────────────────────────

async def transition_fsm(
    db: AsyncSession,
    request: FSMTransitionRequest,
) -> tuple[LeadFSMState, LeadFlowEvent]:
    """
    Execute an FSM state transition.

    Steps:
      1. Resolve current state
      2. Validate transition against VALID_STATE_TRANSITIONS
      3. Write append-only LeadFlowEvent with PII-masked field_value
      4. Update denormalized session.lead_fsm_state cache
      5. Flush to DB

    Returns:
      (new_state, event) — the resulting state and the persisted event.

    Raises:
      InvalidFSMTransitionError: if the requested transition is not allowed.
    """
    current_state = await _resolve_current_state(db, request)
    allowed_next = VALID_STATE_TRANSITIONS.get(current_state, set())

    if request.to_state not in allowed_next:
        logger.error(
            "Invalid FSM transition attempted: session_id=%s %s → %s (allowed: %s)",
            request.session.id,
            current_state.value,
            request.to_state.value,
            [s.value for s in allowed_next],
        )
        raise InvalidFSMTransitionError(current_state, request.to_state)

    event = LeadFlowEvent(
        session_id=request.session.id,
        client_id=request.session.client_id,
        lead_id=request.lead_id,
        event_type=request.event_type,
        from_state=current_state.value,
        to_state=request.to_state.value,
        field_name=request.field_name,
        field_value=mask_pii(request.field_value, request.field_name),
        payload=request.payload or {},
    )
    db.add(event)

    # Update denormalized cache AFTER writing event — order matters
    request.session.lead_fsm_state = request.to_state

    await db.flush()

    logger.info(
        "FSM transition: session_id=%s %s → %s event_type=%s",
        request.session.id,
        current_state.value,
        request.to_state.value,
        request.event_type,
    )

    return request.to_state, event