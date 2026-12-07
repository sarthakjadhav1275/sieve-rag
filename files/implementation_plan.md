# Implementation Plan: SmartRAG

Total time: about 4 weeks. Work in phases. Do not start a phase until the "Done when" check passes.

---

## Phase 0: Setup (half a day)

**Tasks**
- Create repo and virtual environment.
- Install: `fastapi uvicorn sentence-transformers faiss-cpu pypdf anthropic pyyaml streamlit pandas numpy python-dotenv pytest`
- Create the folder structure from `architecture.md`.
- Add `.env` (API key) and `.gitignore`.
- Create `config.yaml`.

**Done when:** `uvicorn app.main:app` starts and `/health` returns OK.

---

## Phase 1: Basic RAG + logging (Week 1)

**Tasks**
1. `ingest.py`: read PDF, split into chunks with overlap, embed, save to FAISS and SQLite `chunks` table.
2. `retriever.py`: embed question, return top-k chunks.
3. `llm.py`: call a model, return answer plus input and output tokens, compute cost from config prices.
4. `pipeline.py`: retrieve, build prompt, call the large model, return the answer with sources.
5. `logger.py`: write one `request_logs` row per request (tokens, cost, latency, model).
6. Routes: `/collections`, upload, `/ask`.

**Prompt template (starter)**
```
Answer the question using only the context below.
If the answer is not in the context, say "I don't know based on the documents."

Context:
{chunks}

Question: {question}
```

**Done when:** you upload a PDF, ask 5 questions, get correct answers with sources, and see 5 rows in `request_logs` with real cost and latency.

---

## Phase 2: Semantic cache (Week 2)

**Tasks**
1. Build `cache.py` with two functions:
   - `lookup(question_vec, collection_id, doc_version)` returns entry or None
   - `store(question, question_vec, answer, sources, ...)`
2. Use a separate FAISS `IndexFlatIP` for question vectors. Normalize vectors so inner product equals cosine similarity.
3. Check all hit rules: similarity, collection, doc_version, TTL.
4. Bump `doc_version` when a document is uploaded.
5. Add `cache.enabled` switch in config.
6. Log `cache_hit` and `similarity`.

**Core idea (sketch)**
```python
def lookup(qvec, collection_id, doc_version):
    scores, ids = index.search(qvec.reshape(1, -1), 3)
    for score, id_ in zip(scores[0], ids[0]):
        if id_ == -1 or score < THRESHOLD:
            continue
        entry = db.get_cache_entry(id_)
        if (entry.collection_id == collection_id
                and entry.doc_version == doc_version
                and entry.expires_at > now()):
            return entry, score
    return None, None
```

**Tests to write**
- Same question twice gives a hit.
- Reworded question gives a hit.
- Different question gives a miss.
- After a new upload, old entries give a miss.

**Done when:** ask "What is machine learning?" then "Define machine learning." and the second is a cache hit in under 200 ms with no LLM call logged.

---

## Phase 3: Router (Week 3, first half)

**Tasks**
1. `router.py` v1 with rules (see `architecture.md`).
2. Return `route` = `small` or `large` plus a short reason.
3. Wire into `pipeline.py` using the `routing.enabled` switch. If off, always use large.
4. Add escalation: if the small answer says "I don't know" or is empty, call large and set `escalated = 1`.
5. Log `route`, `model`, `escalated`.

**Done when:** a mix of 20 easy and hard questions shows both models being used, and escalation works on a test case.

---

## Phase 4: Dashboard (Week 3, second half)

**Tasks**
1. Add `GET /stats` or read SQLite directly from Streamlit.
2. Build the 6 panels listed in `architecture.md`.
3. Add a filter for `mode` (baseline / cache / cache_route) so you can compare runs.

**Done when:** you run 50 requests and every panel shows correct numbers. Cross-check cost with a manual calculation for 3 requests.

---

## Phase 5: Evaluation (Week 4)

**Tasks**
1. **Build the test set** (`eval/questions.jsonl`, 200 questions):
   - About 140 unique questions (easy, medium, hard mix)
   - About 60 rewordings of earlier ones
   - Use 3 to 5 PDFs on one topic (for example, ML textbook chapters)
2. **Write `run_eval.py`:**
   - Takes `--mode baseline | cache | cache_route`
   - Clears the cache before each run
   - Sends all questions in the same order
   - Tags logs with `mode`
3. **Write `judge.py`:**
   - For each question, compare the answer to the baseline answer
   - Ask a judge model to score 1 to 5 for correctness and completeness
   - Use a different model than the one that wrote the answers if possible
4. **Tune the threshold:** try 0.85, 0.88, 0.90, 0.92, 0.95. Plot hit rate against wrong-hit rate. Pick the best.
5. **Manual checks:** read 30 judged answers and 50 cache hits yourself.
6. **Results table:** cost per request, avg latency, p95 latency, hit rate, quality score, for all 3 modes.

**Done when:** you have a results table and at least 2 charts saved in `eval/results/`.

---

## Phase 6: Polish (Week 4)

**Tasks**
- README with: problem, architecture diagram, how to run, results table, charts, what you learned.
- `docker-compose.yml` to run API and dashboard.
- Record a 2-minute demo video or GIF.
- Write the resume line using **real** numbers.
- Short blog post (optional but strong).

---

## Weekly checklist

| Week | You should have |
|---|---|
| 1 | Working RAG with logs |
| 2 | Cache with tests |
| 3 | Router plus dashboard |
| 4 | Eval results, README, demo |

---

## Optional upgrades (after the MVP)

1. Learned router (logistic regression on question embeddings).
2. Redis as the cache store.
3. Streaming responses.
4. Hybrid retrieval (BM25 plus vectors).
5. Cache warm-up from past logs.
6. Per-route quality dashboard.

---

## Common mistakes to avoid

- Skipping logging early. You need the "before" numbers.
- Guessing the threshold instead of measuring it.
- Forgetting to clear the cache between eval runs.
- Using wrong prices, which makes all cost results wrong.
- Writing resume numbers before running the evaluation.
- Testing on only easy questions, which makes the router look better than it is.
