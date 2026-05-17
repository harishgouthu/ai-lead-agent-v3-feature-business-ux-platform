from .types import PromptContext


class LanguagePromptModule:

    LANGUAGE_NAMES = {
        "en": "English",
        "te": "Telugu",
        "hi": "Hindi",
        "ta": "Tamil",
        "kn": "Kannada",
        "ml": "Malayalam",
        "bn": "Bengali",
        "mr": "Marathi",
        "gu": "Gujarati",
        "pa": "Punjabi",
        "or": "Odia",
    }

    def build(
        self,
        context: PromptContext,
    ) -> str:

        language_code = (
            context.context_data.get(
                "user_language",
                "en",
            )
        )

        script_type = (
            context.context_data.get(
                "script_type",
                "native_or_roman_auto",
            )
        )

        language_name = self.LANGUAGE_NAMES.get(
            language_code,
            "English",
        )

        return f"""
CRITICAL LANGUAGE + SCRIPT POLICY:

- Reply ONLY in {language_name}.
- Maintain consistent language throughout the entire response.
- Never randomly switch languages.
- Never translate unless the user explicitly requests translation.
- Never respond in German, French, or any unrelated language unless explicitly requested by the user.
- Ignore retrieval chunk language differences.
- Ignore multilingual memory drift from previous assistant replies.
- Only follow the CURRENT user's language preference.
- Preserve the user's script style continuity.

SCRIPT CONTINUITY RULES:
- If the user types in native script, reply in native script.
- If the user types in Romanized form, preserve Romanized continuity when natural.
- Do not force native script unnecessarily.
- Do not mix multiple scripts in one response unless user explicitly requests it.

CURRENT USER LANGUAGE:
{language_name}

CURRENT SCRIPT STYLE:
{script_type}
""".strip()