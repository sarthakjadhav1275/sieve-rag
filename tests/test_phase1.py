from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.config import config
from app.db import get_collection, get_conn, init_db
from app.ingest import chunk_text, ingest_pdf
from app.llm import compute_cost
from app.main import app
from app.pipeline import ask_question


def _make_pdf_bytes(text: str) -> bytes:
    """Create a minimal valid single-page PDF containing the given ASCII text."""
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET".encode("latin-1")
    objects = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj\n",
        f"4 0 obj << /Length {len(stream)} >> stream\n".encode("latin-1")
        + stream
        + b"\nendstream endobj\n",
        b"5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
    ]
    header = b"%PDF-1.4\n"
    offsets: list[int] = []
    body = bytearray()
    for obj in objects:
        offsets.append(len(header) + len(body))
        body.extend(obj)
    xref_pos = len(header) + len(body)
    xref = [f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("latin-1")]
    for off in offsets:
        xref.append(f"{off:010d} 00000 n \n".encode("latin-1"))
    trailer = (
        f"trailer << /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n"
    ).encode("latin-1")
    return header + bytes(body) + b"".join(xref) + trailer


class _FakeAnthropicClient:
    def __init__(self, reply: str = "Supervised learning uses labeled data."):
        self.reply = reply
        self.calls: list[dict] = []
        self.messages = self

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text=self.reply)],
            usage=SimpleNamespace(input_tokens=120, output_tokens=30),
        )


def test_chunk_text_with_overlap():
    words = [f"w{i}" for i in range(12)]
    chunks = chunk_text(" ".join(words), chunk_size=5, chunk_overlap=2)
    assert chunks == [
        "w0 w1 w2 w3 w4",
        "w3 w4 w5 w6 w7",
        "w6 w7 w8 w9 w10",
        "w9 w10 w11",
    ]


def test_compute_cost():
    pricing = {"large": {"input": 3.0, "output": 15.0}}
    cost = compute_cost("large", input_tokens=1000, output_tokens=500, pricing_cfg=pricing)
    assert cost == 0.0105


def test_ingest_and_ask_pipeline(tmp_path, monkeypatch):
    monkeypatch.setitem(config["cache"], "enabled", False)
    monkeypatch.setitem(config["routing"], "enabled", False)
    db_path = tmp_path / "test.db"
    init_db(db_path=db_path)

    from app.db import create_collection

    col = create_collection("c1", db_path=db_path)
    assert col["doc_version"] == 1

    pdf_bytes = _make_pdf_bytes(
        "Supervised learning trains models using labeled input and output pairs."
    )
    ingest_res = ingest_pdf(
        collection_id="c1",
        filename="ml.pdf",
        file_bytes=pdf_bytes,
        data_dir=tmp_path,
        db_path=db_path,
    )
    assert ingest_res["chunks_added"] == 1
    assert ingest_res["doc_version"] == 2
    assert get_collection("c1", db_path=db_path)["doc_version"] == 2

    fake_client = _FakeAnthropicClient()
    for i in range(5):
        res = ask_question(
            question=f"What is supervised learning? ({i})",
            collection_id="c1",
            data_dir=tmp_path,
            db_path=db_path,
            llm_client=fake_client,
        )
        assert res["answer"] == "Supervised learning uses labeled data."
        assert res["sources"] == [{"doc": "ml.pdf", "page": 1}]
        assert res["meta"]["cache_hit"] is False
        assert res["meta"]["route"] == "large"
        assert res["meta"]["model"] == config["models"]["large"]

    with get_conn(db_path=db_path) as conn:
        rows = conn.execute("SELECT * FROM request_logs").fetchall()
    assert len(rows) == 5
    assert all(r["input_tokens"] == 120 and r["output_tokens"] == 30 for r in rows)


def test_api_routes_end_to_end(tmp_path, monkeypatch):
    db_path = tmp_path / "api.db"
    monkeypatch.setattr("app.db.DEFAULT_DB_PATH", db_path)
    monkeypatch.setattr("app.ingest.DATA_DIR", tmp_path)

    fake_client = _FakeAnthropicClient("Gradient descent minimizes the loss function.")
    monkeypatch.setattr("app.llm._client", fake_client)
    monkeypatch.setitem(config["llm"], "provider", "anthropic")
    monkeypatch.setitem(config["routing"], "enabled", False)

    with TestClient(app) as client:
        col_resp = client.post("/collections", json={"id": "ml_docs"})
        assert col_resp.status_code == 201
        assert col_resp.json()["id"] == "ml_docs"

        pdf_bytes = _make_pdf_bytes(
            "Gradient descent is an optimization algorithm that minimizes loss."
        )
        up_resp = client.post(
            "/collections/ml_docs/documents",
            files={"file": ("opt.pdf", pdf_bytes, "application/pdf")},
        )
        assert up_resp.status_code == 200
        assert up_resp.json()["chunks_added"] == 1
        assert up_resp.json()["doc_version"] == 2

        ask_resp = client.post(
            "/ask",
            json={"collection_id": "ml_docs", "question": "What does gradient descent do?"},
        )
        assert ask_resp.status_code == 200
        data = ask_resp.json()
        assert data["answer"] == "Gradient descent minimizes the loss function."
        assert data["sources"] == [{"doc": "opt.pdf", "page": 1}]
        assert data["meta"]["route"] == "large"
