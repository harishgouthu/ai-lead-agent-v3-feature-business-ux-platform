from functools import lru_cache

import numpy as np
from sentence_transformers import SentenceTransformer


@lru_cache
def get_model() -> SentenceTransformer:
    return SentenceTransformer('all-MiniLM-L6-v2')


def embed_texts(texts: list[str]) -> np.ndarray:
    model = get_model()
    vectors = model.encode(texts, normalize_embeddings=True)
    return np.array(vectors, dtype='float32')
