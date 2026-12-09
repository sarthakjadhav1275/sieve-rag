import psycopg
import pytest

from app.auth import create_token
from app.db import get_database_url, init_db


@pytest.fixture(autouse=True)
def clean_postgres_tables():
    """Ensure schema exists and tables are clean for each test."""
    init_db()
    with psycopg.connect(get_database_url(), autocommit=True) as conn:
        conn.execute(
            """
            TRUNCATE TABLE
                audit_logs,
                request_logs,
                cache_entries,
                chunks,
                documents,
                collections,
                users,
                tenants
            RESTART IDENTITY CASCADE
            """
        )
    yield


@pytest.fixture
def auth_headers() -> dict[str, str]:
    """Return Bearer JWT headers for a default test user."""
    token = create_token(
        user_id="test_user",
        tenant_id="default",
        roles=["employee", "hr", "admin"],
    )
    return {"Authorization": f"Bearer {token}"}
