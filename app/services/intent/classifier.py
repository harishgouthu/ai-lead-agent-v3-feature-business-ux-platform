# Production-Grade `services/intent.py`

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from functools import lru_cache
import re
import time

import numpy as np
from functools import partial
from app.services.local_intent_model import (
    embed_query,
    embed_passage, embed_passages,
)
import json
from pathlib import Path
METADATA_FILE = Path("app/cache/intent_metadata.json")
VECTORS_FILE = Path("app/cache/intent_vectors.npy")
_QUERY_EMBED_CACHE: dict[str, np.ndarray] = {}
MAX_CACHE_SIZE = 1000
logger = logging.getLogger(__name__)


# -------------------------------------------------------------------
# CONFIG
# -------------------------------------------------------------------

MIN_CONFIDENCE = 0.55
HIGH_CONFIDENCE = 0.78
MAX_TEXT_LENGTH = 500


# -------------------------------------------------------------------
# INTENT EXAMPLES
# -------------------------------------------------------------------

INTENT_EXAMPLES: dict[str, list[str]] = {
    "pricing": [
        # English
        "What is the price?",
        "price details",
        "pricing information",
        "how much does it cost",
        "budget details",
        "fees structure",
        "pricing plans",
        "cost of apartment",
        "monthly charges",
        "subscription cost",
        "quotation required",
        "share pricing",
        "price for 2 bhk",
        "tell me the cost",
        "what are the charges",

        # Roman Telugu
        "cost enti",
        "rate enti",
        "naku pricing kavali",
        "price cheppandi",
        "pricing kavali",
        "entha cost untundi",
        "budget enti",
        "dhara vivaralu cheppu",
        "rate cheppandi",
        "emi charges untayi",

        # Roman Hindi
        "mujhe price chahiye",
        "kitna cost hai",
        "price batao",
        "fees kitni hai",
        "mujhe pricing details chahiye",

        # Tamil
        "price venum",
        "rate sollunga",
        "cost details venum",

        # Kannada
        "price beku",
        "rate heli",
        "cost details beku",

        # Native Indic scripts
        "ధర ఎంత",
        "రేటు చెప్పండి",
        "कीमत बताओ",
        "कितना खर्च है",
        "விலை எவ்வளவு",
        "செலவு விவரம் வேண்டும்",
        "ಬೆಲೆ ಎಷ್ಟು",
        "ದರ ಹೇಳಿ",
        "വില എത്ര",
        "ചെലവ് വിവരങ്ങൾ വേണം",
        "দাম কত",
        "মূল্য বলুন",
        "किंमत किती",
        "दर सांगा",
        "ભાવ કેટલો",
        "કિંમત જણાવો",
        "ਕੀਮਤ ਕਿੰਨੀ",
        "ਦਾਮ ਦੱਸੋ",
    ],

    "product_inquiry": [
        # English
        "I need apartment",
        "looking for flat",
        "show available flats",
        "need property details",
        "looking for villa",
        "show me apartments",
        "available houses",
        "need 2 bhk",
        "need 3 bhk",
        "property available?",
        "looking for office space",
        "commercial property details",
        "show available properties",

        # Roman Telugu
        "2 bhk kavali",
        "naku flat kavali",
        "house kavali",
        "property details kavali",
        "villa available aa",
        "apartment details",
        "illu kavali",
        "site available aa",
        "commercial space kavali",
        "rent house kavali",

        # Roman Hindi
        "mujhe flat chahiye",
        "ghar chahiye",
        "property details batao",
        "villa chahiye",
        "office space chahiye",

        # Tamil
        "flat venum",
        "veedu venum",
        "apartment details venum",

        # Kannada
        "flat beku",
        "mane beku",
        "property details kodi",
    ],

    "services": [
        # English
        "what services do you offer",
        "what can you do",
        "company services",
        "tell me about your services",
        "what solutions provide",
        "available services",
        "business services",
        "service information",
        "what products do you provide",
        "tell me about company",
        "what are your offerings",
        "how can you help",

        # Roman Telugu
        "emi services unnayi",
        "available services enti",
        "meeru emi chestaru",
        "company gurinchi cheppu",
        "services details cheppandi",
        "solutions enti",

        # Roman Hindi
        "aap kya services dete ho",
        "company kya karti hai",
        "services batao",
        "kya solutions provide karte ho",

        # Tamil
        "ungal services enna",
        "enna solutions provide panreenga",

        # Kannada
        "nimma services yenu",
        "yen solutions ide",

        # Native Indic scripts
        "మీ సేవలు ఏమిటి",
        "మీరు ఏమి చేస్తారు",
        "आप कौन सी सेवाएं देते हैं",
        "कंपनी क्या करती है",
        "உங்கள் சேவைகள் என்ன",
        "நீங்கள் என்ன செய்கிறீர்கள்",
        "ನಿಮ್ಮ ಸೇವೆಗಳು ಯಾವುವು",
        "ನೀವು ಏನು ಮಾಡುತ್ತೀರಿ",
        "നിങ്ങളുടെ സേവനങ്ങൾ എന്തൊക്കെ",
        "আপনারা কী পরিষেবা দেন",
        "तुमच्या सेवा काय आहेत",
        "તમારી સેવાઓ શું છે",
        "ਤੁਹਾਡੀਆਂ ਸੇਵਾਵਾਂ ਕੀ ਹਨ",
    ],

    "contact": [
        # English
        "contact details",
        "phone number",
        "office address",
        "how can I reach you",
        "share contact information",
        "customer support number",
        "email address",
        "location details",
        "office location",
        "contact support",
        "branch address",
        "support contact",

        # Roman Telugu
        "call cheyyandi",
        "contact kavali",
        "sales number ivvandi",
        "address cheppandi",
        "office ekkada undi",
        "phone number pampandi",

        # Roman Hindi
        "mujhe contact chahiye",
        "phone number do",
        "address batao",
        "office kaha hai",
        "contact details bhejo",

        # Tamil
        "contact number venum",
        "office address venum",

        # Kannada
        "contact details kodi",
        "office address heli",

        # Native Indic scripts
        "సంప్రదింపు వివరాలు",
        "ఫోన్ నంబర్ ఇవ్వండి",
        "संपर्क विवरण भेजें",
        "फोन नंबर दो",
        "தொடர்பு எண் வேண்டும்",
        "அலுவலக முகவரி வேண்டும்",
        "ಸಂಪರ್ಕ ವಿವರಗಳು ಕೊಡಿ",
        "ಫೋನ್ ನಂಬರ್ ಕೊಡಿ",
        "ബന്ധപ്പെടാനുള്ള നമ്പർ വേണം",
        "যোগাযোগের নম্বর দিন",
        "संपर्क क्रमांक द्या",
        "સંપર્ક નંબર આપો",
        "ਸੰਪਰਕ ਨੰਬਰ ਦਿਓ",
    ],

    "lead_capture": [
        # English
        "call me",
        "book demo",
        "schedule meeting",
        "talk to sales",
        "need consultation",
        "please contact me",
        "arrange callback",
        "can someone call me",
        "schedule a call",
        "connect me with sales",
        "book appointment",
        "need expert advice",
        "request callback",
        "want demo",
        "interested in buying",

        # Roman Telugu
        "demo kavali",
        "callback kavali",
        "naaku call cheyyandi",
        "consultation kavali",
        "meeting arrange cheyyandi",
        "sales tho matladali",
        "demo arrange cheyyandi",

        # Roman Hindi
        "mujhe call karo",
        "demo chahiye",
        "consultation chahiye",
        "sales se baat karni hai",
        "callback karo",

        # Tamil
        "demo venum",
        "call pannunga",

        # Kannada
        "demo beku",
        "call madi",

        # Native Indic scripts
        "నాకు కాల్ చేయండి",
        "డెమో కావాలి",
        "मुझे कॉल करें",
        "डेमो चाहिए",
        "என்னை அழைக்கவும்",
        "டெமோ வேண்டும்",
        "ನನಗೆ ಕರೆ ಮಾಡಿ",
        "ಡೆಮೊ ಬೇಕು",
        "എന്നെ വിളിക്കുക",
        "ഡെമോ വേണം",
        "আমাকে কল করুন",
        "ডেমো চাই",
        "मला कॉल करा",
        "डेमो पाहिजे",
        "મને કૉલ કરો",
        "ડેમો જોઈએ",
        "ਮੈਨੂੰ ਕਾਲ ਕਰੋ",
        "ਡੈਮੋ ਚਾਹੀਦਾ",
    ],

    "affirmative": [
        "yes",
        "ok",
        "sure",
        "అవును",
        "avunu",
        "हाँ",
        "haan",
        "ஆம்",
        "aam",
        "ಹೌದು",
        "haudu",
        "അതെ",
        "athe",
        "হ্যাঁ",
        "haan",
        "होय",
        "hoy",
        "હા",
        "ha",
        "ਹਾਂ",
        "haan",
    ],

    "negative": [
        "no",
        "not now",
        "లేదు",
        "ledu",
        "नहीं",
        "nahi",
        "இல்லை",
        "illai",
        "ಇಲ್ಲ",
        "illa",
        "ഇല്ല",
        "illa",
        "না",
        "na",
        "नाही",
        "nahi",
        "ના",
        "na",
        "ਨਹੀਂ",
        "nahi",
    ],

    "restart": [
        "restart",
        "start over",
        "మళ్లీ మొదలు",
        "malli modalu",
        "दोबारा शुरू",
        "dobara",
        "மீண்டும் தொடங்கு",
        "meendum thodangu",
        "ಮತ್ತೆ ಆರಂಭಿಸಿ",
        "matte shuru",
        "വീണ്ടും തുടങ്ങുക",
        "veendum thudangu",
        "আবার শুরু",
        "abar shuru",
        "पुन्हा सुरू",
        "punha suru",
        "ફરી શરૂ",
        "fari sharu",
        "ਮੁੜ ਸ਼ੁਰੂ",
        "mur shuru",
    ],

    "general": [
        "hello",
        "hi",
        "good morning",
        "good evening",
        "thanks",
        "thank you",
        "ok",
        "fine",
        "bye",
        "who are you",
        "help me",
        "can you help",
        "namaste",
        "hello there",
        "hey",

        # Roman Telugu
        "hi anna",
        "ela unnaru",
        "thanks andi",
        "sare",
        "help kavali",

        # Roman Hindi
        "kaise ho",
        "theek hai",

        # Tamil
        "vanakkam",

        # Kannada
        "namaskara",
    ],
}


