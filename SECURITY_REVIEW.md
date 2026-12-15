# Phase 2.1.1 Security Review (2026-12-15)

Internal second review after remediation. Not an independent
penetration test; the application is **not production-ready**.

## Findings fixed in 2.1.1 (all verified before fixing)

- **High — incomplete deletion**: delete/retention removed only one
  image row, orphaning historical versions and preprocessing variant
  files. Now all objects are deleted, idempotently and retry-safely;
  partial failure returns 500 and never reports success.
- **High — replacement upload weaker than initial**: `replace_image`
  decoded before dimension/pixel limits. Both paths now share
  `_validate_upload_bytes` (size → header → dimensions/pixels → decode).
- **Medium — account lockout DoS**: account-only lockout let attackers
  lock out owners. Now (account,IP) progressive lockout + IP-wide
  limit; forwarded IP headers never trusted (no trusted-proxy config).
- **Medium — stale quality verdict**: analyze used the latest report
  per prescription. Now bound to the exact current image_id; missing
  report or unusable verdict → 409.
- **Medium — SQLite connection leaks**: `App.db()` returned raw
  connections relying on GC. Now a context manager closing
  deterministically with commit/rollback semantics.
- **Medium — undeclared dependencies**: Pillow/jsonschema were required
  but unpinned and CI claimed "stdlib only". `requirements.txt` pins
  direct + transitive versions; CI installs them; RefResolver migrated
  to the `referencing` registry (removes deprecation warnings).

## Second review by area

- AuthN/AuthZ: RBAC + visibility (404 for non-owners) unchanged and
  regression-tested. No Critical/High found.
- Cross-user isolation: unchanged; signed URLs actor/purpose-bound.
- Signed access / masking: masking enforced on original and every
  variant, fail-closed. Residual **Low**: signed URL is a bearer
  capability within its 300s TTL (tracked M3).
- Upload/decoding: limits before decode on both paths; decompression
  cap in PNG masking. Residual **Low**: no malware scanning
  (synthetic-only scope).
- Retention/deletion: complete across versions/variants, audited,
  retry-safe. Residual **Low**: physical erasure cannot be guaranteed
  on SSD/CoW/snapshots/backups; file/DB deletion not transactional but
  idempotent retry bounds impact (tracked M4, mitigated).
- DB transactions: deterministic close, rollback on exception tested.
- Audit: login failed/locked, deletion counts, quality, variants all
  audited without credentials.
- Errors: generic messages; no stack traces or credential leakage.

## Residual risks (honest)

Local filesystem + SQLite scaffolding, demo passwords, no TLS
termination in-app, no malware scan, coarse skew estimate, no
perspective correction (out of scope), Pillow required at runtime.
No unresolved Critical or High findings in this review.

## Phase 2.1.2 update
Concurrency binding (stale analysis discarded), deletion journal with
restart recovery, configurable IP rate limit, Pillow upgraded
10.2.0 → 13.0.0 after pip-audit CVEs (re-audit clean). Second review:
no unresolved Critical/High. Still not production-ready.

## Phase 2.1.3 update
Delete-vs-replace and decide-vs-replace race windows closed with
atomic status gate ('deleting') and BEGIN IMMEDIATE decision writes;
deterministic barrier tests added. No unresolved Critical/High.
