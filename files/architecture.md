# Architecture: SmartRAG

## 1. Big picture

```
                    ┌──────────────┐
                    │   Client     │  (chat page / curl)
                    └──────┬───────┘
                           │ POST /ask
                    ┌──────▼───────┐
                    │   FastAPI    │
                    └──────┬───────┘
                           │
              ┌────────────▼────────────┐
              │ 1. Embed question       │  sentence-transformers
              └────────────┬────────────┘
                           │
              ┌────────────▼────────────┐
              │ 2. Semantic cache lookup│  FAISS + SQLite
              └─────┬─────────────┬─────┘
                HIT │             │ MISS
                    │   ┌─────────▼─────────┐
                    │   │ 3. Retrieve chunks│  FAISS (docs index)
                    │   └─────────┬─────────┘
                    │   ┌─────────▼─────────┐
                    │   │ 4. Router         │  rules (v1) / classifier (v2)
                    │   └───┬───────────┬───┘
                    │  easy │           │ hard
                    │   ┌───▼───┐   ┌───▼───┐
                    │   │ Small │   │ Large │
                    │   │  LLM  │   │  LLM  │
                    │   └───┬───┘   └───┬───┘
                    │       └─────┬─────┘
                    │   ┌─────────▼─────────┐
                    │   │ 5. Save to cache  │
                    │   └─────────┬─────────┘
                    │             │
              ┌─────▼─────────────▼─────┐
              │ 6. Log request (SQLite) │
              └────────────┬────────────┘
                           │
                    ┌──────▼───────┐        ┌────────────────┐
                    │ Return answer│        │ Streamlit      │
                    └──────────────┘        │ dashboard      │◄── reads SQLite
                                            └────────────────┘
```

## 2. Components

| Component | Job | Tech |
|---|---|---|
| **API** | Endpoints for upload, ask, stats | FastAPI |
| **Ingestion** | PDF to text to chunks to embeddings | pypdf, sentence-transformers |
| **Doc index** | Find chunks relevant to a question | FAISS |
| **Semantic cache** | Find similar past questions, return saved answer | FAISS (query vectors) + SQLite (answers) |
| **Router** | Pick small or large model | Rules first, classifier later |
| **LLM client** | Call small/large model, count tokens, compute cost | Anthropic SDK |
| **Logger** | Save one row per request | SQLite |
| **Dashboard** | Charts for cost, latency, hits, model split | Streamlit |
| **Evaluator** | Run test set in 3 modes, judge quality | Python script |

## 3. Request flow (step by step)

1. Client sends `POST /ask` with `question` and `collection_id`.
2. Start timer.
3. Embed the question (one vector).
4. **Cache lookup** (if cache is enabled):
   - Find the nearest saved question.
   - HIT if: similarity >= threshold AND same `collection_id` AND same `doc_version` AND not expired.
   - On HIT: return saved answer, log it, stop.
5. **Retrieve** top-k chunks (k = 4) from the doc index.
6. **Route** (if routing is enabled): choose small or large model. Otherwise always large.
7. **Generate** the answer with the chosen model using the question plus chunks.
8. **Escalate** (optional): if small model says it is not sure, call the large model.
9. Save question vector + answer to the cache.
10. Stop timer, compute cost, write log row.
11. Return answer, sources, and metadata (`cache_hit`, `model`, `cost`, `latency_ms`).

## 4. Router design

### v1: Rules (start here)
Score the question; send to **large** if any of these is true:

- Longer than about 30 words
- Contains words like: compare, difference, why, explain how, pros and cons, step by step
- Has more than one question mark
- Retrieved chunks are many and long (big context)

Otherwise send to **small**.

### v2: Learned classifier (later)
1. Take 300+ questions.
2. Answer them with both models, and let a judge decide whether small was good enough.
3. Train logistic regression on question embeddings with label `small_ok` (1 or 0).
4. Route to small only if `P(small_ok) > 0.8`.

### Safety net
If the small model's answer contains "I don't know" or "not in the context", retry with the large model.

## 5. Cache design

### Entry fields
| Field | Meaning |
|---|---|
| `id` | row id (also the FAISS vector id) |
| `question` | original question text |
| `answer` | saved answer |
| `sources` | chunk ids used |
| `collection_id` | which document set |
| `doc_version` | version of that set when answer was made |
| `model` | model that wrote the answer |
| `created_at`, `expires_at` | for TTL |
| `hit_count` | how often reused |

### Rules
- Use cosine similarity on normalized vectors (FAISS `IndexFlatIP`).
- Start threshold at **0.92**. Tune it on the test set.
- When a document is added or removed, bump `doc_version` so old entries stop matching.
- Default TTL: 7 days.

