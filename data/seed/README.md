# Egyptian seed database

Structure: one JSON record per product, validated by `schemas/drug-seed-record.schema.json`.

Rules:

1. Every record carries provenance: `source_id`, `licence`, `allowed_uses`, `verification_status`.
2. Records start as `unverified` and are labelled as such in every UI/report until a pharmacist reviews them (`pharmacist_reviewed`) or they are matched to an official source (`verified`, e.g. EDA registration data obtained with permission).
3. No scraping of the EDA EDDB search and no restricted dataset enters this seed without a licence that allows the intended use.
4. Prices are optional, dated (`price_as_of`), and never presented as official unless the source says so.
5. `seed_drugs.example.json` contains format examples only. They are **unverified examples**, not a clinical database, and must be pharmacist-reviewed and properly sourced before any real use.

Growth path: curated most-prescribed brands first (by specialty), pharmacist review queue, then licensed/official data merge with provenance preserved per field source.