# -------------------------------------------------------------------
# DATA MODELS
# -------------------------------------------------------------------

@dataclass(slots=True)
class IntentResult:
    intent: str
    confidence: float
    matched_example: str | None = None
    similarity_scores: dict[str, float] | None = None


# -------------------------------------------------------------------
# GLOBAL CACHES
# -------------------------------------------------------------------

_EXAMPLE_EMBEDDINGS: dict[str, list[np.ndarray]] = {}
_EXAMPLE_TEXTS: dict[str, list[str]] = {}
_INTENT_RESULT_CACHE: dict[str, IntentResult] = {}
_INITIALIZED = False
_INIT_LOCK = asyncio.Lock()


# -------------------------------------------------------------------
# HELPERS
# -------------------------------------------------------------------


def _normalize_vector(vec: np.ndarray) -> np.ndarray:
    norm = np.linalg.norm(vec)
    if norm == 0:
        return vec
    return vec / norm


@lru_cache(maxsize=256)
def _clean_text(text: str) -> str:
    return " ".join(str(text or "").strip().lower().split())[:MAX_TEXT_LENGTH]



def _cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    return float(np.dot(a, b))


# -------------------------------------------------------------------
# INITIALIZATION
# -------------------------------------------------------------------
def _load_cached_embeddings() -> bool:
    global _INITIALIZED

    if not METADATA_FILE.exists() or not VECTORS_FILE.exists():
        return False

    try:
        # -------------------------------
        # Load metadata JSON
        # -------------------------------
        with open(METADATA_FILE, "r", encoding="utf-8") as f:
            metadata = json.load(f)

        expected_metadata = {
            intent: [_clean_text(example) for example in examples]
            for intent, examples in INTENT_EXAMPLES.items()
        }

        cached_metadata = {
            intent: payload.get("examples", [])
            for intent, payload in metadata.items()
        }

        if cached_metadata != expected_metadata:
            logger.info(
                "Intent examples changed; regenerating cached embeddings"
            )
            return False

        # -------------------------------
        # Load vectors from .npy
        # -------------------------------
        vectors_data = np.load(
            VECTORS_FILE,
            allow_pickle=True,
        ).item()

        # -------------------------------
        # Restore runtime caches
        # -------------------------------
        for intent, payload in metadata.items():

            _EXAMPLE_TEXTS[intent] = payload["examples"]

            stored_vectors = vectors_data.get(intent, [])

            _EXAMPLE_EMBEDDINGS[intent] = [
                np.asarray(vec, dtype=np.float32)
                for vec in stored_vectors
            ]

        _INITIALIZED = True

        logger.info(
            "Loaded cached intent embeddings from .npy"
        )

        return True

    except Exception:
        logger.exception(
            "Failed loading cached intent embeddings"
        )

        return False

