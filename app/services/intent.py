# Production-Grade `services/intent.py`

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from functools import lru_cache
import re

import numpy as np
from functools import partial
from app.services.local_intent_model import (
    embed_query,
    embed_passage,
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

    if _INITIALIZED or _load_cached_embeddings():
        return

    async with _INIT_LOCK:

        if _INITIALIZED:
            return

        logger.info(
            "Initializing local semantic intent embeddings..."
        )

        # -----------------------------------
        # Clear runtime caches
        # -----------------------------------
        _EXAMPLE_EMBEDDINGS.clear()
        _EXAMPLE_TEXTS.clear()

        # -----------------------------------
        # Flatten examples
        # -----------------------------------
        all_cleaned_texts = []
        intent_mapping = []

        for intent, examples in INTENT_EXAMPLES.items():

            for text in examples:

                cleaned = _clean_text(text)

                all_cleaned_texts.append(
                    cleaned
                )

                intent_mapping.append(
                    intent
                )

        loop = asyncio.get_running_loop()

        try:
            # -----------------------------------
            # Generate embeddings locally
            # using MiniLM model
            # -----------------------------------
            all_embeddings = await loop.run_in_executor(
                None,
                lambda: [
                    embed_passage(text)
                    for text in all_cleaned_texts
                ],
            )

        except Exception:

            logger.exception(
                "Failed to generate local intent embeddings"
            )

            return

        # -----------------------------------
        # Safety validation
        # -----------------------------------
        if len(all_embeddings) != len(all_cleaned_texts):

            logger.error(
                "Embedding count mismatch"
            )

            return

        # -----------------------------------
        # Map embeddings back to intents
        # -----------------------------------
        for i, emb in enumerate(all_embeddings):

            intent = intent_mapping[i]

            if intent not in _EXAMPLE_EMBEDDINGS:

                _EXAMPLE_EMBEDDINGS[intent] = []
                _EXAMPLE_TEXTS[intent] = []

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

        _INITIALIZED = True

        _save_cached_embeddings()

        logger.info(
            "Local semantic intent embeddings initialized successfully"
        )

LEAD_CAPTURE_KEYWORDS = [
    # English
    "call me",
    "callback",
    "call back",
    "schedule call",
    "talk to sales",
    "sales call",
    "book demo",
    "consultation",
    "appointment",
    "నాకు కాల్ చేయండి","దయచేసి సంప్రదించండి","मुझे कॉल करें","कॉल बैक","என்னை அழைக்கவும்","தொடர்பு கொள்ளவும்","ನನಗೆ ಕರೆ ಮಾಡಿ","ബന്ധപ്പെടുക","আমাকে কল করুন","मला कॉल करा","મને કૉલ કરો","ਮੈਨੂੰ ਕਾਲ ਕਰੋ",

    # Telugu Roman
    "naaku call cheyyandi",
    "callback kavali",
    "demo kavali",

    # Hindi Roman
    "mujhe call karo",
    "callback karo",
    "demo chahiye",

    # Tamil Roman
    "call pannunga",
    "demo venum",

    # Kannada Roman
    "call madi",
    "demo beku",
]


def _keyword_match(
    text: str,
    keyword: str,
) -> bool:

    keyword = keyword.strip().lower()

    # Multi-word phrases
    if " " in keyword:
        return keyword in text

    # Single-word strict boundary
    return bool(
        re.search(
            rf"\b{re.escape(keyword)}\b",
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

    # -----------------------------------
    # Fast rule-based routing
    # -----------------------------------
    PRICE_KEYWORDS = [
        # English
        "price",
        "pricing",
        "cost",
        "charges",
        "fee",
        "quotation",
        "quote",
        "budget",

        # Telugu Roman
        "dhara",
        "rate",
        "price kavali",
        "entha",

        # Hindi Roman
        "kitna",
        "daam",
        "price kya hai",

        # Tamil Roman
        "vilai",
        "price venum",

        # Kannada Roman
        "bele",
        "price beku",
        "ధర","ధర ఎంత","कीमत","कितना","விலை","எவ்வளவு","ಬೆಲೆ","എത്ര വില","দাম","किंमत","ભાવ","ਕੀਮਤ",
    ]

    CONTACT_KEYWORDS = [
        # English
        "contact",
        "phone",
        "mobile",
        "number",

        # Telugu Roman
        "phone number",
        "contact ivvandi",

        # Hindi Roman
        "number do",
        "sampark",

        # Tamil Roman
        "contact number",

        # Kannada Roman
        "number kodi",
        "సంప్రదించండి","ఫోన్ నంబర్","संपर्क","फ़ोन नंबर","தொடர்பு எண்","ಸಂಪರ್ಕ","ഫോൺ നമ്പർ","যোগাযোগ","संपर्क क्रमांक","સંપર્ક નંબર","ਸੰਪਰਕ",
    ]

    DEMO_KEYWORDS = [
        # English
        "demo",
        "meeting",
        "appointment",
    "నాకు కాల్ చేయండి","దయచేసి సంప్రదించండి","मुझे कॉल करें","कॉल बैक","என்னை அழைக்கவும்","தொடர்பு கொள்ளவும்","ನನಗೆ ಕರೆ ಮಾಡಿ","ബന്ധപ്പെടുക","আমাকে কল করুন","मला कॉल करा","મને કૉલ કરો","ਮੈਨੂੰ ਕਾਲ ਕਰੋ",
        "schedule",

        # Telugu Roman
        "demo kavali",

        # Hindi Roman
        "demo chahiye",

        # Tamil Roman
        "demo venum",

        # Kannada Roman
        "demo beku",
        "డెమో","कॉल बैक","டெமோ","ಡೆಮೊ","ഡെമോ","ডেমো","डेमो","ડેમો","ਡੈਮੋ",
    ]


    if any(_keyword_match(clean_message, keyword) for keyword in AFFIRMATIVE_KEYWORDS):
        result = IntentResult(intent="affirmative", confidence=0.94)
        _INTENT_RESULT_CACHE[clean_message] = result
        return result

    if any(_keyword_match(clean_message, keyword) for keyword in NEGATIVE_KEYWORDS):
        result = IntentResult(intent="negative", confidence=0.94)
        _INTENT_RESULT_CACHE[clean_message] = result
        return result

    if any(_keyword_match(clean_message, keyword) for keyword in RESTART_KEYWORDS):
        result = IntentResult(intent="restart", confidence=0.94)
        _INTENT_RESULT_CACHE[clean_message] = result
        return result

    if any(
        _keyword_match(clean_message, keyword)
        for keyword in PRICE_KEYWORDS
    ):

        result = IntentResult(
            intent="pricing",
            confidence=0.95,
        )

        _INTENT_RESULT_CACHE[
            clean_message
        ] = result

        return result
    if any(
            _keyword_match(clean_message, keyword)
            for keyword in LEAD_CAPTURE_KEYWORDS
    ):
        result = IntentResult(
            intent="lead_capture",
            confidence=0.97,
        )

        _INTENT_RESULT_CACHE[
            clean_message
        ] = result

        return result

    if any(
        _keyword_match(clean_message, keyword)
        for keyword in CONTACT_KEYWORDS
    ):

        result = IntentResult(
            intent="contact",
            confidence=0.95,
        )

        _INTENT_RESULT_CACHE[
            clean_message
        ] = result

        return result

    if any(
            _keyword_match(clean_message, keyword)
            for keyword in DEMO_KEYWORDS
    ):
        result = IntentResult(
            intent="lead_capture",
            confidence=0.95,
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

            # -----------------------------------
            # Cache query embedding
            # -----------------------------------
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