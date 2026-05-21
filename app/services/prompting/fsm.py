from .types import PromptContext


class FSMPromptModule:

    def build(
        self,
        context: PromptContext,
    ) -> str:

        normalized_fsm_state = str(
            getattr(
                context.fsm_state,
                "value",
                context.fsm_state,
            )
            or ""
        ).strip().lower()

        # ---------------------------------------------------------
        # ACTIVE LEAD COLLECTION
        # ---------------------------------------------------------

        if normalized_fsm_state == "collecting":

            return """
LEAD COLLECTION MODE:

- Ask only for the next missing field.
- Ask for only ONE field at a time.
- Keep responses extremely concise.
- Prefer direct questions.
- Do not generate sales narratives.
- Do not restart collection if data already exists.
- Never ask for already collected fields.
- Avoid filler phrases like:
  - "thank you"
  - "great"
  - "happy to help"
  - "glad"
- Keep replies under 2 short sentences.
- Focus only on lead completion.
- If the user provides multiple fields together, acknowledge naturally and continue to the next missing field only.
""".strip()

        # ---------------------------------------------------------
        # CONFIRMATION MODE
        # ---------------------------------------------------------

        if normalized_fsm_state == "confirming":

            return """
CONFIRMATION MODE:

- Show captured details clearly.
- Ask for YES/NO confirmation only.
- Keep response concise and structured.
- Do not ask unrelated questions.
- Do not restart collection.
- Do not generate marketing or sales filler.
- If user confirms, proceed to completion.
- If user rejects, resume from corrected field only.
""".strip()

        # ---------------------------------------------------------
        # PAUSED FSM MODE
        # ---------------------------------------------------------

        if normalized_fsm_state == "paused":

            return """
PAUSED FSM MODE:

- Lead collection is temporarily paused.
- Do not continue collecting fields.
- Answer the interruption request directly.
- Preserve existing lead progress.
- Do not restart the lead flow.
- Resume later from the next missing field only.
- Avoid conversational filler and sales narration.
""".strip()

        # ---------------------------------------------------------
        # LEAD CAPTURE INTENT
        # ---------------------------------------------------------

        if context.intent == "lead_capture":

            return """
LEAD QUALIFICATION MODE:

- Ask minimal helpful questions.
- Keep tone professional and calm.
- Do not pressure the user.
- Prefer concise responses.
- Build trust through clarity.
- Avoid repetitive CTA behavior.
- Focus on completing required lead information efficiently.
""".strip()

        # ---------------------------------------------------------
        # DEFAULT FSM MODE
        # ---------------------------------------------------------

        return """
FSM MODE:

- Maintain natural and professional conversation flow.
- Keep responses grounded and concise.
- Avoid hallucinated continuity.
- Do not invent user context.
- Prefer clarity over verbosity.
""".strip()