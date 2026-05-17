from __future__ import annotations

import logging
import time
from functools import lru_cache
from threading import Semaphore

import numpy as np
from google import genai

from app.core.config import get_settings

logger = logging.getLogger(__name__)

# ---------------------------------------------------
# CONFIG
# ---------------------------------------------------

MODEL_NAME = "models/gemini-embedding-001"

EMBEDDING_DIM = 3072

MAX_RETRIES = 2

BASE_DELAY = 2

MAX_TEXT_LENGTH = 2000

BATCH_SIZE = 32

# ---------------------------------------------------
# Prevent aggressive concurrency bursts
# ---------------------------------------------------

_semaphore = Semaphore(3)

# ---------------------------------------------------
# Global degraded-mode flag
# ---------------------------------------------------

SEMANTIC_EMBEDDINGS_AVAILABLE = True

# ---------------------------------------------------
# GEMINI CLIENT
# ---------------------------------------------------

@lru_cache(maxsize=1)
def get_client() -> genai.Client:

    settings = get_settings()

    api_key = getattr(
        settings,
        "gemini_intent_api_key",
        None,
    )

    if not api_key:

        raise ValueError(
            "GEMINI_INTENT_API_KEY not configured"
        )

    logger.info(
        "initializing_intent_gemini_client"
    )

    return genai.Client(
        api_key=api_key
    )

# ---------------------------------------------------
# TEXT CLEANUP
# ---------------------------------------------------

def _clean_text(
    text: str,
) -> str:

    cleaned = " ".join(
        str(text or "").strip().split()
    )

    if len(cleaned) > MAX_TEXT_LENGTH:

        cleaned = cleaned[:MAX_TEXT_LENGTH]

    return cleaned

# ---------------------------------------------------
# VECTOR NORMALIZATION
# ---------------------------------------------------

def _normalize_vector(
    vector: list[float],
) -> np.ndarray:

    arr = np.asarray(
        vector,
        dtype=np.float32,
    )

    norm = np.linalg.norm(arr)

    if norm <= 1e-8:
        return arr

    return arr / norm

# ---------------------------------------------------
# REAL BATCH EMBEDDING
# ---------------------------------------------------

