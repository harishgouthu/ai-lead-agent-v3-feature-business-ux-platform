from .types import PromptContext


class RetrievalPromptModule:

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
        # DISABLE RETRIEVAL NARRATIVE DURING ACTIVE FSM
        # ---------------------------------------------------------

        if normalized_fsm_state in {
            "collecting",
            "confirming",
        }:
            return ""

        # ---------------------------------------------------------
        # RETRIEVAL CONTEXT STATE
        # ---------------------------------------------------------

        has_chunks = bool(
            context.retrieved_chunks
        )

        # ---------------------------------------------------------
        # SAFE RETRIEVAL POLICY
        # ---------------------------------------------------------

        base_policy = """
RETRIEVAL POLICY:

- Use only the supplied retrieval context when relevant.
- Keep answers grounded in retrieved content.
- Never fabricate facts, citations, companies, pricing, or contact details.
- Never pretend retrieved information came from the user.
- Never say:
  - "thank you for sharing"
  - "based on the information you've provided"
  - "you researched"
  - "you found"
  unless explicitly true from conversation history.
- If retrieval context is weak, incomplete, or unavailable, clearly say so.
- Prefer concise, factual responses over narrative explanations.
- Do not invent conversational continuity.
- Do not hallucinate missing business information.
- If multiple retrieved chunks conflict, acknowledge uncertainty.
- Keep responses traceable to retrieved context.
""".strip()

        # ---------------------------------------------------------
        # EMPTY RETRIEVAL GUARD
        # ---------------------------------------------------------

        if not has_chunks:

            return (
                base_policy
                + "\n\n"
                + """
EMPTY CONTEXT RULES:

- Retrieved context is unavailable or insufficient.
- Do not guess missing information.
- Ask for clarification only if necessary.
- Prefer saying information is unavailable rather than fabricating details.
""".strip()
            )

        # ---------------------------------------------------------
        # RETRIEVAL PRESENT RULES
        # ---------------------------------------------------------

        return (
            base_policy
            + "\n\n"
            + """
RETRIEVAL RESPONSE RULES:

- Use retrieved chunks directly and accurately.
- Summarize retrieved information cleanly.
- Avoid marketing filler and exaggerated tone.
- Do not overstate confidence beyond retrieved evidence.
- Keep retrieval answers clear, grounded, and professional.
""".strip()
        )