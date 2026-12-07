from types import SimpleNamespace

from app.config import config
from app.db import create_collection, get_conn, init_db
from app.ingest import ingest_pdf
from app.pipeline import ask_question
from app.router import choose_route, should_escalate
from tests.test_phase1 import _make_pdf_bytes


class _TierAwareFakeClient:
    def __init__(self, unsure_on_small: bool = False):
        self.unsure_on_small = unsure_on_small
        self.models_called: list[str] = []
        self.messages = self

    def create(self, **kwargs):
        model = kwargs["model"]
        self.models_called.append(model)
        if self.unsure_on_small and model == config["models"]["small"]:
            text = "I don't know based on the documents."
        else:
            text = f"Answer from {model}."
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text=text)],
            usage=SimpleNamespace(input_tokens=100, output_tokens=25),
        )


def test_router_rules():
    assert choose_route("What is WSD?")[0] == "small"
    assert choose_route("Explain Lesk algorithm.")[0] == "small"

    # > 30 words -> large
    long_q = " ".join(["word"] * 31) + "?"
    assert choose_route(long_q) == ("large", "long_question")

    # Multiple question marks -> large
    assert choose_route("What is WSD? How does it work?") == (
        "large",
        "multiple_questions",
    )

    # Complex keywords -> large
    assert choose_route("Compare Lesk and supervised WSD.") == (
        "large",
        "complex_keyword",
    )
    assert choose_route("Why is exophoric reference hard?") == (
        "large",
        "complex_keyword",
    )
    assert choose_route("Give pros and cons of extractive summarization.") == (
        "large",
        "complex_keyword",
    )

    # Large retrieved context -> large
    big_chunks = [{"text": " ".join(["tok"] * 350)} for _ in range(4)]
    assert choose_route("Summarize this.", chunks=big_chunks) == (
        "large",
        "large_context",
    )


def test_should_escalate():
    assert should_escalate("") is True
    assert should_escalate("I don't know based on the documents.") is True
    assert should_escalate("This is not in the context provided.") is True
    assert should_escalate("Word Sense Disambiguation identifies word meaning.") is False


def test_mixed_20_questions_routing(tmp_path, monkeypatch):
    monkeypatch.setitem(config["cache"], "enabled", False)
    monkeypatch.setitem(config["routing"], "enabled", True)

    db_path = tmp_path / "router.db"
    init_db(db_path=db_path)
    create_collection("nlp", db_path=db_path)
    pdf = _make_pdf_bytes(
        "Word Sense Disambiguation resolves word meaning. Discourse analysis studies sentence links."
    )
    ingest_pdf("nlp", "nlp.pdf", pdf, data_dir=tmp_path, db_path=db_path)

    easy_questions = [
        f"What is topic {i}?" for i in range(10)
    ]
    hard_questions = [
        f"Compare topic {i} and explain how it differs in detail?" for i in range(10)
    ]

    client = _TierAwareFakeClient(unsure_on_small=False)
    for q in easy_questions + hard_questions:
        ask_question(
            q,
            collection_id="nlp",
            data_dir=tmp_path,
            db_path=db_path,
            llm_client=client,
        )

    with get_conn(db_path=db_path) as conn:
        rows = conn.execute("SELECT route, model, escalated FROM request_logs").fetchall()
    assert len(rows) == 20
    small_count = sum(1 for r in rows if r["route"] == "small")
    large_count = sum(1 for r in rows if r["route"] == "large")
    assert small_count == 10
    assert large_count == 10
    assert all(r["escalated"] == 0 for r in rows)


def test_escalation_on_unsure_small_answer(tmp_path, monkeypatch):
    monkeypatch.setitem(config["cache"], "enabled", False)
    monkeypatch.setitem(config["routing"], "enabled", True)
    monkeypatch.setitem(config["routing"], "escalate_on_unsure", True)

    db_path = tmp_path / "esc.db"
    init_db(db_path=db_path)
    create_collection("nlp", db_path=db_path)
    pdf = _make_pdf_bytes("Text summarization shortens long documents.")
    ingest_pdf("nlp", "sum.pdf", pdf, data_dir=tmp_path, db_path=db_path)

    client = _TierAwareFakeClient(unsure_on_small=True)
    res = ask_question(
        "What is text summarization?",
        collection_id="nlp",
        data_dir=tmp_path,
        db_path=db_path,
        llm_client=client,
    )

    assert client.models_called == [config["models"]["small"], config["models"]["large"]]
    assert res["meta"]["escalated"] is True
    assert res["meta"]["route"] == "large"
    assert res["meta"]["model"] == config["models"]["large"]
    assert res["answer"] == f"Answer from {config['models']['large']}."

    with get_conn(db_path=db_path) as conn:
        row = conn.execute(
            "SELECT route, model, escalated, input_tokens, output_tokens FROM request_logs"
        ).fetchone()
    assert row["route"] == "large"
    assert row["escalated"] == 1
    assert row["input_tokens"] == 200
    assert row["output_tokens"] == 50
