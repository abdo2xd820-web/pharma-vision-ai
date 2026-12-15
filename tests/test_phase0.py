import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from pharma_vision import validation
from pharma_vision.dataset_split import split_dataset
from pharma_vision.db import apply_migrations
from pharma_vision.metrics import ItemOutcome, calibration_error, compute_metrics, wilson_interval
from pharma_vision.safety_gate import (
    GateBlocked,
    ProcessingRequest,
    ProviderTerms,
    check_processing_allowed,
    record_spend,
)


def sample_prescription():
    return {
        "prescription_id": "RX-TEST-1",
        "pipeline_version": "0.1.0-phase0",
        "metadata": {"doctor_specialty_detected": "allergy", "specialty_confidence": "medium"},
        "image_quality": {"overall_legibility": "medium", "defects": [], "needs_retake": False},
        "medications": [
            {
                "item_number": 1,
                "recognition_status": "requires_pharmacist_review",
                "raw_visual_evidence": {"visible_characters": "A...mentin 1g", "form_tokens": ["Tab"]},
                "candidates": [
                    {
                        "product_id": None,
                        "trade_name": "Augmentin",
                        "arabic_name": "أوجمنتين",
                        "active_ingredients": ["Amoxicillin", "Clavulanic Acid"],
                        "dosage_form": "tablet",
                        "strength": "1g",
                        "evidence_score": 0.8,
                        "evidence": {"visual": 0.8, "pharmaceutical": 0.9, "context": 0.2},
                        "source": {"source_id": "seed_example_unverified", "verification_status": "unverified"},
                    }
                ],
                "selected_candidate_index": None,
                "dosage": {"frequency_ar": "مرتين يوميًا", "timing_ar": "بعد الأكل", "route_ar": "عن طريق الفم"},
            }
        ],
        "non_medication_items": [],
        "cost": {"currency": "USD", "total": 0.001, "per_provider": [
            {"provider": "example", "model": "example-1", "input_tokens": 1000, "output_tokens": 100, "cost": 0.001}
        ]},
        "safety_disclaimer_ar": "تنبيه: هذه القراءة استرشادية، يرجى مراجعة الصيدلي المختص قبل صرف أو تناول أي دواء.",
    }


class TestSchemasAndDomain(unittest.TestCase):
    def test_valid_prescription_passes(self):
        self.assertEqual(validation.validate_prescription(sample_prescription()), [])

    def test_context_cannot_outweigh_visual(self):
        payload = sample_prescription()
        payload["medications"][0]["candidates"][0]["evidence"] = {
            "visual": 0.1, "pharmaceutical": 0.5, "context": 0.9}
        errors = validation.validate_prescription(payload)
        self.assertTrue(any("context" in e for e in errors))

    def test_ambiguous_must_not_select_candidate(self):
        payload = sample_prescription()
        payload["medications"][0]["recognition_status"] = "ambiguous"
        payload["medications"][0]["selected_candidate_index"] = 0
        errors = validation.validate_prescription(payload)
        self.assertTrue(any("must not select" in e for e in errors))

    def test_lasa_requires_confirmation(self):
        payload = sample_prescription()
        payload["medications"][0]["lasa_warning"] = {
            "is_lasa_pair": True, "confusable_with": ["Coversyl"], "requires_confirmation": False}
        errors = validation.validate_prescription(payload)
        self.assertTrue(any("LASA" in e for e in errors))

    def test_seed_examples_valid_and_labelled_unverified(self):
        data = json.loads((ROOT / "data/seed/seed_drugs.example.json").read_text(encoding="utf-8"))
        for record in data["records"]:
            self.assertEqual(validation.validate_seed_record(record), [])
            self.assertEqual(record["provenance"]["verification_status"], "unverified")

    def test_unverified_seed_cannot_claim_training(self):
        data = json.loads((ROOT / "data/seed/seed_drugs.example.json").read_text(encoding="utf-8"))
        record = data["records"][0]
        record["provenance"]["allowed_uses"] = ["training"]
        self.assertTrue(validation.validate_seed_record(record))

    def test_abbreviations_dictionary(self):
        data = json.loads((ROOT / "data/abbreviations.json").read_text(encoding="utf-8"))
        tokens = {e["token"] for e in data["entries"]}
        for required in ["Tab", "Cap", "Amp", "Supp", "Oint", "1x2", "q8h", "PRN"]:
            self.assertIn(required, tokens)
        ambiguous = [e for e in data["entries"] if e.get("ambiguous")]
        self.assertTrue(all(e.get("notes_ar") for e in ambiguous))

    def test_openapi_contract_parses_and_is_versioned(self):
        api = json.loads((ROOT / "api/openapi.json").read_text(encoding="utf-8"))
        self.assertEqual(api["servers"][0]["url"], "/api/v1")
        for path in ["/prescriptions", "/prescriptions/{prescription_id}/analyze",
                     "/prescriptions/{prescription_id}/verify", "/drugs/search"]:
            self.assertIn(path, api["paths"])

    def test_correction_requires_independent_review(self):
        bad = {"state": "approved_for_training", "corrected_by": "pharm-1",
               "audited_by": "pharm-2", "independently_reviewed_by": "pharm-1"}
        self.assertTrue(validation.validate_correction(bad))
        good = {"state": "approved_for_training", "corrected_by": "pharm-1",
                "audited_by": "pharm-2", "independently_reviewed_by": "pharm-3"}
        self.assertEqual(validation.validate_correction(good), [])


