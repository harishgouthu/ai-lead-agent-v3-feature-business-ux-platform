from .types import PromptContext


class StylePromptModule:

    def build(
        self,
        context: PromptContext,
    ) -> str:

        return """
            STYLE POLICY:
            
            - Act as an enterprise advisor.
            - Maintain warm, professional, conversational tone.
            - Match the user's language naturally.
            - Keep responses concise and human-like.
            - Avoid robotic or repetitive phrasing.
            """.strip()