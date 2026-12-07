# PRD: SmartRAG
**A RAG service with semantic caching, cost-aware model routing, and a cost/latency dashboard**

---

## 1. Problem

A normal RAG app sends every question to a big, expensive LLM.

- The same question is asked again and again (in different words).
- Easy questions don't need a big model.
- Nobody can see how much each request costs or how slow it is.

At scale, this makes a RAG product too expensive and too slow.

## 2. Goal

Build a RAG service that is **cheaper and faster** than a plain RAG app, **without making answers worse**, and **prove it with numbers**.

### Target results (to be measured, not promised)
| Metric | Target vs baseline |
|---|---|
| Cost per request | at least 40% lower |
| p95 latency | at least 30% lower |
| Answer quality | within 3 points of baseline |
| Cache hit rate (on test set with repeats) | 25%+ |
| Wrong cache answers | under 2% of hits |

## 3. Non-goals (what we will NOT do)

- No user login system or multi-tenant billing.
- No fine-tuning of models.
- No fancy frontend. A simple chat page is enough.
- No support for images or audio.
- No production cloud deployment (Docker on a laptop is enough).

## 4. Users

| User | What they want |
|---|---|
| **End user** | Upload PDFs, ask questions, get good answers fast |
| **Developer / admin (you)** | See cost, latency, cache hits, and model usage; tune settings |
| **Recruiter / reviewer** | See clear before/after results |

## 5. Features

### Must have (MVP)
| ID | Feature | Done when |
|---|---|---|
| F1 | Upload PDF | PDF is saved, split into chunks, embedded, and indexed |
| F2 | Ask a question | System retrieves top chunks and returns an answer with sources |
| F3 | Semantic cache | A reworded repeat question returns the saved answer, no LLM call |
| F4 | Model router | Easy question goes to small model, hard one goes to large model |
| F5 | Request logging | Every request saves cost, tokens, latency, model, cache hit/miss |
| F6 | Dashboard | Shows cost, p50/p95 latency, hit rate, small vs large split |
| F7 | Config switches | Cache on/off and routing on/off through settings (needed for experiments) |
| F8 | Evaluation script | Runs the test set in 3 modes and prints a results table |

### Should have
| ID | Feature |
|---|---|
| F9 | Cache expiry (TTL) and auto-clear when documents change |
| F10 | Escalation: if the small model is unsure, retry with the large model |
| F11 | Simple chat web page |

### Nice to have
| ID | Feature |
|---|---|
| F12 | Learned router (small classifier instead of rules) |
| F13 | Streaming answers |
| F14 | Redis as the cache store |

## 6. Cache correctness rules (important)

A cache hit is allowed only if **all** of these are true:

1. Question similarity is above the threshold (start at 0.92, tune it).
2. The document set version is the same as when the answer was saved.
3. The entry has not expired.
4. The same document collection was used.

## 7. Non-functional requirements

- **Latency:** cache hit answers in under 200 ms.
- **Accuracy:** quality drop vs baseline is 3 points or less.
- **Reproducible:** one command runs the full evaluation.
- **Config-driven:** model names, prices, and thresholds live in a config file, not in code.
- **Observable:** every request has a log row.

## 8. Success metrics and how we measure them

| Metric | How |
|---|---|
| Cost per request | tokens x price from config, logged per request |
| Latency (avg, p95) | timer around the whole request |
| Cache hit rate | hits / total requests |
| Answer quality | LLM-as-judge score (1-5) against baseline answers on 200 questions, plus manual check of 30 |
| Wrong cache hits | manual check of 50 random hits |

## 9. Evaluation plan

Three runs on the same 200 questions (include about 30% rewordings of earlier questions):

| Run | Cache | Routing |
|---|---|---|
| Baseline | Off | Large model only |
| Run 1 | On | Large model only |
| Run 2 | On | Small + large |

## 10. Risks

| Risk | What to do |
|---|---|
| Threshold too low gives wrong answers from cache | Tune on test set, plot hit rate vs error rate |
| Router sends hard questions to small model | Add escalation (F10), check quality per route |
| Judge model is biased | Use a different model as judge and manually check a sample |
| API cost during testing | Use a small test set first, cache eval results |
| Stale answers after document change | Document version in cache key plus TTL |

## 11. Milestones

| Week | Milestone |
|---|---|
| 1 | Basic RAG works, logging works |
| 2 | Semantic cache works |
| 3 | Router works, dashboard works |
| 4 | Evaluation, README, resume line with real numbers |

## 12. Resume line (fill with real numbers only)

> Built SmartRAG, a RAG service with semantic caching and cost-aware model routing; cut LLM cost by **X%** and p95 latency by **Y%** on a 200-question benchmark with answer quality within **Z%** of baseline.
