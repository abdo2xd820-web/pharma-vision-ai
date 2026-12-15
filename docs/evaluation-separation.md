# Evaluation Separation (binding reporting rule)

Five different things are measured and reported separately, never blended
into one "accuracy" number:

1. **Software/API correctness** — auth, RBAC, isolation, signed URLs,
   audit, privacy gate, storage, deletion. Phase 2.0 tests cover this.
2. **Image preprocessing performance** — quality scoring, deskew,
   contrast/noise handling (Phase 2.1).
3. **Text-region detection & segmentation** — region recall/precision,
   item segmentation correctness (Phase 2.2).
4. **Character/word recognition** — raw transcription error rates per
   language (Arabic/English/mixed), measured on raw output only.
5. **Correct drug identification** — end-to-end medication-level metrics
   from Phase 0: false-positive/false-negative rates, selective
   accuracy, coverage, abstention, Wilson confidence intervals,
   calibration, per-language/per-form slices.

Synthetic tests are acceptable for engineering milestones and prove
software behaviour only. They must never be presented as evidence of
real-world handwriting accuracy. Real-world performance claims require
an independently reviewed, appropriately consented validation dataset
and confidence intervals, with the near-zero confirmed-false-positive
target reported alongside coverage and abstention — never claimed
before that validation exists.

Phase 2.0.1 note: security regression tests (masking, limits, sessions,
audit identity, decision validation, viewer role, retention, frontend
rendering, secret validation) are software-correctness evidence under
category 1 only. They say nothing about recognition or identification
performance.
