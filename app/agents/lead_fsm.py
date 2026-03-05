from __future__ import annotations

"""
agents/lead_fsm.py — Lead Capture Finite-State Machine

Collects name, phone, and requirement from a user over multiple turns
and persists a Lead record to the database on completion.

States:
  IDLE        — Not yet started
  COLLECTING  — Actively collecting fields (name → phone → requirement)
  CAPTURED    — All fields collected, Lead row created (terminal)

  CONFIRMING removed — was defined but never used in any transition.

Design notes:
  - transition() is pure/sync — no I/O, safe to unit test in isolation
  - transition_and_persist() handles DB + notification side effects
  - Duplicate lead guard — CAPTURED state is terminal, re-calling is a no-op
  - Channel validated before DB insert — bad channel string → graceful fallback
  - Notification fires AFTER flush so lead.id is available
  - Internal _step key stripped from context_data before persisting to DB
"""


import logging
from dataclasses import dataclass, field

from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.prompts import LEAD_COMPLETE_MESSAGE
from app.db.models import ChannelEnum, ChatSession, Lead, LeadFSMState
from app.services.notification import notify_lead_captured

logger = logging.getLogger(__name__)

# ── Valid FSM states ───────────────────────────────────────────────────────────

_VALID_STATES = frozenset({"IDLE", "COLLECTING", "CAPTURED"})

# Collection steps in order
_STEPS = ("name", "phone", "requirement")


# ── FSM ────────────────────────────────────────────────────────────────────────

@dataclass
class LeadFSM:
    """
    Finite-state machine for collecting lead contact details.

    Usage:
        fsm = LeadFSM()
        state, marker = fsm.transition(user_input)
        # marker: "ask_name" | "ask_phone" | "ask_requirement" | "complete" | None
    """

    state: str = "IDLE"
    data: dict[str, str] = field(default_factory=dict)

    def transition(self, user_input: str) -> tuple[str, str | None]:
        """
        Apply one FSM transition given the user's latest input.

        Returns:
            (new_state, marker)
            marker is a string key the orchestrator uses to look up a
            reply template, or None if no transition occurred.

        Notes:
            - CAPTURED is terminal — no further transitions
            - Invalid state self-heals to IDLE
            - Empty input does not advance the machine
        """
        text = (user_input or "").strip()

        # Self-heal corrupted state (e.g. from bad DB deserialization)
        if self.state not in _VALID_STATES:
            logger.warning(
                "LeadFSM: invalid state '%s' — resetting to IDLE", self.state
            )
            self.state = "IDLE"

        # Terminal state — no further transitions
        if self.state == "CAPTURED":
            return self.state, None

        # Don't advance on empty input
        if not text:
            current_step = self.data.get("_step", "name")
            return self.state, f"ask_{current_step}"

        # ── IDLE → start collection ────────────────────────────────────────────
        if self.state == "IDLE":
            self.state = "COLLECTING"
            self.data["_step"] = "name"
            return self.state, "ask_name"

        # ── COLLECTING → collect fields in order ───────────────────────────────
        if self.state == "COLLECTING":
            step = self.data.get("_step", "name")

            if step == "name":
                self.data["name"] = text
                self.data["_step"] = "phone"
                return self.state, "ask_phone"

            if step == "phone":
                self.data["phone"] = text
                self.data["_step"] = "requirement"
                return self.state, "ask_requirement"

            if step == "requirement":
                self.data["requirement"] = text
                self.state = "CAPTURED"
                # _step no longer needed — remove before persisting
                self.data.pop("_step", None)
                return self.state, "complete"

        return self.state, None

    def current_prompt_marker(self) -> str | None:
        """
        Return the current ask marker without advancing the machine.
        Used when re-rendering the current question after an error.
        """
        if self.state == "IDLE":
            return "ask_name"
        if self.state == "COLLECTING":
            step = self.data.get("_step", "name")
            return f"ask_{step}"
        return None  # CAPTURED has no pending question

    def to_dict(self) -> dict:
        """Serialise FSM state for storage in ChatSession.context_data."""
        return {
            "fsm_state": self.state,
            # Omit _step from persisted data — it's internal bookkeeping
            **{k: v for k, v in self.data.items() if k != "_step"},
        }

    @classmethod
    def from_dict(cls, data: dict) -> "LeadFSM":
        """Restore FSM from serialised ChatSession.context_data."""
        fsm = cls(state=data.get("fsm_state", "IDLE"))
        fsm.data = {k: v for k, v in data.items() if k != "fsm_state"}
        return fsm


# ── Persistence ────────────────────────────────────────────────────────────────

async def transition_and_persist(
    fsm: LeadFSM,
    db: AsyncSession,
    session: ChatSession,
    user_input: str,
    client_id: str,
    channel: str,
) -> tuple[str, str | None, str | None]:
    """
    Advance the FSM, persist state to the ChatSession, and create
    a Lead record on completion.

    Args:
        fsm:        Current LeadFSM instance
        db:         Active DB session (caller must commit)
        session:    ChatSession row to update
        user_input: Latest message from the user
        client_id:  Tenant scope
        channel:    Source channel string (e.g. "web", "whatsapp")

    Returns:
        (state, marker, completion_message)
        completion_message is set only when marker == "complete"
    """
    state, marker = fsm.transition(user_input)

    # Persist FSM state to session — strip internal _step key
    session.lead_fsm_state = LeadFSMState(state)
    session.context_data = fsm.to_dict()

    completion_message: str | None = None

    if marker == "complete":
        # Guard: only create lead if session doesn't already have one
        # Prevents duplicate leads if this path is called twice
        if session.lead_id is not None:
            logger.warning(
                "LeadFSM: transition_and_persist called with marker=complete "
                "but session already has lead_id=%s — skipping duplicate",
                session.lead_id,
            )
        else:
            # Validate channel — bad string falls back to "web"
            try:
                source = ChannelEnum(channel)
            except ValueError:
                logger.warning(
                    "LeadFSM: unknown channel '%s' — defaulting to 'web'", channel
                )
                source = ChannelEnum.web

            lead = Lead(
                client_id=client_id,
                session_id=session.id,
                name=fsm.data.get("name", "").strip(),
                phone=fsm.data.get("phone", "").strip(),
                requirement=fsm.data.get("requirement", "").strip(),
                source=source,
            )
            db.add(lead)

            # Flush to get lead.id before notification
            # Notification service needs the lead_id for the notification payload
            await db.flush()

            # Link session → lead
            session.lead_id = lead.id

            logger.info(
                "Lead created: lead_id=%s client_id=%s session_id=%s",
                lead.id, client_id, session.id,
            )

            # Fire notification — after flush, lead.id is available
            # Notification failure must not abort the lead creation
            try:
                await notify_lead_captured(client_id=client_id, lead=lead)
            except Exception as exc:
                logger.error(
                    "Lead notification failed (non-fatal): "
                    "lead_id=%s client_id=%s error=%s",
                    lead.id, client_id, exc,
                )

            completion_message = LEAD_COMPLETE_MESSAGE

    else:
        # Non-terminal transition — flush session state update only
        await db.flush()

    return state, marker, completion_message