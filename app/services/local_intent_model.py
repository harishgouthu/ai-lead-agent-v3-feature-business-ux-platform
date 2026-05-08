
import logging
import os
import threading

import numpy as np
from sentence_transformers import SentenceTransformer

logger = logging.getLogger(__name__)

# -----------------------------------
# HF Spaces / Render safe environment
# -----------------------------------

HF_CACHE_DIR = "/app/hf_cache"

os.makedirs(
    HF_CACHE_DIR,
    exist_ok=True,
)

os.environ["HF_HOME"] = HF_CACHE_DIR
os.environ["TRANSFORMERS_CACHE"] = HF_CACHE_DIR

# Prevent CPU oversubscription
os.environ["OMP_NUM_THREADS"] = "1"
os.environ["TOKENIZERS_PARALLELISM"] = "false"

# -----------------------------------
# Embedding model
# -----------------------------------

MODEL_NAME = "intfloat/multilingual-e5-small"

# -----------------------------------
# Lazy-loaded singleton model
# -----------------------------------

_model: SentenceTransformer | None = None

# Thread-safe model initialization
_model_lock = threading.Lock()


def get_model() -> SentenceTransformer:

    global _model

    # Fast path
    if _model is not None:
        return _model

    with _model_lock:

        # Double-check locking
        if _model is not None:
            return _model

        try:

            logger.info(
                "loading_embedding_model",
                extra={
                    "model_name": MODEL_NAME,
                },
            )

            _model = SentenceTransformer(
                MODEL_NAME,
                cache_folder=HF_CACHE_DIR,
                device="cpu",
            )

            # -----------------------------------
            # Warmup inference
            # Reduces first-request latency
            # -----------------------------------
            _model.encode(
                ["query: warmup"],
                normalize_embeddings=True,
            )

            logger.info(
                "embedding_model_loaded"
            )

        except Exception:

            logger.exception(
                "embedding_model_load_failed"
            )

            raise

    return _model


# -----------------------------------
# Text cleanup
# -----------------------------------

def _clean_text(
    text: str,
) -> str:

    return " ".join(
        str(text or "").strip().split()
    )


# -----------------------------------
# Query embedding
# E5 requires "query:" prefix
# -----------------------------------

def embed_query(
    text: str,
) -> np.ndarray:

    model = get_model()

    cleaned = (
        f"query: {_clean_text(text)}"
    )

    embedding = model.encode(
        cleaned,
        normalize_embeddings=True,
    )

    return np.asarray(
        embedding,
        dtype=np.float32,
    )


# -----------------------------------
# Passage embedding
# E5 requires "passage:" prefix
# -----------------------------------

def embed_passage(
    text: str,
) -> np.ndarray:

    model = get_model()

    cleaned = (
        f"passage: {_clean_text(text)}"
    )

    embedding = model.encode(
        cleaned,
        normalize_embeddings=True,
    )

    return np.asarray(
        embedding,
        dtype=np.float32,
    )


# -----------------------------------
# Batch query embeddings
# Useful for ingestion pipelines
# -----------------------------------

def embed_queries(
    texts: list[str],
) -> np.ndarray:

    model = get_model()

    cleaned = [
        f"query: {_clean_text(text)}"
        for text in texts
    ]

    embeddings = model.encode(
        cleaned,
        normalize_embeddings=True,
    )

    return np.asarray(
        embeddings,
        dtype=np.float32,
    )


# -----------------------------------
# Batch passage embeddings
# Useful for RAG ingestion
# -----------------------------------

def embed_passages(
    texts: list[str],
) -> np.ndarray:

    model = get_model()

    cleaned = [
        f"passage: {_clean_text(text)}"
        for text in texts
    ]

    embeddings = model.encode(
        cleaned,
        normalize_embeddings=True,
    )

    return np.asarray(
        embeddings,
        dtype=np.float32,
    )


# -----------------------------------
# Backward compatibility
# -----------------------------------

def local_embed_text(
    text: str,
) -> np.ndarray:

    return embed_query(text)
