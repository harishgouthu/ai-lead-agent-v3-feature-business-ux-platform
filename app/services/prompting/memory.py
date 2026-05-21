from .types import PromptContext


class MemoryPromptModule:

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

        requirement = (
            context.requirement_context
            or ""
        ).strip()

        # ---------------------------------------------------------
        # SAFE REQUIREMENT TRUNCATION
        # ---------------------------------------------------------

        if len(requirement) > 200:

            requirement = (
                requirement[:200]
                + "..."
            )

        # ---------------------------------------------------------
        # ACTIVE FSM SAFETY
        # ---------------------------------------------------------

        if normalized_fsm_state in {
            "collecting",
            "confirming",
            "paused",
        }:

            return f"""
MEMORY POLICY:

- Preserve current lead collection state only.
- Do not inject unrelated historical memory.
- Do not reuse stale lead information automatically.
- Prefer current conversation context over older memory.
- Do not invent prior conversational continuity.
- Do not say:
  - "as discussed earlier"
  - "as mentioned before"
  - "continuing from earlier"
  unless explicitly present in current visible history.
- During active FSM flow, memory influence must remain minimal.
- Never overwrite newly collected lead fields using memory.
- Preserve requirement continuity carefully and conservatively.
- Language switching by the user overrides historical preference.

Current requirement context:
{requirement or 'None'}
""".strip()

        # ---------------------------------------------------------
        # STANDARD MEMORY MODE
        # ---------------------------------------------------------

        return f"""
MEMORY POLICY:

- Preserve useful business and topic continuity.
- Preserve requirement continuity when relevant.
- Prefer recent conversation context over older memory.
- Never invent prior conversational continuity.
- Never assume inferred memory is confirmed user data.
- Do not automatically reuse stale lead information.
- Do not force previous conversation language.
- If the user explicitly switches language,
  immediately follow the new language.
- Language preference overrides historical continuity.
- Use memory conservatively and only when clearly relevant.
- Avoid repetitive callbacks to older conversations unless helpful.

Requirement context:
{requirement or 'None'}
""".strip()