from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True)
class RetrievalConfidenceResult:
    sufficiency_score: float
    hallucination_risk: float
    ambiguity_detected: bool


class RetrievalConfidenceEngine:
    def score(self, *, query: str, chunks: list[str]) -> RetrievalConfidenceResult:
        density = min(len(chunks) / 6.0, 1.0)
        overlap = 1.0 if any(token.lower() in " ".join(chunks).lower() for token in query.split()[:3]) else 0.3
        sufficiency = round((0.6 * density) + (0.4 * overlap), 3)
        risk = round(1.0 - sufficiency, 3)
        return RetrievalConfidenceResult(
            sufficiency_score=sufficiency,
            hallucination_risk=risk,
            ambiguity_detected=sufficiency < 0.45,
        )
