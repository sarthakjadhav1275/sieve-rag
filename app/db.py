import atexit
from contextlib import contextmanager
import json
import os
from pathlib import Path
from typing import Any, Iterator
import uuid

import numpy as np
from pgvector.psycopg import register_vector
import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.config import BASE_DIR

DATA_DIR = BASE_DIR / "data"
MIGRATIONS_DIR = BASE_DIR / "migrations"

_pool: ConnectionPool | None = None


def get_database_url() -> str:
    """Return the admin/owner Postgres connection string from DATABASE_URL."""
    return os.getenv(
        "DATABASE_URL",
        "postgresql://sieve:sieve_dev_password@localhost:5432/sieve",
    )


def get_app_database_url() -> str:
    """Return the non-superuser app_user Postgres connection string."""
    return os.getenv("APP_DATABASE_URL") or get_database_url()


def _configure_conn(conn: psycopg.Connection[Any]) -> None:
    register_vector(conn)


def get_pool() -> ConnectionPool:
    """Lazily initialize and return the psycopg ConnectionPool."""
    global _pool
    if _pool is None:
        _pool = ConnectionPool(
            conninfo=get_app_database_url(),
            min_size=1,
            max_size=10,
            kwargs={"row_factory": dict_row},
            configure=_configure_conn,
            open=True,
        )
    return _pool


def close_pool() -> None:
    """Close the global ConnectionPool if open."""
    global _pool
    if _pool is not None:
        _pool.close()
        _pool = None


atexit.register(close_pool)


@contextmanager
def get_conn(
    tenant_id: str | None = None, as_app_user: bool = False
) -> Iterator[psycopg.Connection[Any]]:
    """Yield a pooled app_user Postgres connection inside a transaction.

    Sets transaction-local app.tenant_id when tenant_id is provided so RLS
    isolates rows per tenant without leaking across pooled requests.
    """
    pool = get_pool()
    with pool.connection() as conn:
        with conn.transaction():
            if tenant_id is not None:
                conn.execute(
                    "SELECT set_config('app.tenant_id', %s, true)", (tenant_id,)
                )
            yield conn


def init_db() -> None:
    """Apply SQL schema, RLS, and audit immutability migrations."""
    for filename in (
        "001_schema.sql",
        "002_rls.sql",
        "003_audit_immutability.sql",
    ):
        sql_file = MIGRATIONS_DIR / filename
        if sql_file.exists():
            sql = sql_file.read_text(encoding="utf-8")
            with psycopg.connect(get_database_url(), autocommit=True) as conn:
                conn.execute(sql)


def create_tenant(tenant_id: str, name: str) -> dict[str, Any]:
    """Create or update a tenant record."""
    with get_conn() as conn:
        row = conn.execute(
            """
            INSERT INTO tenants (id, name) VALUES (%s, %s)
            ON CONFLICT (id) DO UPDATE SET name = EXCLUDED.name
            RETURNING id, name
            """,
            (tenant_id, name),
        ).fetchone()
    return dict(row)


def create_user(
    user_id: str,
    tenant_id: str,
    email: str,
    password_hash: str,
    roles: list[str],
    active: bool = True,
) -> dict[str, Any]:
    """Create or update a user record."""
    with get_conn() as conn:
        row = conn.execute(
            """
            INSERT INTO users (id, tenant_id, email, password_hash, roles, active)
            VALUES (%s, %s, %s, %s, %s, %s)
            ON CONFLICT (id) DO UPDATE SET
                tenant_id = EXCLUDED.tenant_id,
                email = EXCLUDED.email,
                password_hash = EXCLUDED.password_hash,
                roles = EXCLUDED.roles,
                active = EXCLUDED.active
            RETURNING id, tenant_id, email, roles, active
            """,
            (user_id, tenant_id, email.lower(), password_hash, roles, active),
        ).fetchone()
    return dict(row)


