"""Phase 2.1 tests: ingestion, quality, variants, rate limiting.

Synthetic only; quality verdicts are technical, not readability claims.
"""
import base64
import hashlib
import io
import unittest

from PIL import Image

from pharma_vision.app.masking import _decode_png
from pharma_vision.app.quality import assess_quality
try:
    from tests.test_phase20 import Phase20Case
except ImportError:
    from test_phase20 import Phase20Case


def _load_matrix_module():
    import importlib.util
    from pathlib import Path
    path = Path(__file__).resolve().parents[1] / "scripts" / "quality_matrix.py"
    spec = importlib.util.spec_from_file_location("quality_matrix", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def synthetic_png(width=1000, height=1400):
    m = _load_matrix_module()
    return m.to_bytes(m.base_image())


class TestRateLimiting(Phase20Case):
    def test_brute_force_lockout_and_audit(self):
        for _ in range(5):
            status, _ = self.call("POST", "/api/v1/auth/login",
                                  {"email": "pharm@demo.local", "password": "wrong"})
            self.assertEqual(status, 401)
        # Even the correct password is now locked out progressively.
        status, body = self.call("POST", "/api/v1/auth/login",
                                 {"email": "pharm@demo.local",
                                  "password": "pharm-pass-123"})
        self.assertEqual(status, 429)
        self.assertGreater(body["retry_after_seconds"], 0)
        admin = self.login("admin@demo.local", "admin-pass-123")
        _, audit = self.call("GET", "/api/v1/audit", token=admin)
        actions = [a["action"] for a in audit["audit"]]
        self.assertIn("auth.login.failed", actions)
        self.assertIn("auth.login.locked", actions)


class TestIngestDecode(Phase20Case):
    def test_corrupt_image_rejected(self):
        pharm = self.login("pharm@demo.local", "pharm-pass-123")
        truncated = synthetic_png()[:200]  # valid header, truncated body
        status, body = self.upload(pharm, png=truncated)
        self.assertEqual(status, 400)
        self.assertIn("decode", body["error"])


class TestQualityFlow(Phase20Case):
    def test_quality_verdict_and_retake_replace(self):
        pharm = self.login("pharm@demo.local", "pharm-pass-123")
        _, body = self.upload(pharm, png=synthetic_png())
        rx = body["prescription_id"]
        status, report = self.call("POST", f"/api/v1/prescriptions/{rx}/quality", {}, pharm)
        self.assertEqual(status, 200, report)
        self.assertEqual(report["verdict"], "acceptable")
        self.assertEqual(report["thresholds_version"], "quality-thresholds-v1")
        self.assertEqual(report["metrics"]["width_px"], 1000)  # pixels, not DPI
        self.assertIn("not handwriting readability", report["scope_note"])
        # Retake: replace image, previous retained.
        status, replaced = self.call(
            "POST", f"/api/v1/prescriptions/{rx}/replace-image",
            {"consent_basis": "synthetic", "content_type": "image/png",
             "image_base64": base64.b64encode(synthetic_png()).decode()}, pharm)
        self.assertEqual(status, 201, replaced)
        with self.app.db() as conn:
            count = conn.execute(
                "SELECT COUNT(*) FROM prescription_images WHERE prescription_id=?",
                (rx,)).fetchone()[0]
        self.assertEqual(count, 2)

    def test_unusable_blocks_analysis(self):
        pharm = self.login("pharm@demo.local", "pharm-pass-123")
        blank = io.BytesIO()
        Image.new("RGB", (1000, 1400), (255, 255, 255)).save(blank, format="PNG")
        _, body = self.upload(pharm, png=blank.getvalue())
        rx = body["prescription_id"]
        _, report = self.call("POST", f"/api/v1/prescriptions/{rx}/quality", {}, pharm)
        self.assertEqual(report["verdict"], "unusable")
        self.assertEqual(self.call(
            "POST", f"/api/v1/prescriptions/{rx}/analyze", {}, pharm)[0], 409)


class TestVariantsMasking(Phase20Case):
    def test_variants_separate_original_preserved_masked(self):
        pharm = self.login("pharm@demo.local", "pharm-pass-123")
        original = synthetic_png()
        _, body = self.upload(pharm, png=original)
        rx = body["prescription_id"]
        self.call("POST", f"/api/v1/prescriptions/{rx}/masks",
                  {"x": 0.0, "y": 0.0, "w": 0.5, "h": 0.5}, pharm)
        status, created = self.call("POST", f"/api/v1/prescriptions/{rx}/variants", {}, pharm)
        self.assertEqual(status, 201, created)
        self.assertTrue(created["original_preserved"])
        kinds = {v["kind"] for v in created["variants"]}
        self.assertIn("normalized", kinds)
        self.assertIn("binarized", kinds)
        # Original bytes in storage unchanged (hash of stored object).
        with self.app.db() as conn:
            row = conn.execute(
                "SELECT storage_key,sha256 FROM prescription_images "
                "WHERE prescription_id=?", (rx,)).fetchone()
        stored = self.app.storage.get(row["storage_key"])
        self.assertEqual(hashlib.sha256(stored).hexdigest(), row["sha256"])
        # Every variant served masked.
        for variant in created["variants"]:
            _, signed = self.call("GET", f"/api/v1/variants/{variant['variant_id']}/url",
                                  token=pharm)
            status, data = self.call("GET", signed["url"])
            self.assertEqual(status, 200)
            _, _, _, _, _, rows, _, _ = _decode_png(data)
            self.assertEqual(rows[5][5 * 3:5 * 3 + 3], b"\x00\x00\x00",
                             f"variant {variant['kind']} not masked")
            # Unsigned variant access denied.
            self.assertEqual(self.call(
                "GET", f"/api/v1/variants/{variant['variant_id']}?sig=bad&exp=9999999999"
                       f"&purpose=masked&actor=x")[0], 403)


class TestDegradationMatrix(unittest.TestCase):
    def test_matrix_verdicts(self):
        for name, data, expected in _load_matrix_module().matrix():
            verdict = assess_quality(data)["verdict"]
            if name == "clean":
                self.assertEqual(verdict, "acceptable", name)
            else:
                self.assertNotEqual(verdict, "acceptable", name)


if __name__ == "__main__":
    unittest.main()