async def initialize_intent_embeddings() -> None:

    global _INITIALIZED

    EXPECTED_DIM = 3072

    # ---------------------------------------------------
    # Fast cache path
    # ---------------------------------------------------

    if _INITIALIZED or _load_cached_embeddings():
        return

    async with _INIT_LOCK:

        if _INITIALIZED:
            return

        start_time = time.perf_counter()

        logger.info(
            "intent_embedding_initialization_begin"
        )

        # ---------------------------------------------------
        # Clear runtime caches
        # ---------------------------------------------------

        _EXAMPLE_EMBEDDINGS.clear()
        _EXAMPLE_TEXTS.clear()

        # ---------------------------------------------------
        # Intents that should NEVER use semantic embeddings
        # ---------------------------------------------------

        DETERMINISTIC_ONLY_INTENTS = {
            "affirmative",
            "negative",
            "restart",
            "greeting",
        }

        # ---------------------------------------------------
        # Flatten examples
        # ---------------------------------------------------

        all_cleaned_texts: list[str] = []
        intent_mapping: list[str] = []

        for intent, examples in INTENT_EXAMPLES.items():

            if intent in DETERMINISTIC_ONLY_INTENTS:
                continue

            for text in examples:

                cleaned = _clean_text(text)

                if not cleaned:
                    continue

                # IMPORTANT:
                # Never dedupe here.
                # Positional alignment MUST remain stable.
                all_cleaned_texts.append(cleaned)

                intent_mapping.append(intent)

        # ---------------------------------------------------
        # Safety guard
        # ---------------------------------------------------

        if not all_cleaned_texts:

            logger.warning(
                "intent_embedding_initialization_skipped_no_examples"
            )

            return

        logger.info(
            "intent_embedding_generation_begin",
            extra={
                "total_examples": len(all_cleaned_texts),
            },
        )

        # ---------------------------------------------------
        # Batch embedding generation
        # ---------------------------------------------------

        BATCH_SIZE = 32

        all_embeddings: list[np.ndarray] = []

        loop = asyncio.get_running_loop()

        try:

            for start_idx in range(
                0,
                len(all_cleaned_texts),
                BATCH_SIZE,
            ):

                batch_start = time.perf_counter()

                batch = all_cleaned_texts[
                    start_idx:start_idx + BATCH_SIZE
                ]

                logger.info(
                    "intent_embedding_batch_begin",
                    extra={
                        "batch_size": len(batch),
                        "start_index": start_idx,
                    },
                )

                # ---------------------------------------------------
                # Generate embeddings
                # ---------------------------------------------------

                batch_embeddings = await loop.run_in_executor(
                    None,
                    lambda b=batch: embed_passages(b),
                )

                # ---------------------------------------------------
                # Validation
                # ---------------------------------------------------

                if (
                    batch_embeddings is None
                    or len(batch_embeddings) != len(batch)
                ):

                    logger.error(
                        "intent_embedding_batch_mismatch",
                        extra={
                            "expected": len(batch),
                            "actual": (
                                len(batch_embeddings)
                                if batch_embeddings is not None
                                else 0
                            ),
                        },
                    )

                    continue

                validated_embeddings: list[np.ndarray] = []

                for emb in batch_embeddings:

                    try:

                        arr = np.asarray(
                            emb,
                            dtype=np.float32,
                        )

                        # ---------------------------------------------------
                        # Strong vector validation
                        # ---------------------------------------------------

                        if (
                            arr.size == 0
                            or arr.ndim != 1
                            or arr.shape[0] != EXPECTED_DIM
                        ):

                            logger.warning(
                                "invalid_intent_embedding_vector",
                                extra={
                                    "shape": getattr(
                                        arr,
                                        "shape",
                                        None,
                                    ),
                                },
                            )

                            continue

                        arr = _normalize_vector(arr)

                        validated_embeddings.append(arr)

                    except Exception:

                        logger.exception(
                            "intent_embedding_vector_validation_failed"
                        )

                # ---------------------------------------------------
                # Empty batch safety
                # ---------------------------------------------------

                if not validated_embeddings:

                    logger.warning(
                        "intent_embedding_batch_empty_after_validation",
                        extra={
                            "batch_size": len(batch),
                            "start_index": start_idx,
                        },
                    )

                    continue

                # ---------------------------------------------------
                # Alignment safety
                # ---------------------------------------------------

                if len(validated_embeddings) != len(batch):

                    logger.warning(
                        "intent_embedding_partial_batch_loss",
                        extra={
                            "expected": len(batch),
                            "validated": len(
                                validated_embeddings
                            ),
                        },
                    )

                    continue

                all_embeddings.extend(
                    validated_embeddings
                )

                logger.info(
                    "intent_embedding_batch_complete",
                    extra={
                        "batch_size": len(batch),
                        "duration_ms": int(
                            (
                                time.perf_counter()
                                - batch_start
                            ) * 1000
                        ),
                    },
                )

        except Exception:

            logger.exception(
                "intent_embedding_generation_failed"
            )

            return

        # ---------------------------------------------------
        # Final safety validation
        # ---------------------------------------------------

        if len(all_embeddings) != len(all_cleaned_texts):

            logger.error(
                "intent_embedding_count_mismatch",
                extra={
                    "embedding_count": len(
                        all_embeddings
                    ),
                    "text_count": len(
                        all_cleaned_texts
                    ),
                },
            )

            return

        # ---------------------------------------------------
        # Map embeddings back to intents
        # ---------------------------------------------------

        for i, emb in enumerate(all_embeddings):

            intent = intent_mapping[i]

            if intent not in _EXAMPLE_EMBEDDINGS:

                _EXAMPLE_EMBEDDINGS[intent] = []

                _EXAMPLE_TEXTS[intent] = []

            try:

                arr = np.asarray(
                    emb,
                    dtype=np.float32,
                )

                arr = _normalize_vector(arr)

                _EXAMPLE_EMBEDDINGS[
                    intent
                ].append(arr)

                _EXAMPLE_TEXTS[
                    intent
                ].append(
                    all_cleaned_texts[i]
                )

            except Exception:

                logger.exception(
                    "intent_embedding_mapping_failed",
                    extra={
                        "intent": intent,
                        "index": i,
                    },
                )

        # ---------------------------------------------------
        # Persist cache
        # ---------------------------------------------------

        _INITIALIZED = True

        try:

            _save_cached_embeddings()

        except Exception:

            logger.exception(
                "intent_embedding_cache_save_failed"
            )

        # ---------------------------------------------------
        # Final telemetry
        # ---------------------------------------------------

        logger.info(
            "intent_embedding_initialization_complete",
            extra={
                "total_embeddings": len(
                    all_embeddings
                ),
                "total_intents": len(
                    _EXAMPLE_EMBEDDINGS
                ),
                "duration_ms": int(
                    (
                        time.perf_counter()
                        - start_time
                    ) * 1000
                ),
            },
        )

