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

MAX_RETRIES = 5
BASE_DELAY = 2

MAX_TEXT_LENGTH = 2000

# Prevent Gemini free-tier bursts
_semaphore = Semaphore(1)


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

    arr = arr / norm

    return arr


# ---------------------------------------------------
# SINGLE EMBEDDING
# ---------------------------------------------------

def _embed_single(
    text: str,
) -> np.ndarray:

    client = get_client()

    cleaned = _clean_text(text)

    last_error = None

    for attempt in range(MAX_RETRIES):

        try:

            with _semaphore:

                response = client.models.embed_content(
                    model=MODEL_NAME,
                    contents=[cleaned],
                )

            if (
                not response
                or not hasattr(response, "embeddings")
                or not response.embeddings
            ):
                raise ValueError(
                    "Invalid Gemini embedding response"
                )

            vector = response.embeddings[0].values

            if (
                not vector
                or len(vector) != EMBEDDING_DIM
            ):
                raise ValueError(
                    f"Invalid embedding dimension: {len(vector) if vector else None}"
                )

            return _normalize_vector(vector)

        except Exception as exc:

            last_error = exc

            sleep_time = BASE_DELAY ** (attempt + 1)

            logger.warning(
                "intent_embedding_retry",
                extra={
                    "attempt": attempt + 1,
                    "sleep_time": sleep_time,
                    "error": str(exc),
                },
            )

            time.sleep(sleep_time)

    logger.exception(
        "intent_embedding_failed",
        extra={
            "error": str(last_error),
        },
    )

    raise last_error


# ---------------------------------------------------
# QUERY EMBEDDING
# ---------------------------------------------------

def embed_query(
    text: str,
) -> np.ndarray:

    return _embed_single(text)


# ---------------------------------------------------
# PASSAGE EMBEDDING
# ---------------------------------------------------

def embed_passage(
    text: str,
) -> np.ndarray:

    return _embed_single(text)


# ---------------------------------------------------
# BATCH QUERY EMBEDDINGS
# ---------------------------------------------------

def embed_queries(
    texts: list[str],
) -> np.ndarray:

    embeddings = [
        embed_query(text)
        for text in texts
    ]

    return np.asarray(
        embeddings,
        dtype=np.float32,
    )


# ---------------------------------------------------
# BATCH PASSAGE EMBEDDINGS
# ---------------------------------------------------

def embed_passages(
    texts: list[str],
) -> np.ndarray:

    embeddings = [
        embed_passage(text)
        for text in texts
    ]

    return np.asarray(
        embeddings,
        dtype=np.float32,
    )


# ---------------------------------------------------
# BACKWARD COMPATIBILITY
# ---------------------------------------------------

def local_embed_text(
    text: str,
) -> np.ndarray:

    return embed_query(text)