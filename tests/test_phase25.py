import unittest
try:
    from tests.test_phase21 import synthetic_png
except ImportError:
    from test_phase21 import synthetic_png
from pharma_vision.app.evaluation import evaluate_synthetic
class TestEvaluation(unittest.TestCase):
    def test_categories_separate_and_pass(self):
        r = evaluate_synthetic(synthetic_png(), expected_min_regions=4)
        self.assertEqual(len(r["categories"]), 5)
        self.assertTrue(r["categories"]["detection_segmentation"]["pass"])
        self.assertTrue(r["categories"]["drug_identification"]["pass"])
        self.assertIn("not real-world", r["scope_note"])
if __name__ == "__main__":
    unittest.main()
