CREATE TABLE IF NOT EXISTS branches (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    parent_thread_id TEXT NOT NULL DEFAULT 'main',
    kp_id TEXT NOT NULL,
    anchor_type TEXT NOT NULL,
    anchor_json TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'open',
    takeaway_json TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    resolved_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_branches_session_parent
    ON branches (session_id, parent_thread_id, created_at ASC);

CREATE INDEX IF NOT EXISTS idx_branches_session_status
    ON branches (session_id, status, updated_at DESC);
