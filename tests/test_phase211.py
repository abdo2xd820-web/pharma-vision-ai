"""Phase 2.1.1 security remediation regression tests. Synthetic only."""
import base64
import io
import struct
import unittest
import warnings
import zlib
from pathlib import Path

from PIL import Image

try:
    from tests.test_phase20 import Phase20Case, make_png
    from tests.test_phase21 import synthetic_png
except ImportError:
    from test_phase20 import Phase20Case, make_png
    from test_phase21 import synthetic_png


def blank_png():
    buf = io.BytesIO()
    Image.new("RGB", (1000, 1400), (255, 255, 255)).save(buf, format="PNG")
    return buf.getvalue()


class TestCompleteDeletion(Phase20Case):
    def _rx_with_versions_and_variants(self, pharm):
        _, body = self.upload(pharm, png=synthetic_png())
        rx = body["prescription_id"]
        self.call("POST", f"/api/v1/prescriptions/{rx}/replace-image",
                  {"consent_basis": "synthetic", "content_type": "image/png",
                   "image_base64": base64.b64encode(synthetic_png()).decode()}, pharm)
        self.call("POST", f"/api/v1/prescriptions/{rx}/variants", {}, pharm)
        return rx

    def _files(self):
        return [p for p in Path(self.app.config.storage_dir).rglob("*") if p.is_file()]

    def test_delete_covers_versions_and_variants_idempotent(self):
        pharm = self.login("pharm@demo.local", "pharm-pass-123")
        rx = self._rx_with_versions_and_variants(pharm)
        self.assertGreaterEqual(len(self._files()), 4)  # 2 images + variants
        status, body = self.call("DELETE", f"/api/v1/prescriptions/{rx}", token=pharm)
        self.assertEqual(status, 200, body)
        self.assertEqual(self._files(), [])  # no orphans
        # Repeated deletion is idempotent, not an error or false success.
        status, body = self.call("DELETE", f"/api/v1/prescriptions/{rx}", token=pharm)
        self.assertEqual(status, 200)
        self.assertTrue(body["already_deleted"])

    def test_partial_failure_not_reported_success_and_retry_works(self):
        pharm = self.login("pharm@demo.local", "pharm-pass-123")
        rx = self._rx_with_versions_and_variants(pharm)
        original = self.app.storage.secure_delete
        calls = {"n": 0}
        def flaky(key):
            calls["n"] += 1
            if calls["n"] == 2:
                raise OSError("simulated filesystem failure")
            return original(key)
        self.app.storage.secure_delete = flaky
        status, body = self.call("DELETE", f"/api/v1/prescriptions/{rx}", token=pharm)
        self.assertEqual(status, 500)
        self.assertNotIn("securely_deleted", body)
        self.app.storage.secure_delete = original
        status, body = self.call("DELETE", f"/api/v1/prescriptions/{rx}", token=pharm)
        self.assertEqual(status, 200, body)
        self.assertEqual(self._files(), [])

    def test_retention_purge_covers_all_objects(self):
        pharm = self.login("pharm@demo.local", "pharm-pass-123")
        rx = self._rx_with_versions_and_variants(pharm)
        with self.app.db() as conn:
            conn.execute("UPDATE prescriptions SET retention_delete_after='2000-01-01' "
                         "WHERE prescription_id=?", (rx,))
        self.assertEqual(self.app.purge_expired(), 1)
        self.assertEqual(self._files(), [])
        self.assertEqual(self.app.purge_expired(), 0)  # idempotent


class TestReplaceValidation(Phase20Case):
    def _replace(self, pharm, rx, data):
        return self.call("POST", f"/api/v1/prescriptions/{rx}/replace-image",
                         {"consent_basis": "synthetic", "content_type": "image/png",
                          "image_base64": base64.b64encode(data).decode()}, pharm)

    def test_oversized_dimensions_rejected_before_decode(self):
        pharm = self.login("pharm@demo.local", "pharm-pass-123")
        _, body = self.upload(pharm, png=synthetic_png())
        rx = body["prescription_id"]
        status, resp = self._replace(pharm, rx, make_png(9000, 10))
        self.assertEqual(status, 400)
        self.assertIn("dimensions", resp["error"])

    def test_corrupt_header_and_truncated_rejected(self):
        pharm = self.login("pharm@demo.local", "pharm-pass-123")
        _, body = self.upload(pharm, png=synthetic_png())
        rx = body["prescription_id"]
        self.assertEqual(self._replace(pharm, rx, b"\x89PNGgarbage")[0], 400)
        self.assertEqual(self._replace(pharm, rx, synthetic_png()[:200])[0], 400)


