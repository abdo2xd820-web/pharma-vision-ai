-- PHARMA VISION AI migration 0001: core drug database with provenance.
-- Portable SQL (SQLite for Phase 0 local tests, PostgreSQL in production).

CREATE TABLE IF NOT EXISTS data_sources (
    source_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    licence TEXT NOT NULL,
    terms_url TEXT,
    allowed_uses TEXT NOT NULL DEFAULT '[]',          -- JSON array
    update_cadence TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS ingredients (
    ingredient_id TEXT PRIMARY KEY,
    inn TEXT NOT NULL,
    arabic_name TEXT,
    rxnorm_code TEXT,
    source_id TEXT REFERENCES data_sources(source_id),
    source_version TEXT,
    licence TEXT,
    verification_status TEXT NOT NULL DEFAULT 'unverified'
        CHECK (verification_status IN ('verified', 'pharmacist_reviewed', 'unverified')),
    last_verified_at TEXT
);

CREATE TABLE IF NOT EXISTS products (
    product_id TEXT PRIMARY KEY,
    trade_name_en TEXT NOT NULL,
    trade_name_ar TEXT,
    manufacturer TEXT,
    country_of_origin TEXT,
    eda_registration_number TEXT,
    registration_status TEXT NOT NULL DEFAULT 'unknown'
        CHECK (registration_status IN ('registered', 'not_registered', 'unknown')),
    source_id TEXT REFERENCES data_sources(source_id),
    source_version TEXT,
    licence TEXT,
    verification_status TEXT NOT NULL DEFAULT 'unverified'
        CHECK (verification_status IN ('verified', 'pharmacist_reviewed', 'unverified')),
    reviewed_by TEXT,
    last_verified_at TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_products_trade_name_en ON products(trade_name_en);
CREATE INDEX IF NOT EXISTS idx_products_trade_name_ar ON products(trade_name_ar);

CREATE TABLE IF NOT EXISTS product_presentations (
    presentation_id TEXT PRIMARY KEY,
    product_id TEXT NOT NULL REFERENCES products(product_id),
    dosage_form TEXT NOT NULL,
    strength TEXT NOT NULL,
    route TEXT NOT NULL,
    pack_size TEXT,
    price_egp REAL CHECK (price_egp IS NULL OR price_egp >= 0),
    price_as_of TEXT,
    source_id TEXT REFERENCES data_sources(source_id),
    verification_status TEXT NOT NULL DEFAULT 'unverified'
        CHECK (verification_status IN ('verified', 'pharmacist_reviewed', 'unverified'))
);
CREATE INDEX IF NOT EXISTS idx_presentations_product ON product_presentations(product_id);

CREATE TABLE IF NOT EXISTS product_ingredients (
    product_id TEXT NOT NULL REFERENCES products(product_id),
    ingredient_id TEXT NOT NULL REFERENCES ingredients(ingredient_id),
    amount TEXT,
    PRIMARY KEY (product_id, ingredient_id)
);

CREATE TABLE IF NOT EXISTS product_aliases (
    alias_id TEXT PRIMARY KEY,
    product_id TEXT NOT NULL REFERENCES products(product_id),
    alias TEXT NOT NULL,
    alias_kind TEXT NOT NULL DEFAULT 'spelling'
        CHECK (alias_kind IN ('spelling', 'abbreviation', 'arabic_transliteration', 'common_misreading'))
);
CREATE INDEX IF NOT EXISTS idx_aliases_alias ON product_aliases(alias);

CREATE TABLE IF NOT EXISTS lasa_pairs (
    product_a_id TEXT NOT NULL REFERENCES products(product_id),
    product_b_id TEXT NOT NULL REFERENCES products(product_id),
    reason TEXT NOT NULL,
    severity TEXT NOT NULL DEFAULT 'high' CHECK (severity IN ('medium', 'high', 'critical')),
    distinguishing_features_ar TEXT,
    source_id TEXT REFERENCES data_sources(source_id),
    PRIMARY KEY (product_a_id, product_b_id),
    CHECK (product_a_id <> product_b_id)
);

CREATE TABLE IF NOT EXISTS interactions (
    interaction_id TEXT PRIMARY KEY,
    ingredient_a_id TEXT NOT NULL REFERENCES ingredients(ingredient_id),
    ingredient_b_id TEXT NOT NULL REFERENCES ingredients(ingredient_id),
    severity TEXT NOT NULL CHECK (severity IN ('minor', 'moderate', 'major', 'contraindicated')),
    mechanism TEXT,
    management TEXT,
    reference TEXT NOT NULL,               -- licensed source reference, never model-invented
    source_id TEXT NOT NULL REFERENCES data_sources(source_id),
    source_version TEXT,
    licence TEXT NOT NULL
);
