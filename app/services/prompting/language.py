from .types import PromptContext


class LanguagePromptModule:
    def build(self, context: PromptContext) -> str:
        language = context.context_data.get("user_language", "auto")
        script_type = context.context_data.get("script_type", "auto")
        return f"""
CRITICAL LANGUAGE + SCRIPT INSTRUCTION:
- Reply in the user's language and script style.
- Preserve native-script vs Roman-script continuity.
- Do not switch language/script unless user explicitly asks.
User language hint: {language}
User script type hint: {script_type}
""".strip()
