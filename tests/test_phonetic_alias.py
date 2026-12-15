import sys, unittest
sys.path.insert(0, "src")
from pharma_vision.app.retrieval import _phonetic_key, _phonetic_similarity
from pharma_vision.app.aliases import alias_candidate
class T(unittest.TestCase):
    def test_phonetic(self):
        self.assertGreaterEqual(_phonetic_similarity("sedel", "sedal"), 0.8)
        self.assertGreater(_phonetic_similarity("condiche", "candicure"), 0.5)
        self.assertEqual(_phonetic_key("pharmacy"), _phonetic_key("farmasi"))
    def test_alias(self):
        c = alias_candidate("Sedel", {"sedel": {"drug": "Sedal", "reviewed": True, "reviewer": "x"}})
        self.assertEqual(c["name"], "Sedal"); self.assertFalse(c["confirmed"])
if __name__ == "__main__": unittest.main()
