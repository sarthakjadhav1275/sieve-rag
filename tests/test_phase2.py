from fastapi.testclient import TestClient

from app.cache import clear_cache, lookup, store
from app.config import config
from app.db import create_collection, get_cache_entry, get_conn, init_db
from app.embeddings import embed_query
from app.ingest import ingest_pdf
from app.main import app
from app.pipeline import ask_question
from tests.test_phase1 import _FakeAnthropicClient, _make_pdf_bytes


def test_same_and_reworded_question_cache_hit(tmp_path):
    db_path = tmp_path / "cache.db"
    init_db(db_path=db_path)
    create_collection("ml", db_path=db_path)

    pdf_bytes = _make_pdf_bytes(
        "Machine learning is a field of artificial intelligence that learns patterns from data."
    )
    ingest_pdf("ml", "ml.pdf", pdf_bytes, data_dir=tmp_path, db_path=db_path)

    fake_client = _FakeAnthropicClient(
        "Machine learning is a branch of AI that learns patterns from data."
    )

    # First question: cache miss -> calls LLM
    r1 = ask_question(
        "What is machine learning?",
        collection_id="ml",
        data_dir=tmp_path,
        db_path=db_path,
        llm_client=fake_client,
    )
    assert r1["meta"]["cache_hit"] is False
    assert len(fake_client.calls) == 1

    # Exact repeat: cache hit -> no LLM call
    r2 = ask_question(
        "What is machine learning?",
        collection_id="ml",
        data_dir=tmp_path,
        db_path=db_path,
        llm_client=fake_client,
    )
    assert r2["meta"]["cache_hit"] is True
    assert r2["meta"]["route"] == "cache"
    assert r2["meta"]["cost_usd"] == 0.0
    assert r2["meta"]["latency_ms"] < 200
    assert len(fake_client.calls) == 1

    # Reworded question: cache hit in <200 ms -> no LLM call
    r3 = ask_question(
        "Define machine learning.",
        collection_id="ml",
        data_dir=tmp_path,
        db_path=db_path,
        llm_client=fake_client,
    )
    assert r3["meta"]["cache_hit"] is True
    assert r3["meta"]["route"] == "cache"
    assert r3["meta"]["cost_usd"] == 0.0
    assert r3["meta"]["latency_ms"] < 200
    assert len(fake_client.calls) == 1

    # Different question: cache miss -> calls LLM
    r4 = ask_question(
        "What is the capital of France?",
        collection_id="ml",
        data_dir=tmp_path,
        db_path=db_path,
        llm_client=fake_client,
    )
    assert r4["meta"]["cache_hit"] is False
    assert len(fake_client.calls) == 2

    with get_conn(db_path=db_path) as conn:
        logs = conn.execute(
            "SELECT cache_hit, route, input_tokens, output_tokens, cost_usd FROM request_logs ORDER BY id"
        ).fetchall()
    assert len(logs) == 4
    assert [row["cache_hit"] for row in logs] == [0, 1, 1, 0]
    assert logs[1]["input_tokens"] == 0 and logs[2]["input_tokens"] == 0


def test_cache_invalidation_on_doc_upload_and_collection_isolation(tmp_path):
    db_path = tmp_path / "inv.db"
    init_db(db_path=db_path)
    create_collection("c1", db_path=db_path)
    create_collection("c2", db_path=db_path)

    pdf1 = _make_pdf_bytes("Neural networks consist of interconnected layers of nodes.")
    ingest_pdf("c1", "nn.pdf", pdf1, data_dir=tmp_path, db_path=db_path)

    fake_client = _FakeAnthropicClient("Neural networks have layers of nodes.")
    r1 = ask_question(
        "What are neural networks?",
        collection_id="c1",
        data_dir=tmp_path,
        db_path=db_path,
        llm_client=fake_client,
    )
    assert r1["meta"]["cache_hit"] is False
    assert len(fake_client.calls) == 1

    # Different collection must miss
    r_other = ask_question(
        "What are neural networks?",
        collection_id="c2",
        data_dir=tmp_path,
        db_path=db_path,
        llm_client=fake_client,
    )
    assert r_other["meta"]["cache_hit"] is False
    assert len(fake_client.calls) == 2

    # Uploading a new document to c1 bumps doc_version -> old cache entry must miss
    pdf2 = _make_pdf_bytes("Deep neural networks have many hidden layers.")
    ingest_pdf("c1", "dnn.pdf", pdf2, data_dir=tmp_path, db_path=db_path)

    r_after_upload = ask_question(
        "What are neural networks?",
        collection_id="c1",
        data_dir=tmp_path,
        db_path=db_path,
        llm_client=fake_client,
    )
    assert r_after_upload["meta"]["cache_hit"] is False
    assert len(fake_client.calls) == 3


def test_cache_ttl_expiration_and_hit_count(tmp_path):
    db_path = tmp_path / "ttl.db"
    init_db(db_path=db_path)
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
        data_dir=tmp_path,
        db_path=db_path,
    )
    entry, _ = lookup(qvec, "c1", 1, data_dir=tmp_path, db_path=db_path)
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
        data_dir=tmp_path,
        db_path=db_path,
    )
    assert valid_id != expired_id
    hit_entry, sim = lookup(qvec, "c1", 1, data_dir=tmp_path, db_path=db_path)
    assert hit_entry is not None
    assert hit_entry["answer"] == "Fresh answer"
    assert sim >= 0.99
    assert get_cache_entry(valid_id, db_path=db_path)["hit_count"] == 1

    cleared = clear_cache(data_dir=tmp_path, db_path=db_path)
    assert cleared == 2
    assert lookup(qvec, "c1", 1, data_dir=tmp_path, db_path=db_path) == (None, None)


def test_cache_disabled_and_clear_endpoint(tmp_path, monkeypatch):
    db_path = tmp_path / "api_cache.db"
    monkeypatch.setattr("app.db.DEFAULT_DB_PATH", db_path)
    monkeypatch.setattr("app.ingest.DATA_DIR", tmp_path)
    monkeypatch.setattr("app.cache.DATA_DIR", tmp_path)
    monkeypatch.setitem(config["llm"], "provider", "anthropic")
    monkeypatch.setattr("app.llm._client", _FakeAnthropicClient("Cached answer."))

    with TestClient(app) as client:
        client.post("/collections", json={"id": "c_api"})
        pdf = _make_pdf_bytes("Transformers use self-attention mechanisms.")
        client.post(
            "/collections/c_api/documents",
            files={"file": ("tf.pdf", pdf, "application/pdf")},
        )

        # Cache enabled: 1st miss, 2nd hit
        a1 = client.post(
            "/ask", json={"collection_id": "c_api", "question": "What do transformers use?"}
        ).json()
        a2 = client.post(
            "/ask", json={"collection_id": "c_api", "question": "What do transformers use?"}
        ).json()
        assert a1["meta"]["cache_hit"] is False
        assert a2["meta"]["cache_hit"] is True

        # Clear cache endpoint
        clr = client.post("/cache/clear")
        assert clr.status_code == 200
        assert clr.json()["cleared"] == 1

        # Cache disabled: always miss and doesn't store
        monkeypatch.setitem(config["cache"], "enabled", False)
        a3 = client.post(
            "/ask", json={"collection_id": "c_api", "question": "What do transformers use?"}
        ).json()
        a4 = client.post(
            "/ask", json={"collection_id": "c_api", "question": "What do transformers use?"}
        ).json()
        assert a3["meta"]["cache_hit"] is False
        assert a4["meta"]["cache_hit"] is False
