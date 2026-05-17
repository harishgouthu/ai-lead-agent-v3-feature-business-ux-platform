from .types import PromptContext


class MemoryPromptModule:

    def build(
        self,
        context: PromptContext,
    ) -> str:

        requirement = (
            context.requirement_context
            or ""
        ).strip()

        if len(requirement) > 200:

            requirement = (
                requirement[:200]
                + "..."
            )

        return f"""
            MEMORY POLICY:
            
            - Preserve business/topic continuity.
            - Preserve requirement continuity.
            - Do NOT force previous conversation language.
            - If the user explicitly switches language,
              immediately follow the new language.
            - Language preference overrides conversation continuity.
            
            Requirement context:
            {requirement or 'None'}
            """.strip()