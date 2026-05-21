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
            or "en"
        )

        script_type = (
            context.context_data.get(
                "script_type",
                "native_or_roman_auto",
            )
            or "native_or_roman_auto"
        )

        language_name = self.LANGUAGE_NAMES.get(
            language_code,
            "English",
        )

        normalized_fsm_state = str(
            getattr(
                context.fsm_state,
                "value",
                context.fsm_state,
            )
            or ""
        ).strip().lower()

        # ---------------------------------------------------------
        # ACTIVE FSM LANGUAGE POLICY
        # ---------------------------------------------------------

        if normalized_fsm_state in {
            "collecting",
            "confirming",
            "paused",
        }:

            return f"""
CRITICAL LANGUAGE + SCRIPT POLICY (FSM MODE):

- Reply ONLY in {language_name}.
- Maintain consistent language throughout the response.
- Follow ONLY the latest user language preference.
- Never switch languages unless the latest user message explicitly changes language.
- Ignore retrieval chunk language drift.
- Ignore older assistant language continuity.
- Keep FSM replies short and deterministic.
- Avoid multilingual mixing.
- Avoid translating unnecessarily.
- Preserve user script continuity carefully.

SCRIPT CONTINUITY RULES:
- If the user types in native script, reply in native script.
- If the user types in Romanized form, preserve Romanized continuity naturally.
- Do not force native script unnecessarily.
- Do not mix multiple scripts in one response unless explicitly requested.

FSM LANGUAGE RULES:
- Keep lead collection prompts concise.
- Do not add unnecessary English phrases inside native-language replies.
- During paused FSM state, answer interruption in the same user language.
- Resume collection in the same language used before pause.

AUTHORITATIVE USER LANGUAGE:
{language_name}

CURRENT SCRIPT STYLE:
{script_type}
""".strip()

        # ---------------------------------------------------------
        # STANDARD LANGUAGE POLICY
        # ---------------------------------------------------------

        return f"""
CRITICAL LANGUAGE + SCRIPT POLICY:

- Reply ONLY in {language_name}.
- Maintain consistent language throughout the entire response.
- Never switch languages unless the latest user message explicitly changes language.
- Never explain language policy to the user.
- Ignore retrieval chunk language differences.
- Ignore multilingual memory drift from previous assistant replies.
- Only follow the CURRENT user language preference.
- Avoid accidental multilingual mixing.
- Preserve the user's natural communication style.

SCRIPT CONTINUITY RULES:
- If the user types in native script, reply in native script.
- If the user types in Romanized form, preserve Romanized continuity naturally.
- Do not force native script unnecessarily.
- Do not mix multiple scripts in one response unless explicitly requested.
- Preserve readable and natural multilingual flow for Indian languages.

MULTILINGUAL SAFETY RULES:
- Do not inject unrelated English phrases into native-language replies.
- Do not translate proper nouns unnecessarily.
- Keep retrieval summaries aligned with the user's language preference.
- If retrieved content is in another language, summarize it in the user's chosen language.

AUTHORITATIVE USER LANGUAGE:
{language_name}

CURRENT SCRIPT STYLE:
{script_type}
""".strip()