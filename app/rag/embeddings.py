from __future__ import annotations

import logging
import time
from functools import lru_cache
from typing import List
from threading import Semaphore
import concurrent.futures

from google import genai
from app.core.config import get_settings

logger = logging.getLogger(__name__)

_MODEL_NAME = "models/gemini-embedding-001"
EMBEDDING_DIM = 3072

_MAX_RETRIES = 3
_BASE_DELAY = 1
_MAX_TEXT_LENGTH = 8000
_BATCH_SIZE = 16

# 🔥 GLOBAL RATE LIMIT
_semaphore = Semaphore(5)


@lru_cache(maxsize=1)
def get_client() -> genai.Client:
    settings = get_settings()
    api_key = settings.gemini_api_key

    if not api_key:
        raise ValueError("GEMINI_API_KEY not configured")

    logger.info("Initializing Gemini embedding client")
    return genai.Client(api_key=api_key)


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


def _embed_batch(client, texts):
    with _semaphore:
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(
                client.models.embed_content,
                model=_MODEL_NAME,
                contents=texts
            )
            return future.result(timeout=30)


def embed_texts(texts: list[str]) -> list[list[float]]:
    if not texts:
        return []

    texts = _clean_texts(texts)

    if not texts:
        return []

    client = get_client()

    all_embeddings = []
    last_error = None

    # 🔥 batch splitting
    for i in range(0, len(texts), _BATCH_SIZE):
        batch = texts[i:i + _BATCH_SIZE]

        for attempt in range(_MAX_RETRIES):
            try:
                start = time.time()

                response = _embed_batch(client, batch)

                embeddings = [emb.values for emb in response.embeddings]

                if not embeddings:
                    raise ValueError("Empty embeddings returned")

                all_embeddings.extend(embeddings)

                logger.debug(
                    "embed_batch_success",
                    extra={
                        "batch_size": len(batch),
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