from .types import PromptContext


class MemoryPromptModule:
    def build(self, context: PromptContext) -> str:
        requirement = (context.requirement_context or "").strip()
        if len(requirement) > 200:
            requirement = requirement[:200] + "..."
        return f"MEMORY POLICY: Preserve topic continuity. Requirement context: {requirement or 'None'}."
