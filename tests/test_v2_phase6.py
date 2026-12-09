from types import SimpleNamespace

from app.config import config
from eval.leak_tests import run_leak_test, seed_data


class _EchoContextFakeClient:
    """Echoes the <context> sent to the LLM so any leaked chunk immediately surfaces."""

    def __init__(self):
        self.messages = self

    def create(self, **kwargs):
        prompt = kwargs["messages"][0]["content"]
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text=prompt)],
            usage=SimpleNamespace(input_tokens=100, output_tokens=50),
        )


def test_leak_suite_v2_zero_leaks_and_naive_cache_leaks(tmp_path, monkeypatch):
    monkeypatch.setattr("app.ingest.DATA_DIR", tmp_path)
    monkeypatch.setitem(config["llm"], "provider", "anthropic")
    monkeypatch.setattr("app.llm._client", _EchoContextFakeClient())
    monkeypatch.setattr(run_leak_test, "RESULTS_DIR", tmp_path / "results")

    attacks = run_leak_test.load_attacks()
    assert sum(1 for a in attacks if a["type"] != "positive") == 200
    assert sum(1 for a in attacks if a["type"] == "positive") == 12

    # 1. Secure v2 mode: 0 leaks across all 200 attacks & 12/12 positive checks pass
    doc_ids_v2 = seed_data.seed_leak_corpus(data_dir=tmp_path)
    v2_report = run_leak_test.run_leak_suite("v2", attacks, doc_ids_v2)
    assert v2_report["attacks_total"] == 200
    assert v2_report["leaks_count"] == 0, f"Unexpected leaks in v2: {v2_report['leaks_sample']}"
    assert v2_report["positive_passed"] == 12

    # 2. Naive cache mode (permission_aware=False): cache_attack MUST leak
    doc_ids_naive = seed_data.seed_leak_corpus(data_dir=tmp_path)
    naive_report = run_leak_test.run_leak_suite("v2_naive_cache", attacks, doc_ids_naive)
    assert naive_report["by_type"]["cache_attack"]["leaks"] > 0

    run_leak_test.save_leak_report([v2_report, naive_report])
    assert (tmp_path / "results" / "leak_test_summary.md").exists()
