async def generate_suggestions(
    query: str,
    intent: str,
    chunks: list[str],
    fsm_state: str
) -> list[str]:

    # ❌ Don't show during lead capture
    if fsm_state in ["collecting", "confirming"]:
        return []

    context = "\n".join(chunks[:3]) if chunks else ""

    prompt = f"""
Generate 3 short follow-up questions based ONLY on the context.

User Query:
{query}

Context:
{context}

Rules:
- Use ONLY context
- No hallucination
- Max 3 questions
- Keep short
- No numbering

Output:
"""

    try:
        from app.services.llm import complete

        result = await complete(prompt)

        suggestions = [
            line.strip("-• ").strip()
            for line in result.split("\n")
            if line.strip()
        ]

        return suggestions[:3]

    except Exception:
        return []