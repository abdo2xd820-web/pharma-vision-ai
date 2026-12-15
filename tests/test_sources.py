import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from pharma_vision.sources import build_name_index, merge_rxnorm, normalize_name


class TestSources(unittest.TestCase):
    def test_registry_licences_and_quarantine(self):
        registry = json.loads((ROOT / "data/sources/registry.json").read_text(encoding="utf-8"))
        by_id = {s["source_id"]: s for s in registry["sources"]}
        self.assertEqual(by_id["openfda_ndc"]["status"], "downloaded")
        self.assertIn("CC0", by_id["openfda_ndc"]["licence"])
        self.assertEqual(by_id["scraped_egyptian_datasets"]["status"], "quarantined")
        self.assertNotIn("commercial", by_id["scraped_egyptian_datasets"]["allowed_uses"])
        self.assertNotIn("commercial", by_id["who_eml_2025"]["allowed_uses"])  # non-commercial licence

    def test_name_index_from_ndc_records(self):
        records = [{
            "finished": True, "brand_name": "Augmentin", "generic_name": "AMOXICILLIN AND CLAVULANATE",
            "dosage_form": "TABLET", "route": ["ORAL"],
            "active_ingredients": [{"name": "AMOXICILLIN", "strength": "875 mg/1"}],
        }, {
            "finished": False, "brand_name": "BulkThing", "generic_name": "X",
            "dosage_form": "POWDER", "route": [], "active_ingredients": [],
        }]
        index = build_name_index(records)
        self.assertIn("augmentin", index)
        self.assertIn("amoxicillin", index)
        self.assertNotIn("bulkthing", index)  # unfinished filtered out
        self.assertEqual(index["augmentin"]["forms"], ["Tablet"])
        self.assertEqual(index["augmentin"]["sources"], ["openfda_ndc"])

    def test_merge_rxnorm_adds_vocabulary(self):
        index = merge_rxnorm({}, [{"rxcui": "123", "name": "Gabapentin", "term_type": "IN"}])
        self.assertEqual(index["gabapentin"]["rxcui"], "123")
        self.assertEqual(normalize_name("  Augmentin® 1g "), "augmentin 1g")


if __name__ == "__main__":
    unittest.main()


class TestEgyptianLayer(unittest.TestCase):
    def test_parse_egyptian_names(self):
        from pharma_vision.sources import parse_egyptian_product_name
        p = parse_egyptian_product_name("CONVENTIN 300 MG 30 CAPS.")
        self.assertEqual(p["brand"], "Conventin")
        self.assertEqual(p["dosage_form"], "capsule")
        self.assertIn("300 MG", p["strengths"])
        p = parse_egyptian_product_name("COVERSYL PLUS 5/1.25 MG 15 TABS.")
        self.assertEqual(p["brand"], "Coversyl Plus")
        self.assertEqual(p["dosage_form"], "tablet")
        p = parse_egyptian_product_name("AUGMENTIN DUO 228MG/5ML SUSP. 70 ML")
        self.assertEqual(p["dosage_form"], "suspension")
        self.assertNotIn("70 ML", p["strengths"])  # pack size, not strength

    def test_merge_egyptian_resolves_local_brands(self):
        from pharma_vision.sources import merge_egyptian
        records = [{
            "brand": "Conventin", "strengths": ["300 MG"], "dosage_form": "capsule",
            "active_ingredients": ["Gabapentin"], "route_raw": "ORAL.SOLID",
        }, {
            "brand": "Coversyl", "strengths": ["5MG"], "dosage_form": "tablet",
            "active_ingredients": ["Perindopril"], "route_raw": "ORAL.SOLID",
        }]
        index = merge_egyptian({}, records)
        self.assertEqual(index["conventin"]["ingredients"], ["Gabapentin"])
        self.assertEqual(index["coversyl"]["ingredients"], ["Perindopril"])
        self.assertIn("drugeye_egypt", index["conventin"]["sources"])

    def test_drugeye_provenance_wording(self):
        registry = json.loads((ROOT / "data/sources/registry.json").read_text(encoding="utf-8"))
        entry = next(s for s in registry["sources"] if s["source_id"] == "drugeye_egypt")
        self.assertEqual(entry["licence"], "user-stated permission, licence text not found in APK")
        self.assertNotIn("training", entry["allowed_uses"])
        self.assertNotIn("commercial", entry["allowed_uses"])
