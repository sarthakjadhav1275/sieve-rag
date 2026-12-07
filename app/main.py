from contextlib import asynccontextmanager
import sqlite3
from typing import Any

from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel, Field

from app.cache import clear_cache
from app.config import BASE_DIR, config
from app.db import (
    create_collection,
    get_collection,
    get_stats,
    init_db,
    list_collections,
)
from app.ingest import ingest_pdf
from app.pipeline import ask_question


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize SQLite tables on startup."""
    init_db()
    yield


app = FastAPI(title="Sieve", version="0.1.0", lifespan=lifespan)


class CreateCollectionRequest(BaseModel):
    id: str | None = Field(default=None, min_length=1)


class AskRequest(BaseModel):
    collection_id: str = Field(..., min_length=1)
    question: str = Field(..., min_length=1)


@app.get("/", include_in_schema=False)
def root_redirect() -> RedirectResponse:
    """Redirect root to the observability dashboard."""
    return RedirectResponse(url="/dashboard")


@app.get("/dashboard", include_in_schema=False)
def dashboard_page() -> FileResponse:
    """Serve the SmartRAG observability dashboard."""
    dashboard_file = BASE_DIR / "dashboard" / "index.html"
    if not dashboard_file.exists():
        raise HTTPException(status_code=404, detail="Dashboard not found")
    return FileResponse(dashboard_file)


@app.get("/health")
def health() -> dict[str, str]:
    """Health check endpoint."""
    return {"status": "ok", "embedding_model": config["embedding_model"]}


@app.get("/collections")
def list_collections_route() -> list[dict[str, Any]]:
    """List all document collections."""
    return list_collections()


@app.post("/collections", status_code=201)
def create_collection_route(
    body: CreateCollectionRequest | None = None,
) -> dict[str, Any]:
    """Create a new document collection."""
    cid = body.id if body else None
    try:
        return create_collection(cid)
    except sqlite3.IntegrityError as exc:
        raise HTTPException(
            status_code=409, detail=f"Collection '{cid}' already exists"
        ) from exc


@app.post("/collections/{collection_id}/documents")
async def upload_document_route(
    collection_id: str,
    file: UploadFile = File(...),
) -> dict[str, Any]:
    """Upload and index a PDF into a collection."""
    if get_collection(collection_id) is None:
        raise HTTPException(
            status_code=404, detail=f"Collection '{collection_id}' not found"
        )
    filename = file.filename or "document.pdf"
    if not filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are supported")
    file_bytes = await file.read()
    return ingest_pdf(
        collection_id=collection_id, filename=filename, file_bytes=file_bytes
    )


@app.post("/ask")
def ask_route(body: AskRequest) -> dict[str, Any]:
    """Answer a question using the RAG pipeline."""
    if get_collection(body.collection_id) is None:
        raise HTTPException(
            status_code=404, detail=f"Collection '{body.collection_id}' not found"
        )
    return ask_question(question=body.question, collection_id=body.collection_id)


@app.get("/stats")
def stats_route(
    mode: str | None = Query(default=None),
    collection_id: str | None = Query(default=None),
) -> dict[str, Any]:
    """Return aggregated cost, latency, cache, and routing metrics."""
    return get_stats(mode=mode, collection_id=collection_id)


@app.post("/cache/clear")
def clear_cache_route() -> dict[str, int]:
    """Clear all semantic cache entries."""
    cleared = clear_cache()
    return {"cleared": cleared}
