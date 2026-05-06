import os

import numpy as np

from sentence_transformers import (
    SentenceTransformer,
)

# -----------------------------------
# HuggingFace cache directory
# Render-safe writable location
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
# Load model once globally
# -----------------------------------
_model = SentenceTransformer(
    MODEL_NAME,
    cache_folder=HF_CACHE_DIR,
)

# -----------------------------------
# Local embedding helper
# -----------------------------------
def local_embed_text(
    text: str,
) -> np.ndarray:

    embedding = _model.encode(
        text,
        normalize_embeddings=True,
    )

    return np.asarray(
        embedding,
        dtype=np.float32,
    )