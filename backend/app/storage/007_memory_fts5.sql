CREATE TABLE IF NOT EXISTS memory_entries (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    path_id TEXT NOT NULL,
    course_id TEXT NOT NULL,
    kp_id TEXT NOT NULL,
    kp_name TEXT NOT NULL,
    entry_type TEXT NOT NULL,          -- 'misconception' | 'analogy' | 'branch_takeaway' | 'breakthrough'
    tag TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL,
    embedding_blob BLOB,
    embedding_dim INTEGER NOT NULL DEFAULT 0,
    reoccurred_count INTEGER NOT NULL DEFAULT 1,
    resolved INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_memory_entries_type_tag
    ON memory_entries(entry_type, tag, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_memory_entries_session
    ON memory_entries(session_id, kp_id);
CREATE VIRTUAL TABLE IF NOT EXISTS memory_entries_fts USING fts5(
    entry_id UNINDEXED,
    kp_name,
    tag,
    content,
    tokenize='trigram'
);
