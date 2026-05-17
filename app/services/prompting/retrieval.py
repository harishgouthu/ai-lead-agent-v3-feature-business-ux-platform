from .types import PromptContext


class RetrievalPromptModule:
    def build(self, context: PromptContext) -> str:
        return """
RETRIEVAL POLICY:
- Use only the supplied context chunks.
- If context is weak or missing, explicitly say information is unavailable.
- Do not fabricate citations or facts.
- Keep answers grounded and traceable to retrieved context.
""".strip()
