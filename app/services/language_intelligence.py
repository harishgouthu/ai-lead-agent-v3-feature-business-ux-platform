class LanguageIntelligenceEngine:
    def detect_route(self, text: str, fallback_language: str = "en") -> dict[str, str]:
        lowered = text.lower()
        if any(tok in lowered for tok in ["naku", "telugu", "andi"]):
            return {"language": "te", "script": "roman"}
        if any(tok in lowered for tok in ["namaste", "ka", "hai"]):
            return {"language": "hi", "script": "roman"}
        return {"language": fallback_language, "script": "native_or_roman_auto"}
