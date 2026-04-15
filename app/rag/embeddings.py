# from __future__ import annotations
#
# """
# rag/embeddings.py — Sentence Embedding Utility
#
# Loads a SentenceTransformer model once and provides a synchronous
# embed_texts() function for use in thread pool executors.
#
# Model: all-MiniLM-L6-v2
#   - 384-dimension vectors
#   - Cosine similarity compatible (normalize_embeddings=True)
#   - ~80MB, loads in ~1-2s on first call
#
# Usage (always in executor — model.encode() is CPU-bound):
#     loop = asyncio.get_running_loop()
#     vectors = await loop.run_in_executor(None, partial(embed_texts, chunks))
# """
#
# import logging
# import os
# from functools import lru_cache
#
# import numpy as np
# from sentence_transformers import SentenceTransformer
#
# logger = logging.getLogger(__name__)
#
# # ── Constants ──────────────────────────────────────────────────────────────────
#
# # Override via env var for easy model swaps without code changes
# _MODEL_NAME = os.getenv("EMBEDDING_MODEL", "all-MiniLM-L6-v2")
#
# # Embedding dimension — used by callers for validation
# EMBEDDING_DIM = 384
#
#
# # ── Model singleton ────────────────────────────────────────────────────────────
#
# @lru_cache(maxsize=1)
# def get_model() -> SentenceTransformer:
#     """
#     Load and cache the embedding model.
#
#     lru_cache(maxsize=1) ensures exactly one model instance per process.
#     Called lazily on first embed_texts() call — not at import time.
#
#     Note: SentenceTransformer.__init__ is not thread-safe on first load.
#     In production, warm up the model at startup:
#         from app.rag.embeddings import get_model
#         get_model()  # called once in lifespan before workers start
#     """
#     logger.info("Loading embedding model: %s", _MODEL_NAME)
#     model = SentenceTransformer(_MODEL_NAME)
#     logger.info(
#         "Embedding model loaded: model=%s dim=%d",
#         _MODEL_NAME, model.get_sentence_embedding_dimension(),
#     )
#     return model
#
#
# # ── Public API ─────────────────────────────────────────────────────────────────
#
# def embed_texts(texts: list[str]) -> list[list[float]]:
#     """
#     Embed a list of text strings into normalised float32 vectors.
#
#     Synchronous — always call via run_in_executor:
#         vectors = await loop.run_in_executor(None, partial(embed_texts, chunks))
#
#     Args:
#         texts: List of non-empty strings to embed.
#                Empty list returns [] immediately.
#
#     Returns:
#         List of vectors — one per input string.
#         Each vector is a list[float] of length EMBEDDING_DIM (384).
#         Vectors are L2-normalised (unit length) for cosine similarity.
#
#     Raises:
#         ValueError: If any input string is empty (caller should filter upstream)
#         RuntimeError: If model inference fails
#     """
#     if not texts:
#         return []
#
#     # Warn on empty strings — they produce meaningless zero-like vectors
#     empty = [i for i, t in enumerate(texts) if not t or not t.strip()]
#     if empty:
#         logger.warning(
#             "embed_texts: %d empty string(s) at indices %s — "
#             "results will be unreliable",
#             len(empty), empty[:10],
#         )
#
#     model = get_model()
#
#     # encode() returns np.ndarray shape (N, dim)
#     # normalize_embeddings=True → L2-normalised, cosine sim = dot product
#     vectors: np.ndarray = model.encode(
#         texts,
#         normalize_embeddings=True,
#         show_progress_bar=False,
#         convert_to_numpy=True,
#     )
#     vectors = vectors.astype(np.float32)
#
#     # Validate output shape
#     if vectors.ndim != 2 or vectors.shape[0] != len(texts):
#         raise RuntimeError(
#             f"embed_texts: unexpected output shape {vectors.shape} "
#             f"for {len(texts)} inputs"
#         )
#
#     logger.debug("embed_texts: embedded %d texts, shape=%s", len(texts), vectors.shape)
#
#     # Return as list[list[float]] — JSON-serialisable, FAISS/pgvector compatible
#     # Avoids callers depending on numpy types
#     return vectors.tolist()


from __future__ import annotations

"""
rag/embeddings.py — Gemini Embedding Utility (UPDATED)

Replaces SentenceTransformer with Gemini API.

- Uses Google Gemini embedding model
- No heavy ML dependencies (torch removed)
- Returns 3072-dimension vectors
- Production-ready (API-based)

Usage:
    vectors = await loop.run_in_executor(None, partial(embed_texts, chunks))
"""

import logging
import os
from functools import lru_cache

from google import genai

logger = logging.getLogger(__name__)

# ── Constants ────────────────────────────────────────────────────────────────

_MODEL_NAME = "models/gemini-embedding-001"
EMBEDDING_DIM = 3072


# ── Client Singleton ─────────────────────────────────────────────────────────

@lru_cache(maxsize=1)
def get_client() -> genai.Client:
    """
    Create and cache Gemini client.

    Ensures only one client instance per process.
    """
    api_key = os.getenv("GEMINI_API_KEY")

    if not api_key:
        raise ValueError("GEMINI_API_KEY not set in environment")

    logger.info("Initializing Gemini embedding client")

    return genai.Client(api_key=api_key)


# ── Public API ───────────────────────────────────────────────────────────────

def embed_texts(texts: list[str]) -> list[list[float]]:
    """
    Embed texts using Gemini API.

    Args:
        texts: list of strings

    Returns:
        list of embedding vectors (list[list[float]])
    """

    if not texts:
        return []

    # Clean input
    texts = [t.strip() for t in texts if t and t.strip()]

    if not texts:
        return []

    client = get_client()

    try:
        response = client.models.embed_content(
            model=_MODEL_NAME,
            contents=texts   # ✅ IMPORTANT: must be list
        )

        embeddings = [
            emb.values for emb in response.embeddings
        ]

        logger.debug(
            "embed_texts: embedded %d texts (dim=%d)",
            len(embeddings),
            len(embeddings[0]) if embeddings else 0
        )

        return embeddings

    except Exception as e:
        logger.error("Gemini embedding failed: %s", str(e))
        raise RuntimeError("Embedding failed") from e