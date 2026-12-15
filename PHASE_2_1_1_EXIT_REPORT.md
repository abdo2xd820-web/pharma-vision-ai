# PHARMA VISION AI — Phase 2.1.1 Exit Report (2026-12-15)

Status: **COMPLETE** per acceptance criteria. Phase 2.2 NOT started.

## 1–2. Findings verified + root causes
All six confirmed by inspection before fixing (none disproved):
M1 deletion removed one image only, orphaning versions/variants.
M2 `replace_image` decoded before dimension/pixel limits.
M3 account-only lockout enabled owner lockout DoS.
M4 analyze used latest quality report per prescription, not per image.
M5 `App.db()` leaked connections (sqlite3 context doesn't close).
M6 Pillow/jsonschema undeclared/unpinned; CI claimed "stdlib only";
`jsonschema.RefResolver` deprecated.

## 3. Files modified
`src/pharma_vision/app/server.py`, `src/pharma_vision/validation.py`,
`tests/test_phase20.py` + `tests/test_phase201.py` (quality-first flow
for the new binding rule; no tests removed), new
`tests/test_phase211.py`, `requirements.txt` (new),
`.github/workflows/ci.yml`, `README.md`, `SECURITY_REVIEW.md` (new),
this report. No new migrations needed.

## 4. Fixes
Complete idempotent deletion/retention across all versions+variants
with honest failure reporting; shared upload validation (size/header/
dimensions/pixels before decode) for initial + replacement;
(account,IP) progressive lockout + IP-wide limit, 429 +
retry_after_seconds, success resets pair failures, forwarded headers
never trusted; quality verdict bound to exact image_id, missing/
unusable → 409; deterministic DB connection closing with rollback;
pinned dependencies + CI install; RefResolver → referencing registry.

## 5–6. Tests added + actual results
10 new regression tests (deletion completeness/idempotency/partial
failure/retention, replacement limits, attacker-IP vs owner, IP-wide
limit + reset, quality binding both directions + missing report, DB
lifecycle/rollback). **Full suite: 65/65 passing** in a clean venv
(55 existing + 10 new), zero regressions. Compile checks pass.
Clean-environment `pip install -r requirements.txt` verified twice.

## 7. Migrations
Fresh 0001–0005 applied; second run idempotent ("already up to date").

## 8. Remaining risks
See SECURITY_REVIEW.md: bearer signed URLs within TTL (Low), physical
erasure limits (Low), no malware scan, local storage/SQLite, demo
passwords, not production-ready. No unresolved Critical/High.

## 9. Dependency versions
Pillow 10.2.0, jsonschema 4.23.0, attrs 26.1.0,
jsonschema-specifications 2025.9.1, referencing 0.37.0,
rpds-py 2026.9.1, typing_extensions 4.16.0 (all pinned).

## 10. Budget
$0 spent; $10 cap untouched. No external AI/APIs, synthetic only.

## 11. Frozen/originals untouched
Phase 2.0.1 frozen reference SHA-256 `a3a731aa...` and original
Phase 2.1 archive SHA-256 `bda593d3...` re-verified unchanged at exit.
All work in `pharma-vision-ai-work211/`.

## 12. Phase 2.2
NOT started. No perspective correction or recognition features added.
Waiting for separate explicit approval.
