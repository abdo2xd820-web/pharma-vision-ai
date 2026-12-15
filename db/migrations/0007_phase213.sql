-- Phase 2.1.3: allow 'deleting' status (atomic delete gate).
PRAGMA foreign_keys = OFF;
CREATE TABLE prescriptions_new (
    prescription_id TEXT PRIMARY KEY,
    uploaded_by TEXT REFERENCES users(user_id),
    image_sha256 TEXT NOT NULL,
    storage_uri TEXT,
    consent_basis TEXT NOT NULL
        CHECK (consent_basis IN ('patient_consent', 'pharmacy_agreement', 'synthetic', 'licensed_dataset')),
    deidentified INTEGER NOT NULL DEFAULT 0 CHECK (deidentified IN (0, 1)),
    status TEXT NOT NULL DEFAULT 'uploaded'
        CHECK (status IN ('uploaded', 'analyzing', 'pending_verification', 'verified', 'flagged', 'deleting', 'deleted')),
    retention_delete_after TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    current_image_id TEXT REFERENCES prescription_images(image_id)
);
INSERT INTO prescriptions_new SELECT prescription_id, uploaded_by, image_sha256,
    storage_uri, consent_basis, deidentified, status, retention_delete_after,
    created_at, current_image_id FROM prescriptions;
DROP TABLE prescriptions;
ALTER TABLE prescriptions_new RENAME TO prescriptions;
PRAGMA foreign_keys = ON;
