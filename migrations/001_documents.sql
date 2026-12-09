-- Chunks, summaries and their embeddings. Safe on databases created before migrations existed:
-- every statement only adds what is missing.
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS documents (
    id SERIAL PRIMARY KEY,
    source_path TEXT NOT NULL,
    chunk_index INT NOT NULL,
    content TEXT NOT NULL,
    embedding vector({EMBEDDING_DIM}) NOT NULL,
    created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
);

ALTER TABLE documents ADD COLUMN IF NOT EXISTS content_hash TEXT;      -- hash of the converted Markdown
ALTER TABLE documents ADD COLUMN IF NOT EXISTS source_hash TEXT;       -- hash of the original file (duplicates)
ALTER TABLE documents ADD COLUMN IF NOT EXISTS original_source TEXT;   -- e.g. samples/calvin_cycle_slides.pptx
ALTER TABLE documents ADD COLUMN IF NOT EXISTS file_type TEXT;         -- pdf, office, image, audio, video, code, text
ALTER TABLE documents ADD COLUMN IF NOT EXISTS section TEXT;           -- heading path
ALTER TABLE documents ADD COLUMN IF NOT EXISTS location TEXT;          -- page / slide / timestamp / sheet / function
ALTER TABLE documents ADD COLUMN IF NOT EXISTS level TEXT DEFAULT 'chunk';  -- chunk, section, file
ALTER TABLE documents ADD COLUMN IF NOT EXISTS tag TEXT;
ALTER TABLE documents ADD COLUMN IF NOT EXISTS tag_keywords TEXT;
ALTER TABLE documents ADD COLUMN IF NOT EXISTS tag_confidence REAL;
ALTER TABLE documents ADD COLUMN IF NOT EXISTS tag_status TEXT;        -- verified, unverified
ALTER TABLE documents ADD COLUMN IF NOT EXISTS tag_model TEXT;
ALTER TABLE documents ADD COLUMN IF NOT EXISTS tagged BOOLEAN DEFAULT false;

CREATE INDEX IF NOT EXISTS documents_embedding_hnsw_idx ON documents USING hnsw (embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS documents_source_path_idx ON documents (source_path);
CREATE INDEX IF NOT EXISTS documents_source_hash_idx ON documents (source_hash);
