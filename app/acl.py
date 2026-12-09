from typing import Any, Iterable

from fastapi import HTTPException, status

from app.auth import UserContext

VALID_CLASSIFICATIONS = {"public", "internal", "confidential"}


def acl_for_answer(chunks: list[dict[str, Any]]) -> list[str]:
    """Return sorted intersection of allowed_roles across all chunks used."""
    if not chunks:
        return []
    roles = set(chunks[0].get("allowed_roles") or [])
    for chunk in chunks[1:]:
        roles &= set(chunk.get("allowed_roles") or [])
    return sorted(roles)


def normalize_roles(raw_roles: Iterable[str] | str | None) -> list[str]:
    """Normalize a list or comma-separated string of roles."""
    if raw_roles is None:
        return ["employee", "hr", "admin"]
    if isinstance(raw_roles, str):
        parts = [p.strip().lower() for p in raw_roles.split(",") if p.strip()]
    else:
        parts = [str(p).strip().lower() for p in raw_roles if str(p).strip()]
    deduped = list(dict.fromkeys(parts))
    return deduped or ["admin"]


def can_access(user_roles: Iterable[str], allowed_roles: Iterable[str]) -> bool:
    """Return True if user_roles and allowed_roles overlap."""
    return bool(set(user_roles) & set(allowed_roles))


def require_admin(ctx: UserContext) -> None:
    """Raise 403 Forbidden unless ctx has the 'admin' role."""
    if "admin" not in ctx.roles:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Tenant admin role required",
        )
