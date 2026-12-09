from contextlib import asynccontextmanager
from typing import Any

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse, RedirectResponse
import psycopg
from pydantic import BaseModel, Field

from app.acl import VALID_CLASSIFICATIONS, normalize_roles, require_admin
from app.admin import router as admin_router
from app.auth import UserContext, create_token, verify_password
from app.cache import clear_cache
from app.config import BASE_DIR, config
from app.db import (
    create_collection,
    get_collection,
    get_stats,
    get_user_by_email,
    init_db,
    list_collections,
)
from app.deps import get_user_context
from app.ingest import ingest_pdf
from app.pipeline import ask_question


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize Postgres schema on startup."""
    init_db()
    yield


app = FastAPI(title="Sieve", version="0.2.0", lifespan=lifespan)
app.include_router(admin_router)


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=3)
    password: str = Field(..., min_length=1)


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
    """Serve the Sieve observability dashboard."""
    dashboard_file = BASE_DIR / "dashboard" / "index.html"
    if not dashboard_file.exists():
        raise HTTPException(status_code=404, detail="Dashboard not found")
    return FileResponse(dashboard_file)


@app.get("/health")
def health() -> dict[str, str]:
    """Health check endpoint."""
    return {"status": "ok", "embedding_model": config["embedding_model"]}


@app.post("/login")
def login_route(body: LoginRequest) -> dict[str, Any]:
    """Authenticate email/password and issue a signed JWT."""
    user = get_user_by_email(body.email)
    if (
        user is None
        or not user["active"]
        or not verify_password(body.password, user["password_hash"])
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )
    token = create_token(
        user_id=user["id"],
        tenant_id=user["tenant_id"],
        roles=user["roles"],
    )
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "id": user["id"],
            "tenant_id": user["tenant_id"],
            "email": user["email"],
            "roles": user["roles"],
        },
    }


@app.get("/collections")
def list_collections_route() -> list[dict[str, Any]]:
    """List all document collections."""
    return list_collections()


@app.post("/collections", status_code=201)
def create_collection_route(
    body: CreateCollectionRequest | None = None,
    ctx: UserContext = Depends(get_user_context),
) -> dict[str, Any]:
    """Create a new document collection owned by the authenticated tenant."""
    cid = body.id if body else None
    try:
        return create_collection(cid, tenant_id=ctx.tenant_id)
    except psycopg.errors.UniqueViolation as exc:
        raise HTTPException(
            status_code=409, detail=f"Collection '{cid}' already exists"
        ) from exc


@app.post("/collections/{collection_id}/documents")
async def upload_document_route(
    collection_id: str,
    file: UploadFile = File(...),
    allowed_roles: str = Form(default="employee,hr,admin"),
    classification: str = Form(default="internal"),
    ctx: UserContext = Depends(get_user_context),
) -> dict[str, Any]:
    """Upload and index a PDF into a collection with document ACLs (admin only)."""
    require_admin(ctx)
    if classification not in VALID_CLASSIFICATIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid classification. Must be one of {sorted(VALID_CLASSIFICATIONS)}",
        )
    if get_collection(collection_id) is None:
        raise HTTPException(
            status_code=404, detail=f"Collection '{collection_id}' not found"
        )
    filename = file.filename or "document.pdf"
    if not filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are supported")
    file_bytes = await file.read()
    return ingest_pdf(
        collection_id=collection_id,
        filename=filename,
        file_bytes=file_bytes,
        tenant_id=ctx.tenant_id,
        classification=classification,
        allowed_roles=normalize_roles(allowed_roles),
    )


@app.post("/docs")
async def upload_doc_v2_route(
    file: UploadFile = File(...),
    collection_id: str = Form(default="default"),
    allowed_roles: str = Form(default="employee,hr,admin"),
    classification: str = Form(default="internal"),
    ctx: UserContext = Depends(get_user_context),
) -> dict[str, Any]:
    """v2 admin upload endpoint with allowed_roles and classification."""
    require_admin(ctx)
    if classification not in VALID_CLASSIFICATIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid classification. Must be one of {sorted(VALID_CLASSIFICATIONS)}",
        )
    if get_collection(collection_id) is None:
        create_collection(collection_id, tenant_id=ctx.tenant_id)
    filename = file.filename or "document.pdf"
    if not filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are supported")
    file_bytes = await file.read()
    return ingest_pdf(
        collection_id=collection_id,
        filename=filename,
        file_bytes=file_bytes,
        tenant_id=ctx.tenant_id,
        classification=classification,
        allowed_roles=normalize_roles(allowed_roles),
    )


@app.post("/ask")
def ask_route(
    body: AskRequest,
    ctx: UserContext = Depends(get_user_context),
) -> dict[str, Any]:
    """Answer a question using the RAG pipeline."""
    if get_collection(body.collection_id) is None:
        raise HTTPException(
            status_code=404, detail=f"Collection '{body.collection_id}' not found"
        )
    return ask_question(
        question=body.question,
        collection_id=body.collection_id,
        ctx=ctx,
    )


@app.get("/stats")
def stats_route(
    mode: str | None = Query(default=None),
    collection_id: str | None = Query(default=None),
    tenant_id: str | None = Query(default=None),
) -> dict[str, Any]:
    """Return aggregated cost, latency, cache, and routing metrics."""
    return get_stats(mode=mode, collection_id=collection_id, tenant_id=tenant_id)


@app.post("/cache/clear")
def clear_cache_route() -> dict[str, int]:
    """Clear all semantic cache entries."""
    cleared = clear_cache()
    return {"cleared": cleared}
