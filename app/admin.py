from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.acl import normalize_roles, require_admin
from app.auth import UserContext
from app.db import (
    create_tenant,
    delete_document,
    get_audit_logs,
    update_doc_acl,
)
from app.deps import get_user_context

router = APIRouter(tags=["admin"])


class UpdateAclRequest(BaseModel):
    allowed_roles: list[str] = Field(..., min_length=1)


class CreateTenantRequest(BaseModel):
    id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)


@router.patch("/docs/{doc_id}/acl")
def patch_doc_acl_route(
    doc_id: str,
    body: UpdateAclRequest,
    ctx: UserContext = Depends(get_user_context),
) -> dict[str, Any]:
    """Update allowed_roles for a document and invalidate related cache entries."""
    require_admin(ctx)
    roles = normalize_roles(body.allowed_roles)
    updated = update_doc_acl(doc_id=doc_id, allowed_roles=roles, tenant_id=ctx.tenant_id)
    if not updated:
        raise HTTPException(status_code=404, detail=f"Document '{doc_id}' not found")
    return {"document_id": doc_id, "allowed_roles": roles, "cache_invalidated": True}


@router.delete("/docs/{doc_id}")
def delete_doc_route(
    doc_id: str,
    ctx: UserContext = Depends(get_user_context),
) -> dict[str, Any]:
    """Delete a document, its chunks, and related cache entries."""
    require_admin(ctx)
    deleted = delete_document(doc_id=doc_id, tenant_id=ctx.tenant_id)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"Document '{doc_id}' not found")
    return {"document_id": doc_id, "deleted": True}


@router.get("/audit")
def list_audit_route(
    outcome: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=500),
    ctx: UserContext = Depends(get_user_context),
) -> list[dict[str, Any]]:
    """Return append-only audit logs for the authenticated tenant (admin only)."""
    require_admin(ctx)
    return get_audit_logs(tenant_id=ctx.tenant_id, limit=limit, outcome=outcome)


@router.post("/admin/tenants", status_code=201)
def create_tenant_route(
    body: CreateTenantRequest,
    ctx: UserContext = Depends(get_user_context),
) -> dict[str, Any]:
    """Create a new tenant (admin only)."""
    require_admin(ctx)
    return create_tenant(tenant_id=body.id, name=body.name)
