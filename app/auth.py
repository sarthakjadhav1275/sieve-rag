from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import os
from typing import Sequence

import bcrypt
import jwt

JWT_ALGORITHM = "HS256"
DEFAULT_TOKEN_EXPIRE_MINUTES = 30


@dataclass(frozen=True)
class UserContext:
    """Verified identity extracted exclusively from a signed JWT."""

    user_id: str
    tenant_id: str
    roles: frozenset[str]


def _get_jwt_secret() -> str:
    secret = os.getenv("JWT_SECRET", "")
    if not secret:
        raise RuntimeError("Missing JWT_SECRET environment variable")
    return secret


def hash_password(password: str) -> str:
    """Hash a plaintext password using bcrypt."""
    hashed = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt())
    return hashed.decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    """Verify a plaintext password against a stored bcrypt hash."""
    return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))


def create_token(
    user_id: str,
    tenant_id: str,
    roles: Sequence[str],
    expires_minutes: int = DEFAULT_TOKEN_EXPIRE_MINUTES,
) -> str:
    """Create a signed HS256 JWT containing sub, tenant_id, roles, and exp."""
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user_id,
        "tenant_id": tenant_id,
        "roles": list(roles),
        "iat": now,
        "exp": now + timedelta(minutes=expires_minutes),
    }
    return jwt.encode(payload, _get_jwt_secret(), algorithm=JWT_ALGORITHM)


def verify_token(token: str) -> UserContext:
    """Decode and validate a JWT, returning a frozen UserContext."""
    payload = jwt.decode(
        token,
        _get_jwt_secret(),
        algorithms=[JWT_ALGORITHM],
        options={"require": ["sub", "tenant_id", "roles", "exp"]},
    )
    user_id = str(payload["sub"]).strip()
    tenant_id = str(payload["tenant_id"]).strip()
    roles = payload["roles"]
    if not user_id or not tenant_id or not isinstance(roles, list):
        raise jwt.InvalidTokenError("Malformed JWT claims")
    return UserContext(
        user_id=user_id,
        tenant_id=tenant_id,
        roles=frozenset(str(r) for r in roles),
    )
