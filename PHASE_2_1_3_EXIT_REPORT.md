# PHARMA VISION AI — Phase 2.1.3 Exit Report (2026-12-15)

Scope: close the two concurrency windows from the conditional
acceptance of 2.1.2. No features, no architecture change, no 2.2.
Synthetic only, $0 spent.

## Fixes
1. Delete vs Replace: starting a deletion job atomically (BEGIN
   IMMEDIATE) sets prescriptions.status='deleting' (migration 0007
   extends the status CHECK). replace_image re-checks status and
   pending deletion jobs inside its own BEGIN IMMEDIATE transaction
   and rejects with 409, securely deleting the just-stored file so
   nothing is orphaned. Analyze commit also rejects deleting/deleted.
2. Decide vs Replace: the current_image_id check moved inside the
   same BEGIN IMMEDIATE transaction as the verification-event and
   correction writes; a superseded analysis returns 409 and writes
   nothing.

## Deterministic barrier tests (tests/test_phase213.py, 4 new)
- Replace attempted after deletion started (barrier + slow-delete
  hook): 409, delete 200, zero files remain.
- Replace racing delete: either ordering leaves zero files.
- Decide after replace: 409, zero verification events.
- Concurrent decide/replace x8 (barrier): decision event exists iff
  decide returned 200; 409 never leaves an event.

## Results
78/78 tests passing on Python 3.12 locally (74 existing + 4 new),
zero regressions. Migrations 0001-0007 fresh + idempotent.
Python 3.11 is covered by the CI matrix; it is not installed in this
environment, so 3.11 was NOT independently run here — stated honestly
for the reviewer's own verification.
Frozen 2.0.1 (a3a731aa...) and 2.1.2 archive (b2e36207...) hashes
re-verified unchanged. Work in pharma-vision-ai-work213/ only.
Phase 2.2 NOT approved / NOT started.
