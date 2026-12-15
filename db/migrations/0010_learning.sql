CREATE TABLE IF NOT EXISTS learned_aliases (
    ink TEXT PRIMARY KEY,
    drug TEXT NOT NULL,
    confirmations INTEGER NOT NULL DEFAULT 1,
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS reading_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT,
    raw_lines TEXT NOT NULL,
    created_at TEXT NOT NULL
);
