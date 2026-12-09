from typing import Any, Iterable

from app.db import insert_audit_log


def write_audit(
    *,
    tenant_id: str,
    user_id: str,
    roles: Iterable[str],
    question: str,
    cache_hit: bool,
    retrieved_chunk_ids: list[int] | None = None,
    used_chunk_ids: list[int] | None = None,
    cache_entry_id: int | None = None,
    answer_preview: str = "",
    model: str = "none",
    outcome: str = "answered",
) -> int:
    """Write an append-only audit row for every /ask request."""
    preview = (answer_preview or "").strip()[:120]
    return insert_audit_log(
        tenant_id=tenant_id,
        user_id=user_id,
        roles=sorted(str(r) for r in roles),
        question=question,
        cache_hit=cache_hit,
        retrieved_chunk_ids=retrieved_chunk_ids or [],
        used_chunk_ids=used_chunk_ids or [],
        cache_entry_id=cache_entry_id,
        answer_preview=preview,
        model=model,
        outcome=outcome,
    )
