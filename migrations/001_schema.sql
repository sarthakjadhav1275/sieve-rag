CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS tenants (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
  id TEXT PRIMARY KEY,
  tenant_id TEXT REFERENCES tenants(id),
  email TEXT UNIQUE NOT NULL,
  password_hash TEXT NOT NULL,
  roles TEXT[] NOT NULL,
  active BOOLEAN DEFAULT TRUE
);

CREATE TABLE IF NOT EXISTS collections (
  id TEXT PRIMARY KEY,
  tenant_id TEXT DEFAULT 'default',
  doc_version INTEGER DEFAULT 1,
  created_at TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS documents (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL DEFAULT 'default',
  collection_id TEXT,
  filename TEXT,
  classification TEXT DEFAULT 'internal',
  allowed_roles TEXT[] NOT NULL DEFAULT ARRAY['employee', 'hr', 'admin'],
  acl_version INT DEFAULT 1,
  created_at TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS chunks (
  id BIGSERIAL PRIMARY KEY,
  tenant_id TEXT NOT NULL DEFAULT 'default',
  doc_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  allowed_roles TEXT[] NOT NULL DEFAULT ARRAY['employee', 'hr', 'admin'],
  text TEXT,
  page INT,
  embedding vector(384)
);
CREATE INDEX IF NOT EXISTS chunks_tenant_idx ON chunks (tenant_id);
CREATE INDEX IF NOT EXISTS chunks_roles_idx  ON chunks USING GIN (allowed_roles);
CREATE INDEX IF NOT EXISTS chunks_vec_idx    ON chunks USING hnsw (embedding vector_cosine_ops);

CREATE TABLE IF NOT EXISTS cache_entries (
  id BIGSERIAL PRIMARY KEY,
  tenant_id TEXT NOT NULL DEFAULT 'default',
  collection_id TEXT DEFAULT 'default',
  doc_version INT DEFAULT 1,
  question TEXT,
  answer TEXT,
  sources JSONB DEFAULT '[]'::jsonb,
  embedding vector(384),
  source_chunk_ids BIGINT[],
  source_doc_ids TEXT[],
  acl_roles TEXT[] NOT NULL DEFAULT ARRAY['employee', 'hr', 'admin'],
  model TEXT,
  created_at TIMESTAMPTZ DEFAULT now(),
  expires_at TIMESTAMPTZ,
  hit_count INT DEFAULT 0
);
CREATE INDEX IF NOT EXISTS cache_tenant_idx ON cache_entries (tenant_id);
CREATE INDEX IF NOT EXISTS cache_vec_idx    ON cache_entries USING hnsw (embedding vector_cosine_ops);

CREATE TABLE IF NOT EXISTS request_logs (
  id BIGSERIAL PRIMARY KEY,
  ts TIMESTAMPTZ DEFAULT now(),
  tenant_id TEXT DEFAULT 'default',
  user_id TEXT,
  question TEXT,
  collection_id TEXT,
  cache_hit BOOLEAN,
  similarity REAL,
  route TEXT,
  model TEXT,
  input_tokens INT,
  output_tokens INT,
  cost_usd REAL,
  latency_ms INT,
  escalated BOOLEAN DEFAULT FALSE,
  mode TEXT
);

CREATE TABLE IF NOT EXISTS audit_logs (
  id BIGSERIAL PRIMARY KEY,
  ts TIMESTAMPTZ DEFAULT now(),
  tenant_id TEXT NOT NULL,
  user_id TEXT NOT NULL,
  roles TEXT[],
  question TEXT,
  cache_hit BOOLEAN,
  retrieved_chunk_ids BIGINT[],
  used_chunk_ids BIGINT[],
  cache_entry_id BIGINT,
  answer_preview TEXT,
  model TEXT,
  outcome TEXT
);
