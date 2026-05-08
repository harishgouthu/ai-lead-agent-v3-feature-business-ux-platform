import logging
import os

import numpy as np
from sentence_transformers import SentenceTransformer

logger = logging.getLogger(__name__)

# -----------------------------------
# HF Spaces-safe HuggingFace cache
# -----------------------------------
# HF_CACHE_DIR = "/tmp/huggingface"
HF_CACHE_DIR = "/app/hf_cache"
os.makedirs(
    HF_CACHE_DIR,
    exist_ok=True,
)

os.environ["HF_HOME"] = HF_CACHE_DIR
os.environ["TRANSFORMERS_CACHE"] = HF_CACHE_DIR

# -----------------------------------
# Lightweight multilingual model
# Optimized for low RAM deployments
# -----------------------------------
MODEL_NAME = "intfloat/multilingual-e5-small"

# -----------------------------------
# Lazy-loaded singleton model
# -----------------------------------
_model = None

def get_model() -> SentenceTransformer:

    global _model

    if _model is None:

        try:

            logger.info(
                f"loading_embedding_model: {MODEL_NAME}"
            )

            _model = SentenceTransformer(
                MODEL_NAME,
                cache_folder=HF_CACHE_DIR,
                device="cpu",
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
# Query embedding
# -----------------------------------
def embed_query(
    text: str,
) -> np.ndarray:

    model = get_model()

    cleaned = f"query: {' '.join(str(text or '').strip().split())}"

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
# -----------------------------------
def embed_passage(
    text: str,
) -> np.ndarray:

    model = get_model()

    cleaned = f"passage: {' '.join(str(text or '').strip().split())}"

    embedding = model.encode(
        cleaned,
        normalize_embeddings=True,
    )

    return np.asarray(
        embedding,
        dtype=np.float32,
    )


# -----------------------------------
# Backward compatibility
# -----------------------------------
def local_embed_text(
    text: str,
) -> np.ndarray:

    return embed_query(text)