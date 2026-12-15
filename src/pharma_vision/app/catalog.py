"""Drug catalog categories. Source + verification status always travel
with a candidate; categories are never conflated in presentation."""
from __future__ import annotations

import hashlib

CATEGORIES = {
    "egyptian_verified": "Pharmacist-verified Egyptian product",
    "egyptian_unverified": "Unverified Egyptian catalog entry",
    "international_reference": "International reference name",
    "us_fda_labeling": "US FDA labeling reference (United States)",
}

# Phase 2.0 seed for the mock flow only. Real retrieval arrives in 2.3
# against the full Egyptian catalog with per-record verification status.
SEED_CANDIDATES = {
    "augmentin": [
        {"name": "Augmentin 1 g tablet", "ingredient": "Amoxicillin + Clavulanic acid",
         "category": "egyptian_unverified", "source_id": "drugeye_egypt",
         "verification_status": "unverified"},
        {"name": "Augmentin (US label)", "ingredient": "Amoxicillin + Clavulanate",
         "category": "us_fda_labeling", "source_id": "openfda_label",
         "verification_status": "reference_only", "jurisdiction": "United States"},
    ],
    "conventin": [
        {"name": "Conventin 300 mg capsule", "ingredient": "Gabapentin",
         "category": "egyptian_unverified", "source_id": "drugeye_egypt",
         "verification_status": "unverified"},
        # LASA neighbour: always shown, never silently dropped.
        {"name": "Coversyl 5 mg tablet", "ingredient": "Perindopril",
         "category": "egyptian_unverified", "source_id": "drugeye_egypt",
         "verification_status": "unverified", "lasa_of": "Conventin"},
        {"name": "Gabapentin", "ingredient": "Gabapentin",
         "category": "international_reference", "source_id": "rxnorm_prescribable",
         "verification_status": "reference_only"},
    ],
}


def present_candidate(candidate: dict, rank: int, evidence: dict, state: str) -> dict:
    """Presentation contract: category label + verification status beside
    every candidate; rank 1 never implies confirmed."""
    candidate_id = "cand_" + hashlib.sha256(
        f"{candidate['source_id']}|{candidate['category']}|{candidate['name']}".encode()
    ).hexdigest()[:16]
    return {
        "candidate_id": candidate_id,
        "rank": rank,
        "name": candidate["name"],
        "ingredient": candidate.get("ingredient"),
        "category": candidate["category"],
        "category_label": CATEGORIES[candidate["category"]],
        "source_id": candidate["source_id"],
        "verification_status": candidate["verification_status"],
        "jurisdiction": candidate.get("jurisdiction"),
        "lasa_of": candidate.get("lasa_of"),
        "matched_key": candidate.get("matched_key"),
        "matched_key_type": candidate.get("matched_key_type"),
        "evidence": evidence,
        "state": state,  # e.g. requires_pharmacist_review; never auto-confirmed
        "confirmed": False,
    }