class TestRateLimiting211(Phase20Case):
    def test_attacker_ip_cannot_lock_out_owner_elsewhere(self):
        for _ in range(5):
            self.app.login("pharm@demo.local", "wrong", ip="1.2.3.4")
        status, _ = self.app.login("pharm@demo.local", "pharm-pass-123", ip="1.2.3.4")
        self.assertEqual(status, 429)  # attacker pair locked
        status, _ = self.app.login("pharm@demo.local", "pharm-pass-123", ip="5.6.7.8")
        self.assertEqual(status, 200)  # legitimate owner unaffected

    def test_ip_wide_limit_and_success_reset(self):
        for i in range(20):
            self.app.login(f"user{i}@demo.local", "wrong", ip="9.9.9.9")
        status, body = self.app.login("pharm@demo.local", "pharm-pass-123", ip="9.9.9.9")
        self.assertEqual(status, 429)
        self.assertIn("retry_after_seconds", body)
        # Shared IP under threshold: success resets pair failures.
        for _ in range(4):
            self.app.login("pharm@demo.local", "wrong", ip="8.8.8.8")
        self.assertEqual(self.app.login("pharm@demo.local", "pharm-pass-123",
                                        ip="8.8.8.8")[0], 200)
        for _ in range(4):
            self.app.login("pharm@demo.local", "wrong", ip="8.8.8.8")
        self.assertEqual(self.app.login("pharm@demo.local", "pharm-pass-123",
                                        ip="8.8.8.8")[0], 200)


class TestQualityBinding(Phase20Case):
    def _replace(self, pharm, rx, data):
        return self.call("POST", f"/api/v1/prescriptions/{rx}/replace-image",
                         {"consent_basis": "synthetic", "content_type": "image/png",
                          "image_base64": base64.b64encode(data).decode()}, pharm)

    def test_no_report_no_analysis(self):
        pharm = self.login("pharm@demo.local", "pharm-pass-123")
        _, body = self.upload(pharm, png=synthetic_png())
        rx = body["prescription_id"]
        self.assertEqual(self.call(
            "POST", f"/api/v1/prescriptions/{rx}/analyze", {}, pharm)[0], 409)

    def test_acceptable_to_unusable_and_back(self):
        pharm = self.login("pharm@demo.local", "pharm-pass-123")
        _, body = self.upload(pharm, png=synthetic_png())
        rx = body["prescription_id"]
        self.call("POST", f"/api/v1/prescriptions/{rx}/quality", {}, pharm)
        self.assertEqual(self.call(
            "POST", f"/api/v1/prescriptions/{rx}/analyze", {}, pharm)[0], 200)
        # Replace with unusable: old acceptable verdict must not carry.
        self._replace(pharm, rx, blank_png())
        self.assertEqual(self.call(
            "POST", f"/api/v1/prescriptions/{rx}/analyze", {}, pharm)[0], 409)
        self.call("POST", f"/api/v1/prescriptions/{rx}/quality", {}, pharm)
        self.assertEqual(self.call(
            "POST", f"/api/v1/prescriptions/{rx}/analyze", {}, pharm)[0], 409)
        # Replace back with acceptable + assess: analysis allowed again.
        self._replace(pharm, rx, synthetic_png())
        self.call("POST", f"/api/v1/prescriptions/{rx}/quality", {}, pharm)
        self.assertEqual(self.call(
            "POST", f"/api/v1/prescriptions/{rx}/analyze", {}, pharm)[0], 200)


class TestDbLifecycle(Phase20Case):
    def test_connections_closed_and_rollback(self):
        with warnings.catch_warnings():
            warnings.simplefilter("error", ResourceWarning)
            for _ in range(20):
                with self.app.db() as conn:
                    conn.execute("SELECT 1").fetchone()
            try:
                with self.app.db() as conn:
                    conn.execute("INSERT INTO login_attempts(attempt_id,email,success) "
                                 "VALUES ('att_rollback','x@y.z',0)")
                    raise RuntimeError("boom")
            except RuntimeError:
                pass
        with self.app.db() as conn:
            count = conn.execute("SELECT COUNT(*) FROM login_attempts "
                                 "WHERE attempt_id='att_rollback'").fetchone()[0]
        self.assertEqual(count, 0)  # rolled back


if __name__ == "__main__":
    unittest.main()
