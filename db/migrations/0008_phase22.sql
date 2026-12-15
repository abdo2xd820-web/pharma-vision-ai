-- Phase 2.2: detected regions bound to exact image version.
CREATE TABLE IF NOT EXISTS image_regions (
    region_set_id TEXT PRIMARY KEY,
    prescription_id TEXT NOT NULL REFERENCES prescriptions(prescription_id),
    image_id TEXT NOT NULL REFERENCES prescription_images(image_id),
    detector_version TEXT NOT NULL,
    regions_json TEXT NOT NULL,
    created_by TEXT REFERENCES users(user_id),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
