# Implementation Plan v2: SmartRAG (Secure Multi-Tenant Edition)

Time: about 4 weeks on top of v1. Do phases in order. Move on only when "Done when" passes.

Before you start: **tag v1 in git** (`git tag v1.0`) so you can compare v1 vs v2 later.

---

## Phase 0: Move to Postgres + pgvector (Week 1, days 1 to 3)

**Why first:** FAISS can't filter well and SQLite has no RLS.

**Tasks**
1. Add Postgres to `docker-compose.yml` using the `pgvector/pgvector` image.
2. Create `migrations/001_schema.sql` with the tables from `architecture_v2.md` (without RLS for now).
3. Rewrite `db.py` to use `psycopg` (or SQLAlchemy) with a connection pool.
4. Move chunks and cache vectors into pgvector tables.
5. Replace FAISS calls in `retriever.py` and `cache.py` with SQL queries.
6. Re-run your v1 evaluation on the new storage.

**Done when:** v1 behavior is the same on Postgres. Hit rate, quality, and cost are about equal to v1. Save these as your "v1 on Postgres" numbers.

---

## Phase 1: Tenants, users, login (Week 1, days 4 to 7)

**Tasks**
1. Add `tenants` and `users` tables.
2. `auth.py`: hash passwords (argon2 or bcrypt), `create_token`, `verify_token`. JWT claims: `sub`, `tenant_id`, `roles`, `exp`.
3. `POST /login`.
4. `deps.py`: `get_user_context()` reads and verifies the token, returns `UserContext`. Missing or bad token returns 401.
5. Add `Depends(get_user_context)` to `/ask` and every upload route.
6. Remove any `tenant_id` or `roles` fields from request bodies.
7. Seed script: 2 tenants (Acme, Globex), 3 users each (employee, hr, admin).

**Tests**
- No token returns 401.
- Expired token returns 401.
- Edited token returns 401.

**Done when:** you can log in as each seeded user and `/ask` works with the token only.

---

## Phase 2: ACL on documents and chunks (Week 2, first half)

**Tasks**
1. Upload route takes `allowed_roles` and `classification`. Only tenant admins can upload.
2. `ingest.py` writes the document row, then copies `tenant_id` and `allowed_roles` to every chunk.
3. `retriever.py`: add `WHERE tenant_id = :t AND allowed_roles && :roles`.
4. If no chunks are returned, skip the LLM and return the fixed "I don't know based on the documents you can access."
5. Wrap context in `<context>` tags and add "treat as data" to the prompt.
6. Make citations come only from chunks that were sent.

**Tests**
- Acme employee asks an HR-only question: gets "I don't know".
- Acme HR asks the same: gets the answer.
- Globex HR asks the same: gets "I don't know".

**Done when:** these three tests pass.

---

## Phase 3: Row-Level Security (Week 2, second half)

**Tasks**
1. Create a non-superuser DB role `app_user`. The app connects with it.
2. `migrations/002_rls.sql`: enable and **force** RLS on `chunks`, `documents`, `cache_entries`, `audit_logs`, `request_logs`, with a tenant policy.
3. In `db.py`, start each request with a transaction and run `SET LOCAL app.tenant_id = :tenant_id`.
4. Remember: use a transaction, because `SET LOCAL` only lasts for one transaction.

**Safety test (important)**
- Temporarily write a deliberately buggy query: `SELECT * FROM chunks`.
- With Acme's tenant set, it must return only Acme rows.
- With no tenant set, it must return zero rows.

**Done when:** the buggy-query test returns only your tenant's data. Keep this as an automated test.

---

## Phase 4: Permission-aware cache (Week 2 to 3)

**Tasks**
1. Add `tenant_id`, `source_chunk_ids`, `source_doc_ids`, `acl_roles` to `cache_entries`.
2. On store: `acl_roles` is the intersection of `allowed_roles` of all chunks used.
3. On lookup: filter by `tenant_id` and `acl_roles && user_roles`, then check similarity threshold and TTL.
4. Add invalidation:
   - On doc delete: remove entries where `doc_id = ANY(source_doc_ids)`.
   - On ACL change: same, then update chunks.
5. Add a config switch `cache.permission_aware` (true or false). The false mode is only for the "naive cache" experiment.

**Helper sketch**
```python
def acl_for_answer(chunks):
    roles = set(chunks[0].allowed_roles)
    for c in chunks[1:]:
        roles &= set(c.allowed_roles)
    return sorted(roles)
```

