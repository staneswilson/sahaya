-- Sahaya schema. Safe to run repeatedly.

CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS chunks (
    id              BIGSERIAL PRIMARY KEY,
    doc_id          TEXT        NOT NULL,
    chunk_index     INTEGER     NOT NULL,
    text            TEXT        NOT NULL,
    embedding       vector(1024) NOT NULL,
    lang            TEXT        NOT NULL CHECK (lang IN ('en', 'ml')),
    source_url      TEXT        NOT NULL,
    title           TEXT        NOT NULL,
    section         TEXT,
    publisher       TEXT,
    published_date  DATE,
    retrieved_at    TIMESTAMPTZ,
    hazards         TEXT[]      NOT NULL DEFAULT '{}',
    superseded_at   TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    -- English text gets stemming; Malayalam has no Postgres dictionary, so it
    -- is indexed with the 'simple' config (lower-cased tokens, no stemming).
    fts tsvector GENERATED ALWAYS AS (
        to_tsvector(
            CASE WHEN lang = 'en' THEN 'english'::regconfig ELSE 'simple'::regconfig END,
            coalesce(title, '') || ' ' || coalesce(section, '') || ' ' || text
        )
    ) STORED
);

-- Allow historical superseded rows while keeping active (doc_id, chunk_index) unique.
ALTER TABLE chunks ADD COLUMN IF NOT EXISTS superseded_at TIMESTAMPTZ;
-- SHA-256 of the whole source text, so an unchanged re-fetch is not re-embedded.
ALTER TABLE chunks ADD COLUMN IF NOT EXISTS content_sha256 TEXT;
ALTER TABLE chunks DROP CONSTRAINT IF EXISTS chunks_doc_id_chunk_index_key;

CREATE UNIQUE INDEX IF NOT EXISTS chunks_active_uidx
    ON chunks (doc_id, chunk_index)
    WHERE superseded_at IS NULL;

CREATE INDEX IF NOT EXISTS chunks_embedding_hnsw
    ON chunks USING hnsw (embedding vector_cosine_ops)
    WHERE superseded_at IS NULL;

CREATE INDEX IF NOT EXISTS chunks_fts_gin
    ON chunks USING gin (fts)
    WHERE superseded_at IS NULL;

CREATE INDEX IF NOT EXISTS chunks_doc_id
    ON chunks (doc_id);

-- Phase 2 (Week 6): Opt-in user memory with strict key allowlist and 90-day expiry.
CREATE TABLE IF NOT EXISTS user_consent (
    user_id     TEXT        PRIMARY KEY,
    consented   BOOLEAN     NOT NULL,
    asked_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS user_memory (
    id          BIGSERIAL    PRIMARY KEY,
    user_id     TEXT         NOT NULL,
    key         TEXT         NOT NULL CHECK (key IN ('district', 'lang', 'household_needs')),
    value       TEXT         NOT NULL,
    embedding   vector(1024) NOT NULL,
    consent     BOOLEAN      NOT NULL DEFAULT true CHECK (consent = true),
    updated_at  TIMESTAMPTZ  NOT NULL DEFAULT now(),
    expires_at  TIMESTAMPTZ  NOT NULL DEFAULT (now() + interval '90 days'),
    UNIQUE (user_id, key, value)
);

CREATE INDEX IF NOT EXISTS user_memory_user_expires_idx
    ON user_memory (user_id, expires_at);

-- Phase 2 (Week 8): Anonymized query telemetry for the volunteer GraphQL dashboard.
-- Never stores user_id, IP addresses, or personal data.
CREATE TABLE IF NOT EXISTS query_logs (
    id            BIGSERIAL   PRIMARY KEY,
    question_norm TEXT        NOT NULL,
    lang          TEXT        NOT NULL CHECK (lang IN ('en', 'ml')),
    intent        TEXT,
    district      TEXT,
    refused       BOOLEAN     NOT NULL,
    tools_used    TEXT[]      NOT NULL DEFAULT '{}',
    latency_ms    INTEGER     NOT NULL DEFAULT 0,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS query_logs_created_at_idx
    ON query_logs (created_at DESC);

-- Live-data caches in Postgres (LIVE_DATA_BACKEND=postgres, used on Render where
-- services share no disk or bucket). One current row per feed, same JSON shape as
-- data/live/<name>.json; the Go ingester writes through /internal/live/<name>.
CREATE TABLE IF NOT EXISTS live_feeds (
    name        TEXT        PRIMARY KEY,
    payload     JSONB       NOT NULL,
    fetched_at  TIMESTAMPTZ NOT NULL,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Timestamped raw copies of every fetched source, never deleted. Identical bytes
-- are stored once (the ingester checks the last digest before uploading).
CREATE TABLE IF NOT EXISTS raw_snapshots (
    id          BIGSERIAL   PRIMARY KEY,
    name        TEXT        NOT NULL,
    fetched_at  TIMESTAMPTZ NOT NULL,
    ext         TEXT        NOT NULL,
    sha256      TEXT        NOT NULL,
    content     BYTEA       NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS raw_snapshots_name_fetched_idx
    ON raw_snapshots (name, fetched_at DESC);