# -------------------------------------------------------------------
# DETERMINISTIC KEYWORD ROUTING
# -------------------------------------------------------------------
# Keep deterministic routing constants module-level so missing symbols fail
# at import/test time instead of during production conversations. Group each
# language separately for maintainability, then compose the tuples consumed by
# semantic_classify_intent().

PRICE_KEYWORDS_EN = (
    "price",
    "pricing",
    "cost",
    "charges",
    "charge",
    "fee",
    "fees",
    "quotation",
    "quote",
    "budget",
    "plan",
    "plans",
    "rate",
    "how much",
)
PRICE_KEYWORDS_TE = (
    "ధర",
    "ధర ఎంత",
    "రేటు",
    "ఎంత",
    "ఎంత ఖర్చు",
    "ఖర్చు",
    "చార్జీలు",
    "dhara",
    "dhara entha",
    "dara",
    "rate",
    "rate enti",
    "price enti",
    "price entha",
    "cost enti",
    "entha",
    "entha cost",
    "entha rate",
    "pricing kavali",
    "price kavali",
)
PRICE_KEYWORDS_HI = (
    "कीमत",
    "दाम",
    "कितना",
    "कितनी",
    "खर्च",
    "शुल्क",
    "रेट",
    "मूल्य",
    "kitna",
    "kitni",
    "daam",
    "dam",
    "rate",
    "price batao",
    "price kya hai",
    "cost kitna",
    "fees kitni",
)
PRICE_KEYWORDS_TA = (
    "விலை",
    "எவ்வளவு",
    "செலவு",
    "கட்டணம்",
    "vilai",
    "evvalavu",
    "evalavu",
    "selavu",
    "rate sollunga",
    "price venum",
    "cost details venum",
)
PRICE_KEYWORDS_KN = (
    "ಬೆಲೆ",
    "ಎಷ್ಟು",
    "ವೆಚ್ಚ",
    "ಶುಲ್ಕ",
    "bele",
    "eshtu",
    "yeshtu",
    "rate heli",
    "price beku",
    "cost details beku",
)
PRICE_KEYWORDS_ML = (
    "വില",
    "എത്ര",
    "ചെലവ്",
    "ഫീസ്",
    "vila",
    "ethra",
    "etra",
    "chelavu",
    "price venam",
)
PRICE_KEYWORDS_BN = (
    "দাম",
    "কত",
    "মূল্য",
    "খরচ",
    "চার্জ",
    "daam",
    "dam koto",
    "koto",
    "mullo",
    "khoroch",
)
PRICE_KEYWORDS_MR = (
    "किंमत",
    "दर",
    "किती",
    "खर्च",
    "शुल्क",
    "kimat",
    "kimmat",
    "dar",
    "kiti",
    "kharcha",
)
PRICE_KEYWORDS_GU = (
    "ભાવ",
    "કિંમત",
    "કેટલું",
    "ખર્ચ",
    "ફી",
    "bhav",
    "kimat",
    "ketlu",
    "kharch",
)
PRICE_KEYWORDS_PA = (
    "ਕੀਮਤ",
    "ਕਿੰਨਾ",
    "ਦਾਮ",
    "ਖਰਚ",
    "ਫੀਸ",
    "keemat",
    "kinna",
    "daam",
    "kharch",
)
PRICE_KEYWORDS = (
    PRICE_KEYWORDS_EN
    + PRICE_KEYWORDS_TE
    + PRICE_KEYWORDS_HI
    + PRICE_KEYWORDS_TA
    + PRICE_KEYWORDS_KN
    + PRICE_KEYWORDS_ML
    + PRICE_KEYWORDS_BN
    + PRICE_KEYWORDS_MR
    + PRICE_KEYWORDS_GU
    + PRICE_KEYWORDS_PA
)