def get_user_by_email(email: str) -> dict[str, Any] | None:
    """Fetch a user by email address."""
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT id, tenant_id, email, password_hash, roles, active
            FROM users WHERE email = %s
            """,
            (email.lower(),),
        ).fetchone()
    return dict(row) if row else None


def create_collection(
    collection_id: str | None = None, tenant_id: str = "default"
) -> dict[str, Any]:
    """Create a new document collection and return its record."""
    cid = collection_id or uuid.uuid4().hex[:8]
    with get_conn() as conn:
        row = conn.execute(
            """
            INSERT INTO collections (id, tenant_id, doc_version)
            VALUES (%s, %s, 1)
            RETURNING id, tenant_id, doc_version, created_at::text AS created_at
            """,
            (cid, tenant_id),
        ).fetchone()
    return dict(row)


def get_collection(collection_id: str) -> dict[str, Any] | None:
    """Fetch a collection by ID, or None if not found."""
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT id, tenant_id, doc_version, created_at::text AS created_at
            FROM collections WHERE id = %s
            """,
            (collection_id,),
        ).fetchone()
    return dict(row) if row else None


def list_collections() -> list[dict[str, Any]]:
    """Return all document collections ordered by creation time."""
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT id, tenant_id, doc_version, created_at::text AS created_at
            FROM collections ORDER BY created_at DESC
            """
        ).fetchall()
    return [dict(r) for r in rows]


def bump_doc_version(collection_id: str) -> int:
    """Increment and return a collection's doc_version."""
    with get_conn() as conn:
        row = conn.execute(
            """
            UPDATE collections
            SET doc_version = doc_version + 1
            WHERE id = %s
            RETURNING doc_version
            """,
            (collection_id,),
        ).fetchone()
    if row is None:
        raise ValueError(f"Collection not found: {collection_id}")
    return int(row["doc_version"])


