from fastapi.testclient import TestClient
import psycopg
import pytest

from app.config import config
from app.db import get_conn
from app.main import app
from app.pipeline import NO_ACCESS_ANSWER
from scripts.seed_users import DEFAULT_PASSWORD, seed_all
from tests.test_phase1 import _FakeAnthropicClient, _make_pdf_bytes


def _login(client: TestClient, email: str) -> dict[str, str]:
    res = client.post("/login", json={"email": email, "password": DEFAULT_PASSWORD})
    assert res.status_code == 200
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def test_audit_log_is_append_only_for_app_user():
    seed_all()
    with get_conn(tenant_id="acme") as conn:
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
                "acme",
                "acme_emp",
                ["employee"],
                "test q",
                False,
                [],
                [],
                None,
                "preview",
                "none",
                "no_access_results",
            ),
        ).fetchone()
        audit_id = row["id"]

    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with get_conn(tenant_id="acme") as conn:
            conn.execute(
                "UPDATE audit_logs SET outcome = 'tampered' WHERE id = %s", (audit_id,)
            )

    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with get_conn(tenant_id="acme") as conn:
            conn.execute("DELETE FROM audit_logs WHERE id = %s", (audit_id,))


def test_20_requests_produce_20_audit_rows_and_tenant_isolation(tmp_path, monkeypatch):
    monkeypatch.setattr("app.ingest.DATA_DIR", tmp_path)
    monkeypatch.setitem(config["cache"], "enabled", True)
    monkeypatch.setitem(config["cache"], "permission_aware", True)
    monkeypatch.setitem(config["llm"], "provider", "anthropic")
    monkeypatch.setattr("app.llm._client", _FakeAnthropicClient("Audit test answer."))

    seed_all()

    with TestClient(app) as client:
        acme_admin = _login(client, "admin@acme.com")
        acme_emp = _login(client, "employee@acme.com")
        globex_admin = _login(client, "admin@globex.com")

        # Upload 1 HR-only doc to acme and 1 public doc to globex
        client.post(
            "/docs",
            data={
                "collection_id": "acme_c",
                "allowed_roles": "hr,admin",
                "classification": "confidential",
            },
            files={"file": ("hr.pdf", _make_pdf_bytes("Acme HR secret."), "application/pdf")},
            headers=acme_admin,
        )
        client.post(
            "/docs",
            data={
                "collection_id": "globex_c",
                "allowed_roles": "employee,hr,admin",
                "classification": "public",
            },
            files={"file": ("pub.pdf", _make_pdf_bytes("Globex public doc."), "application/pdf")},
            headers=globex_admin,
        )

        # 15 requests in acme (10 allowed admin, 5 denied employee) + 5 in globex = 20
        for i in range(10):
            r = client.post(
                "/ask",
                json={"collection_id": "acme_c", "question": f"Acme question {i % 3}?"},
                headers=acme_admin,
            )
            assert r.status_code == 200
        for i in range(5):
            r = client.post(
                "/ask",
                json={"collection_id": "acme_c", "question": f"Acme denied {i}?"},
                headers=acme_emp,
            )
            assert r.json()["answer"] == NO_ACCESS_ANSWER
        for i in range(5):
            r = client.post(
                "/ask",
                json={"collection_id": "globex_c", "question": f"Globex question {i}?"},
                headers=globex_admin,
            )
            assert r.status_code == 200

        # Non-admin cannot view /audit
        assert client.get("/audit", headers=acme_emp).status_code == 403

        # Acme admin sees ONLY 15 acme audit rows
        acme_audit = client.get("/audit", headers=acme_admin)
        assert acme_audit.status_code == 200
        acme_rows = acme_audit.json()
        assert len(acme_rows) == 15
        assert all(r["tenant_id"] == "acme" for r in acme_rows)

        # Globex admin sees ONLY 5 globex audit rows
        globex_audit = client.get("/audit", headers=globex_admin)
        assert globex_audit.status_code == 200
        globex_rows = globex_audit.json()
        assert len(globex_rows) == 5
        assert all(r["tenant_id"] == "globex" for r in globex_rows)

        # Stats includes denied_count
        stats = client.get("/stats?tenant_id=acme").json()
        assert stats["summary"]["denied_count"] == 5


def test_admin_patch_acl_and_delete_doc_routes(tmp_path, monkeypatch):
    monkeypatch.setattr("app.ingest.DATA_DIR", tmp_path)
    monkeypatch.setitem(config["cache"], "enabled", True)
    monkeypatch.setitem(config["cache"], "permission_aware", True)
    monkeypatch.setitem(config["llm"], "provider", "anthropic")
    monkeypatch.setattr("app.llm._client", _FakeAnthropicClient("Policy answer."))

    seed_all()

    with TestClient(app) as client:
        acme_admin = _login(client, "admin@acme.com")
        acme_emp = _login(client, "employee@acme.com")
        globex_admin = _login(client, "admin@globex.com")

        up = client.post(
            "/docs",
            data={
                "collection_id": "c_adm",
                "allowed_roles": "employee,hr,admin",
                "classification": "internal",
            },
            files={"file": ("pol.pdf", _make_pdf_bytes("Policy details."), "application/pdf")},
            headers=acme_admin,
        )
        doc_id = up.json()["document_id"]

        # Non-admin blocked
        assert (
            client.patch(
                f"/docs/{doc_id}/acl",
                json={"allowed_roles": ["hr"]},
                headers=acme_emp,
            ).status_code
            == 403
        )
        assert client.delete(f"/docs/{doc_id}", headers=acme_emp).status_code == 403

        # Cross-tenant admin cannot modify acme doc (RLS -> 404)
        assert (
            client.patch(
                f"/docs/{doc_id}/acl",
                json={"allowed_roles": ["hr"]},
                headers=globex_admin,
            ).status_code
            == 404
        )

        # Acme admin restricts doc to hr,admin
        patch_res = client.patch(
            f"/docs/{doc_id}/acl",
            json={"allowed_roles": ["hr", "admin"]},
            headers=acme_admin,
        )
        assert patch_res.status_code == 200
        assert patch_res.json()["cache_invalidated"] is True

        # Employee now denied
        r_emp = client.post(
            "/ask",
            json={"collection_id": "c_adm", "question": "What is the policy?"},
            headers=acme_emp,
        )
        assert r_emp.json()["answer"] == NO_ACCESS_ANSWER

        # Acme admin deletes doc
        del_res = client.delete(f"/docs/{doc_id}", headers=acme_admin)
        assert del_res.status_code == 200
        assert del_res.json()["deleted"] is True
