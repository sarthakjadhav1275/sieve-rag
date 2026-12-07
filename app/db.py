import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from app.config import BASE_DIR

DATA_DIR = BASE_DIR / "data"
DEFAULT_DB_PATH = DATA_DIR / "smartrag.db"


def get_db_path() -> Path:
    """Return the configured SQLite database path."""
    return DEFAULT_DB_PATH


@contextmanager
def get_conn(db_path: Path | None = None) -> Iterator[sqlite3.Connection]:
    """Yield a SQLite connection with row_factory set to sqlite3.Row."""
    path = db_path or get_db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db(db_path: Path | None = None) -> None:
    """Create all SmartRAG tables if they do not exist."""
    with get_conn(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS collections (
                id TEXT PRIMARY KEY,
                doc_version INTEGER DEFAULT 1,
                created_at TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS documents (
                id TEXT PRIMARY KEY,
                collection_id TEXT,
                filename TEXT,
                created_at TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS chunks (
                id INTEGER PRIMARY KEY,
                document_id TEXT,
                text TEXT,
                page INTEGER
            );

            CREATE TABLE IF NOT EXISTS cache_entries (
                id INTEGER PRIMARY KEY,
                question TEXT,
                answer TEXT,
                sources TEXT,
                collection_id TEXT,
                doc_version INTEGER,
                model TEXT,
                created_at TIMESTAMP,
                expires_at TIMESTAMP,
                hit_count INTEGER DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS request_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TIMESTAMP,
                question TEXT,
                collection_id TEXT,
                cache_hit INTEGER,
                similarity REAL,
                route TEXT,
                model TEXT,
                input_tokens INTEGER,
                output_tokens INTEGER,
                cost_usd REAL,
                latency_ms INTEGER,
                escalated INTEGER DEFAULT 0,
                mode TEXT
            );
            """
        )


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def create_collection(
    collection_id: str | None = None, db_path: Path | None = None
) -> dict[str, Any]:
    """Create a new document collection and return its record."""
    cid = collection_id or uuid.uuid4().hex[:8]
    now = _now_iso()
    with get_conn(db_path) as conn:
        conn.execute(
            "INSERT INTO collections (id, doc_version, created_at) VALUES (?, ?, ?)",
            (cid, 1, now),
        )
    return {"id": cid, "doc_version": 1, "created_at": now}


def get_collection(
    collection_id: str, db_path: Path | None = None
) -> dict[str, Any] | None:
    """Fetch a collection by ID, or None if not found."""
    with get_conn(db_path) as conn:
        row = conn.execute(
            "SELECT id, doc_version, created_at FROM collections WHERE id = ?",
            (collection_id,),
        ).fetchone()
    return dict(row) if row else None


def bump_doc_version(collection_id: str, db_path: Path | None = None) -> int:
    """Increment and return a collection's doc_version."""
    with get_conn(db_path) as conn:
        conn.execute(
            "UPDATE collections SET doc_version = doc_version + 1 WHERE id = ?",
            (collection_id,),
        )
        row = conn.execute(
            "SELECT doc_version FROM collections WHERE id = ?",
            (collection_id,),
        ).fetchone()
    if row is None:
        raise ValueError(f"Collection not found: {collection_id}")
    return int(row["doc_version"])


def insert_document(
    doc_id: str,
    collection_id: str,
    filename: str,
    db_path: Path | None = None,
) -> None:
    """Insert a document metadata row."""
    with get_conn(db_path) as conn:
        conn.execute(
            "INSERT INTO documents (id, collection_id, filename, created_at) VALUES (?, ?, ?, ?)",
            (doc_id, collection_id, filename, _now_iso()),
        )


def insert_chunks(
    document_id: str,
    chunks: list[tuple[str, int]],
    db_path: Path | None = None,
) -> list[int]:
    """Insert chunk rows and return their assigned integer IDs."""
    ids: list[int] = []
    with get_conn(db_path) as conn:
        for text, page in chunks:
            cur = conn.execute(
                "INSERT INTO chunks (document_id, text, page) VALUES (?, ?, ?)",
                (document_id, text, page),
            )
            ids.append(int(cur.lastrowid))
    return ids


def get_chunks_by_ids(
    chunk_ids: list[int], db_path: Path | None = None
) -> dict[int, dict[str, Any]]:
    """Fetch chunk records with their document filename, keyed by chunk ID."""
    if not chunk_ids:
        return {}
    placeholders = ",".join("?" for _ in chunk_ids)
    query = f"""
        SELECT c.id, c.document_id, c.text, c.page, d.filename, d.collection_id
        FROM chunks c
        JOIN documents d ON c.document_id = d.id
        WHERE c.id IN ({placeholders})
    """
    with get_conn(db_path) as conn:
        rows = conn.execute(query, chunk_ids).fetchall()
    return {int(row["id"]): dict(row) for row in rows}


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
    db_path: Path | None = None,
) -> int:
    """Insert a request log row and return its ID."""
    with get_conn(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO request_logs (
                ts, question, collection_id, cache_hit, similarity,
                route, model, input_tokens, output_tokens, cost_usd,
                latency_ms, escalated, mode
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                _now_iso(),
                question,
                collection_id,
                int(cache_hit),
                similarity,
                route,
                model,
                input_tokens,
                output_tokens,
                cost_usd,
                latency_ms,
                int(escalated),
                mode,
            ),
        )
        return int(cur.lastrowid)


def insert_cache_entry(
    question: str,
    answer: str,
    sources_json: str,
    collection_id: str,
    doc_version: int,
    model: str,
    expires_at: str,
    db_path: Path | None = None,
) -> int:
    """Insert a semantic cache entry and return its integer ID."""
    with get_conn(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO cache_entries (
                question, answer, sources, collection_id, doc_version,
                model, created_at, expires_at, hit_count
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0)
            """,
            (
                question,
                answer,
                sources_json,
                collection_id,
                doc_version,
                model,
                _now_iso(),
                expires_at,
            ),
        )
        return int(cur.lastrowid)


def get_cache_entry(
    entry_id: int, db_path: Path | None = None
) -> dict[str, Any] | None:
    """Fetch a single cache entry by ID."""
    with get_conn(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM cache_entries WHERE id = ?",
            (entry_id,),
        ).fetchone()
    return dict(row) if row else None


def increment_cache_hit(entry_id: int, db_path: Path | None = None) -> None:
    """Increment hit_count for a cache entry."""
    with get_conn(db_path) as conn:
        conn.execute(
            "UPDATE cache_entries SET hit_count = hit_count + 1 WHERE id = ?",
            (entry_id,),
        )


def clear_cache_entries(db_path: Path | None = None) -> int:
    """Delete all rows from cache_entries and return the count deleted."""
    with get_conn(db_path) as conn:
        cur = conn.execute("DELETE FROM cache_entries")
        return int(cur.rowcount)


def list_collections(db_path: Path | None = None) -> list[dict[str, Any]]:
    """Return all document collections ordered by creation time."""
    with get_conn(db_path) as conn:
        rows = conn.execute(
            "SELECT id, doc_version, created_at FROM collections ORDER BY created_at DESC"
        ).fetchall()
    return [dict(r) for r in rows]


def _percentiles(values: list[int | float]) -> dict[str, float]:
    if not values:
        return {"p50": 0.0, "p95": 0.0}
    import numpy as np

    arr = np.asarray(values, dtype=np.float64)
    return {
        "p50": round(float(np.percentile(arr, 50)), 1),
        "p95": round(float(np.percentile(arr, 95)), 1),
    }


def get_stats(
    mode: str | None = None,
    collection_id: str | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Compute all 6 dashboard panel datasets from request_logs."""
    clauses: list[str] = []
    params: list[Any] = []
    if mode:
        clauses.append("mode = ?")
        params.append(mode)
    if collection_id:
        clauses.append("collection_id = ?")
        params.append(collection_id)

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with get_conn(db_path) as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                f"SELECT * FROM request_logs {where} ORDER BY id ASC",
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
    hits = [r for r in rows if int(r["cache_hit"] or 0) == 1]
    misses = [r for r in rows if int(r["cache_hit"] or 0) == 0]
    cache_hit_rate = round((len(hits) / total_requests) * 100.0, 2) if total_requests else 0.0
    avg_latency_ms = (
        round(sum(int(r["latency_ms"] or 0) for r in rows) / total_requests, 1)
        if total_requests
        else 0.0
    )
    escalated_count = sum(1 for r in rows if int(r["escalated"] or 0) == 1)

    cost_over_time: list[dict[str, Any]] = []
    cache_hit_rate_over_time: list[dict[str, Any]] = []
    cum_cost = 0.0
    cum_hits = 0
    for idx, r in enumerate(rows, start=1):
        c = float(r["cost_usd"] or 0.0)
        cum_cost = round(cum_cost + c, 8)
        is_hit = int(r["cache_hit"] or 0) == 1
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
