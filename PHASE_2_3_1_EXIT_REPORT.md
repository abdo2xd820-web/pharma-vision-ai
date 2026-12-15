# Phase 2.3.1 Exit Report — Full-Index Retrieval

Date: 2026-12-15 (overnight loop, marvin's explicit authorization:
continue subsequent phases without waiting for approval while asleep;
$0 spent, synthetic/mock only, no real prescriptions, no external or
paid provider, frozen/prior archives untouched, separate working copy
`pharma-vision-ai-work231/`).

## Goal

Wire candidate retrieval to the full drug name index (86,425 names)
+ Egyptian layer instead of only the seed catalog — the stated next
engineering step in `files/morning-report-20261215-full.md`.
Phase 2.6 (real provider pilot) deliberately NOT started; it still
waits for marvin's provider choice, paid-tier privacy confirmation,
and spend approval.

## What was built

- `src/pharma_vision/app/retrieval.py` rewritten:
  - Optional index via `PHARMA_NAME_INDEX` env var (wired through
    `Config.name_index_path`) or explicit `index_path` argument
    (unset → env; `None` → seed only; path → that file).
  - Lazy load on first use (never at import), cached by
    (path, mtime, size), loaded under a lock so concurrent first
    queries share one build; only the current index is retained.
  - Fail-safe: missing/corrupt/invalid/oversized index → seed
    catalog, with honest `catalog.index_status`
    (`loaded`/`not_configured`/`missing`/`corrupt`/`invalid`/
    `too_large`) and `catalog.source` in every response. No
    filesystem path or exception text leaks into responses.
  - The 41MB index is NOT copied into the repo or zip.
  - Prefilter (stdlib only, no new dependencies): exact + prefix
    (bisect) + distinct-trigram overlap, length-ratio bound;
    difflib scores only a bounded pool (≤400 trigram candidates).
  - Index records pruned at load (brands/routes/rxcui dropped,
    lists capped at 64, strings interned, trigram postings as
    `array('i')`) to bound memory.
  - Form/strength evidence from the record's `forms`/`strengths`
    fields (unit normalization `1 g` → `1 GM`; boundary-aware
    strength match so `5mg` does not match inside `15mg`), with
    name-substring fallback for seed candidates.
  - Presentation diversity caps (≤2 rows per name key, ≤3 per
    ingredient group, ≤5 total) so one drug's source/variant rows
    cannot crowd out a different-drug close call or LASA name.
    All provenances remain visible in `evidence.sources`.
- `POST /api/v1/candidates` unchanged contract + `catalog` block;
  audit now records state + catalog source + index_status, never
  raw text. Pharmacist-only RBAC unchanged.
- `scripts/smoke_name_index.py`: manual real-index smoke/latency
  check (not a unit test; unit tests use a small synthetic fixture).
- README status/phase log brought up to date truthfully (it was
  stale at Phase 2.1.3).

## Safety semantics (preserved exactly)

- Visual/text evidence primary; context bonus capped at 0.05 and
  cannot rescue gibberish (tested).
- Abstain below 0.55 (`abstain_unreadable`); close call (<0.08)
  across different drugs → `ambiguous_abstain`; same-drug variants
  (same ingredient group, incl. clavulanate alias normalization, or
  variant-name prefix) do not trigger false ambiguity (tested with
  Augmentin/Augmentin Duo under form+strength+context bonuses).
- `confirmed=False` always; rank-first never confirmed.
- Every candidate carries category + source_id +
  verification_status. Mapping: `drugeye_egypt` →
  `egyptian_unverified`/`unverified`; `rxnorm_prescribable` →
  `international_reference`/`reference_only`; `openfda_ndc` →
  `us_fda_labeling`/`reference_only` + jurisdiction "United States"
  (known label imprecision: NDC is US FDA directory data, not label
  text; `source_id` distinguishes it from `openfda_label`).
  International/unverified is never presented as confirmed Egyptian.
- LASA: Conventin/Coversyl surfaced together in both directions,
  via explicit pair lookup (they share no trigram, so prefiltering
  alone would miss the neighbour), scored honestly on its own name.
- Egyptian-layer provenance unchanged: user-stated permission,
  licence text not found in APK. No documented licence or training
  rights are claimed anywhere.

Deliberate behaviour changes (safety tightenings, no test weakened):
1. A LASA neighbour is scored on its own name instead of inheriting
   the matched drug's exact-match score (seed Coversyl previously
   scored 1.0 for a "Conventin" reading; now 0.471, still shown).
2. Candidates below 0.35 name similarity are no longer displayed
   (gibberish previously returned 0.0-score seed names alongside
   `abstain_unreadable`; now the abstention stands alone).

## Tests

