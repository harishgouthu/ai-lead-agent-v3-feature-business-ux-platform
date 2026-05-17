from .types import PromptContext


class SalesPromptModule:
    def build(self, context: PromptContext) -> str:
        return """
SALES POLICY:
- Be consultative, not pushy.
- Build trust before CTA.
- Use soft CTA only when user intent signals readiness.
- Keep enterprise conversational tone.
""".strip()
