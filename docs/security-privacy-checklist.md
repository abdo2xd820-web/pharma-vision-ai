# Security & Privacy Checklist — Phase 2.0 (with evidence)

| # | Control | Status | Evidence |
|---|---|---|---|
| 1 | Images stored privately, never public URLs | ✅ | `PrivateStorage` outside web root, opaque keys, mode 0600; unsigned image GET → 403 (`test_signed_url_required_and_expires`) |
| 2 | Strict user-level authorization / isolation | ✅ | owner-or-admin visibility; other user → 404, empty list (`test_user_isolation_and_admin_read_all`) |
| 3 | Short-lived signed URLs | ✅ | HMAC-SHA256, default TTL 300s, expired/bad signature → 403 (same test) |
| 4 | Audit views, downloads, edits, deletion | ✅ | `audit_log` entries asserted for upload/view/delete; decisions/masks/login/analyze also audited; admin-only audit endpoint |
| 5 | Configurable retention + secure deletion | ✅ | `PHARMA_RETENTION_DAYS` (default 30), `retention_delete_after` per prescription, `purge_expired()`, overwrite-then-unlink delete (storage empty after delete in test) |
| 6 | EXIF/metadata removal | ✅ | JPEG APPn/COM and PNG tEXt/zTXt/iTXt/tIME/eXIf stripped on ingest (`test_exif_and_png_metadata_stripped`) |
| 7 | EXIF removal ≠ de-identification | ✅ | documented in code/docs; manual identifier masks supported (`image_masks`, `test_manual_masking`); automatic identifier detection is a later milestone |
| 8 | No external provider processing | ✅ | `external_providers_enabled=False`, mock provider offline/deterministic, health endpoint reports it, analysis `cost_usd=0` |
| 9 | Real prescriptions blocked | ✅ | privacy gate rejects non-synthetic consent basis with 403 (`test_real_prescription_rejected`) |
| 10 | Password/session hygiene | ✅ | PBKDF2-HMAC-SHA256 240k iterations + per-user salt; session tokens stored only as SHA-256 hashes with expiry/revocation columns |
| 11 | RBAC | ✅ | permission matrix in `security.py`; doctor read-own only, upload/review 403 (`test_doctor_cannot_upload_or_review`) |
| 12 | Catalog separation in presentation | ✅ | four categories with labels + verification status + jurisdiction on every candidate; US labeling never presented as Egyptian (`test_end_to_end_synthetic_review_flow`) |
| 13 | No auto-confirmation / abstention | ✅ | rank-1 candidate `confirmed:false`; ambiguous LASA item `ambiguous_abstain` with Coversyl shown; unreadable abstains with zero candidates |
| 14 | Corrections never auto-trained | ✅ | correction state `submitted` quarantine; DB checks require independent reviewer ≠ corrector before training approval |
| 15 | Response hardening | ✅ | `X-Content-Type-Options: nosniff`, `Cache-Control: no-store` on API/image responses |

Known limits (stated, not hidden): local filesystem storage and SQLite
are Phase 2.0 scaffolding (production target: encrypted object storage
+ PostgreSQL behind the same abstractions); TLS termination is a
deployment concern; automatic in-image identifier detection is not yet
built — manual masking is. Demo passwords must be changed before any
shared deployment.

## Phase 2.0.1 remediation (2026-12-15)

| Fix | Evidence |
|---|---|
| Masks actually applied to served image (re-encoded, blacked pixels; original only via pharmacist/admin `purpose=original` signed URL; JPEG masking fails closed without Pillow) | `test_masked_output_blacks_region_original_preserved` |
| Request body limit (413), malformed Content-Length (400), image dimension/pixel limits | `TestLimits` (3 tests) |
| Logout endpoint, session revocation, expiry enforced per request, hashed tokens | `TestSessions` |
| Audit records actual actor + role + owner separately; signed URLs bound to actor+purpose; no anonymous image access | `test_audit_records_actual_actor_not_owner`, `test_unauthorized_signed_url_access` |
| Decision validation: item must exist, candidate must belong to that item, fabricated IDs rejected | `test_invalid_item_and_candidate_rejected` |
| Viewer role migration 0004 (rebuild users, data preserved, idempotent) + read-only enforcement | `TestViewerRole`, `TestViewerReadOnly` |
| Scheduled retention sweep (in-process thread + `scripts/run_retention.py`), audited as `system:retention` | `test_automatic_retention_purge_audited` |
| Safe DOM rendering (no unsafe HTML injection) | `test_no_unsafe_innerhtml` |
| Production secret enforcement (`PHARMA_ENV=production` + persistent `PHARMA_SECRET` ≥32 chars, fail-safe) | `test_production_secret_validation` |
| Headers: CSP, X-Frame-Options DENY, Referrer/Permissions policy, nosniff, no-store; **no CORS headers (same-origin only)** | live smoke header check |
| SQLite WAL + busy_timeout; generic 500 errors (no stack traces to clients) | code + smoke |

### Deployment / TLS
Terminate TLS at a reverse proxy (e.g. nginx/Caddy) and forward to the
app on localhost; never expose the app port or storage directory
directly. Set `PHARMA_ENV=production` and a persistent `PHARMA_SECRET`
from a secrets manager — rotating it invalidates outstanding signed
URLs (by design). Backups of the DB/storage contain prescription
images and must be encrypted and retention-managed like the primary.

### Erasure honesty
Deletion overwrites file bytes before unlink, but on SSDs,
copy-on-write filesystems, snapshots and backups physical erasure
cannot be guaranteed by this layer. Do not claim guaranteed erasure;
crypto-shredding (per-image keys) is the production-grade answer and
is not yet implemented.

## Phase 2.1
- [x] M1 full-decode ingest validation, M2 decompression cap, M5 login
      rate limiting with progressive lockout + audit.
- [x] Masking enforced on every processed variant (fail closed).
- [x] Original preserved byte-for-byte; variants separate private
      objects with independent audit + purpose-bound signed access.
- [ ] M3 signed-URL bearer within TTL — tracked, accepted.
- [ ] M4 delete atomicity — tracked, idempotent sweep bounds impact.