class TestMigrations(unittest.TestCase):
    def test_migrations_apply_and_enforce_rules(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = str(Path(tmp) / "test.db")
            applied = apply_migrations(db, str(ROOT / "db/migrations"))
            self.assertEqual(applied, ["0001_core.sql", "0002_prescriptions_audit_cost.sql",
                                       "0003_phase2_foundations.sql",
                                       "0004_viewer_role.sql",
                                       "0005_phase21.sql",
                                       "0006_phase212.sql",
                                       "0007_phase213.sql",
                                       "0008_phase22.sql"])
            # Idempotent second run.
            self.assertEqual(apply_migrations(db, str(ROOT / "db/migrations")), [])

            conn = sqlite3.connect(db)
            conn.execute("PRAGMA foreign_keys = ON")
            tables = {r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            for required in ["products", "product_presentations", "lasa_pairs",
                             "prescriptions", "pharmacist_corrections", "budget_ledger",
                             "provider_registry", "audit_log", "feature_flags"]:
                self.assertIn(required, tables)

            # Budget ledger hard cap enforced by CHECK constraint.
            conn.execute("INSERT INTO budget_ledger(entry_id, scope, cap_usd, spent_usd) "
                         "VALUES ('b1', 'initial_ai_testing', 10.0, 9.99)")
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute("UPDATE budget_ledger SET spent_usd = 10.01 WHERE entry_id = 'b1'")
            conn.rollback()

            # Correction cannot be approved for training without independent reviewer.
            conn.execute("INSERT INTO users(user_id, role) VALUES ('p1', 'pharmacist')")
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    "INSERT INTO pharmacist_corrections"
                    "(correction_id, corrected_by, correction_json, state) "
                    "VALUES ('c1', 'p1', '{}', 'approved_for_training')")
            conn.close()


class TestSafetyGate(unittest.TestCase):
    def test_free_tier_blocked_for_real_prescription(self):
        provider = ProviderTerms("gemini", "gemini-3.5-flash-lite", tier="free",
                                 privacy_terms_confirmed=True, data_used_for_training=False,
                                 credential_verified=True)
        request = ProcessingRequest(is_real_prescription=True, consent_confirmed=True,
                                    secure_processing_confirmed=True, estimated_cost_usd=0.01)
        with self.assertRaises(GateBlocked):
            check_processing_allowed(provider, request, spent_usd=0.0)

    def test_paid_tier_allowed_when_all_confirmed(self):
        provider = ProviderTerms("gemini", "paid-model", tier="paid",
                                 privacy_terms_confirmed=True, data_used_for_training=False,
                                 credential_verified=True)
        request = ProcessingRequest(is_real_prescription=True, consent_confirmed=True,
                                    secure_processing_confirmed=True, estimated_cost_usd=0.01)
        check_processing_allowed(provider, request, spent_usd=1.0)  # no raise

    def test_unverified_credential_blocked(self):
        provider = ProviderTerms("qwen", "qwen3-vl-plus", tier="paid", credential_verified=False)
        with self.assertRaises(GateBlocked):
            check_processing_allowed(provider, ProcessingRequest(is_real_prescription=False), spent_usd=0.0)

    def test_budget_hard_cap_10_usd(self):
        self.assertAlmostEqual(record_spend(9.99, 0.01), 10.00)
        with self.assertRaises(GateBlocked):
            record_spend(9.99, 0.02)


class TestMetrics(unittest.TestCase):
    def test_metrics_report_coverage_abstention_and_fp(self):
        outcomes = [
            ItemOutcome("Augmentin", "Augmentin", presented_as_confirmed=True, language="mixed", dosage_form="tablet"),
            ItemOutcome("Conventin", "Coversyl", presented_as_confirmed=True, language="english", dosage_form="capsule"),
            ItemOutcome("Zyrtec", None, language="mixed", dosage_form="tablet"),  # abstained
            ItemOutcome("Panadol", "Panadol", language="arabic", dosage_form="tablet"),
        ]
        m = compute_metrics(outcomes)
        self.assertEqual(m["total_items"], 4)
        self.assertAlmostEqual(m["coverage"]["rate"], 0.75)
        self.assertAlmostEqual(m["abstention_rate"]["rate"], 0.25)
        self.assertAlmostEqual(m["selective_accuracy"]["rate"], 2 / 3)
        self.assertAlmostEqual(m["confirmed_false_positive_rate"]["rate"], 1 / 3)
        self.assertIn("ci95", m["false_positive_rate"])
        self.assertIn("by_language", m["slices"])
        self.assertIn("by_dosage_form", m["slices"])

    def test_wilson_interval_widens_for_small_samples(self):
        lo_small, hi_small = wilson_interval(0, 10)
        lo_big, hi_big = wilson_interval(0, 1000)
        self.assertGreater(hi_small - lo_small, hi_big - lo_big)

    def test_calibration_error(self):
        perfect = [(0.9, True)] * 9 + [(0.9, False)]
        self.assertLess(calibration_error(perfect), 0.05)
        overconfident = [(0.99, False)] * 10
        self.assertGreater(calibration_error(overconfident), 0.9)


class TestDatasetSplit(unittest.TestCase):
    def test_deterministic_stratified_no_leakage(self):
        entries = []
        for i in range(100):
            entries.append({
                "sample_id": f"RX-{i:06d}",
                "legibility": ["high", "medium", "low"][i % 3],
                "language_mix": ["arabic", "english", "mixed"][i % 3],
                "group_id": f"batch-{i // 2}",  # pairs must stay together
            })
        first = split_dataset(entries)
        second = split_dataset(entries)
        self.assertEqual(first, second)  # deterministic
        all_ids = first["train"] + first["dev"] + first["test"]
        self.assertEqual(sorted(all_ids), sorted(e["sample_id"] for e in entries))
        # No group leakage across splits.
        location = {}
        for split, ids in first.items():
            for sample_id in ids:
                location[sample_id] = split
        for i in range(0, 100, 2):
            self.assertEqual(location[f"RX-{i:06d}"], location[f"RX-{i + 1:06d}"])
        # Roughly 70/15/15.
        self.assertTrue(55 <= len(first["train"]) <= 85)
        self.assertTrue(5 <= len(first["test"]) <= 30)


if __name__ == "__main__":
    unittest.main()