CONTACT_KEYWORDS_EN = (
    "contact",
    "contact details",
    "phone",
    "phone number",
    "mobile",
    "mobile number",
    "number",
    "email",
    "email address",
    "address",
    "office address",
    "location",
    "reach you",
    "support number",
)
CONTACT_KEYWORDS_TE = (
    "సంప్రదించండి",
    "సంప్రదింపు",
    "ఫోన్ నంబర్",
    "ఫోన్",
    "మొబైల్",
    "నంబర్",
    "చిరునామా",
    "ఆఫీస్ ఎక్కడ",
    "contact kavali",
    "contact ivvandi",
    "phone number kavali",
    "phone number pampandi",
    "number ivvandi",
    "address cheppandi",
    "office ekkada",
)
CONTACT_KEYWORDS_HI = (
    "संपर्क",
    "फ़ोन नंबर",
    "फोन नंबर",
    "मोबाइल नंबर",
    "नंबर",
    "पता",
    "ईमेल",
    "ऑफिस कहाँ",
    "sampark",
    "phone number do",
    "number do",
    "contact chahiye",
    "address batao",
    "office kaha",
)
CONTACT_KEYWORDS_TA = (
    "தொடர்பு",
    "தொடர்பு எண்",
    "போன் நம்பர்",
    "மொபைல்",
    "முகவரி",
    "அலுவலகம்",
    "contact number venum",
    "phone number venum",
    "address venum",
    "office enga",
)
CONTACT_KEYWORDS_KN = (
    "ಸಂಪರ್ಕ",
    "ಫೋನ್ ನಂಬರ್",
    "ಫೋನ್ ಸಂಖ್ಯೆ",
    "ಮೊಬೈಲ್",
    "ನಂಬರ್",
    "ವಿಳಾಸ",
    "ಆಫೀಸ್ ಎಲ್ಲಿ",
    "contact details kodi",
    "number kodi",
    "phone number kodi",
    "office address heli",
)
CONTACT_KEYWORDS_ML = (
    "ബന്ധപ്പെടുക",
    "ബന്ധപ്പെടാനുള്ള നമ്പർ",
    "ഫോൺ നമ്പർ",
    "മൊബൈൽ",
    "വിലാസം",
    "ഓഫീസ് എവിടെ",
    "contact number venam",
    "phone number venam",
    "address parayu",
)
CONTACT_KEYWORDS_BN = (
    "যোগাযোগ",
    "ফোন নম্বর",
    "মোবাইল নম্বর",
    "নম্বর",
    "ঠিকানা",
    "ইমেল",
    "jogajog",
    "phone number din",
    "number dao",
    "address bolun",
)
CONTACT_KEYWORDS_MR = (
    "संपर्क",
    "संपर्क क्रमांक",
    "फोन नंबर",
    "मोबाईल",
    "पत्ता",
    "ईमेल",
    "sampark kramank",
    "phone number dya",
    "patta sanga",
)
CONTACT_KEYWORDS_GU = (
    "સંપર્ક",
    "સંપર્ક નંબર",
    "ફોન નંબર",
    "મોબાઇલ",
    "સરનામું",
    "ઈમેલ",
    "sampark number",
    "phone number aapo",
    "address kaho",
)
CONTACT_KEYWORDS_PA = (
    "ਸੰਪਰਕ",
    "ਫੋਨ ਨੰਬਰ",
    "ਮੋਬਾਈਲ",
    "ਨੰਬਰ",
    "ਪਤਾ",
    "ਈਮੇਲ",
    "sampark number",
    "phone number deo",
    "pata dasso",
)
CONTACT_KEYWORDS = (
    CONTACT_KEYWORDS_EN
    + CONTACT_KEYWORDS_TE
    + CONTACT_KEYWORDS_HI
    + CONTACT_KEYWORDS_TA
    + CONTACT_KEYWORDS_KN
    + CONTACT_KEYWORDS_ML
    + CONTACT_KEYWORDS_BN
    + CONTACT_KEYWORDS_MR
    + CONTACT_KEYWORDS_GU
    + CONTACT_KEYWORDS_PA
)

LEAD_CAPTURE_KEYWORDS_EN = (
    "call me",
    "please call me",
    "callback",
    "call back",
    "request callback",
    "arrange callback",
    "schedule call",
    "schedule a call",
    "talk to sales",
    "sales call",
    "connect me with sales",
    "book demo",
    "book a demo",
    "need demo",
    "want demo",
    "consultation",
    "need consultation",
    "appointment",
    "book appointment",
    "please contact me",
)
LEAD_CAPTURE_KEYWORDS_TE = (
    "నాకు కాల్ చేయండి",
    "నాకు కాల్ చెయ్యండి",
    "దయచేసి సంప్రదించండి",
    "కాల్ బ్యాక్",
    "డెమో కావాలి",
    "డెమో ఏర్పాటు చేయండి",
    "మీటింగ్ ఏర్పాటు చేయండి",
    "సేల్స్ తో మాట్లాడాలి",
    "naaku call cheyyandi",
    "naku call cheyyandi",
    "call cheyyandi",
    "callback kavali",
    "call back kavali",
    "demo kavali",
    "demo arrange cheyyandi",
    "meeting arrange cheyyandi",
    "sales tho matladali",
)
LEAD_CAPTURE_KEYWORDS_HI = (
    "मुझे कॉल करें",
    "मुझे कॉल करो",
    "कॉल बैक",
    "डेमो चाहिए",
    "डेमो बुक करें",
    "मीटिंग शेड्यूल करें",
    "सेल्स से बात करनी है",
    "mujhe call karo",
    "mujhe call karen",
    "mujhe call kare",
    "callback karo",
    "call back karo",
    "demo chahiye",
    "demo book karo",
    "sales se baat karni hai",
)
LEAD_CAPTURE_KEYWORDS_TA = (
    "என்னை அழைக்கவும்",
    "தொடர்பு கொள்ளவும்",
    "கால் பேக்",
    "டெமோ வேண்டும்",
    "டெமோ புக் செய்யவும்",
    "மீட்டிங் ஏற்பாடு செய்யவும்",
    "call pannunga",
    "callback venum",
    "demo venum",
    "meeting arrange pannunga",
)
LEAD_CAPTURE_KEYWORDS_KN = (
    "ನನಗೆ ಕರೆ ಮಾಡಿ",
    "ದಯವಿಟ್ಟು ಕರೆ ಮಾಡಿ",
    "ಕಾಲ್ ಬ್ಯಾಕ್",
    "ಡೆಮೊ ಬೇಕು",
    "ಮೀಟಿಂಗ್ ವ್ಯವಸ್ಥೆ ಮಾಡಿ",
    "ಸೇಲ್ಸ್ ಜೊತೆ ಮಾತಾಡಬೇಕು",
    "nanage kare madi",
    "nange call madi",
    "call madi",
    "callback beku",
    "demo beku",
    "meeting arrange madi",
)
LEAD_CAPTURE_KEYWORDS_ML = (
    "എന്നെ വിളിക്കുക",
    "ബന്ധപ്പെടുക",
    "കോൾ ബാക്ക്",
    "ഡെമോ വേണം",
    "മീറ്റിംഗ് ക്രമീകരിക്കുക",
    "enne vilikkuka",
    "call cheyyu",
    "callback venam",
    "demo venam",
)
LEAD_CAPTURE_KEYWORDS_BN = (
    "আমাকে কল করুন",
    "কল ব্যাক",
    "ডেমো চাই",
    "মিটিং করুন",
    "সেলসের সাথে কথা বলতে চাই",
    "amake call korun",
    "call back chai",
    "demo chai",
    "meeting chai",
)
LEAD_CAPTURE_KEYWORDS_MR = (
    "मला कॉल करा",
    "कॉल बॅक",
    "डेमो पाहिजे",
    "मीटिंग ठरवा",
    "सेल्सशी बोलायचे आहे",
    "mala call kara",
    "callback pahije",
    "demo pahije",
    "meeting tharva",
)
LEAD_CAPTURE_KEYWORDS_GU = (
    "મને કૉલ કરો",
    "કૉલ બેક",
    "ડેમો જોઈએ",
    "મીટિંગ ગોઠવો",
    "સેલ્સ સાથે વાત કરવી છે",
    "mane call karo",
    "callback joie",
    "demo joie",
    "meeting gothavo",
)
LEAD_CAPTURE_KEYWORDS_PA = (
    "ਮੈਨੂੰ ਕਾਲ ਕਰੋ",
    "ਕਾਲ ਬੈਕ",
    "ਡੈਮੋ ਚਾਹੀਦਾ",
    "ਮੀਟਿੰਗ ਰੱਖੋ",
    "ਸੇਲਜ਼ ਨਾਲ ਗੱਲ ਕਰਨੀ ਹੈ",
    "mainu call karo",
    "callback chahida",
    "demo chahida",
    "meeting rakho",
)
LEAD_CAPTURE_KEYWORDS = (
    LEAD_CAPTURE_KEYWORDS_EN
    + LEAD_CAPTURE_KEYWORDS_TE
    + LEAD_CAPTURE_KEYWORDS_HI
    + LEAD_CAPTURE_KEYWORDS_TA
    + LEAD_CAPTURE_KEYWORDS_KN
    + LEAD_CAPTURE_KEYWORDS_ML
    + LEAD_CAPTURE_KEYWORDS_BN
    + LEAD_CAPTURE_KEYWORDS_MR
    + LEAD_CAPTURE_KEYWORDS_GU
    + LEAD_CAPTURE_KEYWORDS_PA
)
# ---------------------------------------------------
# AFFIRMATIVE KEYWORDS
# IMPORTANT:
# Removed dangerous generic tokens:
# - ok
# - okay
#
# These were conflicting with:
# - "ok call me"
# - "ok callback"
# - "ok demo"
# - "okay contact me"
#
# causing lead_capture to become affirmative.
# ---------------------------------------------------

