# Drug Data Sources — Free, Trusted, Licence-Checked

Downloaded 2026-12-15 into `drug-data-sources/raw/` (outside the code repo; hashes and counts in the manifest). Registry: `data/sources/registry.json`.

## What we now have locally

| Source | Records | Licence | What it proves |
|---|---:|---|---|
| openFDA NDC Directory | 138,921 listings (117,248 finished), 40,569 brand names, 7,675 ingredients, 142 dosage forms | CC0 | Ingredient ↔ brand ↔ form ↔ strength combinations exist |
| openFDA Drugs@FDA | 29,516 applications | CC0 | US-approved products |
| openFDA Orange Book | 49,166 product rows | CC0 | US therapeutic equivalence |
| RxNorm prescribable subset (mirror CSVs) | 82,013 concepts, 5,904 ingredients | Public domain subset | Normalized names, RxCUI codes, brand→ingredient links |
| EMA medicines table | ~2,785 medicines | EMA reuse (attribution) | EU centrally authorised brands/substances |
| WHO Essential Medicines 2025 | 24th list PDF | CC BY-NC-SA (non-commercial) | Priority/essential ingredient-form combinations |

## The honest gap

None of these prove **Egyptian** registration, Egyptian trade names, local pack sizes or prices. Egyptian brands (the names actually handwritten on Egyptian prescriptions) still need:

1. Official EDA EDDB access/permission or a licensed Egyptian dataset, and/or
2. A pharmacist-curated Egyptian seed (Phase 0 structure), verified record by record.

Unofficial scraped Egyptian datasets exist online (~12,000 rows claimed by one project), but their licence/provenance is unclear and the EDA portal sits behind a verification code. Per the approved specification they are **quarantined**: usable only as a lead list to verify, never as trusted data or commercial training data.

## Deferred by size (registered, not downloaded yet)

- openFDA drug labeling: 14 files, ~1.8 GB — download at the label/RAG phase; API meanwhile.
- DailyMed full SPL release: multi-GB parts; same label family.
- ChEMBL: CC BY-SA share-alike — API lookup only, segregated from commercial data.

## How the layers combine

Global layer (downloaded): ingredient names, brand-name vocabulary, plausible forms/strengths, LASA candidate generation, spelling variants.
Egyptian layer (to build): local brands, registration numbers, packs, prices — pharmacist-reviewed, provenance per record.
Matching rule: a candidate supported only by the global layer is labelled as such; Egyptian availability is claimed only from the Egyptian layer.

## Egyptian layer added 2026-12-15: DRUG EYE database

Marvin supplied the DRUG EYE APK (v25.07) and stated the program allows using the data («البرنامج سامح عادي نستخدم البيانات»). No licence text was found inside the APK, so provenance is recorded exactly as **"user-stated permission, licence text not found in APK"** — never as a documented licence, and not for commercial training without documented permission.

Extracted `persons` table: **23,596 Egyptian products**, 21,361 with active ingredients, 16,638 unique brands, 7,271 unique ingredients, 5,013 companies. Normalized into `egyptian-products.jsonl` (brand, parsed strengths, parsed dosage form, ingredients, company, pharmacology, route, price) and merged into the name index: **62,586 → 86,425 names**. Conventin (7 products, gabapentin, tablet/capsule, 100–800 mg) and Coversyl (6 products, perindopril ± indapamide, 5/10 mg) now resolve.

Data-quality warnings: records are `unverified`; prices have no as-of date and some are clearly outdated; some routes are wrong in the source; cosmetics/hair/skin products are included. Pharmacist review still required before clinical presentation.

## Label files downloaded 2026-12-15

openFDA drug labeling (SPL): 14 zip partitions, 1.88 GB, **265,895 label records**, export 2026-12-14, CC0. Zip integrity verified for all 14 files. Stored under `drug-data-sources/raw/openfda-label/`. This is US label text (indications, warnings, contraindications, drug-interaction sections) for the future RAG/clinical-reference layer with citations — not Egyptian label text and not a structured interaction database.
