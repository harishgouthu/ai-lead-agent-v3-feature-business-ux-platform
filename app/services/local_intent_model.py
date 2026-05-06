import os

import numpy as np

from sentence_transformers import (
    SentenceTransformer,
)

# -----------------------------------
# Render-safe HuggingFace cache
# -----------------------------------
HF_CACHE_DIR = "/tmp/huggingface"

os.makedirs(
    HF_CACHE_DIR,
    exist_ok=True,
)

os.environ["HF_HOME"] = HF_CACHE_DIR
os.environ["TRANSFORMERS_CACHE"] = HF_CACHE_DIR
os.environ["HUGGINGFACE_HUB_CACHE"] = HF_CACHE_DIR

# -----------------------------------
# Model configuration
# -----------------------------------
MODEL_NAME = (
    "sentence-transformers/"
    "paraphrase-multilingual-MiniLM-L12-v2"
)

# -----------------------------------
# Lazy-loaded singleton model
# -----------------------------------
_model = None


def get_model() -> SentenceTransformer:

    global _model

    if _model is None:

        _model = SentenceTransformer(
            MODEL_NAME,
            cache_folder=HF_CACHE_DIR,
        )

    return _model


# -----------------------------------
# Local embedding helper
# -----------------------------------
def local_embed_text(
    text: str,
) -> np.ndarray:

    model = get_model()

    embedding = model.encode(
        text,
        normalize_embeddings=True,
    )

    return np.asarray(
        embedding,
        dtype=np.float32,
    )