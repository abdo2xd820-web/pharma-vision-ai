"""Phase 2.3.1 tests: retrieval wired to the full name index.

Uses a small synthetic fixture index in a temp dir — never the real
41MB index. Synthetic fixtures prove engineering behaviour only.
"""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

try:
    from tests.test_phase20 import Phase20Case
except ImportError:
    from test_phase20 import Phase20Case
from pharma_vision.app.retrieval import clear_index_cache, retrieve

FIXTURE_INDEX = {
    # Egyptian-layer-only name (absent from the seed catalog).
    "zorvaxin": {"display_name": "Zorvaxin", "forms": ["capsule"],
                 "strengths": ["250 MG"], "ingredients": ["Zorvaxine"],
                 "brands": ["Zorvaxin"], "routes": ["Oral.Solid"],
                 "sources": ["drugeye_egypt"],
                 "egyptian_product_count": 3},
    "conventin": {"display_name": "Conventin",
                  "forms": ["tablet", "capsule"],
                  "strengths": ["300 MG"], "ingredients": ["Gabapentin"],
                  "sources": ["drugeye_egypt"],
                  "egyptian_product_count": 7},
    "coversyl": {"display_name": "Coversyl", "forms": ["tablet"],
                 "strengths": ["5MG"], "ingredients": ["Perindopril"],
                 "sources": ["drugeye_egypt"],
                 "egyptian_product_count": 6},
    "augmentin": {"display_name": "Augmentin",
                  "forms": ["tablet", "suspension"],
                  "strengths": ["1 GM", "625 MG"],
                  "ingredients": ["Amoxicillin", "Clavulanate Potassium"],
                  "sources": ["openfda_ndc", "rxnorm_prescribable",
                              "drugeye_egypt"],
                  "egyptian_product_count": 12},
    "augmentin duo": {"display_name": "Augmentin Duo",
                      "forms": ["tablet"], "strengths": ["625 MG"],
                      "ingredients": ["Amoxicillin", "Clavulanic Acid"],
                      "sources": ["drugeye_egypt"],
                      "egyptian_product_count": 4},
    "gabapentin": {"display_name": "Gabapentin", "forms": ["capsule"],
                   "strengths": ["300 MG"],
                   "ingredients": ["Gabapentin"],
                   "sources": ["openfda_ndc", "rxnorm_prescribable"]},
    # US-reference-only name.
    "usonlydrug": {"display_name": "Usonlydrug", "forms": ["tablet"],
                   "strengths": ["10 MG"], "ingredients": ["Usonlyine"],
                   "sources": ["openfda_ndc"]},
    # Different-drug close-call pair for ambiguity abstention.
    "zantopra": {"display_name": "Zantopra", "forms": ["tablet"],
                 "strengths": ["20 MG"], "ingredients": ["Alphaine"],
                 "sources": ["drugeye_egypt"]},
    "zantopre": {"display_name": "Zantopre", "forms": ["tablet"],
                 "strengths": ["20 MG"], "ingredients": ["Betaine"],
                 "sources": ["drugeye_egypt"]},
}


class FixtureIndexCase(unittest.TestCase):
    def setUp(self):
        clear_index_cache()
        self.tmp = tempfile.TemporaryDirectory()
        self.index_path = str(Path(self.tmp.name) / "name-index.json")
        Path(self.index_path).write_text(json.dumps(FIXTURE_INDEX))

    def tearDown(self):
        clear_index_cache()
        self.tmp.cleanup()


