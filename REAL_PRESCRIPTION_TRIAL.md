# Real-prescription trial (2026-12-15, local only)
4 user-supplied prescription photos processed locally; no external
provider, identifiers not recorded here.
Quality: 3 retake_recommended (skew), 1 acceptable, first close-up
unusable (low resolution + skew).
Regions v1 -> v2 (long-stroke removal): close-up 1->2 bands,
GI prescription 4->7, neurology 1->1, gynae full page 1->3.
Detector still merges lines on real handwriting; not solved.
Recognition remains mock: candidate names below were transcribed by
the assistant visually and checked against the typed index
(Sulfasalazine, Pantoloc, Tegretol, Amigraine, Spiritomega, Suprax,
Clarinase, Rowatinex exact brand/generic matches; Zolmosdan and
Condance/Pronivel readings ambiguous/abstain). This validates
retrieval, NOT handwriting recognition accuracy.
Next real step: provider/model recognition decision (2.6) or a
local OCR model evaluation, plus region detector redesign.

## Regions v3 (valley splitting)
Tall merged bands split recursively at ink valleys. Real counts:
close-up 3, GI 10, neurology 11, gynae 9 regions (incl. printed
header/footer bands). Deskew rotation was tested and rejected
(it reduced region counts). Still no recognition claim.

## Free ensemble trial (gynae crop, consented, identifiers removed)
Gemini two independent passes agreed on most lines; OCR.space free
was near-garbage on handwriting (kept as weak signal only).
Retrieval resolved e.g. Pravotin Plus 0.96, Spiritomega, Candicure,
Suprax/Rowachol exact; several lines abstained. Two-pass agreement
+ index correction is the tuned free configuration; Azure/Google
free tiers still need marvin's own account signup to join ensemble.
