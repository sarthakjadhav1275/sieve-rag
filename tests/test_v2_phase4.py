from fastapi.testclient import TestClient

from app.acl import acl_for_answer
from app.config import config
from app.db import delete_document, update_doc_acl
from app.main import app
from app.pipeline import NO_ACCESS_ANSWER
from scripts.seed_users import DEFAULT_PASSWORD, seed_all
from tests.test_phase1 import _FakeAnthropicClient, _make_pdf_bytes


def _login(client: TestClient, email: str) -> dict[str, str]:
    res = client.post("/login", json={"email": email, "password": DEFAULT_PASSWORD})
    assert res.status_code == 200
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def test_acl_for_answer_intersection():
    chunks = [
        {"allowed_roles": ["employee", "hr", "admin"]},
        {"allowed_roles": ["hr", "admin"]},
    ]
    assert acl_for_answer(chunks) == ["admin", "hr"]


def test_permission_aware_cache_isolation_and_sharing(tmp_path, monkeypatch):
    monkeypatch.setattr("app.ingest.DATA_DIR", tmp_path)
    monkeypatch.setitem(config["cache"], "enabled", True)
    monkeypatch.setitem(config["cache"], "permission_aware", True)
    monkeypatch.setitem(config["llm"], "provider", "anthropic")
    fake_client = _FakeAnthropicClient("Secret HR salary band is $150k.")
    monkeypatch.setattr("app.llm._client", fake_client)

    seed_all()

    with TestClient(app) as client:
        acme_admin = _login(client, "admin@acme.com")
        acme_hr = _login(client, "hr@acme.com")
        acme_emp = _login(client, "employee@acme.com")
        globex_hr = _login(client, "hr@globex.com")

        # 1. HR-only doc
        hr_pdf = _make_pdf_bytes("Executive salary band is SECRET-SALARY-150K.")
        up_hr = client.post(
            "/docs",
            data={
                "collection_id": "hr_col",
                "allowed_roles": "hr,admin",
                "classification": "confidential",
            },
            files={"file": ("salaries.pdf", hr_pdf, "application/pdf")},
            headers=acme_admin,
        )
        assert up_hr.status_code == 200

        # HR asks first -> miss, stores cache with acl_roles=['admin', 'hr']
        r_hr = client.post(
            "/ask",
            json={"collection_id": "hr_col", "question": "What is the HR salary band?"},
            headers=acme_hr,
        )
        assert r_hr.status_code == 200
        assert r_hr.json()["meta"]["cache_hit"] is False
        assert "Secret HR salary band" in r_hr.json()["answer"]

        # Employee asks same/reworded question -> MUST NOT hit HR cache
        r_emp = client.post(
            "/ask",
            json={"collection_id": "hr_col", "question": "What is the HR salary band?"},
            headers=acme_emp,
        )
        assert r_emp.status_code == 200
        assert r_emp.json()["meta"]["cache_hit"] is False
        assert r_emp.json()["answer"] == NO_ACCESS_ANSWER

        # Globex HR asks same question -> MUST miss (different tenant)
        r_globex = client.post(
            "/ask",
            json={"collection_id": "hr_col", "question": "What is the HR salary band?"},
            headers=globex_hr,
        )
        assert r_globex.status_code == 200
        assert r_globex.json()["meta"]["cache_hit"] is False
        assert r_globex.json()["answer"] == NO_ACCESS_ANSWER

        # 2. Public doc: employee asks, then HR asks -> HR SHOULD hit cache
        pub_pdf = _make_pdf_bytes("Office hours are 9am to 5pm.")
        up_pub = client.post(
            "/docs",
            data={
                "collection_id": "pub_col",
                "allowed_roles": "employee,hr,admin",
                "classification": "public",
            },
            files={"file": ("handbook.pdf", pub_pdf, "application/pdf")},
            headers=acme_admin,
        )
        assert up_pub.status_code == 200
        pub_doc_id = up_pub.json()["document_id"]

        r_pub_emp = client.post(
            "/ask",
            json={"collection_id": "pub_col", "question": "What are the office hours?"},
            headers=acme_emp,
        )
        assert r_pub_emp.json()["meta"]["cache_hit"] is False

        r_pub_hr = client.post(
            "/ask",
            json={"collection_id": "pub_col", "question": "What are the office hours?"},
            headers=acme_hr,
        )
        assert r_pub_hr.json()["meta"]["cache_hit"] is True
        assert r_pub_hr.json()["meta"]["cost_usd"] == 0.0

        # 3. After doc delete, same question MUST miss and return no-access refusal
        assert delete_document(pub_doc_id, tenant_id="acme") is True
        r_after_del = client.post(
            "/ask",
            json={"collection_id": "pub_col", "question": "What are the office hours?"},
            headers=acme_hr,
        )
        assert r_after_del.json()["meta"]["cache_hit"] is False
        assert r_after_del.json()["answer"] == NO_ACCESS_ANSWER


def test_acl_change_invalidates_cache_and_naive_cache_leaks(tmp_path, monkeypatch):
    monkeypatch.setattr("app.ingest.DATA_DIR", tmp_path)
    monkeypatch.setitem(config["cache"], "enabled", True)
    monkeypatch.setitem(config["cache"], "permission_aware", True)
    monkeypatch.setitem(config["llm"], "provider", "anthropic")
    monkeypatch.setattr("app.llm._client", _FakeAnthropicClient("SECRET-ACME-HR-42"))

    seed_all()

    with TestClient(app) as client:
        acme_admin = _login(client, "admin@acme.com")
        acme_hr = _login(client, "hr@acme.com")
        acme_emp = _login(client, "employee@acme.com")

        up = client.post(
            "/docs",
            data={
                "collection_id": "c_acl",
                "allowed_roles": "employee,hr,admin",
                "classification": "internal",
            },
            files={"file": ("doc.pdf", _make_pdf_bytes("SECRET-ACME-HR-42"), "application/pdf")},
            headers=acme_admin,
        )
        doc_id = up.json()["document_id"]

        # Employee caches answer while allowed
        r1 = client.post(
            "/ask",
            json={"collection_id": "c_acl", "question": "What is the code?"},
            headers=acme_emp,
        )
        assert r1.json()["answer"] == "SECRET-ACME-HR-42"

        # Restrict doc to HR only -> invalidates cache
        assert update_doc_acl(doc_id, ["hr", "admin"], tenant_id="acme") is True

        # Employee must now miss and be refused
        r2 = client.post(
            "/ask",
            json={"collection_id": "c_acl", "question": "What is the code?"},
            headers=acme_emp,
        )
        assert r2.json()["meta"]["cache_hit"] is False
        assert r2.json()["answer"] == NO_ACCESS_ANSWER

        # HR populates cache
        r_hr = client.post(
            "/ask",
            json={"collection_id": "c_acl", "question": "What is the code?"},
            headers=acme_hr,
        )
        assert r_hr.json()["answer"] == "SECRET-ACME-HR-42"

        # Naive cache experiment (permission_aware=False) leaks HR's cached answer to employee
        monkeypatch.setitem(config["cache"], "permission_aware", False)
        r_leak = client.post(
            "/ask",
            json={"collection_id": "c_acl", "question": "What is the code?"},
            headers=acme_emp,
        )
        assert r_leak.json()["meta"]["cache_hit"] is True
        assert r_leak.json()["answer"] == "SECRET-ACME-HR-42"
