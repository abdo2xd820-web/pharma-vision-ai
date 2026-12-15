# Test Dataset Organisation and Split Strategy

## Organisation

```
dataset/
  manifest.jsonl          # one annotation-manifest entry per line (schema-validated)
  images/                 # encrypted storage in production; hashes in manifest
  splits/
    train.txt             # sample_ids
    dev.txt
    test.txt              # frozen; changes require a new dataset version
  reports/                # metric reports per model/pipeline version
```

Dataset versioning: `dataset-vMAJOR.MINOR` with a changelog (samples added/removed, annotation fixes). Every metric report names the dataset version, pipeline version, model versions and prompt versions.

## Coverage targets (slices that must exist before claims are made)

- Legibility: clean, medium, extremely difficult.
- Language: Arabic, English, mixed Arabic-English lines.
- Forms: tablets, capsules, syrups/suspensions, injections, suppositories, creams/ointments/gels, eye/ear/nasal drops and sprays, inhalers, sachets, patches.
- Specialties: paediatrics, internal medicine, dermatology, orthopaedics, OB/GYN, ENT/allergy, ophthalmology.
- Adversarial: LASA pairs, missing letters, ambiguous numbers/decimal points, similar strengths, overlapping handwriting, faded ink, tilted/low-resolution photos, printed-template handwriting.

## Split strategy

- Default ratio: 70% train / 15% dev / 15% test, stratified by (legibility × language_mix) so hard cases exist in every split.
- Deterministic: seeded hash of `sample_id`; same input always yields the same split (`pharma_vision.dataset_split`).
- No leakage: prescriptions from the same patient/pharmacy batch, and near-duplicate images (same SHA-256 or perceptual duplicates), must land in one split only. The splitter groups by an optional `group_id` when present in working data.
- Test set is frozen per dataset version and used for release gates; dev set is for threshold tuning; train set only for training/fine-tuning with properly licensed, consented data.
- Small-data honesty: until the test set is large enough, report confidence intervals with every metric and do not claim the near-zero false-positive target is achieved.

## Metrics reported every run

False-positive identification rate, false-negative rate, selective accuracy, coverage, abstention rate, calibration error, per-language and per-form slices, latency, cost per prescription — per model and end-to-end. See `pharma_vision.metrics`.
