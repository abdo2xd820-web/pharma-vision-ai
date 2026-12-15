"""Phase 2.3.2 remediation: ingredient/brand separation, fail-safe
index loading, resource limits. Synthetic fixtures only."""
import json
import tempfile
import unittest
from pathlib import Path

try:
    from tests.test_phase20 import Phase20Case
except ImportError:
    from test_phase20 import Phase20Case

from pharma_vision.app.retrieval import NameIndex, clear_index_cache, retrieve
from pharma_vision.sources import merge_egyptian


def write_index(raw) -> str:
    fh = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
    json.dump(raw, fh)
    fh.close()
    clear_index_cache()
    return fh.name


def record(display, ingredients, brands, key_types=None):
    r = {"display_name": display, "forms": ["tablet"],
         "strengths": ["1g"], "ingredients": ingredients,
         "brands": brands, "routes": [], "sources": ["drugeye_egypt"],
         "egyptian_product_count": 3}
    if key_types is not None:
        r["key_types"] = key_types
    return r


INDEX = {
    "augmentin": record("Augmentin", ["Amoxicillin", "Clavulanic Acid"],
                        ["Augmentin"], ["brand"]),
    # Legacy-style ingredient key: display is a containing brand.
    "amoxicillin": record("Augmentin", ["Amoxicillin", "Clavulanic Acid"],
                          ["Augmentin", "Amoxil", "Hiconcil"]),
    "clavulanic acid": record("Augmentin",
                              ["Amoxicillin", "Clavulanic Acid"],
                              ["Augmentin"], ["active_ingredient"]),
    "conventin": record("Conventin", ["Gabapentin"], ["Conventin"],
                        ["brand"]),
    "coversyl": record("Coversyl", ["Perindopril"], ["Coversyl"],
                       ["brand"]),
    "gabapentin": record("Conventin", ["Gabapentin"],
                         ["Conventin", "Gabatin"]),
}


class TestIngredientSeparation(unittest.TestCase):
    def setUp(self):
        self.path = write_index(INDEX)

    def test_amoxicillin_is_not_augmentin_exact_match(self):
        r = retrieve("Amoxicillin", index_path=self.path)
        top = r["candidates"][0]
        self.assertEqual(top["matched_key_type"], "active_ingredient")
        self.assertEqual(top["matched_key"], "amoxicillin")
        self.assertNotIn("Augmentin", top["name"])
        self.assertLessEqual(top["score"], 0.84)
        self.assertTrue(top["evidence"]["ingredient_match_only"])
        self.assertIn("Augmentin", top["evidence"]["related_brands"])
        self.assertFalse(top["confirmed"])
        self.assertEqual(r["state"], "requires_pharmacist_review")

    def test_brand_query_still_brand(self):
        r = retrieve("Augmentin", index_path=self.path)
        top = r["candidates"][0]
        self.assertEqual(top["matched_key_type"], "brand")
        self.assertIn("Augmentin", top["name"])

    def test_multi_ingredient_and_shared_ingredient(self):
        r = retrieve("Clavulanic Acid", index_path=self.path)
        self.assertEqual(r["candidates"][0]["matched_key_type"],
                         "active_ingredient")
        r = retrieve("Gabapentin", index_path=self.path)
        top = r["candidates"][0]
        # Generic-name or ingredient match is fine; a brand is not.
        self.assertIn(top["matched_key_type"],
                      ("active_ingredient", "generic"))
        self.assertNotIn("Conventin", top["name"])

    def test_merge_egyptian_types(self):
        idx = merge_egyptian({}, [{
            "brand": "Augmentin", "dosage_form": "tablet",
            "strengths": ["1g"],
            "active_ingredients": ["Amoxicillin", "Clavulanic Acid"],
            "route_raw": "ORAL"}])
        self.assertEqual(idx["amoxicillin"]["display_name"], "Amoxicillin")
        self.assertEqual(idx["amoxicillin"]["key_types"],
                         ["active_ingredient"])
        self.assertEqual(idx["augmentin"]["key_types"], ["brand"])

    def test_lasa_and_abstention_preserved(self):
        r = retrieve("Conventin", index_path=self.path)
        self.assertTrue(any("Coversyl" in c["name"]
                            for c in r["candidates"]))
        self.assertEqual(retrieve("xqzwkj", index_path=self.path)["state"],
                         "abstain_unreadable")


class TestFailSafeIndex(unittest.TestCase):
    def test_malformed_records_never_crash(self):
        raw = dict(INDEX)
        raw.update({
            "bad1": {"sources": [["unhashable"]], "display_name": "X"},
            "bad2": {"sources": 42, "display_name": "X"},
            "bad3": {"sources": ["drugeye_egypt"], "forms": {"a": 1},
                     "display_name": "X"},
            "bad4": {"sources": ["drugeye_egypt"],
                     "ingredients": [[["nested"]]], "display_name": "X"},
            "bad5": {"sources": ["drugeye_egypt"],
                     "display_name": {"nested": True}},
            "bad6": "not-a-record",
            "bad7": {"sources": ["drugeye_egypt"],
                     "egyptian_product_count": True, "display_name": "X"},
        })
        path = write_index(raw)
        r = retrieve("Augmentin", index_path=path)
        self.assertEqual(r["catalog"]["index_status"], "loaded")
        self.assertIn("Augmentin", r["candidates"][0]["name"])

    def test_oversized_records_rejected_safely(self):
        raw = {
            "x" * 5000: record("Huge", [], ["Huge"], ["brand"]),
            "bigcoll": {**record("Big", [], ["Big"], ["brand"]),
                        "forms": ["tablet"] * 10000},
            "bigstr": {**record("Big", [], ["Big"], ["brand"]),
                       "display_name": "y" * 100000},
            "augmentin": INDEX["augmentin"],
        }
        path = write_index(raw)
        r = retrieve("Augmentin", index_path=path)
        self.assertEqual(r["catalog"]["index_status"], "loaded")
        self.assertIn("Augmentin", r["candidates"][0]["name"])

    def test_all_invalid_falls_back_to_seed_no_path_leak(self):
        path = write_index({"bad": {"sources": [["unhashable"]]}})
        r = retrieve("Augmentin", index_path=path)
        self.assertEqual(r["catalog"]["source"], "seed")
        self.assertIn(r["catalog"]["index_status"], ("invalid", "corrupt"))
        self.assertNotIn(path, json.dumps(r))
        self.assertIn("Augmentin", r["candidates"][0]["name"])

    def test_nameindex_direct_malformed(self):
        idx = NameIndex({"a": {"sources": [[]]}, "b": None,
                         "conventin": INDEX["conventin"]})
        self.assertEqual(len(idx.entries), 1)


class TestRbacPreserved(Phase20Case):
    def test_candidates_pharmacist_only(self):
        doctor = self.login("doctor@demo.local", "doctor-pass-123")
        self.assertEqual(self.call("POST", "/api/v1/candidates",
                                   {"raw_text": "Amoxicillin"}, doctor)[0],
                         403)
        pharm = self.login("pharm@demo.local", "pharm-pass-123")
        status, _ = self.call("POST", "/api/v1/candidates",
                              {"raw_text": "Amoxicillin"}, pharm)
        self.assertEqual(status, 200)


if __name__ == "__main__":
    unittest.main()
