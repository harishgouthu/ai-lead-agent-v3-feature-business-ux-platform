"""Lead capture finite-state machine."""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.prompts import LEAD_COMPLETE_MESSAGE
from app.db.models import ChannelEnum, ChatSession, Lead, LeadFSMState
from app.services.notification import notify_new_lead

@dataclass
class LeadFSM:
    """State machine for collecting lead details."""

    state: str = "IDLE"
    data: dict[str, str] = field(default_factory=dict)

    def transition(self, user_input: str) -> tuple[str, str | None]:
        """Apply FSM transition for the next user input."""
        text = user_input.strip()
        if self.state not in {"IDLE", "COLLECTING", "CONFIRMING", "CAPTURED"}:
            self.state = "IDLE"

        if self.state == "IDLE":
            self.state = "COLLECTING"
            self.data["_step"] = "name"
            return self.state, "ask_name"
        if self.state == "COLLECTING" and self.data.get("_step", "name") == "name":
            self.data["name"] = text
            self.data["_step"] = "phone"
            return self.state, "ask_phone"
        if self.state == "COLLECTING" and self.data.get("_step") == "phone":
            self.data["phone"] = text
            self.data["_step"] = "requirement"
            return self.state, "ask_requirement"
        if self.state == "COLLECTING" and self.data.get("_step") == "requirement":
            self.data["requirement"] = text
            self.state = "CAPTURED"
            self.data.pop("_step", None)
            return self.state, "complete"
        return self.state, None

    async def transition_and_persist(
        self,
        db: AsyncSession,
        session: ChatSession,
        user_input: str,
        client_id: str,
        channel: str,
    ) -> tuple[str, str | None, str | None]:
        """Transition, persist session state, and create lead on completion."""
        state, marker = self.transition(user_input)
        session.lead_fsm_state = LeadFSMState(state)
        session.context_data = self.data

        completion_message: str | None = None
        if marker == "complete":
            lead = Lead(
                client_id=client_id,
                session_id=session.id,
                name=self.data.get("name", ""),
                phone=self.data.get("phone", ""),
                requirement=self.data.get("requirement", ""),
                source=ChannelEnum(channel),
            )
            db.add(lead)
            await notify_new_lead(client_id, self.data)
            completion_message = LEAD_COMPLETE_MESSAGE

        await db.flush()
        return state, marker, completion_message
