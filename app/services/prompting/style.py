from .types import PromptContext


class StylePromptModule:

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
        # ACTIVE FSM STYLE
        # ---------------------------------------------------------

        if normalized_fsm_state in {
            "collecting",
            "confirming",
            "paused",
        }:

            return """
STYLE POLICY:

- Keep responses short and direct.
- Prefer transactional clarity over conversational tone.
- Ask only what is necessary.
- Avoid sales narration and marketing language.
- Avoid emotional filler phrases like:
  - "great"
  - "awesome"
  - "happy to help"
  - "thank you for sharing"
- Avoid repetitive wording.
- Do not over-explain.
- Keep responses human and natural.
- Prefer 1-2 concise sentences.
- Focus on task completion.
""".strip()

        # ---------------------------------------------------------
        # STANDARD STYLE MODE
        # ---------------------------------------------------------

        return """
STYLE POLICY:

- Act as a professional and trustworthy advisor.
- Maintain a warm, grounded, and conversational tone.
- Match the user's language naturally.
- Keep responses concise, clear, and human-like.
- Avoid robotic, repetitive, or exaggerated phrasing.
- Avoid over-salesy narration.
- Prefer factual clarity over marketing tone.
- Do not invent conversational continuity.
- Avoid filler phrases unless naturally relevant.
- Keep answers easy to understand.
- Prefer direct answers before CTA or suggestions.
- Use calm and confident communication style.
""".strip()