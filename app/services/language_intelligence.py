from __future__ import annotations

import re
import urllib.request
from pathlib import Path

import fasttext


MODEL_DIR = (
    Path(__file__).resolve().parent.parent
    / "models"
)

MODEL_PATH = MODEL_DIR / "lid.176.bin"

MODEL_URL = (
    "https://dl.fbaipublicfiles.com/fasttext/"
    "supervised-models/lid.176.bin"
)


def ensure_model_exists() -> None:

    MODEL_DIR.mkdir(
        parents=True,
        exist_ok=True,
    )

    if MODEL_PATH.exists():
        return

    print("Downloading FastText language model...")

    urllib.request.urlretrieve(
        MODEL_URL,
        MODEL_PATH,
    )

    print("FastText model downloaded successfully.")


class LanguageIntelligenceEngine:

    MIN_LANGUAGE_SWITCH_WORDS = 4

    MIN_CONFIDENCE = 0.75

    SUPPORTED_LANGUAGES = {
        "en",
        "te",
        "hi",
        "ta",
        "kn",
        "ml",
        "bn",
        "mr",
        "gu",
        "pa",
        "or",
    }

    LANGUAGE_PATTERNS = {
        "te": {
            "script": r"[\u0C00-\u0C7F]",
            "roman_tokens": [
                "naku",
                "andi",
                "cheppu",
                "meeru",
                "avunu",
                "kaadu",
                "ippudu",
                "telugu",
                "inka",
                "enti",
            ],
        },
        "hi": {
            "script": r"[\u0900-\u097F]",
            "roman_tokens": [
                "kya",
                "kaise",
                "hai",
                "bhai",
                "mujhe",
                "aap",
                "haan",
                "nahi",
                "hindi",
                "acha",
                "theek",
            ],
        },
    }

    _model = None

    def __init__(self) -> None:

        if (
            LanguageIntelligenceEngine._model
            is None
        ):

            ensure_model_exists()

            LanguageIntelligenceEngine._model = (
                fasttext.load_model(
                    str(MODEL_PATH)
                )
            )

        self.model = (
            LanguageIntelligenceEngine._model
        )

    def detect_route(
        self,
        text: str,
        fallback_language: str = "en",
        existing_language: str | None = None,
    ) -> dict[str, str]:

        cleaned = str(text or "").strip()

        if not cleaned:

            return {
                "language": (
                    existing_language
                    or fallback_language
                ),
                "script": "native_or_roman_auto",
            }

        lowered = cleaned.lower()

        words = lowered.split()

        # -----------------------------------
        # Prevent unstable short-message drift
        # -----------------------------------

        if (
            existing_language
            and len(words)
            < self.MIN_LANGUAGE_SWITCH_WORDS
        ):

            return {
                "language": existing_language,
                "script": self._detect_script(
                    cleaned,
                ),
            }

        # -----------------------------------
        # Strong English safeguard
        # -----------------------------------

        if self._is_strong_english(
            lowered,
        ):

            return {
                "language": "en",
                "script": "roman",
            }

        # -----------------------------------
        # Native script detection first
        # MOST reliable for Indian languages
        # -----------------------------------

        for lang, config in (
            self.LANGUAGE_PATTERNS.items()
        ):

            if re.search(
                config["script"],
                cleaned,
            ):

                return {
                    "language": lang,
                    "script": "native",
                }

        # -----------------------------------
        # Roman token heuristics
        # Better for Hinglish/Roman Telugu
        # -----------------------------------

        for lang, config in (
            self.LANGUAGE_PATTERNS.items()
        ):

            score = 0

            for token in (
                config["roman_tokens"]
            ):

                if re.search(
                    rf"\b{re.escape(token)}\b",
                    lowered,
                ):

                    score += 1

            if score >= 2:

                return {
                    "language": lang,
                    "script": "roman",
                }

        # -----------------------------------
        # fastText fallback
        # -----------------------------------

        try:

            prediction = self.model.predict(
                cleaned.replace("\n", " "),
                k=1,
            )

            label = prediction[0][0]

            confidence = float(
                prediction[1][0]
            )

            language = (
                label.replace(
                    "__label__",
                    "",
                )
                .strip()
                .lower()
            )

        except Exception:

            return {
                "language": (
                    existing_language
                    or fallback_language
                ),
                "script": self._detect_script(
                    cleaned,
                ),
            }

        # -----------------------------------
        # Confidence safeguard
        # -----------------------------------

        if (
            confidence
            < self.MIN_CONFIDENCE
        ):

            return {
                "language": (
                    existing_language
                    or fallback_language
                ),
                "script": self._detect_script(
                    cleaned,
                ),
            }

        # -----------------------------------
        # Restrict unsupported languages
        # Prevent German/French drift
        # -----------------------------------

        if (
            language
            not in self.SUPPORTED_LANGUAGES
        ):

            language = (
                existing_language
                or fallback_language
            )

        return {
            "language": language,
            "script": self._detect_script(
                cleaned,
            ),
        }

    @staticmethod
    def _detect_script(
        text: str,
    ) -> str:

        return (
            "native"
            if re.search(
                r"[^\x00-\x7F]",
                text,
            )
            else "roman"
        )

    @staticmethod
    def _is_strong_english(
        text: str,
    ) -> bool:

        english_patterns = [
            r"\bhello\b",
            r"\bhi\b",
            r"\bhow are you\b",
            r"\bpricing\b",
            r"\bdetails\b",
            r"\bcontact\b",
            r"\bservices\b",
            r"\bprice\b",
            r"\bcall me\b",
            r"\bthank you\b",
        ]

        matches = 0

        for pattern in english_patterns:

            if re.search(
                pattern,
                text,
            ):

                matches += 1

        return matches >= 2