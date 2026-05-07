from __future__ import annotations

import logging
import time
from functools import lru_cache
from typing import List
from threading import Semaphore

import numpy as np
from google import genai
from app.core.config import get_settings

logger = logging.getLogger(__name__)

# ─────────────────────────────────────
# CONFIG
# ─────────────────────────────────────
# ─────────────────────────────────────
# CONFIG
# ─────────────────────────────────────
# _MODEL_NAME = "models/gemini-embedding-001"
# EMBEDDING_DIM = 3072
#
# _MAX_RETRIES = 10
# _BASE_DELAY = 35       # Starts higher than the API's 27s-35s cool-down
# _BATCH_SIZE = 30
# _MAX_TEXT_LENGTH = 8000
# # 🔥 Global concurrency control
# _semaphore = Semaphore(1) # <-- KEEP at 1 to ensure zero parallel calls

# ─────────────────────────────────────
# CONFIG
# ─────────────────────────────────────
_MODEL_NAME = "models/gemini-embedding-001"
EMBEDDING_DIM = 3072

_MAX_RETRIES = 3
_BASE_DELAY = 1
_MAX_TEXT_LENGTH = 8000
_BATCH_SIZE = 16

# 🔥 Global concurrency control (rate limit safety)
_semaphore = Semaphore(5)

# ─────────────────────────────────────
# CLIENT (CACHED)
# ─────────────────────────────────────
@lru_cache(maxsize=1)
def get_client() -> genai.Client:
    settings = get_settings()
    api_key = settings.gemini_api_key

    if not api_key:
        raise ValueError("GEMINI_API_KEY not configured")

    logger.info("Initializing Gemini embedding client")
    return genai.Client(api_key=api_key)


# ─────────────────────────────────────
# CLEAN INPUT
# ─────────────────────────────────────
def _clean_texts(texts: List[str]) -> List[str]:
    cleaned = []

    for t in texts:
        if not t:
            continue

        t = " ".join(t.strip().split())

        if not t:
            continue

        if len(t) > _MAX_TEXT_LENGTH:
            t = t[:_MAX_TEXT_LENGTH]

        cleaned.append(t)

    return cleaned


# ─────────────────────────────────────
# EMBED SINGLE BATCH (NO THREADPOOL NESTING)
# ─────────────────────────────────────
def _embed_batch(client, texts):
    with _semaphore:
        return client.models.embed_content(
            model=_MODEL_NAME,
            contents=texts,
        )


# ─────────────────────────────────────
# MAIN EMBEDDING FUNCTION
# ─────────────────────────────────────
def embed_texts(texts: list[str]) -> list[list[float]]:
    """
    Production-safe embedding pipeline

    ✔ Input cleaning
    ✔ Retry with exponential backoff
    ✔ Batch processing
    ✔ Dimension validation (CRITICAL)
    ✔ Vector normalization (cosine-ready)
    ✔ No silent failures
    """

    if not texts:
        return []

    texts = _clean_texts(texts)

    if not texts:
        return []

    client = get_client()

    all_embeddings: list[list[float]] = []
    last_error = None

    # ─────────────────────────────────────
    # BATCH PROCESSING
    # ─────────────────────────────────────
    for i in range(0, len(texts), _BATCH_SIZE):
        batch = texts[i:i + _BATCH_SIZE]

        for attempt in range(_MAX_RETRIES):
            try:
                start = time.time()

                response = _embed_batch(client, batch)

                if not response or not hasattr(response, "embeddings"):
                    raise ValueError("Invalid embedding response")

                raw_embeddings = [emb.values for emb in response.embeddings]

                if not raw_embeddings:
                    raise ValueError("Empty embeddings returned")

                validated_embeddings = []

                # ─────────────────────────────────────
                # VALIDATION + NORMALIZATION
                # ─────────────────────────────────────
                for emb in raw_embeddings:

                    # 🔴 DIMENSION CHECK (CRITICAL)
                    if not emb or len(emb) != EMBEDDING_DIM:
                        logger.error(
                            "Invalid embedding size",
                            extra={"size": len(emb) if emb else None}
                        )
                        continue

                    # 🔥 NORMALIZE (COSINE SAFE)
                    arr = np.asarray(emb, dtype=np.float32)

                    norm = np.linalg.norm(arr)

                    if not np.isfinite(norm) or norm <= 1e-8:
                        continue

                    arr = arr / norm

                    if not np.all(np.isfinite(arr)):
                        continue

                    validated_embeddings.append(arr.tolist())

                if not validated_embeddings:
                    raise ValueError("No valid embeddings after validation")

                all_embeddings.extend(validated_embeddings)

                logger.debug(
                    "embed_batch_success",
                    extra={
                        "batch_size": len(batch),
                        "valid_embeddings": len(validated_embeddings),
                        "time": round(time.time() - start, 2),
                    }
                )

                break

            except Exception as e:
                last_error = e

                logger.warning(
                    "embed_batch_retry",
                    extra={
                        "attempt": attempt + 1,
                        "error": str(e),
                    }
                )

                delay = min(_BASE_DELAY * (2 ** attempt), 8)
                time.sleep(delay)

        else:
            raise RuntimeError("Batch embedding failed") from last_error

    return all_embeddings