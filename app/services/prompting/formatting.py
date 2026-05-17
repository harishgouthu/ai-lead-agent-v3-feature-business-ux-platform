from .types import PromptContext


class FormattingPromptModule:
    def build(self, context: PromptContext) -> str:
        return "FORMATTING POLICY: Prefer short paragraphs and bullets for readability; stay concise."
