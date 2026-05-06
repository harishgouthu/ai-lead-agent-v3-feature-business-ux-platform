import numpy as np

from sentence_transformers import (
    SentenceTransformer,
)

MODEL_NAME = (
    "sentence-transformers/"
    "paraphrase-multilingual-MiniLM-L12-v2"
)

_model = SentenceTransformer(MODEL_NAME)


def local_embed_text(text: str) -> np.ndarray:

    embedding = _model.encode(
        text,
        normalize_embeddings=True,
    )

    return np.asarray(
        embedding,
        dtype=np.float32,
    )