"""Phase 2.2 region detection tests (category 3 only)."""
import unittest
try:
    from tests.test_phase20 import Phase20Case
    from tests.test_phase21 import synthetic_png
except ImportError:
    from test_phase20 import Phase20Case
    from test_phase21 import synthetic_png
from pharma_vision.app.regions import detect_regions

class TestRegions(Phase20Case):
    def test_detects_synthetic_lines_bound_to_image(self):
        result = detect_regions(synthetic_png())
        # Header + 4 medication lines in the synthetic fixture.
        self.assertGreaterEqual(len(result["regions"]), 4)
        for r in result["regions"]:
            b = r["bbox"]
            self.assertTrue(0 <= b["x"] <= 1 and 0 <= b["y"] <= 1)
            self.assertTrue(0 < b["w"] <= 1 and 0 < b["h"] <= 1)
        ys = [r["bbox"]["y"] for r in result["regions"]]
        self.assertEqual(ys, sorted(ys))
        pharm = self.login("pharm@demo.local", "pharm-pass-123")
        _, body = self.upload(pharm, png=synthetic_png())
        rx = body["prescription_id"]
        status, resp = self.call("POST", f"/api/v1/prescriptions/{rx}/regions", {}, pharm)
        self.assertEqual(status, 200, resp)
        self.assertEqual(resp["image_id"], body["image_id"])
        self.assertIn("no text recognition", resp["scope_note"])
    def test_blank_image_no_regions(self):
        import io
        from PIL import Image
        buf = io.BytesIO(); Image.new("RGB",(800,1000),(255,255,255)).save(buf,format="PNG")
        self.assertEqual(detect_regions(buf.getvalue())["regions"], [])
if __name__ == "__main__":
    unittest.main()
