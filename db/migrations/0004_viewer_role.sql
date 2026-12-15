-- PHARMA VISION AI migration 0004: add 'viewer' role (Phase 2.0.1).
-- SQLite cannot alter a CHECK constraint, so rebuild users preserving data.
PRAGMA foreign_keys = OFF;
CREATE TABLE users_new (
    user_id TEXT PRIMARY KEY,
    role TEXT NOT NULL CHECK (role IN ('pharmacist','doctor','patient','admin','viewer')),
    display_name TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    email TEXT,
    password_hash TEXT,
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0,1))
);
INSERT INTO users_new(user_id, role, display_name, created_at, email, password_hash, is_active)
    SELECT user_id, role, display_name, created_at, email, password_hash, is_active FROM users;
DROP TABLE users;
ALTER TABLE users_new RENAME TO users;
CREATE UNIQUE INDEX IF NOT EXISTS idx_users_email ON users(email) WHERE email IS NOT NULL;
PRAGMA foreign_keys = ON;
