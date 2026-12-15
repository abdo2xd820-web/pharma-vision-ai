"""Phase 2.5: evaluation harness — five categories, always separate.

Synthetic results are engineering evidence only and must never be
presented as real-world handwriting accuracy.
"""
from __future__ import annotations

from .regions import detect_regions
from .retrieval import retrieve


def evaluate_synthetic(synthetic_png: bytes, expected_min_regions: int) -> dict:
    regions = detect_regions(synthetic_png)["regions"]
    cases = [("Augmentin", "requires_pharmacist_review"),
             ("Conventin", None),  # LASA: any non-confirmed state
             ("xqzwkj", "abstain_unreadable")]
    retrieval_results = []
    for raw, expected in cases:
        result = retrieve(raw)
        ok = expected is None or result["state"] == expected
        retrieval_results.append({"raw": raw, "state": result["state"], "ok": ok,
                                  "any_confirmed": any(
                                      c["confirmed"] for c in result["candidates"])})
    return {
        "categories": {
            "software_api": "covered by automated test suite",
            "preprocessing": "quality matrix (scripts/quality_matrix.py)",
            "detection_segmentation": {
                "regions_found": len(regions),
                "expected_min": expected_min_regions,
                "pass": len(regions) >= expected_min_regions},
            "recognition": "mock provider only; no accuracy claim",
            "drug_identification": {
                "cases": retrieval_results,
                "pass": all(c["ok"] and not c["any_confirmed"]
                            for c in retrieval_results)},
        },
        "scope_note": "Synthetic engineering evidence only; not real-world "
                      "handwriting accuracy.",
    }
