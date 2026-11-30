CREATE TABLE IF NOT EXISTS users (
    id text PRIMARY KEY,
    name text NOT NULL,
    persona text NOT NULL CHECK (persona IN ('engineer', 'manager', 'executive')),
    groups text[] NOT NULL
);

CREATE TABLE IF NOT EXISTS policies (
    doc_class text PRIMARY KEY,
    allowed_groups text[] NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS documents (
    doc_id text PRIMARY KEY,
    title text NOT NULL,
    date date NOT NULL,
    doc_class text NOT NULL REFERENCES policies(doc_class),
    team text,
    severity text CHECK (severity IN ('SEV1', 'SEV2', 'SEV3')),
    path text NOT NULL,
    UNIQUE (doc_id, doc_class)
);

CREATE TABLE IF NOT EXISTS chunks (
    chunk_id text PRIMARY KEY,
    doc_id text NOT NULL REFERENCES documents(doc_id) ON DELETE CASCADE,
    doc_class text NOT NULL,
    section text NOT NULL,
    line_start int NOT NULL CHECK (line_start >= 1),
    line_end int NOT NULL CHECK (line_end >= line_start),
    text text NOT NULL,
    embedding vector(384) NOT NULL,
    -- A chunk cannot claim a less restricted class than its parent document.
    FOREIGN KEY (doc_id, doc_class) REFERENCES documents(doc_id, doc_class)
        ON UPDATE CASCADE ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS chunks_embedding_hnsw
    ON chunks USING hnsw (embedding vector_cosine_ops);
