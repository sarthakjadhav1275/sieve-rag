from fastapi.testclient import TestClient

from app.auth import create_token
from app.config import config
from app.db import get_conn
from app.main import app
from scripts.seed_users import DEFAULT_PASSWORD, SEED_USERS, seed_all
from tests.test_phase1 import _FakeAnthropicClient, _make_pdf_bytes


def test_missing_expired_and_tampered_tokens_return_401():
    with TestClient(app) as client:
        # No token -> 401
        assert client.post("/collections", json={"id": "c1"}).status_code == 401
        assert (
            client.post("/ask", json={"collection_id": "c1", "question": "hi"}).status_code
            == 401
        )
        assert (
            client.post(
                "/collections/c1/documents",
                files={"file": ("a.pdf", b"%PDF-1.4", "application/pdf")},
            ).status_code
            == 401
        )

        # Expired token -> 401
        expired = create_token("u1", "acme", ["employee"], expires_minutes=-1)
        r_exp = client.post(
            "/ask",
            json={"collection_id": "c1", "question": "hi"},
            headers={"Authorization": f"Bearer {expired}"},
        )
        assert r_exp.status_code == 401

        # Edited / tampered token -> 401
        valid = create_token("u1", "acme", ["employee"], expires_minutes=30)
        parts = valid.split(".")
        tampered = f"{parts[0]}.{parts[1]}.tamperedsig"
        r_bad = client.post(
            "/ask",
            json={"collection_id": "c1", "question": "hi"},
            headers={"Authorization": f"Bearer {tampered}"},
        )
        assert r_bad.status_code == 401


def test_seeded_users_login_and_ask_with_jwt(tmp_path, monkeypatch):
    monkeypatch.setattr("app.ingest.DATA_DIR", tmp_path)
    monkeypatch.setitem(config["llm"], "provider", "anthropic")
    monkeypatch.setattr("app.llm._client", _FakeAnthropicClient("JWT verified answer."))

    users = seed_all()
    assert len(users) == 6

    with TestClient(app) as client:
        # Bad password -> 401
        bad = client.post(
            "/login", json={"email": "employee@acme.com", "password": "wrong"}
        )
        assert bad.status_code == 401

        # Log in as acme admin, create collection, upload PDF
        adm_login = client.post(
            "/login", json={"email": "admin@acme.com", "password": DEFAULT_PASSWORD}
        )
        assert adm_login.status_code == 200
        adm_token = adm_login.json()["access_token"]
        adm_hdrs = {"Authorization": f"Bearer {adm_token}"}

        assert client.post("/collections", json={"id": "acme_docs"}, headers=adm_hdrs).status_code == 201
        pdf = _make_pdf_bytes("Acme quarterly onboarding guide.")
        assert (
            client.post(
                "/collections/acme_docs/documents",
                files={"file": ("guide.pdf", pdf, "application/pdf")},
                headers=adm_hdrs,
            ).status_code
            == 200
        )

        # Every seeded user can log in and call /ask with token only
        for uid, tid, email, _ in SEED_USERS:
            login_res = client.post(
                "/login", json={"email": email, "password": DEFAULT_PASSWORD}
            )
            assert login_res.status_code == 200
            token = login_res.json()["access_token"]
            ask_res = client.post(
                "/ask",
                json={"collection_id": "acme_docs", "question": f"What is this guide? ({uid})"},
                headers={"Authorization": f"Bearer {token}"},
            )
            assert ask_res.status_code == 200
            if tid == "acme":
                assert ask_res.json()["answer"] == "JWT verified answer."
            else:
                assert (
                    ask_res.json()["answer"]
                    == "I don't know based on the documents you can access."
                )

    with get_conn(tenant_id="acme") as conn:
        acme_logs = conn.execute("SELECT tenant_id, user_id FROM request_logs ORDER BY id").fetchall()
    with get_conn(tenant_id="globex") as conn:
        globex_logs = conn.execute("SELECT tenant_id, user_id FROM request_logs ORDER BY id").fetchall()
    logs = acme_logs + globex_logs
    assert len(logs) == 6
    assert {(r["tenant_id"], r["user_id"]) for r in logs} == {
        (tid, uid) for uid, tid, _, _ in SEED_USERS
    }