class TestIndexRetrieval(FixtureIndexCase):
    def test_egyptian_only_hit_with_form_strength_evidence(self):
        r = retrieve("Zorvaxin", form="capsule", strength="250 mg",
                     index_path=self.index_path)
        self.assertEqual(r["catalog"]["index_status"], "loaded")
        self.assertEqual(r["catalog"]["source"], "name_index+seed")
        self.assertEqual(r["catalog"]["index_entries"], len(FIXTURE_INDEX))
        top = r["candidates"][0]
        self.assertEqual(top["name"], "Zorvaxin")
        self.assertEqual(top["category"], "egyptian_unverified")
        self.assertEqual(top["source_id"], "drugeye_egypt")
        self.assertEqual(top["verification_status"], "unverified")
        # Form/strength come from the record fields, not the name.
        self.assertEqual(top["evidence"]["form_match"], "capsule")
        self.assertEqual(top["evidence"]["strength_match"], "250 MG")
        self.assertEqual(r["state"], "requires_pharmacist_review")

    def test_misspelling_and_strength_unit_normalization(self):
        r = retrieve("augmentn", form="tablet", strength="1 g",
                     index_path=self.index_path)
        self.assertEqual(r["candidates"][0]["name"], "Augmentin")
        self.assertEqual(
            r["candidates"][0]["evidence"]["strength_match"], "1 GM")

    def test_category_and_verification_labels_never_conflated(self):
        r = retrieve("Augmentin", index_path=self.index_path)
        by_source = {c["source_id"]: c for c in r["candidates"]
                     if c["name"] == "Augmentin"}
        self.assertEqual(by_source["drugeye_egypt"]["category"],
                         "egyptian_unverified")
        self.assertEqual(by_source["drugeye_egypt"]["verification_status"],
                         "unverified")
        self.assertEqual(by_source["rxnorm_prescribable"]["category"],
                         "international_reference")
        self.assertEqual(
            by_source["rxnorm_prescribable"]["verification_status"],
            "reference_only")
        # All provenances remain visible in evidence even when the
        # per-name presentation cap shows only two rows.
        self.assertEqual(
            set(by_source["drugeye_egypt"]["evidence"]["sources"]),
            {"openfda_ndc", "rxnorm_prescribable", "drugeye_egypt"})
        us = retrieve("Usonlydrug", index_path=self.index_path)
        top = us["candidates"][0]
        self.assertEqual(top["category"], "us_fda_labeling")
        self.assertEqual(top["source_id"], "openfda_ndc")
        self.assertEqual(top["verification_status"], "reference_only")
        self.assertEqual(top["jurisdiction"], "United States")

    def test_lasa_surfaced_both_directions_with_index(self):
        for query, neighbour in (("Conventin", "Coversyl"),
                                 ("Coversyl", "Conventin")):
            r = retrieve(query, index_path=self.index_path)
            names = [c["name"] for c in r["candidates"]]
            self.assertTrue(any(neighbour in n for n in names),
                            (query, names))
            lasa = next(c for c in r["candidates"]
                        if neighbour in c["name"])
            self.assertTrue(lasa["evidence"].get("lasa_neighbour"))
            self.assertEqual(lasa["lasa_of"], query)
            # Scored on its own name, never as an exact match.
            self.assertLess(lasa["score"], 0.55)

    def test_gibberish_abstains_with_index_and_context_cannot_rescue(self):
        r = retrieve("xqzwkj", index_path=self.index_path)
        self.assertEqual(r["state"], "abstain_unreadable")
        r = retrieve("xqzwkj", context_hint="gabapentin",
                     index_path=self.index_path)
        self.assertEqual(r["state"], "abstain_unreadable")

    def test_context_bonus_capped_with_index(self):
        r = retrieve("Zorvaxin", context_hint="zorvaxine",
                     index_path=self.index_path)
        for c in r["candidates"]:
            self.assertLessEqual(
                c["evidence"].get("context_bonus_capped", 0), 0.05)
        self.assertEqual(
            r["candidates"][0]["evidence"]["context_bonus_capped"], 0.05)

    def test_close_call_different_drugs_ambiguous_abstain(self):
        r = retrieve("zantopr", index_path=self.index_path)
        self.assertEqual(r["state"], "ambiguous_abstain")
        names = {c["name"] for c in r["candidates"]}
        self.assertTrue({"Zantopra", "Zantopre"} <= names)

    def test_same_drug_variant_no_false_ambiguity(self):
        r = retrieve("Augmentin", form="tablet", strength="1 g",
                     context_hint="amoxicillin",
                     index_path=self.index_path)
        self.assertEqual(r["state"], "requires_pharmacist_review")

    def test_confirmed_always_false(self):
        for query in ("Augmentin", "Conventin", "Zorvaxin", "xqzwkj",
                      "zantopr"):
            r = retrieve(query, index_path=self.index_path)
            self.assertTrue(all(not c["confirmed"]
                                for c in r["candidates"]), query)
            self.assertLessEqual(len(r["candidates"]), 5)

    def test_exact_match_is_not_its_own_lasa_neighbour(self):
        r = retrieve("Coversyl", index_path=self.index_path)
        self.assertEqual(r["candidates"][0]["name"], "Coversyl")
        self.assertIsNone(r["candidates"][0]["lasa_of"])

    def test_strength_boundary_no_false_match(self):
        # "50 mg" must not match inside the record's "250 MG".
        r = retrieve("Zorvaxin", strength="50 mg",
                     index_path=self.index_path)
        self.assertNotIn("strength_match",
                         r["candidates"][0]["evidence"])
        r = retrieve("Zorvaxin", strength="250mg",
                     index_path=self.index_path)
        self.assertEqual(r["candidates"][0]["evidence"]["strength_match"],
                         "250 MG")

    def test_gibberish_shows_no_zero_similarity_noise(self):
        r = retrieve("xqzwkj", index_path=self.index_path)
        self.assertEqual(r["state"], "abstain_unreadable")
        for c in r["candidates"]:
            self.assertGreaterEqual(c["evidence"]["name_similarity"],
                                    0.35)

    def test_env_var_configuration(self):
        with mock.patch.dict(os.environ,
                             {"PHARMA_NAME_INDEX": self.index_path}):
            r = retrieve("Zorvaxin")
        self.assertEqual(r["catalog"]["index_status"], "loaded")
        self.assertEqual(r["candidates"][0]["name"], "Zorvaxin")


