# Sieve

**A semantic-aware RAG service with FAISS semantic caching, cost-aware model routing, and an integrated observability dashboard.**

---

## Problem

A standard RAG pipeline sends every incoming question—including repeated or reworded queries and simple factual lookups—to a large, expensive LLM, with zero visibility into per-request token cost or latency. **Sieve** puts a semantic cache and a rule-based complexity router in front of the LLM, logs every request to SQLite, and proves cost/latency savings with reproducible benchmarks.

## Architecture

```text
  Client (Chat UI / Dashboard / curl)
         │
         ├── GET  /dashboard ──────────────────────────► dashboard/index.html (Tailwind + Chart.js)
         ├── GET  /stats?mode=&collection_id= ─────────► app/db.py (SQLite request_logs aggregations)
         ├── POST /collections/{id}/documents ─────────► app/ingest.py (pypdf → chunks → FAISS + SQLite, bumps doc_version)
         └── POST /ask
                │
                ▼
         app/pipeline.py
                ├── 1. Embed question (all-MiniLM-L6-v2, L2-normalized)
                ├── 2. Semantic Cache Lookup (FAISS cache.faiss + SQLite cache_entries)
                │        ├── HIT (sim ≥ 0.90, same collection_id & doc_version, TTL ≤ 7d) → $0.00, <200 ms
                │        └── MISS
                ├── 3. Retrieve top-4 chunks (FAISS docs_{collection_id}.faiss + SQLite chunks)
                ├── 4. Route (app/router.py: v1 rules → small vs large + unsure escalation)
                ├── 5. Generate (Groq OpenAI-compatible or Anthropic SDK)
                └── 6. Store in cache + Log request (tokens, cost_usd, latency_ms, route, mode)
```

## Quick Start (Local)

```powershell
# 1. Activate virtual environment and install dependencies
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# 2. Configure API key in .env (GROQ_API_KEY or ANTHROPIC_API_KEY)
#    and verify models/pricing in config.yaml

# 3. Start Sieve (API + Dashboard + Chat UI)
uvicorn app.main:app --reload
```

Open **http://127.0.0.1:8000/dashboard** for the **Chat**, **Dashboard**, and **About Us** views, or **http://127.0.0.1:8000/docs** for the interactive OpenAPI docs.

## Run with Docker

```powershell
docker compose up --build
```

Then open **http://127.0.0.1:8000/dashboard**.

## Evaluation & Threshold Tuning

Sieve includes a 200-question NLP benchmark (`eval/questions.jsonl`: 140 unique easy/medium/hard questions + 60 interleaved rewordings), a 3-mode runner, an LLM-as-judge scorer, and a similarity threshold sweeper:

```powershell
# 1. Sweep similarity thresholds (0.85 - 0.95) and generate PNG charts
$env:PYTHONPATH = '.'
python eval/tune_threshold.py

# 2. Run 3-mode evaluation (baseline | cache | cache_route)
python eval/run_eval.py --all --sleep 1.5

# 3. Score candidate answers (1-5) against baseline using a separate judge model
python eval/judge.py --mode cache_route --model qwen/qwen3.8-27b
```

### Observed Results

**10-Question Live 3-Mode Smoke Run (Groq `openai/gpt-oss-20b` + `openai/gpt-oss-120b`, judged by `qwen/qwen3.8-27b`):**

| Mode | Requests | Total Cost (USD) | Avg Cost (USD) | Avg Latency (ms) | p95 Latency (ms) | Cache Hit Rate | Split (C/S/L) | Judge Score |
|---|---:|---:|---:|---:|---:|---:|---|---:|
| `baseline` | 20 | \$0.007474 | \$0.000374 | 3,828.8 | 14,122.5 | 0.0% | 0/0/20 | — |
| `cache` | 10 | \$0.002302 | \$0.000230 | 6,163.7 | 12,795.5 | 40.0% | 4/0/6 | — |
| `cache_route` | 17 | \$0.002945 | \$0.000173 | 1,735.4 | 4,858.8 | 29.41% | 5/11/1 | **4.9 / 5.0** |

**200-Question Threshold Sweep (`eval/questions.jsonl`):**

| Threshold | Hits | Wrong Hits | Hit Rate | Wrong-Hit Rate |
|---:|---:|---:|---:|---:|
| `0.85` | 65 | 20 | 32.50% | 30.77% |
| `0.88` | 56 | 13 | 28.00% | 23.21% |
| `0.90` | 51 | 8 | 25.50% | 15.69% |
| `0.92` | 43 | 7 | 21.50% | 16.28% |
| `0.95` | 21 | 1 | 10.50% | 4.76% |

![Threshold vs Hit & Wrong-Hit Rate](eval/results/threshold_vs_hit_error.png)
![True Hits vs Wrong Hits](eval/results/threshold_true_vs_wrong_hits.png)

## What We Learned
- **Threshold calibration matters:** With `all-MiniLM-L6-v2`, rewordings like *"What is machine learning?"* vs. *"Define machine learning."* score `0.9094`. Starting at `0.92` missed valid rewordings; tuning to `0.90` pushed hit rate above `25%` (`25.50%` on the 200-question set, `<50 ms` on cache hits).
- **Escalation prevents quality drops:** Routing simple queries to the small model (`openai/gpt-oss-20b`) and escalating unsure answers to `openai/gpt-oss-120b` achieved a **53.7% lower average cost per request** (`$0.000173` vs `$0.000374`) while keeping answer quality at **4.9 / 5.0**.
- **Versioned cache keys:** Including `collection_id` and `doc_version` (bumped on every PDF upload) prevents stale cache hits after document updates.

## Tests

```powershell
pytest -v
```
