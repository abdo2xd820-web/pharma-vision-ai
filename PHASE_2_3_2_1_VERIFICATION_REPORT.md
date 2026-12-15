# PHARMA VISION AI — Phase 2.3.2.1 Verification Report (2026-12-15)

Narrow remediation approved by Marvin after CONDITIONAL PASS.
Separate copy pharma-vision-ai-work2321/. Frozen/prior archives
untouched, $0 spent, no external AI/paid services/real prescriptions,
no new phase.

## Index rebuilt with typed key_types
scripts/build_index.py rerun from existing raw sources into
drug-data-sources/normalized-typed/ (original index preserved):
86,425 names, Egyptian records 23,596, sources drugeye_egypt /
openfda_ndc / rxnorm_prescribable. Loaded entries 83,919.
- clavulanic acid: key_types [active_ingredient] (was generic).
- amoxicillin/gabapentin: [active_ingredient, brand, generic];
  retrieval now picks the safest label (generic > active_ingredient
  > brand) so a multi-type name is never claimed as exact brand.
  This priority fix was caught during this remediation: brand-first
  priority would have mislabeled Amoxicillin as brand.

## Real typed-index verification
- Amoxicillin -> generic 1.0, pharmacist review.
- Clavulanic Acid -> active_ingredient, capped 0.84,
  ingredient_match_only; state ambiguous_abstain due to close
  levulinic acid neighbour (safer abstention, documented).
- Augmentin/Conventin/Coversyl -> brand 1.0, LASA preserved.
- Gabapentin -> generic 1.0. Garbage abstains.

## Duplicate candidates investigation
Duplicates are per-source category rows (Egyptian unverified vs
US/international reference) with distinct source/category/
verification labels. Merging them was tried and broke the
category-separation safety test, so per-source rows are retained
by design; presentation may group visually in a future UI phase.

## Tests
116/116 passing on Python 3.12 (115 existing + 1 new
tests/test_phase2321.py), zero regressions: LASA, abstention,
RBAC, pharmacist review preserved.

## Changed files
- src/pharma_vision/app/retrieval.py (safest-label priority,
  source merging in evidence, dedupe rationale comment)
- tests/test_phase2321.py (new)
- PHASE_2_3_2_1_VERIFICATION_REPORT.md (new)
- drug-data-sources/normalized-typed/ (rebuilt typed index,
  outside repo archive; original index untouched)
