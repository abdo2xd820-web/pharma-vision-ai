CREATE TABLE IF NOT EXISTS reading_cache (
    user_id TEXT NOT NULL,
    image_hash TEXT NOT NULL,
    result_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (user_id, image_hash)
);