## 6. Data model (SQLite)

```sql
CREATE TABLE collections (
  id TEXT PRIMARY KEY,
  doc_version INTEGER DEFAULT 1,
  created_at TIMESTAMP
);

CREATE TABLE documents (
  id TEXT PRIMARY KEY,
  collection_id TEXT,
  filename TEXT,
  created_at TIMESTAMP
);

CREATE TABLE chunks (
  id INTEGER PRIMARY KEY,   -- also FAISS id
  document_id TEXT,
  text TEXT,
  page INTEGER
);

CREATE TABLE cache_entries (
  id INTEGER PRIMARY KEY,   -- also FAISS id
  question TEXT,
  answer TEXT,
  sources TEXT,
  collection_id TEXT,
  doc_version INTEGER,
  model TEXT,
  created_at TIMESTAMP,
  expires_at TIMESTAMP,
  hit_count INTEGER DEFAULT 0
);

CREATE TABLE request_logs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TIMESTAMP,
  question TEXT,
  collection_id TEXT,
  cache_hit INTEGER,
  similarity REAL,
  route TEXT,               -- 'small' | 'large' | 'cache'
  model TEXT,
  input_tokens INTEGER,
  output_tokens INTEGER,
  cost_usd REAL,
  latency_ms INTEGER,
  escalated INTEGER DEFAULT 0,
  mode TEXT                 -- 'baseline' | 'cache' | 'cache_route'
);
```

## 7. API

| Method | Path | Purpose |
|---|---|---|
| POST | `/collections` | Create a document collection |
| POST | `/collections/{id}/documents` | Upload a PDF (bumps `doc_version`) |
| POST | `/ask` | Ask a question |
| GET | `/stats` | Totals and percentiles for the dashboard |
| POST | `/cache/clear` | Clear the cache |
| GET | `/health` | Health check |

### `/ask` request
```json
{ "collection_id": "c1", "question": "What is supervised learning?" }
```

### `/ask` response
```json
{
  "answer": "...",
  "sources": [{"doc": "ml.pdf", "page": 3}],
  "meta": {
    "cache_hit": false,
    "route": "small",
    "model": "claude-haiku-5-5",
    "cost_usd": 0.0004,
    "latency_ms": 1180
  }
}
```

## 8. Config (`config.yaml`)

```yaml
embedding_model: sentence-transformers/all-MiniLM-L6-v2
chunk_size: 500          # words or tokens, pick one and keep it
chunk_overlap: 80
top_k: 4

cache:
  enabled: true
  threshold: 0.92
  ttl_days: 7

routing:
  enabled: true
  mode: rules            # rules | classifier
  escalate_on_unsure: true

models:
  small: claude-haiku-5-5
  large: claude-sonnet-5-5

# Fill from the official pricing page (USD per 1M tokens)
pricing:
  small: { input: 0.0, output: 0.0 }
  large: { input: 0.0, output: 0.0 }
```

Set the real prices before running experiments, or cost numbers will be wrong.

## 9. Folder structure

```
smartrag/
├── app/
│   ├── main.py            # FastAPI app and routes
│   ├── config.py          # loads config.yaml
│   ├── db.py              # SQLite helpers
│   ├── ingest.py          # PDF to chunks to embeddings
│   ├── embeddings.py      # embed() with the sentence-transformers model
│   ├── retriever.py       # FAISS doc index
│   ├── cache.py           # semantic cache
│   ├── router.py          # small vs large decision
│   ├── llm.py             # model calls, tokens, cost
│   ├── pipeline.py        # the full /ask flow
│   └── logger.py          # write request_logs
├── dashboard/
│   └── app.py             # Streamlit
├── eval/
│   ├── questions.jsonl    # 200 test questions
│   ├── run_eval.py        # runs 3 modes
│   ├── judge.py           # LLM-as-judge scoring
│   └── results/           # CSVs and charts
├── data/                  # PDFs, FAISS files, smartrag.db
├── tests/
├── config.yaml
├── requirements.txt
├── docker-compose.yml
└── README.md
```

## 10. Dashboard panels

1. Total requests, total cost, average cost per request
2. Cost over time (line)
3. Latency p50 / p95 (cache hit vs miss)
4. Cache hit rate over time
5. Small vs large vs cache split (pie or bar)
6. Table of the slowest and most expensive requests

## 11. Correctness and safety checklist

- [ ] Cache key includes `collection_id` and `doc_version`
- [ ] Cache entries expire
- [ ] Similarity threshold is tuned, not guessed
- [ ] Prices come from config
- [ ] API keys are in `.env`, never in git
- [ ] Router escalation exists for unsure small-model answers
- [ ] Eval uses a fixed seed and the same questions in every mode
