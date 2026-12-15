-- PHARMA VISION AI migration 0003: Phase 2.0 foundations.
-- Auth credentials/sessions, private images, identifier masks.
-- Images are referenced by private storage keys only, never public URLs.

ALTER TABLE users ADD COLUMN email TEXT;
ALTER TABLE users ADD COLUMN password_hash TEXT;
ALTER TABLE users ADD COLUMN is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0,1));
CREATE UNIQUE INDEX IF NOT EXISTS idx_users_email ON users(email) WHERE email IS NOT NULL;

CREATE TABLE IF NOT EXISTS sessions (
    session_id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(user_id),
    token_hash TEXT NOT NULL UNIQUE,       -- SHA-256 of bearer token; raw token never stored
    expires_at TEXT NOT NULL,
    revoked_at TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS prescription_images (
    image_id TEXT PRIMARY KEY,
    prescription_id TEXT NOT NULL REFERENCES prescriptions(prescription_id),
    storage_key TEXT NOT NULL UNIQUE,      -- private key, not a URL
    content_type TEXT NOT NULL CHECK (content_type IN ('image/jpeg','image/png')),
    byte_size INTEGER NOT NULL CHECK (byte_size > 0),
    sha256 TEXT NOT NULL,
    exif_removed INTEGER NOT NULL DEFAULT 0 CHECK (exif_removed IN (0,1)),
    synthetic INTEGER NOT NULL DEFAULT 1 CHECK (synthetic IN (0,1)),
    deleted_at TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Manual identifier masking regions (normalized 0..1 coordinates).
-- EXIF removal is NOT de-identification; visible identifiers are masked here.
CREATE TABLE IF NOT EXISTS image_masks (
    mask_id TEXT PRIMARY KEY,
    image_id TEXT NOT NULL REFERENCES prescription_images(image_id),
    created_by TEXT NOT NULL REFERENCES users(user_id),
    x REAL NOT NULL CHECK (x >= 0 AND x <= 1),
    y REAL NOT NULL CHECK (y >= 0 AND y <= 1),
    w REAL NOT NULL CHECK (w > 0 AND w <= 1),
    h REAL NOT NULL CHECK (h > 0 AND h <= 1),
    label TEXT NOT NULL DEFAULT 'identifier',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_prescriptions_owner ON prescriptions(uploaded_by);
CREATE INDEX IF NOT EXISTS idx_audit_entity ON audit_log(entity, entity_id);
CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);