def insert_document(
    doc_id: str,
    collection_id: str,
    filename: str,
    tenant_id: str = "default",
    classification: str = "internal",
    allowed_roles: list[str] | None = None,
) -> None:
    """Insert a document metadata row."""
    roles = allowed_roles or ["employee", "hr", "admin"]
    with get_conn(tenant_id=tenant_id) as conn:
        conn.execute(
            """
            INSERT INTO documents (
                id, tenant_id, collection_id, filename, classification, allowed_roles
            ) VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (doc_id, tenant_id, collection_id, filename, classification, roles),
        )


def insert_chunks(
    document_id: str,
    chunks: list[tuple[str, int, np.ndarray]],
    tenant_id: str = "default",
    allowed_roles: list[str] | None = None,
) -> list[int]:
    """Insert chunk rows with pgvector embeddings and return their IDs."""
    roles = allowed_roles or ["employee", "hr", "admin"]
    ids: list[int] = []
    with get_conn(tenant_id=tenant_id) as conn:
        for text, page, emb in chunks:
            row = conn.execute(
                """
                INSERT INTO chunks (tenant_id, doc_id, allowed_roles, text, page, embedding)
                VALUES (%s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (tenant_id, document_id, roles, text, page, emb),
            ).fetchone()
            ids.append(int(row["id"]))
    return ids


def search_chunks(
    collection_id: str,
    query_vec: np.ndarray,
    top_k: int = 4,
    tenant_id: str = "default",
    user_roles: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Retrieve top-k chunks pre-filtered by tenant_id, allowed_roles, and collection_id."""
    roles = list(user_roles) if user_roles is not None else ["employee", "hr", "admin"]
    if not roles:
        return []
    with get_conn(tenant_id=tenant_id) as conn:
        rows = conn.execute(
            """
            SELECT c.id, c.doc_id AS document_id, c.text, c.page, c.allowed_roles,
                   d.filename, d.collection_id,
                   1 - (c.embedding <=> %s) AS score
            FROM chunks c
            JOIN documents d ON c.doc_id = d.id
            WHERE c.tenant_id = %s
              AND c.allowed_roles && %s::text[]
              AND d.collection_id = %s
            ORDER BY c.embedding <=> %s
            LIMIT %s
            """,
            (query_vec, tenant_id, roles, collection_id, query_vec, top_k),
        ).fetchall()
    return [dict(r) for r in rows]


def insert_request_log(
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
    """Insert a request log row and return its ID."""
    with get_conn(tenant_id=tenant_id) as conn:
        row = conn.execute(
            """
            INSERT INTO request_logs (
                tenant_id, user_id, question, collection_id, cache_hit, similarity,
                route, model, input_tokens, output_tokens, cost_usd,
                latency_ms, escalated, mode
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING id
            """,
            (
                tenant_id,
                user_id,
                question,
                collection_id,
                cache_hit,
                similarity,
                route,
                model,
                input_tokens,
                output_tokens,
                cost_usd,
                latency_ms,
                escalated,
                mode,
            ),
        ).fetchone()
    return int(row["id"])


def insert_cache_entry(
    question: str,
    qvec: np.ndarray,
    answer: str,
    sources: list[dict[str, Any]],
    collection_id: str,
    doc_version: int,
    model: str,
    expires_at: str,
    tenant_id: str = "default",
    source_chunk_ids: list[int] | None = None,
    source_doc_ids: list[str] | None = None,
    acl_roles: list[str] | None = None,
) -> int:
    """Insert a semantic cache entry with its pgvector embedding and return its ID."""
    roles = acl_roles or ["employee", "hr", "admin"]
    with get_conn(tenant_id=tenant_id) as conn:
        row = conn.execute(
            """
            INSERT INTO cache_entries (
                tenant_id, collection_id, doc_version, question, answer, sources,
                embedding, source_chunk_ids, source_doc_ids, acl_roles, model, expires_at
            ) VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s, %s, %s, %s::timestamptz)
            RETURNING id
            """,
            (
                tenant_id,
                collection_id,
                doc_version,
                question,
                answer,
                json.dumps(sources),
                qvec,
                source_chunk_ids or [],
                source_doc_ids or [],
                roles,
                model,
                expires_at,
            ),
        ).fetchone()
    return int(row["id"])


def lookup_cache_entry(
    qvec: np.ndarray,
    collection_id: str,
    doc_version: int,
    threshold: float,
    tenant_id: str = "default",
    user_roles: list[str] | None = None,
    permission_aware: bool = True,
) -> tuple[dict[str, Any] | None, float | None]:
    """Find the nearest valid cache entry above similarity threshold."""
    roles = list(user_roles) if user_roles is not None else ["employee", "hr", "admin"]
    if permission_aware and not roles:
        return None, None

    acl_clause = "AND acl_roles && %s::text[]" if permission_aware else ""
    params: tuple[Any, ...] = (
        (qvec, tenant_id, collection_id, doc_version, roles, qvec)
        if permission_aware
        else (qvec, tenant_id, collection_id, doc_version, qvec)
    )

    with get_conn(tenant_id=tenant_id) as conn:
        row = conn.execute(
            f"""
            SELECT id, question, answer, sources, collection_id, doc_version, model,
                   1 - (embedding <=> %s) AS sim
            FROM cache_entries
            WHERE tenant_id = %s
              AND collection_id = %s
              AND doc_version = %s
              {acl_clause}
              AND expires_at > now()
            ORDER BY embedding <=> %s
            LIMIT 1
            """,
            params,
        ).fetchone()

        if row is None or float(row["sim"]) < threshold:
            return None, None

        conn.execute(
            "UPDATE cache_entries SET hit_count = hit_count + 1 WHERE id = %s",
            (row["id"],),
        )
        entry = dict(row)
        if isinstance(entry["sources"], str):
            entry["sources"] = json.loads(entry["sources"])
        return entry, float(row["sim"])


def invalidate_cache_for_doc(doc_id: str, tenant_id: str = "default") -> int:
    """Delete cache entries whose source_doc_ids contain doc_id."""
    with get_conn(tenant_id=tenant_id) as conn:
        cur = conn.execute(
            "DELETE FROM cache_entries WHERE %s = ANY(source_doc_ids)",
            (doc_id,),
        )
        return int(cur.rowcount)


def update_doc_acl(
    doc_id: str,
    allowed_roles: list[str],
    tenant_id: str = "default",
) -> bool:
    """Update document and chunk allowed_roles and invalidate related cache entries."""
    with get_conn(tenant_id=tenant_id) as conn:
        row = conn.execute(
            """
            UPDATE documents
            SET allowed_roles = %s, acl_version = acl_version + 1
            WHERE id = %s
            RETURNING id
            """,
            (allowed_roles, doc_id),
        ).fetchone()
        if row is None:
            return False
        conn.execute(
            "UPDATE chunks SET allowed_roles = %s WHERE doc_id = %s",
            (allowed_roles, doc_id),
        )
        conn.execute(
            "DELETE FROM cache_entries WHERE %s = ANY(source_doc_ids)",
            (doc_id,),
        )
        return True


def delete_document(doc_id: str, tenant_id: str = "default") -> bool:
    """Delete a document (cascades chunks) and invalidate related cache entries."""
    with get_conn(tenant_id=tenant_id) as conn:
        conn.execute(
            "DELETE FROM cache_entries WHERE %s = ANY(source_doc_ids)",
            (doc_id,),
        )
        cur = conn.execute("DELETE FROM documents WHERE id = %s", (doc_id,))
        return int(cur.rowcount) > 0


def insert_audit_log(
    *,
    tenant_id: str,
    user_id: str,
    roles: list[str],
    question: str,
    cache_hit: bool,
    retrieved_chunk_ids: list[int],
    used_chunk_ids: list[int],
    cache_entry_id: int | None,
    answer_preview: str,
    model: str,
    outcome: str,
) -> int:
    """Insert an append-only row into audit_logs."""
    with get_conn(tenant_id=tenant_id) as conn:
        row = conn.execute(
            """
            INSERT INTO audit_logs (
                tenant_id, user_id, roles, question, cache_hit,
                retrieved_chunk_ids, used_chunk_ids, cache_entry_id,
                answer_preview, model, outcome
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING id
            """,
            (
                tenant_id,
                user_id,
                roles,
                question,
                cache_hit,
                retrieved_chunk_ids,
                used_chunk_ids,
                cache_entry_id,
                answer_preview,
                model,
                outcome,
            ),
        ).fetchone()
    return int(row["id"])


def get_audit_logs(
    tenant_id: str,
    limit: int = 50,
    outcome: str | None = None,
) -> list[dict[str, Any]]:
    """Fetch audit logs for a tenant (enforced by Postgres RLS)."""
    with get_conn(tenant_id=tenant_id) as conn:
        if outcome:
            rows = conn.execute(
                """
                SELECT id, ts::text AS ts, tenant_id, user_id, roles, question,
                       cache_hit, retrieved_chunk_ids, used_chunk_ids,
                       cache_entry_id, answer_preview, model, outcome
                FROM audit_logs
                WHERE outcome = %s
                ORDER BY id DESC
                LIMIT %s
                """,
                (outcome, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT id, ts::text AS ts, tenant_id, user_id, roles, question,
                       cache_hit, retrieved_chunk_ids, used_chunk_ids,
                       cache_entry_id, answer_preview, model, outcome
                FROM audit_logs
                ORDER BY id DESC
                LIMIT %s
                """,
                (limit,),
            ).fetchall()
    return [dict(r) for r in rows]


def clear_cache_entries(tenant_id: str | None = None) -> int:
    """Delete cache_entries (for a tenant, or all when tenant_id is None)."""
    if tenant_id is not None:
        with get_conn(tenant_id=tenant_id) as conn:
            cur = conn.execute("DELETE FROM cache_entries")
            return int(cur.rowcount)
    with psycopg.connect(get_database_url(), autocommit=True) as conn:
        cur = conn.execute("DELETE FROM cache_entries")
        return int(cur.rowcount)


def _percentiles(values: list[int | float]) -> dict[str, float]:
    if not values:
        return {"p50": 0.0, "p95": 0.0}
    arr = np.asarray(values, dtype=np.float64)
    return {
        "p50": round(float(np.percentile(arr, 50)), 1),
        "p95": round(float(np.percentile(arr, 95)), 1),
    }


def get_stats(
    mode: str | None = None,
    collection_id: str | None = None,
    tenant_id: str | None = None,
) -> dict[str, Any]:
    """Compute all 6 dashboard panel datasets from request_logs."""
    clauses: list[str] = []
    params: list[Any] = []
    if mode:
        clauses.append("mode = %s")
        params.append(mode)
    if collection_id:
        clauses.append("collection_id = %s")
        params.append(collection_id)

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    ctx_mgr = (
        get_conn(tenant_id=tenant_id)
        if tenant_id is not None
        else psycopg.connect(get_database_url(), row_factory=dict_row)
    )
    with ctx_mgr as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                f"""
                SELECT id, ts::text AS ts, tenant_id, user_id, question, collection_id,
                       cache_hit, similarity, route, model, input_tokens, output_tokens,
                       cost_usd, latency_ms, escalated, mode
                FROM request_logs {where} ORDER BY id ASC
                """,
                params,
            ).fetchall()
        ]
        modes = [
            r["mode"]
            for r in conn.execute(
                "SELECT DISTINCT mode FROM request_logs WHERE mode IS NOT NULL ORDER BY mode"
            ).fetchall()
        ]
        log_collections = [
            r["collection_id"]
            for r in conn.execute(
                "SELECT DISTINCT collection_id FROM request_logs WHERE collection_id IS NOT NULL ORDER BY collection_id"
            ).fetchall()
        ]

    total_requests = len(rows)
    total_cost = round(sum(float(r["cost_usd"] or 0.0) for r in rows), 8)
    avg_cost = round(total_cost / total_requests, 8) if total_requests else 0.0
    hits = [r for r in rows if bool(r["cache_hit"])]
    misses = [r for r in rows if not bool(r["cache_hit"])]
    cache_hit_rate = round((len(hits) / total_requests) * 100.0, 2) if total_requests else 0.0
    avg_latency_ms = (
        round(sum(int(r["latency_ms"] or 0) for r in rows) / total_requests, 1)
        if total_requests
        else 0.0
    )
    escalated_count = sum(1 for r in rows if bool(r["escalated"]))
    denied_count = sum(1 for r in rows if r["route"] == "none")

    cost_over_time: list[dict[str, Any]] = []
    cache_hit_rate_over_time: list[dict[str, Any]] = []
    cum_cost = 0.0
    cum_hits = 0
    for idx, r in enumerate(rows, start=1):
        c = float(r["cost_usd"] or 0.0)
        cum_cost = round(cum_cost + c, 8)
        is_hit = bool(r["cache_hit"])
        if is_hit:
            cum_hits += 1
        cost_over_time.append(
            {
                "index": idx,
                "ts": r["ts"],
                "cost_usd": c,
                "cumulative_cost_usd": cum_cost,
                "route": r["route"],
                "question": r["question"],
            }
        )
        cache_hit_rate_over_time.append(
            {
                "index": idx,
                "ts": r["ts"],
                "hit_rate_pct": round((cum_hits / idx) * 100.0, 2),
                "cache_hit": is_hit,
            }
        )

    hit_latencies = [int(r["latency_ms"] or 0) for r in hits]
    miss_latencies = [int(r["latency_ms"] or 0) for r in misses]
    all_latencies = [int(r["latency_ms"] or 0) for r in rows]

    route_split = {
        "small": sum(1 for r in rows if r["route"] == "small"),
        "large": sum(1 for r in rows if r["route"] == "large"),
        "cache": sum(1 for r in rows if r["route"] == "cache"),
    }

    slowest_requests = sorted(
        rows, key=lambda r: int(r["latency_ms"] or 0), reverse=True
    )[:10]
    most_expensive_requests = sorted(
        rows, key=lambda r: float(r["cost_usd"] or 0.0), reverse=True
    )[:10]

    return {
        "summary": {
            "total_requests": total_requests,
            "total_cost_usd": total_cost,
            "avg_cost_usd": avg_cost,
            "cache_hit_rate": cache_hit_rate,
            "avg_latency_ms": avg_latency_ms,
            "escalated_count": escalated_count,
            "denied_count": denied_count,
        },
        "cost_over_time": cost_over_time,
        "latency_percentiles": {
            "overall": {**_percentiles(all_latencies), "count": total_requests},
            "cache_hit": {**_percentiles(hit_latencies), "count": len(hits)},
            "cache_miss": {**_percentiles(miss_latencies), "count": len(misses)},
        },
        "cache_hit_rate_over_time": cache_hit_rate_over_time,
        "route_split": route_split,
        "slowest_requests": slowest_requests,
        "most_expensive_requests": most_expensive_requests,
        "filters": {
            "modes": modes,
            "collections": log_collections,
        },
    }
