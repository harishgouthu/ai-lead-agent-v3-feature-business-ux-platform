from lingua import Language
from lingua import LanguageDetectorBuilder


# =========================================================
# DETECTOR
# =========================================================

_detector = (
    LanguageDetectorBuilder
    .from_languages(
        Language.ENGLISH,
        Language.HINDI,
        Language.TELUGU,
        Language.TAMIL,
        Language.KANNADA,
        Language.MALAYALAM,
        Language.BENGALI,
        Language.GUJARATI,
        Language.MARATHI,
        Language.PUNJABI,
    )
    .build()
)


# =========================================================
# LANGUAGE MAP
# =========================================================

LANG_MAP = {
    Language.ENGLISH: "en",
    Language.HINDI: "hi",
    Language.TELUGU: "te",
    Language.TAMIL: "ta",
    Language.KANNADA: "kn",
    Language.MALAYALAM: "ml",
    Language.BENGALI: "bn",
    Language.GUJARATI: "gu",
    Language.MARATHI: "mr",
    Language.PUNJABI: "pa",
}


# =========================================================
# DETECT LANGUAGE
# =========================================================

def detect_language(text: str) -> str:
    try:

        text = str(text or "").strip()

        if not text:
            return "auto"

        language = _detector.detect_language_of(text)

        if language is None:
            return "auto"

        return LANG_MAP.get(language, "auto")

    except Exception:
        return "auto"