- Before: 86/86 (verified in the fresh copy before changes).
- After: **105/105** (86 prior + 19 new in `tests/test_phase231.py`),
  zero regressions, Python 3.12, pinned deps from `requirements.txt`
  (existing venv). Python 3.11 is CI-matrix only and was NOT run
  locally — not claimed.
- New tests cover: Egyptian-only fixture hit with form/strength
  evidence from record fields; misspelling; category/verification
  labels per source incl. US-only; LASA both directions + exact
  match not labelled its own neighbour; gibberish abstention with
  index + context cannot rescue; context cap; different-drug close
  call → ambiguous; same-drug variant → no false ambiguity;
  confirmed always False; env-var configuration; seed fallback
  (not configured / missing / corrupt / invalid, no path leakage);
  malformed input never crashes; endpoint index-backed + RBAC +
  corrupt-index still answers from seed; strength boundary match;
  no zero-similarity noise.

## Real-index smoke (manual, `scripts/smoke_name_index.py`)

Index: 86,425 keys → 83,919 entries loaded; 2,506 keys skipped for
normalized length >100 (ingredient-list keys, incl. 21 with
`drugeye_egypt` source — unreachable by name query; honest
limitation). Load: first query incl. load ≈2.6–3.3 s across runs.
Warm queries (n=120): median 10.1 ms, p95 13.1 ms, max 14.1 ms.
Pathological repeated-trigram query: ~55 ms. Memory: ~62 MiB live
index (tracemalloc); process RSS peak ~277 MiB during load
(JSON parse transient + allocator retention).

| Query | State | Top candidates |
|---|---|---|
| Augmentin (tablet, 1 g) | requires_pharmacist_review | Augmentin 1.0 egyptian_unverified; Augmentin 1.0 international_reference; Julmentin 0.878 egyptian_unverified |
| Conventin | requires_pharmacist_review | Conventin 1.0; Conventin Xr 0.9; Coversyl 0.471 lasa_of=Conventin |
| Coversyl | requires_pharmacist_review | Coversyl 1.0; Coversyl Plus 0.8; Conventin 0.471 lasa_of=Coversyl |
| augmentn | requires_pharmacist_review | Augmentin 0.941 (egyptian + international); Augmentin Duo 0.8 |
| conventn | requires_pharmacist_review | Conventin 0.941; Conventin Xr 0.842; Coversyl 0.5 lasa_of=Conventin |
| xqzwkj | abstain_unreadable | (none shown) |

All candidates `confirmed=False` with category/source/verification.

## Self-review defects found and fixed

1. Exact-match Coversyl carried `lasa_of=Conventin` (seed merge) —
   the read drug labelled as its own neighbour. Fixed + test.
2. Strength substring false match (`5mg` inside `15mg`/`250mg`).
   Boundary-aware match + test.
3. Gibberish returned 0.0-score seed candidates beside abstention.
   Similarity floor for displayed pool (LASA bypasses) + test.
4. Repeated-trigram query rescanned posting lists (132 ms).
   Distinct trigrams + query cap 64 → ~55 ms worst observed.
5. Concurrent first queries could each parse the 41MB file
   (memory spike). Load under lock; single retained index.
6. Memory: pruned records, interned strings, `array('i')`
   postings, slots entries (live index ~62 MiB).
7. Non-string `raw_text`/`form`/`context_hint` crashed or could
   crash retrieval (pre-existing). Coerced safely; abstains.
8. Unbounded echo of `raw_text` in response. Capped at 512 chars;
   candidates ≤5, evidence fields bounded, index size/entry caps.
9. Audit recorded a hard-coded `"seed"` entity; now records actual
   catalog source + index_status, still never raw text.
10. Short form strings (`"in"`) substring-matched forms spuriously.
    Minimum length for substring form match.

## Honest limitations / unverified

- Synthetic/mock only; no real prescriptions, no accuracy claim.
  Retrieval quality on real handwriting readings is unmeasured.
- Only one explicit LASA pair (Conventin/Coversyl) is encoded;
  other neighbours surface only via similarity ranking.
- 2,506 over-long index keys (21 Egyptian-sourced) are not
  retrievable by name.
- `us_fda_labeling` category name is imprecise for `openfda_ndc`
  records (see mapping note above).
- Python 3.11 not run locally (CI matrix only).
- $0 spent; no provider integration; Phase 2.6 untouched.

## Archives

- Working copy: `pharma-vision-ai-work231/` (from work25; work25,
  `files/frozen/`, and prior zips untouched — SHA-256 re-verified
  after packaging; see morning-report addendum).
- Zip: `files/pharma-vision-ai-phase231.zip` (no `__pycache__`, no
  index data). Its SHA-256 is recorded in the morning-report
  addendum (a zip cannot contain its own hash).