AFFIRMATIVE_KEYWORDS_EN = (
    "yes",
    "y",
    "yeah",
    "yep",
    "sure",
    "confirm",
    "confirmed",
    "correct",
    "proceed",
    "go ahead",
    "sounds good",
    "fine",
    "alright",
    "all right",
)

AFFIRMATIVE_KEYWORDS_TE = (
    "అవును",
    "సరే",
    "ఓకే",
    "అలాగే",
    "ha",
    "haa",
    "avunu",
    "sare",
    "yes andi",
    "correct andi",
)

AFFIRMATIVE_KEYWORDS_HI = (
    "हाँ",
    "हां",
    "जी",
    "ठीक है",
    "haan",
    "han",
    "ha",
    "ji",
    "theek hai",
    "thik hai",
    "sahi hai",
)

AFFIRMATIVE_KEYWORDS_TA = (
    "ஆம்",
    "ஆமாம்",
    "சரி",
    "aam",
    "amam",
    "seri",
    "sari",
)

AFFIRMATIVE_KEYWORDS_KN = (
    "ಹೌದು",
    "ಸರಿ",
    "haudu",
    "howdu",
    "sari",
)

AFFIRMATIVE_KEYWORDS_ML = (
    "അതെ",
    "ശരി",
    "athe",
    "sheri",
    "shari",
)

AFFIRMATIVE_KEYWORDS_BN = (
    "হ্যাঁ",
    "হ্যা",
    "ঠিক আছে",
    "haan",
    "hyan",
    "thik ache",
)

AFFIRMATIVE_KEYWORDS_MR = (
    "हो",
    "होय",
    "ठीक आहे",
    "ho",
    "hoy",
    "thik aahe",
)

AFFIRMATIVE_KEYWORDS_GU = (
    "હા",
    "બરાબર",
    "હા ઠીક છે",
    "ha",
    "haan",
    "barabar",
)

AFFIRMATIVE_KEYWORDS_PA = (
    "ਹਾਂ",
    "ਠੀਕ ਹੈ",
    "han",
    "haan",
    "theek hai",
)

AFFIRMATIVE_KEYWORDS = (
    AFFIRMATIVE_KEYWORDS_EN
    + AFFIRMATIVE_KEYWORDS_TE
    + AFFIRMATIVE_KEYWORDS_HI
    + AFFIRMATIVE_KEYWORDS_TA
    + AFFIRMATIVE_KEYWORDS_KN
    + AFFIRMATIVE_KEYWORDS_ML
    + AFFIRMATIVE_KEYWORDS_BN
    + AFFIRMATIVE_KEYWORDS_MR
    + AFFIRMATIVE_KEYWORDS_GU
    + AFFIRMATIVE_KEYWORDS_PA
)

NEGATIVE_KEYWORDS_EN = ("no", "n", "nope", "not now", "don't", "dont", "cancel", "stop", "decline", "negative", "not interested")
NEGATIVE_KEYWORDS_TE = ("లేదు", "వద్దు", "కాదు", "ఇప్పుడు వద్దు", "ledu", "vaddu", "kaadu", "kadu", "ippudu vaddu")
NEGATIVE_KEYWORDS_HI = ("नहीं", "नही", "मत", "नहीं चाहिए", "nahi", "nahin", "mat", "nahi chahiye")
NEGATIVE_KEYWORDS_TA = ("இல்லை", "வேண்டாம்", "illa", "illai", "vendam", "venam")
NEGATIVE_KEYWORDS_KN = ("ಇಲ್ಲ", "ಬೇಡ", "ಕాదు", "illa", "beda", "bekagilla", "kadu")
NEGATIVE_KEYWORDS_ML = ("ഇല്ല", "വേണ്ട", "alla", "illa", "venda", "vendam")
NEGATIVE_KEYWORDS_BN = ("না", "নাহ", "লাগবে না", "na", "nah", "lagbe na")
NEGATIVE_KEYWORDS_MR = ("नाही", "नको", "नकोय", "nahi", "nako")
NEGATIVE_KEYWORDS_GU = ("ના", "નહીં", "નથી જોઈએ", "na", "nahi", "nathi joie")
NEGATIVE_KEYWORDS_PA = ("ਨਹੀਂ", "ਨਾ", "ਨਹੀ ਚਾਹੀਦਾ", "nahi", "na", "nahi chahida")
NEGATIVE_KEYWORDS = (
    NEGATIVE_KEYWORDS_EN
    + NEGATIVE_KEYWORDS_TE
    + NEGATIVE_KEYWORDS_HI
    + NEGATIVE_KEYWORDS_TA
    + NEGATIVE_KEYWORDS_KN
    + NEGATIVE_KEYWORDS_ML
    + NEGATIVE_KEYWORDS_BN
    + NEGATIVE_KEYWORDS_MR
    + NEGATIVE_KEYWORDS_GU
    + NEGATIVE_KEYWORDS_PA
)

