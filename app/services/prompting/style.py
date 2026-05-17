from .types import PromptContext


class StylePromptModule:
    def build(self, context: PromptContext) -> str:
        return "STYLE POLICY: Act as an enterprise advisor with warm, professional, conversational tone."
