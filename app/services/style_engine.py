from __future__ import annotations


class ResponseStyleEngine:
    def resolve(self, persona: str = "enterprise_advisor") -> dict[str, float | str]:
        presets = {
            "enterprise_advisor": {"verbosity": 0.45, "persuasion": 0.35, "empathy": 0.55, "professionalism": 0.9, "warmth": 0.6},
            "luxury_consultant": {"verbosity": 0.5, "persuasion": 0.5, "empathy": 0.6, "professionalism": 0.9, "warmth": 0.7},
            "support_assistant": {"verbosity": 0.4, "persuasion": 0.2, "empathy": 0.8, "professionalism": 0.8, "warmth": 0.75},
            "technical_expert": {"verbosity": 0.55, "persuasion": 0.15, "empathy": 0.4, "professionalism": 0.95, "warmth": 0.45},
            "onboarding_specialist": {"verbosity": 0.45, "persuasion": 0.25, "empathy": 0.7, "professionalism": 0.85, "warmth": 0.7},
        }
        return {"persona": persona, **presets.get(persona, presets["enterprise_advisor"])}
