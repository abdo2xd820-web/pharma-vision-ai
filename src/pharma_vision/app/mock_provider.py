"""Deterministic mock recognition provider (Phase 2.0).

No external AI provider, no paid calls, no network. Output is fixed for
synthetic demo images so the full review flow can be tested end to end.
Raw recognition is kept strictly separate from drug interpretation, and
uncertain items abstain instead of presenting a confirmed drug.
"""
from __future__ import annotations

import hashlib

from .catalog import SEED_CANDIDATES, present_candidate

PROVIDER_ID = "mock_deterministic_v1"


class MockRecognitionProvider:
    provider_id = PROVIDER_ID
    external = False
    cost_usd = 0.0

    def analyze(self, image_bytes: bytes) -> dict:
        # Deterministic: same image -> same output.
        digest = hashlib.sha256(image_bytes).hexdigest()[:8]
        items = [
            {
                "item_number": 1,
                "bbox": {"x": 0.08, "y": 0.22, "w": 0.62, "h": 0.10},
                "raw_recognition": {"text": "Augmentin 1g tab", "language": "en",
                                    "visible_characters": "Augmentin 1g"},
                "interpretation": {"form": "tablet", "strength": "1 g",
                                   "frequency": "1x2", "timing": "after food"},
                "state": "requires_pharmacist_review",
                "candidates": [
                    present_candidate(c, i + 1,
                                      {"visual": 0.9 - 0.2 * i, "form_strength": 0.9,
                                       "context": 0.0},
                                      "requires_pharmacist_review")
                    for i, c in enumerate(SEED_CANDIDATES["augmentin"])
                ],
            },
            {
                "item_number": 2,
                "bbox": {"x": 0.08, "y": 0.40, "w": 0.55, "h": 0.10},
                "raw_recognition": {"text": "Conventin 300 cap", "language": "en",
                                    "visible_characters": "Con...tin 300"},
                "interpretation": {"form": "capsule", "strength": "300 mg"},
                # Ambiguous LASA case: abstain, show alternatives, confirm nothing.
                "state": "ambiguous_abstain",
                "candidates": [
                    present_candidate(c, i + 1,
                                      {"visual": 0.55 - 0.05 * i, "form_strength": 0.8,
                                       "context": 0.0},
                                      "ambiguous_abstain")
                    for i, c in enumerate(SEED_CANDIDATES["conventin"])
                ],
            },
            {
                "item_number": 3,
                "bbox": {"x": 0.08, "y": 0.58, "w": 0.40, "h": 0.10},
                "raw_recognition": {"text": "", "language": "unknown",
                                    "visible_characters": ""},
                "interpretation": {},
                "state": "unreadable_abstain",
                "candidates": [],
            },
        ]
        return {
            "provider_id": self.provider_id,
            "external_provider_used": False,
            "cost_usd": 0.0,
            "synthetic": True,
            "image_fingerprint": digest,
            "disclaimer": "Mock output on a synthetic image. Not a clinical reading.",
            "items": items,
        }
