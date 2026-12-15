-- Phase 2.1: login rate limiting, quality reports, image variants.
CREATE TABLE IF NOT EXISTS login_attempts (
    attempt_id TEXT PRIMARY KEY,
    email TEXT NOT NULL,
    ip TEXT,
    success INTEGER NOT NULL CHECK (success IN (0,1)),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_login_attempts_email ON login_attempts(email, created_at);

CREATE TABLE IF NOT EXISTS quality_reports (
    report_id TEXT PRIMARY KEY,
    prescription_id TEXT NOT NULL REFERENCES prescriptions(prescription_id),
    image_id TEXT NOT NULL REFERENCES prescription_images(image_id),
    thresholds_version TEXT NOT NULL,
    verdict TEXT NOT NULL CHECK (verdict IN ('acceptable','retake_recommended','unusable')),
    metrics_json TEXT NOT NULL,
    reasons_json TEXT NOT NULL,
    created_by TEXT REFERENCES users(user_id),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Processed variants are separate private objects; original untouched.
CREATE TABLE IF NOT EXISTS image_variants (
    variant_id TEXT PRIMARY KEY,
    image_id TEXT NOT NULL REFERENCES prescription_images(image_id),
    kind TEXT NOT NULL CHECK (kind IN ('normalized','binarized','deskewed')),
    storage_key TEXT NOT NULL UNIQUE,
    content_type TEXT NOT NULL,
    byte_size INTEGER NOT NULL,
    sha256 TEXT NOT NULL,
    deleted_at TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
