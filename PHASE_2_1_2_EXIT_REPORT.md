# PHARMA VISION AI — Phase 2.1.2 Exit Report (2026-12-15)

Status: COMPLETE. Phase 2.2 NOT started. Synthetic only, $0 spent.

## Implemented (approved plan, recommended defaults)
1. Concurrency: migration 0006 adds analyses.image_id +
   prescriptions.current_image_id (single source of truth, backfilled).
   Analyze reads current image+quality, runs provider OUTSIDE any DB
   transaction, re-checks current_image_id under BEGIN IMMEDIATE before
   committing; stale result discarded with 409
   image_changed_during_analysis + audit. Decide rejects superseded
   analyses. Threaded tests: replace-during-analysis discards stale
   (no analysis row), concurrent replaces keep one consistent current.
2. Deletion journal: deletion_jobs recorded before work; failures
   leave resumable jobs; recovery on startup and in retention sweep;
   audit rows never deleted with the prescription. Restart-recovery
   test with fault injection passes, no orphan files.
3. Rate limiting: IP-wide threshold configurable
   (PHARMA_LOGIN_IP_MAX_FAILURES, default 20). Tests: shared-IP legit
   users, distributed attack (owner unaffected), concurrent attempts,
   lockout expiry/recovery, forged forwarded headers ignored (peer IP
   only).
4. README status/phase-log truth pass; supported Python 3.11/3.12.
5. Dependencies: CI matrix 3.11+3.12, weekly pip-audit job +
   Dependabot. pip-audit found CVEs in Pillow 10.2.0; upgraded pin to
   Pillow 13.0.0, re-audit clean ("No known vulnerabilities found"),
   full suite re-run green. Image.getdata() replaced with tobytes();
   degradation matrix still 7/7.
6. Security tests: role×endpoint matrix, signed-URL expiry, JPEG
   masking, error-leakage scan.

## Results
74/74 tests passing (65 existing + 9 new), zero regressions.
Migrations 0001-0006 fresh + idempotent second run.
Frozen 2.0.1 (a3a731aa...) and 2.1.1 archive (c8bdeaf4...) hashes
re-verified unchanged. Work in pharma-vision-ai-work212/ only.

## Remaining risks
Not production-ready: local storage/SQLite, demo passwords, no
malware scan, bearer signed URLs within TTL, physical-erasure limits.
No unresolved Critical/High in second review (SECURITY_REVIEW.md).
