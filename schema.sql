CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS knowledge_chunks (
    document_id text NOT NULL,
    version integer NOT NULL,
    chunk_id integer NOT NULL,
    doc jsonb NOT NULL,
    embedding vector(384) NOT NULL,
    PRIMARY KEY (document_id, version, chunk_id)
);

CREATE TABLE IF NOT EXISTS ticket_proposals (
    id uuid PRIMARY KEY,
    tenant_id text NOT NULL,
    user_id text NOT NULL,
    body jsonb NOT NULL
);
CREATE TABLE IF NOT EXISTS tickets (
    id text PRIMARY KEY,
    tenant_id text NOT NULL,
    user_id text NOT NULL,
    proposal_id uuid UNIQUE REFERENCES ticket_proposals(id),
    body jsonb NOT NULL
);

CREATE TABLE IF NOT EXISTS agent_requests (
    id uuid PRIMARY KEY,
    tenant_id text NOT NULL,
    user_id text NOT NULL,
    session_id text NOT NULL,
    idem_key text NOT NULL,
    question text NOT NULL,
    retrieval text NOT NULL,
    state text NOT NULL CHECK(state IN ('running','completed','cancelled','error')),
    answer text,
    proposal jsonb,
    error text,
    model_calls integer NOT NULL DEFAULT 0,
    first_text_ms integer,
    started_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, user_id, session_id, idem_key)
);

CREATE TABLE IF NOT EXISTS user_memory (
    tenant_id text NOT NULL,
    user_id text NOT NULL,
    memory_key text NOT NULL,
    version integer NOT NULL DEFAULT 1,
    value text,
    embedding vector(384),
    deleted boolean NOT NULL DEFAULT false,
    PRIMARY KEY (tenant_id, user_id, memory_key),
    CHECK ((deleted AND value IS NULL AND embedding IS NULL)
        OR (NOT deleted AND value IS NOT NULL AND embedding IS NOT NULL))
);

ALTER TABLE agent_requests ADD COLUMN IF NOT EXISTS provider_attempts jsonb NOT NULL DEFAULT '[]';
ALTER TABLE agent_requests ADD COLUMN IF NOT EXISTS trace jsonb NOT NULL DEFAULT '{}';
ALTER TABLE ticket_proposals ADD COLUMN IF NOT EXISTS session_id text;
ALTER TABLE ticket_proposals ADD COLUMN IF NOT EXISTS superseded boolean NOT NULL DEFAULT false;
ALTER TABLE user_memory ADD COLUMN IF NOT EXISTS changed_at timestamptz NOT NULL DEFAULT now();
