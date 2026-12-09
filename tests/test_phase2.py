from fastapi.testclient import TestClient

from app.cache import clear_cache, lookup, store
from app.config import config
from app.db import create_collection, get_conn
from app.embeddings import embed_query
from app.ingest import ingest_pdf
from app.main import app
from app.pipeline import ask_question
from tests.test_phase1 import _FakeAnthropicClient, _make_pdf_bytes


def test_same_and_reworded_question_cache_hit(tmp_path):
    create_collection("ml")
    pdf_bytes = _make_pdf_bytes(
        "Machine learning is a field of artificial intelligence that learns patterns from data."
    )
    ingest_pdf("ml", "ml.pdf", pdf_bytes, data_dir=tmp_path)

    fake_client = _FakeAnthropicClient(
        "Machine learning is a branch of AI that learns patterns from data."
    )

    r1 = ask_question("What is machine learning?", collection_id="ml", llm_client=fake_client)
    assert r1["meta"]["cache_hit"] is False
    assert len(fake_client.calls) == 1

    r2 = ask_question("What is machine learning?", collection_id="ml", llm_client=fake_client)
    assert r2["meta"]["cache_hit"] is True
    assert r2["meta"]["route"] == "cache"
    assert r2["meta"]["cost_usd"] == 0.0
    assert len(fake_client.calls) == 1

    r3 = ask_question("Define machine learning.", collection_id="ml", llm_client=fake_client)
    assert r3["meta"]["cache_hit"] is True
    assert r3["meta"]["route"] == "cache"
    assert r3["meta"]["cost_usd"] == 0.0
    assert len(fake_client.calls) == 1

    r4 = ask_question("What is the capital of France?", collection_id="ml", llm_client=fake_client)
    assert r4["meta"]["cache_hit"] is False
    assert len(fake_client.calls) == 2

    with get_conn(tenant_id="default") as conn:
        logs = conn.execute(
            "SELECT cache_hit, route, input_tokens, output_tokens, cost_usd FROM request_logs ORDER BY id"
        ).fetchall()
    assert len(logs) == 4
    assert [bool(row["cache_hit"]) for row in logs] == [False, True, True, False]
    assert logs[1]["input_tokens"] == 0 and logs[2]["input_tokens"] == 0


def test_cache_invalidation_on_doc_upload_and_collection_isolation(tmp_path):
    create_collection("c1")
    create_collection("c2")

    pdf1 = _make_pdf_bytes("Neural networks consist of interconnected layers of nodes.")
    ingest_pdf("c1", "nn.pdf", pdf1, data_dir=tmp_path)
    ingest_pdf("c2", "other.pdf", _make_pdf_bytes("Support vector machines."), data_dir=tmp_path)

    fake_client = _FakeAnthropicClient("Neural networks have layers of nodes.")
    r1 = ask_question("What are neural networks?", collection_id="c1", llm_client=fake_client)
    assert r1["meta"]["cache_hit"] is False
    assert len(fake_client.calls) == 1

    r_other = ask_question("What are neural networks?", collection_id="c2", llm_client=fake_client)
    assert r_other["meta"]["cache_hit"] is False
    assert len(fake_client.calls) == 2

    pdf2 = _make_pdf_bytes("Deep neural networks have many hidden layers.")
    ingest_pdf("c1", "dnn.pdf", pdf2, data_dir=tmp_path)

    r_after_upload = ask_question("What are neural networks?", collection_id="c1", llm_client=fake_client)
    assert r_after_upload["meta"]["cache_hit"] is False
    assert len(fake_client.calls) == 3


def test_cache_ttl_expiration_and_hit_count():
    qvec = embed_query("What is gradient descent?")

    expired_id = store(
        question="What is gradient descent?",
        qvec=qvec,
        answer="Old answer",
        sources=[],
        collection_id="c1",
        doc_version=1,
        model="m1",
        ttl_days=-1,
    )
    entry, _ = lookup(qvec, "c1", 1)
    assert entry is None

    valid_id = store(
        question="What is gradient descent?",
        qvec=qvec,
        answer="Fresh answer",
        sources=[{"doc": "opt.pdf", "page": 1}],
        collection_id="c1",
        doc_version=1,
        model="m1",
        ttl_days=7,
    )
    assert valid_id != expired_id
    hit_entry, sim = lookup(qvec, "c1", 1)
    assert hit_entry is not None
    assert hit_entry["answer"] == "Fresh answer"
    assert sim >= 0.99

    with get_conn(tenant_id="default") as conn:
        row = conn.execute("SELECT hit_count FROM cache_entries WHERE id = %s", (valid_id,)).fetchone()
    assert row["hit_count"] == 1

    cleared = clear_cache()
    assert cleared == 2
    assert lookup(qvec, "c1", 1) == (None, None)


def test_cache_disabled_and_clear_endpoint(tmp_path, monkeypatch, auth_headers):
    monkeypatch.setattr("app.ingest.DATA_DIR", tmp_path)
    monkeypatch.setitem(config["llm"], "provider", "anthropic")
    monkeypatch.setattr("app.llm._client", _FakeAnthropicClient("Cached answer."))

    with TestClient(app) as client:
        client.post("/collections", json={"id": "c_api"}, headers=auth_headers)
        pdf = _make_pdf_bytes("Transformers use self-attention mechanisms.")
        client.post(
            "/collections/c_api/documents",
            files={"file": ("tf.pdf", pdf, "application/pdf")},
            headers=auth_headers,
        )

        a1 = client.post(
            "/ask",
            json={"collection_id": "c_api", "question": "What do transformers use?"},
            headers=auth_headers,
        ).json()
        a2 = client.post(
            "/ask",
            json={"collection_id": "c_api", "question": "What do transformers use?"},
            headers=auth_headers,
        ).json()
        assert a1["meta"]["cache_hit"] is False
        assert a2["meta"]["cache_hit"] is True

        clr = client.post("/cache/clear")
        assert clr.status_code == 200
        assert clr.json()["cleared"] == 1

        monkeypatch.setitem(config["cache"], "enabled", False)
        a3 = client.post(
            "/ask",
            json={"collection_id": "c_api", "question": "What do transformers use?"},
            headers=auth_headers,
        ).json()
        a4 = client.post(
            "/ask",
            json={"collection_id": "c_api", "question": "What do transformers use?"},
            headers=auth_headers,
        ).json()
        assert a3["meta"]["cache_hit"] is False
        assert a4["meta"]["cache_hit"] is False
