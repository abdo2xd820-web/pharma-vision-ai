"""Phase 2.3 retrieval/ranking tests."""
import unittest
try:
    from tests.test_phase20 import Phase20Case
except ImportError:
    from test_phase20 import Phase20Case
from pharma_vision.app.retrieval import retrieve

class TestRetrieval(Phase20Case):
    def test_exact_match_requires_review_never_confirmed(self):
        r = retrieve("Augmentin", form="tablet", strength="1 g")
        self.assertEqual(r["state"], "requires_pharmacist_review")
        self.assertIn("Augmentin", r["candidates"][0]["name"])
        self.assertTrue(all(not c["confirmed"] for c in r["candidates"]))
        self.assertTrue(all(c["verification_status"] for c in r["candidates"]))
    def test_lasa_surfaced_and_garbage_abstains(self):
        r = retrieve("Conventin")
        names = [c["name"] for c in r["candidates"]]
        self.assertTrue(any("Coversyl" in n for n in names))
        self.assertEqual(retrieve("xqzwkj")["state"], "abstain_unreadable")
    def test_context_bonus_capped(self):
        r = retrieve("Augmentin", context_hint="amoxicillin")
        for c in r["candidates"]:
            self.assertLessEqual(c["evidence"].get("context_bonus_capped", 0), 0.05)
    def test_endpoint_rbac(self):
        pharm = self.login("pharm@demo.local", "pharm-pass-123")
        status, body = self.call("POST", "/api/v1/candidates",
                                 {"raw_text": "Conventin"}, pharm)
        self.assertEqual(status, 200, body)
        doctor = self.login("doctor@demo.local", "doctor-pass-123")
        self.assertEqual(self.call("POST", "/api/v1/candidates",
                                   {"raw_text": "Conventin"}, doctor)[0], 403)
if __name__ == "__main__":
    unittest.main()
