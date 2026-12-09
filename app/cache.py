from datetime import datetime, timedelta, timezone
from typing import Any, Iterable

import numpy as np

from app.config import config
from app.db import (
    clear_cache_entries,
    insert_cache_entry,
    invalidate_cache_for_doc,
    lookup_cache_entry,
)


def lookup(
    qvec: np.ndarray,
    collection_id: str,
    doc_version: int,
    threshold: float | None = None,
    tenant_id: str = "default",
    user_roles: Iterable[str] | None = None,
    permission_aware: bool | None = None,
) -> tuple[dict[str, Any] | None, float | None]:
    """Find a valid cached answer matching similarity, tenant, ACL, doc_version, and TTL."""
    cache_cfg = config.get("cache", {})
    thresh = float(threshold if threshold is not None else cache_cfg.get("threshold", 0.90))
    perm_aware = (
        bool(permission_aware)
        if permission_aware is not None
        else bool(cache_cfg.get("permission_aware", True))
    )
    vec = np.asarray(qvec, dtype=np.float32)
    roles = list(user_roles) if user_roles is not None else ["employee", "hr", "admin"]
    return lookup_cache_entry(
        qvec=vec,
        collection_id=collection_id,
        doc_version=doc_version,
        threshold=thresh,
        tenant_id=tenant_id,
        user_roles=roles,
        permission_aware=perm_aware,
    )


def store(
    question: str,
    qvec: np.ndarray,
    answer: str,
    sources: list[dict[str, Any]],
    collection_id: str,
    doc_version: int,
    model: str,
    ttl_days: int | None = None,
    tenant_id: str = "default",
    source_chunk_ids: list[int] | None = None,
    source_doc_ids: list[str] | None = None,
    acl_roles: list[str] | None = None,
) -> int:
    """Store a question vector and answer with source ACL metadata in Postgres."""
    ttl = int(ttl_days if ttl_days is not None else config["cache"]["ttl_days"])
    expires_at = (datetime.now(timezone.utc) + timedelta(days=ttl)).isoformat()
    vec = np.asarray(qvec, dtype=np.float32)
    return insert_cache_entry(
        question=question,
        qvec=vec,
        answer=answer,
        sources=sources,
        collection_id=collection_id,
        doc_version=doc_version,
        model=model,
        expires_at=expires_at,
        tenant_id=tenant_id,
        source_chunk_ids=source_chunk_ids,
        source_doc_ids=source_doc_ids,
        acl_roles=acl_roles,
    )


def invalidate_for_doc(doc_id: str, tenant_id: str = "default") -> int:
    """Remove cache entries referencing doc_id."""
    return invalidate_cache_for_doc(doc_id=doc_id, tenant_id=tenant_id)


def clear_cache(tenant_id: str | None = None) -> int:
    """Remove cache entries from Postgres."""
    return clear_cache_entries(tenant_id=tenant_id)
