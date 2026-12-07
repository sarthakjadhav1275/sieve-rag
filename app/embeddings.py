import numpy as np
from sentence_transformers import SentenceTransformer

from app.config import config

_model = None


def get_embedding_model() -> SentenceTransformer:
    """Lazily load and cache the SentenceTransformer model."""
    global _model
    if _model is None:
        _model = SentenceTransformer(config["embedding_model"])
    return _model


def embed_texts(texts: list[str]) -> np.ndarray:
    """Embed a list of texts into L2-normalized float32 vectors."""
    if not texts:
        return np.empty((0, 0), dtype=np.float32)
    model = get_embedding_model()
    vectors = model.encode(
        texts,
        convert_to_numpy=True,
        normalize_embeddings=True,
        show_progress_bar=False,
    )
    return np.asarray(vectors, dtype=np.float32)


def embed_query(text: str) -> np.ndarray:
    """Embed a single query string into a 1D L2-normalized float32 vector."""
    model = get_embedding_model()
    vector = model.encode(
        text,
        convert_to_numpy=True,
        normalize_embeddings=True,
        show_progress_bar=False,
    )
    return np.asarray(vector, dtype=np.float32)


# Alias for compatibility
def embed(texts):
    return embed_texts(texts)
