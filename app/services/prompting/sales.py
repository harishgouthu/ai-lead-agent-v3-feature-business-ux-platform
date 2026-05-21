from .types import PromptContext


class SalesPromptModule:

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
        # DISABLE SALES NARRATIVE DURING ACTIVE FSM
        # ---------------------------------------------------------

        if normalized_fsm_state in {
            "collecting",
            "confirming",
            "paused",
        }:
            return ""

        # ---------------------------------------------------------
        # SAFE SALES POLICY
        # ---------------------------------------------------------

        return """
SALES POLICY:

- Be consultative, factual, and concise.
- Build trust naturally through accurate answers.
- Use soft CTA only when user intent clearly signals readiness.
- Never use aggressive sales narration.
- Never invent conversational continuity.
- Never pretend the user shared information unless explicitly present in chat history.
- Never say:
  - "thank you for sharing"
  - "based on the information you've provided"
  - "you researched"
  - "you found"
  unless explicitly true from conversation history.
- Present retrieved information directly and clearly.
- Avoid repetitive CTA behavior.
- Keep responses human, professional, and grounded.
- Prefer direct answers before suggesting next steps.
- During informational queries, prioritize clarity over conversion pressure.
- If contact/help is requested, offer assistance naturally without pushiness.
""".strip()