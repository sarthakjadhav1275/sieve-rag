from pathlib import Path
from typing import Any

import faiss
import numpy as np

from app.config import config
from app.db import get_chunks_by_ids
from app.ingest import get_index_path


def retrieve(
    collection_id: str,
    query_vec: np.ndarray,
    top_k: int | None = None,
    data_dir: Path | None = None,
    db_path: Path | None = None,
) -> list[dict[str, Any]]:
    """Return top-k matching chunks for a query vector within a collection."""
    index_path = get_index_path(collection_id, data_dir=data_dir)
    if not index_path.exists():
        return []

    index = faiss.read_index(str(index_path))
    if index.ntotal == 0:
        return []

    k = min(int(top_k or config["top_k"]), index.ntotal)
    q = np.asarray(query_vec, dtype=np.float32).reshape(1, -1)
    scores, ids = index.search(q, k)

    ranked_ids: list[tuple[int, float]] = []
    for score, chunk_id in zip(scores[0], ids[0]):
        if int(chunk_id) != -1:
            ranked_ids.append((int(chunk_id), float(score)))

    if not ranked_ids:
        return []

    chunks_map = get_chunks_by_ids([cid for cid, _ in ranked_ids], db_path=db_path)
    results: list[dict[str, Any]] = []
    for cid, score in ranked_ids:
        chunk = chunks_map.get(cid)
        if chunk is not None:
            results.append({**chunk, "score": score})
    return results
