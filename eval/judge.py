import argparse
import csv
import json
import os
from pathlib import Path
import re
import time
from typing import Any

import requests

from app.config import config

RESULTS_DIR = Path("eval/results")

JUDGE_PROMPT = """You are an impartial evaluator. Compare the Candidate Answer against the Reference (Baseline) Answer for the question below.
Score the Candidate Answer from 1 to 5 on correctness and completeness:
1 = completely wrong or missing
2 = mostly incorrect or missing key facts
3 = partially correct
4 = mostly correct and complete
5 = accurate and as complete as the reference

Question: {question}

Reference Answer:
{reference}

Candidate Answer:
{candidate}

Reply with ONLY a JSON object: {{"score": <int 1-5>, "reason": "<short 1-sentence reason>"}}"""


def _load_answers(path: Path) -> dict[str, dict[str, Any]]:
    data: dict[str, dict[str, Any]] = {}
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                row = json.loads(line)
                data[row["id"]] = row
    return data


def _parse_judge_json(text: str) -> tuple[int, str]:
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if match:
        try:
            obj = json.loads(match.group(0))
            score = max(1, min(5, int(obj.get("score", 3))))
            reason = str(obj.get("reason", ""))
            return score, reason
        except Exception:
            pass
    num = re.search(r"\b([1-5])\b", text)
    return (int(num.group(1)) if num else 3), text.strip()[:200]


def call_judge_llm(prompt: str, model_name: str) -> tuple[int, str]:
    """Call an OpenAI-compatible judge model and return (score, reason)."""
    llm_cfg = config.get("llm", {})
    base_url = llm_cfg.get("base_url", "https://api.groq.com/openai/v1").rstrip("/")
    api_key_env = llm_cfg.get("api_key_env", "GROQ_API_KEY")
    api_key = os.getenv(api_key_env, "")
    if not api_key:
        raise RuntimeError(f"Missing API key in environment variable: {api_key_env}")

    for attempt in range(4):
        resp = requests.post(
            f"{base_url}/chat/completions",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": model_name,
                "max_tokens": 200,
                "messages": [{"role": "user", "content": prompt}],
            },
            timeout=60,
        )
        if resp.status_code == 429 and attempt < 3:
            wait_s = float(resp.headers.get("Retry-After", 5 * (attempt + 1)))
            time.sleep(min(wait_s, 30.0))
            continue
        resp.raise_for_status()
        break
    content = resp.json()["choices"][0]["message"]["content"]
    return _parse_judge_json(content)


def judge_mode(
    mode: str,
    judge_model: str = "qwen/qwen3.8-27b",
    limit: int | None = None,
    judge_fn: Any = None,
) -> dict[str, Any]:
    """Score answers_{mode}.jsonl against answers_baseline.jsonl."""
    base_path = RESULTS_DIR / "answers_baseline.jsonl"
    cand_path = RESULTS_DIR / f"answers_{mode}.jsonl"
    if not base_path.exists() or not cand_path.exists():
        raise FileNotFoundError(
            f"Missing baseline or candidate file: {base_path}, {cand_path}"
        )

    baseline = _load_answers(base_path)
    candidate = _load_answers(cand_path)
    scorer = judge_fn or call_judge_llm

    rows: list[dict[str, Any]] = []
    ids = list(candidate.keys())[:limit] if limit else list(candidate.keys())
    for qid in ids:
        if qid not in baseline:
            continue
        prompt = JUDGE_PROMPT.format(
            question=candidate[qid]["question"],
            reference=baseline[qid]["answer"],
            candidate=candidate[qid]["answer"],
        )
        score, reason = scorer(prompt, judge_model)
        rows.append(
            {
                "id": qid,
                "question": candidate[qid]["question"],
                "route": candidate[qid]["meta"]["route"],
                "cache_hit": candidate[qid]["meta"]["cache_hit"],
                "score": score,
                "reason": reason,
            }
        )

    out_csv = RESULTS_DIR / f"judge_{mode}.csv"
    if rows:
        with out_csv.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            writer.writeheader()
            writer.writerows(rows)

    avg_score = round(sum(r["score"] for r in rows) / len(rows), 3) if rows else 0.0
    print(f"[judge:{mode}] judged={len(rows)}, avg_score={avg_score}/5.0 -> {out_csv}")
    return {"mode": mode, "judged": len(rows), "avg_score": avg_score}


def main() -> None:
    parser = argparse.ArgumentParser(description="LLM-as-judge evaluation against baseline.")
    parser.add_argument("--mode", choices=["cache", "cache_route"], required=True)
    parser.add_argument("--model", default="qwen/qwen3.8-27b")
    parser.add_argument("--limit", type=int, default=None)
    args = parser.parse_args()
    judge_mode(args.mode, judge_model=args.model, limit=args.limit)


if __name__ == "__main__":
    main()