class TestSeedFallback(FixtureIndexCase):
    def test_not_configured_seed_only(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            r = retrieve("Augmentin", form="tablet", strength="1 g")
        self.assertEqual(r["catalog"],
                         {"source": "seed",
                          "index_status": "not_configured",
                          "index_entries": None})
        self.assertIn("Augmentin", r["candidates"][0]["name"])
        self.assertEqual(r["state"], "requires_pharmacist_review")
        # Egyptian-only fixture name is not invented without the index.
        r = retrieve("Zorvaxin", index_path=None)
        self.assertEqual(r["state"], "abstain_unreadable")

    def test_missing_index_fails_safe_to_seed(self):
        r = retrieve("Conventin",
                     index_path=str(Path(self.tmp.name) / "nope.json"))
        self.assertEqual(r["catalog"]["index_status"], "missing")
        self.assertEqual(r["catalog"]["source"], "seed")
        self.assertTrue(any("Coversyl" in c["name"]
                            for c in r["candidates"]))

    def test_corrupt_and_invalid_index_fail_safe(self):
        corrupt = Path(self.tmp.name) / "corrupt.json"
        corrupt.write_text("{not json")
        r = retrieve("Augmentin", index_path=str(corrupt))
        self.assertEqual(r["catalog"]["index_status"], "corrupt")
        self.assertIn("Augmentin", r["candidates"][0]["name"])
        # No filesystem path or exception text leaks into the result.
        self.assertNotIn(str(corrupt), json.dumps(r))
        invalid = Path(self.tmp.name) / "invalid.json"
        invalid.write_text(json.dumps(["not", "a", "dict"]))
        r = retrieve("Augmentin", index_path=str(invalid))
        self.assertEqual(r["catalog"]["index_status"], "invalid")
        self.assertIn("Augmentin", r["candidates"][0]["name"])

    def test_malformed_input_never_crashes(self):
        for raw in (None, 123, "", "x" * 100000):
            r = retrieve(raw, form=123, strength=None,
                         context_hint=["gabapentin"],
                         index_path=self.index_path)
            self.assertEqual(r["state"], "abstain_unreadable")
            self.assertTrue(all(not c["confirmed"]
                                for c in r["candidates"]))


class TestCandidatesEndpointWithIndex(Phase20Case):
    def setUp(self):
        super().setUp()
        clear_index_cache()
        self.index_path = str(Path(self.tmp.name) / "name-index.json")
        Path(self.index_path).write_text(json.dumps(FIXTURE_INDEX))
        self.config.name_index_path = self.index_path

    def tearDown(self):
        clear_index_cache()
        super().tearDown()

    def test_endpoint_index_backed_and_rbac(self):
        pharm = self.login("pharm@demo.local", "pharm-pass-123")
        status, body = self.call("POST", "/api/v1/candidates",
                                 {"raw_text": "Zorvaxin"}, pharm)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["candidates"][0]["name"], "Zorvaxin")
        self.assertEqual(body["catalog"]["index_status"], "loaded")
        doctor = self.login("doctor@demo.local", "doctor-pass-123")
        self.assertEqual(self.call("POST", "/api/v1/candidates",
                                   {"raw_text": "Zorvaxin"}, doctor)[0],
                         403)

    def test_endpoint_corrupt_index_still_answers_from_seed(self):
        Path(self.index_path).write_text("{broken")
        clear_index_cache()
        pharm = self.login("pharm@demo.local", "pharm-pass-123")
        status, body = self.call("POST", "/api/v1/candidates",
                                 {"raw_text": "Augmentin"}, pharm)
        self.assertEqual(status, 200, body)
        self.assertEqual(body["catalog"]["index_status"], "corrupt")
        self.assertIn("Augmentin", body["candidates"][0]["name"])


if __name__ == "__main__":
    unittest.main()
