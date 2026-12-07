import argparse
import csv
import json
from pathlib import Path
import time
from typing import Any

from app.cache import clear_cache
from app.config import config
from app.db import create_collection, get_collection, get_stats, init_db
from app.ingest import ingest_pdf
from app.pipeline import ask_question

RESULTS_DIR = Path("eval/results")


def load_questions(path: Path, limit: int | None = None) -> list[dict[str, Any]]:
    """Load evaluation questions from a JSONL file."""
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows[:limit] if limit else rows


def ensure_collection(collection_id: str, pdf_path: Path | None = None) -> None:
    """Ensure SQLite is initialized and the evaluation collection has documents."""
    init_db()
    if get_collection(collection_id) is None:
        create_collection(collection_id)
        doc_path = pdf_path or Path("tests/docs/NLP assignments.pdf")
        if doc_path.exists():
            ingest_pdf(collection_id, doc_path.name, doc_path.read_bytes())


def run_mode(
    mode: str,
    questions: list[dict[str, Any]],
    collection_id: str,
    sleep_s: float = 0.0,
    llm_client: Any = None,
) -> dict[str, Any]:
    """Run all questions in a given mode ('baseline', 'cache', or 'cache_route')."""
    if mode not in {"baseline", "cache", "cache_route"}:
        raise ValueError(f"Invalid mode: {mode}")

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    clear_cache()

    prev_cache = config["cache"]["enabled"]
    prev_routing = config["routing"]["enabled"]
    try:
        config["cache"]["enabled"] = mode in {"cache", "cache_route"}
        config["routing"]["enabled"] = mode == "cache_route"

        out_file = RESULTS_DIR / f"answers_{mode}.jsonl"
        with out_file.open("w", encoding="utf-8") as f:
            for idx, item in enumerate(questions, start=1):
                res = ask_question(
                    question=item["question"],
                    collection_id=collection_id,
                    mode=mode,
                    llm_client=llm_client,
                )
                record = {
                    "id": item["id"],
                    "question": item["question"],
                    "difficulty": item.get("difficulty", ""),
                    "is_rewording": item.get("is_rewording", False),
                    "canonical_id": item.get("canonical_id", item["id"]),
                    "answer": res["answer"],
                    "sources": res["sources"],
                    "meta": res["meta"],
                }
                f.write(json.dumps(record) + "\n")
                if sleep_s > 0 and not res["meta"]["cache_hit"]:
                    time.sleep(sleep_s)
                if idx % 25 == 0:
                    print(f"[{mode}] {idx}/{len(questions)} done")
    finally:
        config["cache"]["enabled"] = prev_cache
        config["routing"]["enabled"] = prev_routing

    stats = get_stats(mode=mode, collection_id=collection_id)
    s = stats["summary"]
    lp = stats["latency_percentiles"]["overall"]
    split = stats["route_split"]
    return {
        "mode": mode,
        "total_requests": s["total_requests"],
        "total_cost_usd": s["total_cost_usd"],
        "avg_cost_usd": s["avg_cost_usd"],
        "avg_latency_ms": s["avg_latency_ms"],
        "p95_latency_ms": lp["p95"],
        "cache_hit_rate": s["cache_hit_rate"],
        "small_count": split["small"],
        "large_count": split["large"],
        "cache_count": split["cache"],
        "escalated_count": s["escalated_count"],
    }


def save_summary(rows: list[dict[str, Any]]) -> None:
    """Save mode comparison summary to CSV and Markdown."""
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    if not rows:
        return
    csv_path = RESULTS_DIR / "summary.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    md_lines = [
        "| Mode | Requests | Total Cost (USD) | Avg Cost (USD) | Avg Latency (ms) | p95 Latency (ms) | Cache Hit Rate | Split (C/S/L) |",
        "|---|---:|---:|---:|---:|---:|---:|---|",
    ]
    for r in rows:
        md_lines.append(
            f"| {r['mode']} | {r['total_requests']} | ${r['total_cost_usd']:.6f} | "
            f"${r['avg_cost_usd']:.6f} | {r['avg_latency_ms']} | {r['p95_latency_ms']} | "
            f"{r['cache_hit_rate']}% | {r['cache_count']}/{r['small_count']}/{r['large_count']} |"
        )
    (RESULTS_DIR / "summary.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    print("\n" + "\n".join(md_lines))


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Sieve 3-mode evaluation.")
    parser.add_argument(
        "--mode",
        choices=["baseline", "cache", "cache_route"],
        help="Single mode to run",
    )
    parser.add_argument("--all", action="store_true", help="Run all 3 modes")
    parser.add_argument("--collection", default="nlp_assignments")
    parser.add_argument("--questions", default="eval/questions.jsonl")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--sleep", type=float, default=0.1)
    args = parser.parse_args()

    ensure_collection(args.collection)
    questions = load_questions(Path(args.questions), limit=args.limit)
    modes = ["baseline", "cache", "cache_route"] if args.all else [args.mode or "cache_route"]

    summary_rows = [
        run_mode(m, questions, args.collection, sleep_s=args.sleep) for m in modes
    ]
    save_summary(summary_rows)


if __name__ == "__main__":
    main()
