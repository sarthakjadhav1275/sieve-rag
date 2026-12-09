from typing import Any, Iterable

import numpy as np

from app.config import config
from app.db import search_chunks


def retrieve(
    collection_id: str,
    query_vec: np.ndarray,
    top_k: int | None = None,
    tenant_id: str = "default",
    user_roles: Iterable[str] | None = None,
) -> list[dict[str, Any]]:
    """Return top-k matching chunks pre-filtered by tenant_id and user_roles."""
    k = int(top_k or config["top_k"])
    q = np.asarray(query_vec, dtype=np.float32)
    roles = list(user_roles) if user_roles is not None else ["employee", "hr", "admin"]
    return search_chunks(
        collection_id=collection_id,
        query_vec=q,
        top_k=k,
        tenant_id=tenant_id,
        user_roles=roles,
    )
