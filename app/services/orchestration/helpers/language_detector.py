from pathlib import Path
from functools import lru_cache
import logging

import fasttext

logger = logging.getLogger(__name__)

# =========================================================
# MODEL PATH
# =========================================================

MODEL_PATH = (
    Path(__file__)
    .resolve()
    .parents[3]
    / "models"
    / "lid.176.bin"
)

# =========================================================
# LANGUAGE MAP
# =========================================================

LANG_MAP = {
    "__label__en": "en",
    "__label__hi": "hi",
    "__label__te": "te",
    "__label__ta": "ta",
    "__label__kn": "kn",
    "__label__ml": "ml",
    "__label__bn": "bn",
    "__label__gu": "gu",
    "__label__mr": "mr",
    "__label__pa": "pa",
}

# =========================================================
# MODEL LOADER
# =========================================================
@lru_cache(maxsize=1)
def get_language_detector():

    try:

        detector = fasttext.load_model(
            str(MODEL_PATH)
        )

        logger.info(
            "fasttext_language_model_loaded",
            extra={
                "model_path": str(MODEL_PATH),
            },
        )

        return detector

    except Exception:

        logger.exception(
            "fasttext_language_model_load_failed",
            extra={
                "model_path": str(MODEL_PATH),
            },
        )

        return None


# =========================================================
# DETECT LANGUAGE
# =========================================================

def detect_language(
    text: str,
) -> str:

    try:

        text = str(
            text or ""
        ).strip()

        if not text:
            return "auto"

        detector = get_language_detector()

        if detector is None:
            return "auto"

        labels, scores = detector.predict(
            text,
            k=1,
        )

        if not labels:
            return "auto"

        detected_label = labels[0]

        return LANG_MAP.get(
            detected_label,
            detected_label.replace(
                "__label__",
                "",
            ),
        )

    except Exception:

        logger.exception(
            "language_detection_failed"
        )

        return "auto"