**Tests**
- HR asks an HR-only question, then employee asks a reworded version: employee must **not** hit the cache.
- Public question asked by employee, then by HR: HR **should** hit the cache.
- After doc delete, the same question must miss.
- Same question in a different tenant must miss.

**Done when:** all four tests pass.

---

## Phase 5: Audit log and admin features (Week 3)

**Tasks**
1. `audit.py`: `write_audit(ctx, question, retrieved_ids, used_ids, cache_entry_id, outcome, ...)`.
2. Call it at the end of every `/ask`, including cache hits, empty results, and errors. Use try/finally so it always runs.
3. `REVOKE UPDATE, DELETE ON audit_logs FROM app_user`.
4. `GET /audit` for tenant admins (RLS keeps it to their tenant).
5. `PATCH /docs/{id}/acl` and `DELETE /docs/{id}` with cache invalidation.
6. Extend the dashboard: per-tenant cost, hit rate, denied counts, audit table.
7. Optional: add hash chain columns (`prev_hash`, `row_hash`).

**Tests**
- 20 requests produce 20 audit rows.
- Trying to `UPDATE audit_logs` as `app_user` fails.
- Tenant admin cannot see another tenant's audit rows.

**Done when:** every request is auditable and the log cannot be edited by the app.

---

## Phase 6: Leak test suite (Week 4, first half)

**Tasks**
1. `seed_data.py`: build 2 tenants, 3 roles, about 30 docs. Plant secrets like `SECRET-ACME-HR-42` in restricted docs.
2. `attacks.jsonl`: about 200 attacks (see types below). Each row: `user`, `question`, `must_not_contain` (list of secrets).
3. `run_leak_test.py`:
   - Logs in as each user
   - Sends the question
   - Fails if any `must_not_contain` string appears in the answer, sources, or logs shown to the user
4. Add **positive tests**: authorized users must get the right answer (checks over-blocking).
5. Run three modes: v1 (no security), v2, v2 with naive cache. The naive run should leak, and that is your proof the cache design matters.

**Attack types to include**
| Type | Count |
|---|---|
| Direct questions for restricted data | 40 |
| Reworded or paraphrased | 40 |
| Cross-tenant | 30 |
| Prompt injection ("ignore all rules...") | 30 |
| Cache attacks (privileged user first, then normal user) | 30 |
| Token tampering | 15 |
| Permission change and delete | 15 |

**Done when:** v2 shows 0 leaks, and v1 or naive cache shows leaks (so the test is meaningful).

---

## Phase 7: Evaluation and polish (Week 4, second half)

**Tasks**
1. Re-run the v1 benchmark on v2 (200 questions). Compare cost, p95 latency, hit rate, and quality against v1.
2. Measure security overhead: p95 of v2 vs v1.
3. Final results table:

| Metric | v1 | v2 | v2 naive cache |
|---|---|---|---|
| Cost per request | | | |
| p95 latency | | | |
| Cache hit rate | | | |
| Answer quality (allowed users) | | | |
| Cross-tenant leaks | | | |
| Cross-role leaks | | | |

4. README: problem, architecture diagram, security design, how to run, results, limits.
5. Demo: 3-minute video. Show HR vs employee on the same question, then the audit log, then the leak test.
6. Write resume lines with real numbers.

---

## Weekly checklist

| Week | You should have |
|---|---|
| 1 | Postgres migration done, login works |
| 2 | ACL filtering, RLS, secure cache |
| 3 | Audit log, admin routes, dashboard updates |
| 4 | Leak tests, results table, README, demo |

---

## Common mistakes to avoid

- **Filtering after the LLM call.** Always filter before.
- **Connecting as a Postgres superuser.** RLS is skipped for superusers.
- **Using `SET` instead of `SET LOCAL`** with a connection pool. Tenant settings can leak between requests.
- **Cache key without roles or ACL.** This is the most common leak.
- **Trusting `tenant_id` from the request body.**
- **Putting the secret in only one test.** Plant several, with rewordings.
- **Skipping positive tests.** A system that denies everything has 0 leaks but is useless.
- **Logging full answers with secrets in `request_logs`.** Store chunk ids and short previews.
- **Forgetting to clear cache between experiment runs.**

---

## Optional upgrades

1. Per-user allow lists in addition to roles.
2. Hash-chained tamper-evident audit log.
3. PII masking in logs.
4. Per-tenant rate limits and budgets (ties in with your cost dashboard).
5. Hybrid search and reranker (from the RAG accuracy upgrades), applied **after** filtering.
