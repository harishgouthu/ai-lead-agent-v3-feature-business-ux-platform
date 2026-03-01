from __future__ import annotations

from dataclasses import dataclass

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import ChatSession, LeadFlowEvent, LeadFSMState


VALID_STATE_TRANSITIONS: dict[LeadFSMState, set[LeadFSMState]] = {
    LeadFSMState.idle: {LeadFSMState.collecting},
    LeadFSMState.collecting: {LeadFSMState.confirming, LeadFSMState.idle},
    LeadFSMState.confirming: {LeadFSMState.captured, LeadFSMState.collecting, LeadFSMState.idle},
    LeadFSMState.captured: {LeadFSMState.idle},
}


@dataclass(slots=True)
class FSMTransitionRequest:
    session: ChatSession
    to_state: LeadFSMState
    event_type: str
    lead_id: int | None = None
    field_name: str | None = None
    field_value: str | None = None
    payload: dict | None = None
    from_state: LeadFSMState | None = None


def mask_pii(value: str | None, field_name: str | None = None) -> str | None:
    """Mask PII values for event logging.

    - phone: keep only last 3 visible digits => "****567"
    - email: keep first char of local/domain and preserve TLD => "j***@g***.com"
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

    # best-effort generic masking for unknown PII
    if len(text) <= 3:
        return "***"
    return f"***{text[-3:]}"


async def _resolve_current_state(db: AsyncSession, request: FSMTransitionRequest) -> LeadFSMState:
    """Resolve current FSM state from append-only event history first."""
    if request.from_state is not None:
        return request.from_state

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
        return LeadFSMState.idle


async def transition_fsm(
    db: AsyncSession,
    request: FSMTransitionRequest,
) -> tuple[LeadFSMState, LeadFlowEvent]:
    """Write LeadFlowEvent append-only record and then update ChatSession cache.

    Raises:
        HTTPException(422): INVALID_FSM_TRANSITION when state jump is illegal.
    """
    current_state = await _resolve_current_state(db, request)
    allowed_next = VALID_STATE_TRANSITIONS.get(current_state, set())

    if request.to_state not in allowed_next:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "INVALID_FSM_TRANSITION",
                "message": f"Invalid transition: {current_state.value} -> {request.to_state.value}",
            },
        )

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

    # Update denormalized cache strictly AFTER writing event.
    request.session.lead_fsm_state = request.to_state

    await db.flush()
    return request.to_state, event
