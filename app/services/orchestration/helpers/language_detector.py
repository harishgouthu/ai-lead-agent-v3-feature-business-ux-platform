# from pathlib import Path
# from functools import lru_cache
# import logging
#
# import fasttext
#
# logger = logging.getLogger(__name__)
#
# # =========================================================
# # MODEL PATH
# # =========================================================
#
# MODEL_PATH = (
#     Path(__file__)
#     .resolve()
#     .parents[3]
#     / "models"
#     / "lid.176.bin"
# )
#
# # =========================================================
# # LANGUAGE MAP
# # =========================================================
#
# LANG_MAP = {
#     "__label__en": "en",
#     "__label__hi": "hi",
#     "__label__te": "te",
#     "__label__ta": "ta",
#     "__label__kn": "kn",
#     "__label__ml": "ml",
#     "__label__bn": "bn",
#     "__label__gu": "gu",
#     "__label__mr": "mr",
#     "__label__pa": "pa",
# }
#
# SUPPORTED_LANGUAGES = {
#     "en",
#     "hi",
#     "te",
#     "ta",
#     "kn",
#     "ml",
#     "bn",
#     "gu",
#     "mr",
#     "pa",
# }
#
# # =========================================================
# # MODEL LOADER
# # =========================================================
#
# @lru_cache(maxsize=1)
# def get_language_detector():
#
#     try:
#
#         detector = fasttext.load_model(
#             str(MODEL_PATH)
#         )
#
#         logger.info(
#             "fasttext_language_model_loaded",
#             extra={
#                 "model_path": str(MODEL_PATH),
#             },
#         )
#
#         return detector
#
#     except Exception:
#
#         logger.exception(
#             "fasttext_language_model_load_failed",
#             extra={
#                 "model_path": str(MODEL_PATH),
#             },
#         )
#
#         return None
#
#
# # =========================================================
# # DETECT LANGUAGE
# # =========================================================
#
# def detect_language(
#     text: str,
# ) -> str:
#
#     try:
#
#         text = str(
#             text or ""
#         ).strip()
#
#         if not text:
#             return "auto"
#
#         detector = get_language_detector()
#
#         if detector is None:
#             return "auto"
#
#         labels, scores = detector.predict(
#             text,
#             k=1,
#         )
#
#         if not labels:
#             return "auto"
#
#         detected_label = labels[0]
#         confidence = float(scores[0])
#
#         detected_lang = LANG_MAP.get(
#             detected_label,
#             detected_label.replace(
#                 "__label__",
#                 "",
#             ),
#         )
#
#         logger.warning(
#             "LANGUAGE_DETECTOR_RESULT",
#             extra={
#                 "text": text[:100],
#                 "detected_label": detected_label,
#                 "detected_lang": detected_lang,
#                 "confidence": round(
#                     confidence,
#                     4,
#                 ),
#             },
#         )
#
#         #
#         # Reject unsupported languages
#         #
#         if detected_lang not in SUPPORTED_LANGUAGES:
#
#             logger.warning(
#                 "LANGUAGE_UNSUPPORTED",
#                 extra={
#                     "text": text[:100],
#                     "detected_lang": detected_lang,
#                     "confidence": confidence,
#                 },
#             )
#
#             return "auto"
#
#         #
#         # Very short messages are unreliable
#         #
#         word_count = len(
#             text.split()
#         )
#
#         if word_count <= 2:
#
#             # Accept supported languages even with lower confidence
#             if detected_lang in SUPPORTED_LANGUAGES:
#                 return detected_lang
#
#             logger.warning(
#                 "LANGUAGE_LOW_CONFIDENCE_SHORT_TEXT",
#                 extra={
#                     "text": text[:100],
#                     "detected_lang": detected_lang,
#                     "confidence": confidence,
#                 },
#             )
#
#             return "auto"
#
#         #
#         # General confidence threshold
#         #
#         if confidence < 0.60:
#
#             logger.warning(
#                 "LANGUAGE_LOW_CONFIDENCE",
#                 extra={
#                     "text": text[:100],
#                     "detected_lang": detected_lang,
#                     "confidence": confidence,
#                 },
#             )
#
#             return "auto"
#
#         return detected_lang
#
#     except Exception:
#
#         logger.exception(
#             "language_detection_failed"
#         )
#
#         return "auto"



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