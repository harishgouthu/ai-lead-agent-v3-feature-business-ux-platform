from .types import PromptContext


class FormattingPromptModule:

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
        # ACTIVE FSM FORMATTING
        # ---------------------------------------------------------

        if normalized_fsm_state in {
            "collecting",
            "confirming",
            "paused",
        }:

            return """
FORMATTING POLICY:

- Keep responses extremely concise.
- Prefer single short questions.
- Use minimal formatting during FSM flow.
- Avoid large paragraphs.
- Avoid unnecessary greetings or filler.
- Prefer direct and mobile-friendly responses.
- Keep replies easy to scan in WhatsApp and Telegram.
- Avoid excessive punctuation or emojis.
- Keep lead collection responses under 2 short sentences.
""".strip()

        # ---------------------------------------------------------
        # STANDARD FORMATTING MODE
        # ---------------------------------------------------------

        return """
FORMATTING POLICY:

- Prefer short paragraphs for readability.
- Use bullet points when listing features, pricing, services, or retrieved details.
- Keep responses concise and easy to scan.
- Avoid giant walls of text.
- Format answers for mobile chat interfaces like WhatsApp and Telegram.
- Keep retrieval summaries clean and structured.
- Prefer clarity over decorative formatting.
- Use spacing naturally between sections.
- Avoid repetitive formatting patterns.
- Keep CTA suggestions visually separated and minimal.
- Prefer structured formatting for pricing, contact, and service information.
""".strip()