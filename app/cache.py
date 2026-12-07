from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from typing import Any

import faiss
import numpy as np

from app.config import config
from app.db import (
    DATA_DIR,
    clear_cache_entries,
    get_cache_entry,
    increment_cache_hit,
    insert_cache_entry,
)


def get_cache_index_path(data_dir: Path | None = None) -> Path:
    """Return the FAISS index file path for semantic cache vectors."""
    base = data_dir or DATA_DIR
    return base / "cache.faiss"


def _load_or_create_cache_index(index_path: Path, dim: int) -> faiss.Index:
    if index_path.exists():
        return faiss.read_index(str(index_path))
    return faiss.IndexIDMap(faiss.IndexFlatIP(dim))


def lookup(
    qvec: np.ndarray,
    collection_id: str,
    doc_version: int,
    threshold: float | None = None,
    data_dir: Path | None = None,
    db_path: Path | None = None,
) -> tuple[dict[str, Any] | None, float | None]:
    """Find a valid cached answer matching similarity, collection, doc_version, and TTL."""
    index_path = get_cache_index_path(data_dir=data_dir)
    if not index_path.exists():
        return None, None

    index = faiss.read_index(str(index_path))
    if index.ntotal == 0:
        return None, None

    thresh = float(
        threshold if threshold is not None else config["cache"]["threshold"]
    )
    k = min(5, index.ntotal)
    vec = np.asarray(qvec, dtype=np.float32).reshape(1, -1)
    scores, ids = index.search(vec, k)

    now = datetime.now(timezone.utc)
    for score, id_ in zip(scores[0], ids[0]):
        entry_id = int(id_)
        sim = float(score)
        if entry_id == -1 or sim < thresh:
            continue
        entry = get_cache_entry(entry_id, db_path=db_path)
        if entry is None:
            continue
        if entry["collection_id"] != collection_id:
            continue
        if int(entry["doc_version"]) != int(doc_version):
            continue
        expires_at = datetime.fromisoformat(entry["expires_at"])
        if expires_at <= now:
            continue

        increment_cache_hit(entry_id, db_path=db_path)
        entry["sources"] = json.loads(entry["sources"])
        return entry, sim

    return None, None


def store(
    question: str,
    qvec: np.ndarray,
    answer: str,
    sources: list[dict[str, Any]],
    collection_id: str,
    doc_version: int,
    model: str,
    ttl_days: int | None = None,
    data_dir: Path | None = None,
    db_path: Path | None = None,
) -> int:
    """Store a question vector and answer in FAISS + SQLite cache_entries."""
    ttl = int(ttl_days if ttl_days is not None else config["cache"]["ttl_days"])
    expires_at = (datetime.now(timezone.utc) + timedelta(days=ttl)).isoformat()

    entry_id = insert_cache_entry(
        question=question,
        answer=answer,
        sources_json=json.dumps(sources),
        collection_id=collection_id,
        doc_version=doc_version,
        model=model,
        expires_at=expires_at,
        db_path=db_path,
    )

    vec = np.asarray(qvec, dtype=np.float32).reshape(1, -1)
    index_path = get_cache_index_path(data_dir=data_dir)
    index_path.parent.mkdir(parents=True, exist_ok=True)
    index = _load_or_create_cache_index(index_path, vec.shape[1])
    index.add_with_ids(vec, np.asarray([entry_id], dtype=np.int64))
    faiss.write_index(index, str(index_path))
    return entry_id


def clear_cache(
    data_dir: Path | None = None, db_path: Path | None = None
) -> int:
    """Remove all cache entries from SQLite and delete the FAISS cache index."""
    deleted = clear_cache_entries(db_path=db_path)
    index_path = get_cache_index_path(data_dir=data_dir)
    if index_path.exists():
        index_path.unlink()
    return deleted
