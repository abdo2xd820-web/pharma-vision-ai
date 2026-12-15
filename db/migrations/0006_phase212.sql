-- Phase 2.1.2: image-version binding + deletion journal.
ALTER TABLE analyses ADD COLUMN image_id TEXT REFERENCES prescription_images(image_id);
ALTER TABLE prescriptions ADD COLUMN current_image_id TEXT REFERENCES prescription_images(image_id);
UPDATE prescriptions SET current_image_id = (
  SELECT image_id FROM prescription_images
  WHERE prescription_id = prescriptions.prescription_id AND deleted_at IS NULL
  ORDER BY created_at DESC, rowid DESC LIMIT 1);
CREATE TABLE IF NOT EXISTS deletion_jobs (
    job_id TEXT PRIMARY KEY,
    prescription_id TEXT NOT NULL,
    actor TEXT NOT NULL,
    reason TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('pending','complete','failed')),
    attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    completed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_deletion_jobs_state ON deletion_jobs(state);
