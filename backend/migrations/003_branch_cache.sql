CREATE TABLE IF NOT EXISTS branch_cache (
    cache_key TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    poi_id TEXT NOT NULL,
    payload TEXT NOT NULL,
    collected_at REAL NOT NULL,
    expires_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_branch_cache_expires ON branch_cache(expires_at);
