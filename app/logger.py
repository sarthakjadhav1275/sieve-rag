from app.db import insert_request_log


def log_request(
    *,
    question: str,
    collection_id: str,
    cache_hit: bool,
    similarity: float | None,
    route: str,
    model: str,
    input_tokens: int,
    output_tokens: int,
    cost_usd: float,
    latency_ms: int,
    escalated: bool = False,
    mode: str = "baseline",
    tenant_id: str = "default",
    user_id: str | None = None,
) -> int:
    """Persist a single request log row to Postgres."""
    return insert_request_log(
        question=question,
        collection_id=collection_id,
        cache_hit=cache_hit,
        similarity=similarity,
        route=route,
        model=model,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cost_usd=cost_usd,
        latency_ms=latency_ms,
        escalated=escalated,
        mode=mode,
        tenant_id=tenant_id,
        user_id=user_id,
    )