def _embed_batch(
    texts: list[str],
) -> np.ndarray:

    global SEMANTIC_EMBEDDINGS_AVAILABLE

    batch_start = time.perf_counter()

    # ---------------------------------------------------
    # Cleanup + dedupe
    # ---------------------------------------------------

    cleaned_texts: list[str] = []

    seen: set[str] = set()

    for text in texts:

        cleaned = _clean_text(text)

        if not cleaned:
            continue

        if cleaned in seen:
            continue

        seen.add(cleaned)

        cleaned_texts.append(cleaned)

    # ---------------------------------------------------
    # Empty safety
    # ---------------------------------------------------

    if not cleaned_texts:

        logger.warning(
            "intent_embedding_empty_batch"
        )

        return np.zeros(
            (0, EMBEDDING_DIM),
            dtype=np.float32,
        )

    client = get_client()

    last_error = None

    current_batch = cleaned_texts

    # ---------------------------------------------------
    # Retry loop
    # ---------------------------------------------------

    for attempt in range(MAX_RETRIES):

        try:

            logger.info(
                "intent_embedding_batch_begin",
                extra={
                    "attempt": attempt + 1,
                    "batch_size": len(
                        current_batch
                    ),
                },
            )

            # ---------------------------------------------------
            # Gemini request
            # ---------------------------------------------------

            with _semaphore:

                request_start = (
                    time.perf_counter()
                )

                response = (
                    client.models.embed_content(
                        model=MODEL_NAME,
                        contents=current_batch,
                    )
                )

                request_duration_ms = int(
                    (
                        time.perf_counter()
                        - request_start
                    ) * 1000
                )

            # ---------------------------------------------------
            # Response validation
            # ---------------------------------------------------

            if (
                not response
                or not hasattr(
                    response,
                    "embeddings",
                )
                or not response.embeddings
            ):

                raise ValueError(
                    "Invalid Gemini embedding response"
                )

            if (
                len(response.embeddings)
                != len(current_batch)
            ):

                raise ValueError(
                    "Embedding count mismatch"
                )

            # ---------------------------------------------------
            # Vector normalization
            # ---------------------------------------------------

            vectors = []

            for emb in response.embeddings:

                vector = getattr(
                    emb,
                    "values",
                    None,
                )

                if (
                    not vector
                    or len(vector)
                    != EMBEDDING_DIM
                ):

                    raise ValueError(
                        "Invalid embedding dimension"
                    )

                vectors.append(
                    _normalize_vector(
                        vector
                    )
                )

            SEMANTIC_EMBEDDINGS_AVAILABLE = True

            logger.info(
                "intent_embedding_batch_complete",
                extra={
                    "batch_size": len(
                        current_batch
                    ),
                    "request_duration_ms": request_duration_ms,
                    "total_duration_ms": int(
                        (
                            time.perf_counter()
                            - batch_start
                        ) * 1000
                    ),
                },
            )

            return np.asarray(
                vectors,
                dtype=np.float32,
            )

        except Exception as exc:

            last_error = exc

            SEMANTIC_EMBEDDINGS_AVAILABLE = False

            # ---------------------------------------------------
            # Adaptive batch shrinking
            # ---------------------------------------------------

            if len(current_batch) > 8:

                reduced_size = max(
                    8,
                    len(current_batch) // 2,
                )

                logger.warning(
                    "intent_embedding_batch_shrinking",
                    extra={
                        "old_batch_size": len(
                            current_batch
                        ),
                        "new_batch_size": reduced_size,
                    },
                )

                current_batch = current_batch[
                    :reduced_size
                ]

            sleep_time = min(
                BASE_DELAY * (2 ** attempt),
                10,
            )

            logger.warning(
                "intent_embedding_batch_retry",
                extra={
                    "attempt": attempt + 1,
                    "batch_size": len(
                        current_batch
                    ),
                    "sleep_time": sleep_time,
                    "error": str(exc),
                },
            )

            time.sleep(sleep_time)

    # ---------------------------------------------------
    # Final degraded-mode fallback
    # ---------------------------------------------------

    logger.exception(
        "intent_embedding_batch_failed",
        extra={
            "error": str(last_error),
            "batch_size": len(
                current_batch
            ),
            "total_duration_ms": int(
                (
                    time.perf_counter()
                    - batch_start
                ) * 1000
            ),
        },
    )

    # ---------------------------------------------------
    # Return safe zero vectors instead of crashing
    # ---------------------------------------------------

    return np.zeros(
        (
            len(current_batch),
            EMBEDDING_DIM,
        ),
        dtype=np.float32,
    )
# ---------------------------------------------------
# QUERY EMBEDDING
# ---------------------------------------------------

def embed_query(
    text: str,
) -> np.ndarray:

    embeddings = _embed_batch(
        [text]
    )

    if len(embeddings) == 0:

        return np.zeros(
            EMBEDDING_DIM,
            dtype=np.float32,
        )

    return embeddings[0]

# ---------------------------------------------------
# PASSAGE EMBEDDING
# ---------------------------------------------------

def embed_passage(
    text: str,
) -> np.ndarray:

    embeddings = _embed_batch(
        [text]
    )

    if len(embeddings) == 0:

        return np.zeros(
            EMBEDDING_DIM,
            dtype=np.float32,
        )

    return embeddings[0]

# ---------------------------------------------------
# BATCH QUERY EMBEDDINGS
# ---------------------------------------------------

def embed_queries(
    texts: list[str],
) -> np.ndarray:

    all_vectors = []

    for start_idx in range(
        0,
        len(texts),
        BATCH_SIZE,
    ):

        batch = texts[
            start_idx:start_idx + BATCH_SIZE
        ]

        vectors = _embed_batch(
            batch
        )

        all_vectors.extend(
            vectors
        )

    return np.asarray(
        all_vectors,
        dtype=np.float32,
    )

# ---------------------------------------------------
# BATCH PASSAGE EMBEDDINGS
# ---------------------------------------------------

def embed_passages(
    texts: list[str],
) -> np.ndarray:

    all_vectors = []

    for start_idx in range(
        0,
        len(texts),
        BATCH_SIZE,
    ):

        batch = texts[
            start_idx:start_idx + BATCH_SIZE
        ]

        vectors = _embed_batch(
            batch
        )

        all_vectors.extend(
            vectors
        )

    return np.asarray(
        all_vectors,
        dtype=np.float32,
    )

# ---------------------------------------------------
# BACKWARD COMPATIBILITY
# ---------------------------------------------------

def local_embed_text(
    text: str,
) -> np.ndarray:

    return embed_query(text)