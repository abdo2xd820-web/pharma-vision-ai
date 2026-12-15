# Prescription Annotation Guide (v0.1)

Purpose: create pharmacist-verified ground truth for Egyptian handwritten prescriptions. Annotate what is written, not what should have been prescribed.

## Who annotates

- Two licensed pharmacists independently annotate each prescription.
- A senior pharmacist adjudicates disagreements.
- Annotator IDs are recorded; no annotator reviews their own work as the independent reviewer.

## Consent and privacy (before any image enters the dataset)

- Record `consent_basis`: patient consent, pharmacy agreement, synthetic, or licensed dataset.
- De-identify before annotation: mask patient name, phone, address, doctor name/stamp/signature, clinic letterhead. Flatten masks into pixels.
- Store images in encrypted storage only; manifest stores SHA-256 hash, never a public URL.
- Real prescriptions are never sent to free-tier AI providers.

## Per-prescription fields

- Legibility (high/medium/low), language mix (arabic/english/mixed), specialty if visible.
- Diagnosis only if explicitly written; never infer it.
- Non-medication items separately: lab tests, imaging, follow-up, instructions.

## Per-medication fields

For each item, in written order:

1. Bounding region of the handwritten line.
2. Gold trade name exactly as intended by the prescriber; `null` + `unreadable: true` if genuinely unreadable — do not guess.
3. Active ingredients, dosage form, strength, dose amount, route, frequency, duration, instructions (Arabic as written, then normalised).
4. Flag LASA cases (look-alike/sound-alike risk) and ambiguous numbers/decimal points.
5. Note visible evidence: which letters/numbers are actually legible.

## Rules

- Context may help an annotator, but the gold label must be justified by visible ink; if two readings are plausible, mark ambiguous and record both.
- Abbreviations follow `data/abbreviations.json`; ambiguous tokens (OD, Supp, Drops, Spray) require the disambiguating evidence to be noted.
- Quantities and durations are transcribed as written; inconsistencies are flagged, not corrected.
- Agreement is measured per field; low-agreement fields trigger guide revision and re-annotation of the affected slice.

## Manifest

One JSON object per prescription, validated by `schemas/annotation-manifest.schema.json`. Splits are assigned by the deterministic splitter (see dataset doc), never by hand after seeing model results.
