import time
from pathlib import Path
from typing import Any

from anthropic import Anthropic

from app.cache import lookup, store
from app.config import config
from app.db import get_collection
from app.embeddings import embed_query
from app.llm import generate_answer
from app.logger import log_request
from app.retriever import retrieve
from app.router import choose_route, should_escalate

PROMPT_TEMPLATE = """Answer the question using only the context below.
If the answer is not in the context, say "I don't know based on the documents."

Context:
{chunks}

Question: {question}"""


def _format_chunks(chunks: list[dict[str, Any]]) -> str:
    if not chunks:
        return "(No relevant context found.)"
    return "\n\n".join(
        f"[{c['filename']}, page {c['page']}]\n{c['text']}" for c in chunks
    )


def _extract_sources(chunks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[tuple[str, int]] = set()
    sources: list[dict[str, Any]] = []
    for c in chunks:
        key = (c["filename"], int(c["page"]))
        if key not in seen:
            seen.add(key)
            sources.append({"doc": c["filename"], "page": int(c["page"])})
    return sources


def ask_question(
    question: str,
    collection_id: str,
    mode: str | None = None,
    data_dir: Path | None = None,
    db_path: Path | None = None,
    llm_client: Anthropic | None = None,
) -> dict[str, Any]:
    """Run the RAG pipeline: embed -> cache -> retrieve -> route -> generate -> log."""
    collection = get_collection(collection_id, db_path=db_path)
    if collection is None:
        raise ValueError(f"Collection not found: {collection_id}")

    doc_version = int(collection["doc_version"])
    cache_enabled = bool(config.get("cache", {}).get("enabled", True))
    routing_cfg = config.get("routing", {})
    routing_enabled = bool(routing_cfg.get("enabled", True))
    escalate_enabled = bool(routing_cfg.get("escalate_on_unsure", True))

    if mode is not None:
        effective_mode = mode
    elif cache_enabled and routing_enabled:
        effective_mode = "cache_route"
    elif cache_enabled:
        effective_mode = "cache"
    else:
        effective_mode = "baseline"

    start = time.perf_counter()
    query_vec = embed_query(question)

    if cache_enabled:
        cached_entry, similarity = lookup(
            qvec=query_vec,
            collection_id=collection_id,
            doc_version=doc_version,
            data_dir=data_dir,
            db_path=db_path,
        )
        if cached_entry is not None and similarity is not None:
            latency_ms = int((time.perf_counter() - start) * 1000)
            log_request(
                question=question,
                collection_id=collection_id,
                cache_hit=True,
                similarity=similarity,
                route="cache",
                model=cached_entry["model"],
                input_tokens=0,
                output_tokens=0,
                cost_usd=0.0,
                latency_ms=latency_ms,
                escalated=False,
                mode=effective_mode,
                db_path=db_path,
            )
            return {
                "answer": cached_entry["answer"],
                "sources": cached_entry["sources"],
                "meta": {
                    "cache_hit": True,
                    "similarity": round(similarity, 4),
                    "route": "cache",
                    "model": cached_entry["model"],
                    "cost_usd": 0.0,
                    "latency_ms": latency_ms,
                    "escalated": False,
                },
            }

    chunks = retrieve(
        collection_id=collection_id,
        query_vec=query_vec,
        data_dir=data_dir,
        db_path=db_path,
    )

    if routing_enabled:
        tier, route_reason = choose_route(question, chunks)
    else:
        tier, route_reason = "large", "routing_disabled"

    prompt = PROMPT_TEMPLATE.format(
        chunks=_format_chunks(chunks),
        question=question,
    )

    llm_res = generate_answer(prompt, tier=tier, client=llm_client)
    input_tokens = llm_res["input_tokens"]
    output_tokens = llm_res["output_tokens"]
    cost_usd = llm_res["cost_usd"]
    answer = llm_res["answer"]
    model_used = llm_res["model"]
    escalated = False

    if tier == "small" and escalate_enabled and should_escalate(answer):
        large_res = generate_answer(prompt, tier="large", client=llm_client)
        input_tokens += large_res["input_tokens"]
        output_tokens += large_res["output_tokens"]
        cost_usd = round(cost_usd + large_res["cost_usd"], 8)
        answer = large_res["answer"]
        model_used = large_res["model"]
        tier = "large"
        escalated = True

    sources = _extract_sources(chunks)

    if cache_enabled:
        store(
            question=question,
            qvec=query_vec,
            answer=answer,
            sources=sources,
            collection_id=collection_id,
            doc_version=doc_version,
            model=model_used,
            data_dir=data_dir,
            db_path=db_path,
        )

    latency_ms = int((time.perf_counter() - start) * 1000)
    log_request(
        question=question,
        collection_id=collection_id,
        cache_hit=False,
        similarity=None,
        route=tier,
        model=model_used,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cost_usd=cost_usd,
        latency_ms=latency_ms,
        escalated=escalated,
        mode=effective_mode,
        db_path=db_path,
    )

    return {
        "answer": answer,
        "sources": sources,
        "meta": {
            "cache_hit": False,
            "route": tier,
            "route_reason": route_reason,
            "model": model_used,
            "cost_usd": cost_usd,
            "latency_ms": latency_ms,
            "escalated": escalated,
        },
    }
