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
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    -- English text gets stemming; Malayalam has no Postgres dictionary, so it
    -- is indexed with the 'simple' config (lower-cased tokens, no stemming).
    fts tsvector GENERATED ALWAYS AS (
        to_tsvector(
            CASE WHEN lang = 'en' THEN 'english'::regconfig ELSE 'simple'::regconfig END,
            coalesce(title, '') || ' ' || coalesce(section, '') || ' ' || text
        )
    ) STORED,
    UNIQUE (doc_id, chunk_index)
);

CREATE INDEX IF NOT EXISTS chunks_embedding_hnsw
    ON chunks USING hnsw (embedding vector_cosine_ops);

CREATE INDEX IF NOT EXISTS chunks_fts_gin
    ON chunks USING gin (fts);

CREATE INDEX IF NOT EXISTS chunks_doc_id
    ON chunks (doc_id);