RESTART_KEYWORDS_EN = ("restart", "start over", "start again", "reset", "begin again", "new chat", "fresh start", "restart conversation")
RESTART_KEYWORDS_TE = ("మళ్లీ మొదలు", "మళ్ళీ మొదలు", "మళ్లీ ప్రారంభించు", "తిరిగి మొదలు", "malli modalu", "mallee modalu", "malli start", "malli prarambhinchu", "tirigi modalu")
RESTART_KEYWORDS_HI = ("फिर से शुरू", "दोबारा शुरू", "रीस्टार्ट", "शुरू से", "dobara", "dobara shuru", "phir se shuru", "restart karo", "shuru se")
RESTART_KEYWORDS_TA = ("மீண்டும் தொடங்கு", "திரும்ப தொடங்கு", "ரீஸ்டார்ட்", "meendum thodangu", "thirumba start", "restart pannunga")
RESTART_KEYWORDS_KN = ("ಮತ್ತೆ ಆರಂಭಿಸಿ", "ಮತ್ತೆ ಶುರು", "ರೀಸ್ಟಾರ್ಟ್", "matte arambisi", "matte shuru", "restart madi")
RESTART_KEYWORDS_ML = ("വീണ്ടും തുടങ്ങുക", "റീസ്റ്റാർട്ട്", "veendum thudangu", "restart cheyyu")
RESTART_KEYWORDS_BN = ("আবার শুরু", "রিস্টার্ট", "abar shuru", "restart korun")
RESTART_KEYWORDS_MR = ("पुन्हा सुरू", "रीस्टार्ट", "punha suru", "restart kara")
RESTART_KEYWORDS_GU = ("ફરી શરૂ", "રીસ્ટાર્ટ", "fari sharu", "restart karo")
RESTART_KEYWORDS_PA = ("ਮੁੜ ਸ਼ੁਰੂ", "ਰੀਸਟਾਰਟ", "mur shuru", "restart karo")
RESTART_KEYWORDS = (
    RESTART_KEYWORDS_EN
    + RESTART_KEYWORDS_TE
    + RESTART_KEYWORDS_HI
    + RESTART_KEYWORDS_TA
    + RESTART_KEYWORDS_KN
    + RESTART_KEYWORDS_ML
    + RESTART_KEYWORDS_BN
    + RESTART_KEYWORDS_MR
    + RESTART_KEYWORDS_GU
    + RESTART_KEYWORDS_PA
)

DEMO_KEYWORDS = (
    "demo",
    "book demo",
    "డెమో",
    "डेमो",
    "டெமோ",
    "ಡೆಮೊ",
    "ഡെമോ",
    "ডেমো",
    "डेमो",
    "ડેમો",
    "ਡੈਮੋ",
    "demo kavali",
    "demo chahiye",
    "demo venum",
    "demo beku",
    "demo venam",
    "demo chai",
    "demo pahije",
    "demo joie",
    "demo chahida",
)
CALLBACK_KEYWORDS = (
    "callback",
    "call back",
    "request callback",
    "కాల్ బ్యాక్",
    "कॉल बैक",
    "கால் பேக்",
    "ಕಾಲ್ ಬ್ಯಾಕ್",
    "കോൾ ബാക്ക്",
    "কল ব্যাক",
    "कॉल बॅक",
    "કૉલ બેક",
    "ਕਾਲ ਬੈਕ",
    "callback kavali",
    "callback karo",
    "callback venum",
    "callback beku",
    "callback venam",
    "call back chai",
    "callback pahije",
    "callback joie",
    "callback chahida",
)

_KEYWORD_GROUPS: dict[str, tuple[str, ...]] = {
    "pricing": PRICE_KEYWORDS,
    "contact": CONTACT_KEYWORDS,
    "lead_capture": LEAD_CAPTURE_KEYWORDS,
    "affirmative": AFFIRMATIVE_KEYWORDS,
    "negative": NEGATIVE_KEYWORDS,
    "restart": RESTART_KEYWORDS,
    "demo": DEMO_KEYWORDS,
    "callback": CALLBACK_KEYWORDS,
}


INTENT_PRIORITY = {
    "lead_capture": 100,
    "contact": 90,
    "pricing": 80,
    "product_inquiry": 70,
    "services": 60,
    "restart": 50,
    "affirmative": 20,
    "negative": 20,
    "general": 10,
}

def _validate_keyword_groups() -> None:
    missing_or_empty = [name for name, keywords in _KEYWORD_GROUPS.items() if not keywords]
    if missing_or_empty:
        raise RuntimeError(f"Intent keyword groups must not be empty: {', '.join(missing_or_empty)}")


_validate_keyword_groups()

def _has_non_ascii(text: str) -> bool:
    return any(ord(char) > 127 for char in text)


def _keyword_match(
    text: str,
    keyword: str,
) -> bool:

    keyword = keyword.strip().lower()

    if not text or not keyword:
        return False

    # ---------------------------------------------------
    # Native script matching
    # ---------------------------------------------------

    if _has_non_ascii(keyword):

        if " " in keyword:

            return bool(
                re.search(
                    rf"(?<![\w\u0900-\u0D7F]){re.escape(keyword)}(?![\w\u0900-\u0D7F])",
                    text,
                )
            )

        return bool(
            re.search(
                rf"(?<![\w\u0900-\u0D7F]){re.escape(keyword)}(?![\w\u0900-\u0D7F])",
                text,
            )
        )

    # ---------------------------------------------------
    # Romanized / English matching
    # ---------------------------------------------------

    return bool(
        re.search(
            rf"(?<![a-z0-9]){re.escape(keyword)}(?![a-z0-9])",
            text,
        )
    )

