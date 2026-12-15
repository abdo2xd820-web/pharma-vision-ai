-- PHARMA VISION AI migration 0002: prescriptions, verification audit,
-- pharmacist corrections (independent review before training), providers, cost.

CREATE TABLE IF NOT EXISTS users (
    user_id TEXT PRIMARY KEY,
    role TEXT NOT NULL CHECK (role IN ('pharmacist', 'doctor', 'patient', 'admin')),
    display_name TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS prescriptions (
    prescription_id TEXT PRIMARY KEY,
    uploaded_by TEXT REFERENCES users(user_id),
    image_sha256 TEXT NOT NULL,
    storage_uri TEXT,                       -- encrypted object storage; never a public URL
    consent_basis TEXT NOT NULL
        CHECK (consent_basis IN ('patient_consent', 'pharmacy_agreement', 'synthetic', 'licensed_dataset')),
    deidentified INTEGER NOT NULL DEFAULT 0 CHECK (deidentified IN (0, 1)),
    status TEXT NOT NULL DEFAULT 'uploaded'
        CHECK (status IN ('uploaded', 'analyzing', 'pending_verification', 'verified', 'flagged', 'deleted')),
    retention_delete_after TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS analyses (
    analysis_id TEXT PRIMARY KEY,
    prescription_id TEXT NOT NULL REFERENCES prescriptions(prescription_id),
    pipeline_version TEXT NOT NULL,
    result_json TEXT NOT NULL,              -- validated against prescription.schema.json
    total_cost_usd REAL NOT NULL DEFAULT 0 CHECK (total_cost_usd >= 0),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS provider_registry (
    provider_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    model TEXT NOT NULL,
    tier TEXT NOT NULL CHECK (tier IN ('free', 'paid', 'enterprise', 'self_hosted')),
    privacy_terms_confirmed INTEGER NOT NULL DEFAULT 0 CHECK (privacy_terms_confirmed IN (0, 1)),
    data_used_for_training INTEGER,         -- 0/1, NULL = unconfirmed
    arabic_handwriting_verified INTEGER NOT NULL DEFAULT 0 CHECK (arabic_handwriting_verified IN (0, 1)),
    credential_verified_at TEXT,            -- set only after a real successful call
    licence_notes TEXT,
    price_input_per_1m_usd REAL,
    price_output_per_1m_usd REAL,
    price_per_1000_pages_usd REAL,
    price_version TEXT
);

CREATE TABLE IF NOT EXISTS analysis_costs (
    cost_id TEXT PRIMARY KEY,
    analysis_id TEXT NOT NULL REFERENCES analyses(analysis_id),
    provider_id TEXT NOT NULL REFERENCES provider_registry(provider_id),
    input_tokens INTEGER,
    output_tokens INTEGER,
    pages INTEGER,
    cost_usd REAL NOT NULL CHECK (cost_usd >= 0),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS budget_ledger (
    entry_id TEXT PRIMARY KEY,
    scope TEXT NOT NULL,                    -- e.g. 'initial_ai_testing'
    cap_usd REAL NOT NULL CHECK (cap_usd >= 0),
    spent_usd REAL NOT NULL DEFAULT 0 CHECK (spent_usd >= 0),
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (spent_usd <= cap_usd)
);

CREATE TABLE IF NOT EXISTS verification_events (
    event_id TEXT PRIMARY KEY,
    prescription_id TEXT NOT NULL REFERENCES prescriptions(prescription_id),
    item_number INTEGER NOT NULL,
    reviewer_id TEXT NOT NULL REFERENCES users(user_id),
    decision TEXT NOT NULL
        CHECK (decision IN ('confirmed', 'alternative_chosen', 'manually_edited', 'marked_unreadable')),
    before_json TEXT,
    after_json TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Corrections never enter training directly: audit + independent review first.
CREATE TABLE IF NOT EXISTS pharmacist_corrections (
    correction_id TEXT PRIMARY KEY,
    prescription_id TEXT REFERENCES prescriptions(prescription_id),
    item_number INTEGER,
    corrected_by TEXT NOT NULL REFERENCES users(user_id),
    correction_json TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'submitted'
        CHECK (state IN ('submitted', 'audited', 'independently_reviewed', 'approved_for_training', 'rejected')),
    audited_by TEXT REFERENCES users(user_id),
    independently_reviewed_by TEXT REFERENCES users(user_id),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (state <> 'approved_for_training' OR independently_reviewed_by IS NOT NULL),
    CHECK (independently_reviewed_by IS NULL OR independently_reviewed_by <> corrected_by)
);

CREATE TABLE IF NOT EXISTS audit_log (
    audit_id TEXT PRIMARY KEY,
    actor_id TEXT,
    action TEXT NOT NULL,
    entity TEXT NOT NULL,
    entity_id TEXT,
    details_json TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS feature_flags (
    flag_key TEXT PRIMARY KEY,
    enabled INTEGER NOT NULL DEFAULT 0 CHECK (enabled IN (0, 1)),
    roles TEXT NOT NULL DEFAULT '[]',       -- JSON array of roles allowed
    description TEXT
);
