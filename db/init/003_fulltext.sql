-- Keyword search alongside the vector index. The column is generated from the chunk text, so
-- ingest needs no change; hybrid retrieval fuses both rankings inside the same policy join.
ALTER TABLE chunks
    ADD COLUMN IF NOT EXISTS tsv tsvector
    GENERATED ALWAYS AS (to_tsvector('english', text)) STORED;

CREATE INDEX IF NOT EXISTS chunks_tsv_gin ON chunks USING gin (tsv);