async def semantic_classify_intent(
    message: str,
) -> IntentResult:

    if not message:
        return IntentResult(
            intent="general",
            confidence=0.0,
        )

    clean_message = _clean_text(message)

    # -----------------------------------
    # Final intent result cache
    # -----------------------------------
    cached_result = _INTENT_RESULT_CACHE.get(
        clean_message
    )

    if cached_result is not None:
        return cached_result
    # ---------------------------------------------------
    # Collect deterministic matches
    # ---------------------------------------------------

    matched_intents: list[
        tuple[str, float]
    ] = []

    # ---------------------------------------------------
    # LEAD CAPTURE (highest business priority)
    # ---------------------------------------------------

    if any(
        _keyword_match(clean_message, keyword)
        for keyword in LEAD_CAPTURE_KEYWORDS
    ):

        matched_intents.append(
            ("lead_capture", 0.97)
        )

    if any(
        _keyword_match(clean_message, keyword)
        for keyword in CALLBACK_KEYWORDS
    ):

        matched_intents.append(
            ("lead_capture", 0.96)
        )

    if any(
        _keyword_match(clean_message, keyword)
        for keyword in DEMO_KEYWORDS
    ):

        matched_intents.append(
            ("lead_capture", 0.95)
        )

    # ---------------------------------------------------
    # CONTACT
    # ---------------------------------------------------

    if any(
        _keyword_match(clean_message, keyword)
        for keyword in CONTACT_KEYWORDS
    ):

        matched_intents.append(
            ("contact", 0.95)
        )

    # ---------------------------------------------------
    # PRICING
    # ---------------------------------------------------

    if any(
        _keyword_match(clean_message, keyword)
        for keyword in PRICE_KEYWORDS
    ):

        matched_intents.append(
            ("pricing", 0.95)
        )

    # ---------------------------------------------------
    # RESTART
    # ---------------------------------------------------

    if any(
        _keyword_match(clean_message, keyword)
        for keyword in RESTART_KEYWORDS
    ):

        matched_intents.append(
            ("restart", 0.94)
        )

    # ---------------------------------------------------
    # NEGATIVE
    # ---------------------------------------------------

    if any(
        _keyword_match(clean_message, keyword)
        for keyword in NEGATIVE_KEYWORDS
    ):

        matched_intents.append(
            ("negative", 0.94)
        )

    # ---------------------------------------------------
    # AFFIRMATIVE
    # LOWEST conversational priority
    # ---------------------------------------------------

    if any(
        _keyword_match(clean_message, keyword)
        for keyword in AFFIRMATIVE_KEYWORDS
    ):

        matched_intents.append(
            ("affirmative", 0.90)
        )

    # ---------------------------------------------------
    # Resolve deterministic matches
    # using business-priority ordering
    # ---------------------------------------------------

    if matched_intents:

        matched_intents.sort(
            key=lambda x: (
                x[1],
                INTENT_PRIORITY.get(
                    x[0],
                    0,
                ),
            ),
            reverse=True,
        )

        best_intent, best_confidence = (
            matched_intents[0]
        )

        result = IntentResult(
            intent=best_intent,
            confidence=best_confidence,
        )

        _INTENT_RESULT_CACHE[
            clean_message
        ] = result

        return result

    try:

        # -----------------------------------
        # Query embedding cache
        # -----------------------------------

        cached_vector = _QUERY_EMBED_CACHE.get(
            clean_message
        )

        if cached_vector is not None:

            query_vector = cached_vector

        else:

            loop = asyncio.get_running_loop()

            query_vector = await loop.run_in_executor(
                None,
                partial(
                    embed_query,
                    clean_message,
                ),
            )

            query_vector = np.asarray(
                query_vector,
                dtype=np.float32,
            )

            query_vector = _normalize_vector(
                query_vector
            )

            if len(_QUERY_EMBED_CACHE) >= MAX_CACHE_SIZE:
                _QUERY_EMBED_CACHE.clear()

            _QUERY_EMBED_CACHE[
                clean_message
            ] = query_vector

    except Exception:

        logger.exception(
            "Local intent embedding generation failed"
        )

        return IntentResult(
            intent="general",
            confidence=0.0,
        )

    best_intent = "general"
    best_score = -1.0
    best_example = None

    similarity_scores: dict[str, float] = {}

    # -----------------------------------
    # Semantic similarity search
    # -----------------------------------

    for intent, vectors in _EXAMPLE_EMBEDDINGS.items():

        scores = [
            _cosine_similarity(
                query_vector,
                vec,
            )
            for vec in vectors
        ]

        if not scores:
            continue

        intent_score = max(scores)

        similarity_scores[intent] = round(
            intent_score,
            4,
        )

        if intent_score > best_score:

            best_score = intent_score
            best_intent = intent

            best_index = scores.index(
                intent_score
            )

            best_example = _EXAMPLE_TEXTS[
                intent
            ][best_index]

    # -----------------------------------
    # Confidence threshold
    # -----------------------------------

    if best_score < MIN_CONFIDENCE:
        best_intent = "general"

    result = IntentResult(
        intent=best_intent,
        confidence=round(
            float(best_score),
            4,
        ),
        matched_example=best_example,
        similarity_scores=similarity_scores,
    )

    # -----------------------------------
    # Cache final result
    # -----------------------------------

    _INTENT_RESULT_CACHE[
        clean_message
    ] = result

    return result

async def is_high_confidence_intent(
    message: str,
) -> bool:
    result = await semantic_classify_intent(message)
    return result.confidence >= HIGH_CONFIDENCE


def _save_cached_embeddings() -> None:
    try:
        METADATA_FILE.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        # -----------------------------------
        # Metadata JSON (lightweight)
        # -----------------------------------
        metadata_payload = {}

        # -----------------------------------
        # Vector storage (.npy)
        # -----------------------------------
        vectors_payload = {}

        for intent, vectors in _EXAMPLE_EMBEDDINGS.items():

            metadata_payload[intent] = {
                "examples": _EXAMPLE_TEXTS[intent],
            }

            vectors_payload[intent] = [
                vec.astype(np.float32)
                for vec in vectors
            ]

        # -----------------------------------
        # Save metadata JSON
        # -----------------------------------
        with open(
            METADATA_FILE,
            "w",
            encoding="utf-8",
        ) as f:
            json.dump(
                metadata_payload,
                f,
                ensure_ascii=False,
            )

        # -----------------------------------
        # Save vectors as .npy
        # -----------------------------------
        np.save(
            VECTORS_FILE,
            vectors_payload,
            allow_pickle=True,
        )

        logger.info(
            "Saved intent embeddings cache (.npy)"
        )

    except Exception:
        logger.exception(
            "Failed saving intent embeddings cache"
        )
