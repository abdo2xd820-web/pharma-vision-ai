"""Schema + domain validation for PHARMA VISION AI payloads.

Domain rules enforced beyond JSON Schema:
- Context evidence weight must not dominate visual evidence.
- Ambiguous/unreadable items must not present a selected candidate as confirmed.
- LASA items must require pharmacist confirmation.
- Unverified seed records must be labelled unverified (schema) and may not
  claim training/commercial use without a licence that allows it.
- Pharmacist corrections need audit + independent review before training.
"""
from __future__ import annotations

import json
from pathlib import Path

try:
    import jsonschema
except ImportError:  # pragma: no cover
    jsonschema = None

ROOT = Path(__file__).resolve().parents[2]
SCHEMAS = ROOT / "schemas"

# Context is a bounded reranking signal only (Phase 1 v2, principle 2).
MAX_CONTEXT_WEIGHT = 0.25


def load_schema(name: str) -> dict:
    return json.loads((SCHEMAS / name).read_text(encoding="utf-8"))


def validate_schema(instance: dict, schema_name: str) -> list[str]:
    """Return list of schema error messages (empty = valid)."""
    if jsonschema is None:
        return ["jsonschema package not installed"]
    schema = load_schema(schema_name)
    # Resolve the medication $ref for prescription payloads.
    store = {}
    for path in SCHEMAS.glob("*.schema.json"):
        doc = json.loads(path.read_text(encoding="utf-8"))
        store[path.name] = doc
        if "$id" in doc:
            store[doc["$id"]] = doc
    from referencing import Registry, Resource
    registry = Registry().with_resources(
        [(uri, Resource.from_contents(doc)) for uri, doc in store.items()])
    validator = jsonschema.Draft202012Validator(schema, registry=registry)
    return [f"{list(e.path)}: {e.message}" for e in sorted(validator.iter_errors(instance), key=str)]


def validate_medication_domain(med: dict) -> list[str]:
    errors: list[str] = []
    status = med.get("recognition_status")
    candidates = med.get("candidates", [])
    selected = med.get("selected_candidate_index")

    if status in ("ambiguous", "unreadable") and selected is not None:
        errors.append(
            f"item {med.get('item_number')}: {status} item must not select a candidate as confirmed"
        )
    if status == "high_confidence" and not candidates:
        errors.append(f"item {med.get('item_number')}: high_confidence requires at least one candidate")
    if selected is not None and not (0 <= selected < len(candidates)):
        errors.append(f"item {med.get('item_number')}: selected_candidate_index out of range")

    for cand in candidates:
        ev = cand.get("evidence", {})
        visual, context = ev.get("visual", 0), ev.get("context", 0)
        if context > MAX_CONTEXT_WEIGHT:
            errors.append(
                f"candidate {cand.get('trade_name')}: context weight {context} exceeds cap {MAX_CONTEXT_WEIGHT}"
            )
        if context > visual:
            errors.append(
                f"candidate {cand.get('trade_name')}: context evidence must never outweigh visual evidence"
            )

    lasa = med.get("lasa_warning") or {}
    if lasa.get("is_lasa_pair") and not lasa.get("requires_confirmation"):
        errors.append(f"item {med.get('item_number')}: LASA pair must require pharmacist confirmation")
    if lasa.get("is_lasa_pair") and status == "high_confidence":
        errors.append(f"item {med.get('item_number')}: LASA pair cannot be high_confidence without verification")
    return errors


def validate_prescription(payload: dict) -> list[str]:
    errors = validate_schema(payload, "prescription.schema.json")
    for med in payload.get("medications", []):
        errors.extend(validate_medication_domain(med))
    cost = payload.get("cost", {})
    per_provider_sum = sum(p.get("cost", 0) for p in cost.get("per_provider", []))
    if abs(per_provider_sum - cost.get("total", 0)) > 1e-6:
        errors.append("cost.total must equal sum of per_provider costs")
    return errors


def validate_seed_record(record: dict) -> list[str]:
    errors = validate_schema(record, "drug-seed-record.schema.json")
    prov = record.get("provenance", {})
    if prov.get("verification_status") == "unverified":
        allowed = set(prov.get("allowed_uses", []))
        if allowed & {"training", "commercial"}:
            errors.append("unverified record must not claim training/commercial use")
        if prov.get("reviewed_by"):
            errors.append("unverified record must not name a reviewer; use pharmacist_reviewed")
    if prov.get("verification_status") in ("pharmacist_reviewed", "verified"):
        if not prov.get("last_verified_at"):
            errors.append("reviewed/verified record requires last_verified_at")
    return errors


CORRECTION_STATES = ["submitted", "audited", "independently_reviewed", "approved_for_training", "rejected"]


def validate_correction(correction: dict) -> list[str]:
    """Pharmacist corrections: audit + independent review before training."""
    errors: list[str] = []
    state = correction.get("state", "submitted")
    if state not in CORRECTION_STATES:
        errors.append(f"unknown correction state: {state}")
    if state in ("independently_reviewed", "approved_for_training"):
        reviewer = correction.get("independently_reviewed_by")
        if not reviewer:
            errors.append("independent review requires independently_reviewed_by")
        elif reviewer == correction.get("corrected_by"):
            errors.append("independent reviewer must differ from the correcting pharmacist")
    if state == "approved_for_training" and not correction.get("audited_by"):
        errors.append("approved_for_training requires audited_by")
    return errors
