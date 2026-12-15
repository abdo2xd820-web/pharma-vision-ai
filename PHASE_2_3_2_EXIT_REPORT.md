# PHARMA VISION AI — Phase 2.3.2 Exit Report (2026-12-15)

Focused remediation of 2.3.1 in pharma-vision-ai-work232/. Prior and
frozen archives untouched. No external AI, no real prescriptions,
no paid services, $0 spent, Phase 2.6 not started.

## P0 — Drug names vs ingredient names
Audit finding confirmed: merge_egyptian() added active-ingredient
keys with display_name set to a containing commercial brand, so an
"Amoxicillin" reading could surface as an exact "Augmentin" match.
The same pattern existed in build_name_index() (ingredients added as
plain names) and merge_rxnorm() (IN/PIN/MIN indistinguishable from BN).

Fixes:
- Explicit key types everywhere: brand / generic / active_ingredient
  (sources.py: build_name_index, merge_rxnorm via term_type,
  merge_egyptian; ingredient keys display the ingredient itself).
- Retrieval preserves matched_key + matched_key_type on every
  candidate and in evidence; legacy index records without key_types
  are inferred conservatively (ingredient key with a different-brand
  display is active_ingredient, display corrected to the ingredient).
- Ingredient-only matches: score capped at 0.84 (never exact),
  evidence ingredient_match_only + requires_pharmacist_review,
  containing brands listed only as related_brands, candidate name is
  the ingredient — never an unrelated commercial brand.
- Seed candidates typed too (brand vs generic).

## P0 — Fail-safe index loading
Every record/field validated before NameIndex construction:
key/display/source/collection element types and lengths, unhashable
elements, non-iterable values, bool counts. Malformed records are
skipped; loading never crashes retrieval; all-invalid index falls
back to seed with honest index_status; no paths/exception text in
responses. Broader exception guard in _load_index.

## P1 — Resource limits
File-size cap (256MB) and entry cap retained; added key length,
string length, collection truncation (64), posting-list cap and
total-postings cap enforced during construction. Note: strict
collection rejection initially dropped real entries (83,919 ->
82,243); changed to truncation, restoring 83,919 loaded entries on
the real index while keeping construction bounded.

## Tests
115/115 passing on Python 3.12 (105 existing + 10 new in
tests/test_phase232.py): ingredient vs brand confusion
(Amoxicillin/Augmentin), multi-ingredient (Clavulanic Acid),
shared ingredient (Gabapentin), ingredient alias with related
brands, malformed/unhashable/non-iterable records, oversized and
adversarial records, safe seed fallback without path leakage,
LASA + abstention preserved, pharmacist-only RBAC preserved.
No existing safety test weakened or removed.
Real-index sanity: Amoxicillin -> generic exact (not Augmentin),
Augmentin -> brand 1.0, Conventin -> brand 1.0, garbage abstains.

## Changed files
- src/pharma_vision/sources.py
- src/pharma_vision/app/retrieval.py
- src/pharma_vision/app/catalog.py
- tests/test_phase232.py (new)
- PHASE_2_3_2_EXIT_REPORT.md (new)
