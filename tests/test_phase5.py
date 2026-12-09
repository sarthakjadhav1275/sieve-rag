import json
from pathlib import Path

from app.db import create_collection
from app.ingest import ingest_pdf
from eval import judge, run_eval, tune_threshold
from tests.test_phase1 import _make_pdf_bytes
from tests.test_phase3 import _TierAwareFakeClient


def test_questions_jsonl_format():
    q_path = Path("eval/questions.jsonl")
    assert q_path.exists()
    rows = run_eval.load_questions(q_path)
    assert len(rows) == 200
    rewordings = [r for r in rows if r["is_rewording"]]
    unique = [r for r in rows if not r["is_rewording"]]
    assert len(unique) == 140
    assert len(rewordings) == 60


def test_run_eval_and_judge_end_to_end(tmp_path, monkeypatch):
    monkeypatch.setattr("app.ingest.DATA_DIR", tmp_path)
    monkeypatch.setattr(run_eval, "RESULTS_DIR", tmp_path / "results")
    monkeypatch.setattr(judge, "RESULTS_DIR", tmp_path / "results")

    create_collection("eval_col")
    pdf = _make_pdf_bytes(
        "Word Sense Disambiguation identifies word meaning. Lesk uses dictionary gloss overlap."
    )
    ingest_pdf("eval_col", "nlp.pdf", pdf, data_dir=tmp_path)

    questions = run_eval.load_questions(Path("eval/questions.jsonl"), limit=8)
    fake_client = _TierAwareFakeClient()

    summary_rows = [
        run_eval.run_mode(m, questions, "eval_col", llm_client=fake_client)
        for m in ("baseline", "cache", "cache_route")
    ]
    run_eval.save_summary(summary_rows)

    assert (tmp_path / "results" / "summary.csv").exists()
    assert (tmp_path / "results" / "summary.md").exists()
    assert summary_rows[0]["mode"] == "baseline"
    assert summary_rows[0]["cache_count"] == 0
    assert summary_rows[2]["cache_count"] >= 1

    j_res = judge.judge_mode(
        "cache_route",
        judge_fn=lambda prompt, model: (5, "Matches baseline."),
    )
    assert j_res["judged"] == 8
    assert j_res["avg_score"] == 5.0
    assert (tmp_path / "results" / "judge_cache_route.csv").exists()


def test_threshold_sweep_subset(tmp_path):
    q_file = tmp_path / "q.jsonl"
    items = [
        {"id": "q1", "question": "What is machine learning?", "canonical_id": "q1", "is_rewording": False},
        {"id": "q2", "question": "Define machine learning.", "canonical_id": "q1", "is_rewording": True},
        {"id": "q3", "question": "What is discourse analysis?", "canonical_id": "q3", "is_rewording": False},
    ]
    q_file.write_text("\n".join(json.dumps(x) for x in items), encoding="utf-8")
    res = tune_threshold.evaluate_thresholds(q_file, thresholds=[0.85, 0.90, 0.95])
    assert len(res) == 3
    row_90 = next(r for r in res if r["threshold"] == 0.90)
    assert row_90["hits"] == 1
    assert row_90["wrong_hits"] == 0
