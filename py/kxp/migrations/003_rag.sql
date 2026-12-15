-- Lesson 6: the knowledge base. Documents are split into chunks; each chunk has
-- BOTH a full-text index (exact words, tickers, numbers) and an embedding
-- (meaning). Hybrid search uses both.
-- Needs the pgvector extension (see LESSON-06.md setup).

CREATE TABLE documents (
    doc_id        BIGSERIAL PRIMARY KEY,
    source_type   TEXT NOT NULL,     -- 'contract_rules' | 'event_meta' | 'official' | 'news' | 'note'
    source_ref    TEXT NOT NULL,     -- URL, file path or market ticker: WHERE it came from
    title         TEXT,
    series_ticker TEXT,
    event_ticker  TEXT,
    market_ticker TEXT,
    published_at  TIMESTAMPTZ,       -- when the source says it was written (may be NULL)
    retrieved_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    content_hash  TEXT NOT NULL,     -- sha256 of the text: detects changes
    version       INT NOT NULL DEFAULT 1,
    is_current    BOOLEAN NOT NULL DEFAULT true,   -- older versions stay for audit
    suspicious    BOOLEAN NOT NULL DEFAULT false,  -- looks like it's trying to instruct an AI
    body          TEXT NOT NULL
);
CREATE UNIQUE INDEX documents_current_ref ON documents (source_ref) WHERE is_current;

CREATE TABLE chunks (
    chunk_id     BIGSERIAL PRIMARY KEY,
    doc_id       BIGINT NOT NULL REFERENCES documents ON DELETE CASCADE,
    ord          INT NOT NULL,                       -- position inside the document
    body         TEXT NOT NULL,
    tsv          TSVECTOR GENERATED ALWAYS AS (to_tsvector('english', body)) STORED,
    embed_model  TEXT NOT NULL,
    embedding    vector(1536) NOT NULL
);
CREATE INDEX chunks_tsv ON chunks USING GIN (tsv);
CREATE INDEX chunks_embedding ON chunks USING hnsw (embedding vector_cosine_ops);
