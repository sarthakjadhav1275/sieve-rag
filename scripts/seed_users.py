from app.auth import hash_password
from app.db import create_tenant, create_user, init_db

DEFAULT_PASSWORD = "password123"

SEED_TENANTS = [
    ("acme", "Acme Corp"),
    ("globex", "Globex Inc"),
]

SEED_USERS = [
    ("acme_emp", "acme", "employee@acme.com", ["employee"]),
    ("acme_hr", "acme", "hr@acme.com", ["employee", "hr"]),
    ("acme_admin", "acme", "admin@acme.com", ["employee", "hr", "admin"]),
    ("globex_emp", "globex", "employee@globex.com", ["employee"]),
    ("globex_hr", "globex", "hr@globex.com", ["employee", "hr"]),
    ("globex_admin", "globex", "admin@globex.com", ["employee", "hr", "admin"]),
]


def seed_all(password: str = DEFAULT_PASSWORD) -> list[dict]:
    """Seed Acme and Globex tenants with employee, hr, and admin users."""
    init_db()
    for tid, name in SEED_TENANTS:
        create_tenant(tid, name)

    pw_hash = hash_password(password)
    users = []
    for uid, tid, email, roles in SEED_USERS:
        users.append(create_user(uid, tid, email, pw_hash, roles, active=True))
    return users


if __name__ == "__main__":
    created = seed_all()
    print(f"Seeded {len(SEED_TENANTS)} tenants and {len(created)} users.")
