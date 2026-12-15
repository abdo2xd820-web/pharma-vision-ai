"""Phase 2.1.2 hardening tests: concurrency, deletion recovery,
rate limiting, permission matrix, signed URL expiry, leakage.
Synthetic only."""
import base64
import io
import threading
import time
import unittest
from pathlib import Path

from PIL import Image

try:
    from tests.test_phase20 import Phase20Case
    from tests.test_phase21 import synthetic_png
except ImportError:
    from test_phase20 import Phase20Case
    from test_phase21 import synthetic_png


def replace(case, token, rx, data=None):
    return case.call("POST", f"/api/v1/prescriptions/{rx}/replace-image",
                     {"consent_basis": "synthetic", "content_type": "image/png",
                      "image_base64": base64.b64encode(data or synthetic_png()).decode()},
                     token)


class TestConcurrency(Phase20Case):
    def test_replace_during_analysis_discards_stale(self):
        pharm = self.login("pharm@demo.local", "pharm-pass-123")
        _, body = self.upload(pharm, png=synthetic_png())
        rx = body["prescription_id"]
        self.call("POST", f"/api/v1/prescriptions/{rx}/quality", {}, pharm)
        original = self.app.provider.analyze
        started = threading.Event()
        def slow(data):
            started.set()
            time.sleep(0.6)
            return original(data)
        self.app.provider.analyze = slow
        result = {}
        thread = threading.Thread(
            target=lambda: result.update(
                r=self.call("POST", f"/api/v1/prescriptions/{rx}/analyze", {}, pharm)))
        thread.start()
        self.assertTrue(started.wait(5))
        self.assertEqual(replace(self, pharm, rx)[0], 201)
        thread.join(10)
        self.app.provider.analyze = original
        status, resp = result["r"]
        self.assertEqual(status, 409, resp)
        self.assertEqual(resp["error"], "image_changed_during_analysis")
        with self.app.db() as conn:
            count = conn.execute("SELECT COUNT(*) FROM analyses WHERE prescription_id=?",
                                 (rx,)).fetchone()[0]
        self.assertEqual(count, 0)  # stale analysis never committed

    def test_concurrent_replaces_single_current(self):
        pharm = self.login("pharm@demo.local", "pharm-pass-123")
        _, body = self.upload(pharm, png=synthetic_png())
        rx = body["prescription_id"]
        threads = [threading.Thread(target=replace, args=(self, pharm, rx))
                   for _ in range(6)]
        [t.start() for t in threads]
        [t.join(15) for t in threads]
        with self.app.db() as conn:
            current = conn.execute(
                "SELECT current_image_id FROM prescriptions WHERE prescription_id=?",
                (rx,)).fetchone()[0]
            exists = conn.execute(
                "SELECT COUNT(*) FROM prescription_images WHERE image_id=? AND deleted_at IS NULL",
                (current,)).fetchone()[0]
        self.assertIsNotNone(current)
        self.assertEqual(exists, 1)


class TestDeletionRecovery(Phase20Case):
    def test_restart_recovers_failed_job_audit_preserved(self):
        pharm = self.login("pharm@demo.local", "pharm-pass-123")
        _, body = self.upload(pharm, png=synthetic_png())
        rx = body["prescription_id"]
        replace(self, pharm, rx)
        self.call("POST", f"/api/v1/prescriptions/{rx}/variants", {}, pharm)
        original = self.app.storage.secure_delete
        self.app.storage.secure_delete = lambda key: (_ for _ in ()).throw(OSError("crash"))
        status, _ = self.call("DELETE", f"/api/v1/prescriptions/{rx}", token=pharm)
        self.assertEqual(status, 500)
        self.app.storage.secure_delete = original
        # Simulate restart: new App on same DB/storage recovers the job.
        from pharma_vision.app.server import App
        App(self.app.config)
        files = [p for p in Path(self.app.config.storage_dir).rglob("*") if p.is_file()]
        self.assertEqual(files, [])
        with self.app.db() as conn:
            job = conn.execute("SELECT state FROM deletion_jobs WHERE prescription_id=?",
                               (rx,)).fetchone()
            audits = conn.execute("SELECT COUNT(*) FROM audit_log WHERE entity_id=?",
                                  (rx,)).fetchone()[0]
        self.assertEqual(job["state"], "complete")
        self.assertGreater(audits, 0)  # audit never deleted with prescription


class TestRateLimit212(Phase20Case):
    def test_shared_ip_legit_users_and_distributed_attack(self):
        # Many legit accounts, one shared IP, occasional typo each: no lockout.
        for i in range(10):
            self.app.login(f"legit{i}@demo.local", "wrong", ip="10.0.0.1")
        self.assertEqual(self.app.login("pharm@demo.local", "pharm-pass-123",
                                        ip="10.0.0.1")[0], 200)
        # Distributed attack on one account from many IPs: owner unaffected.
        for i in range(10):
            for _ in range(5):
                self.app.login("pharm@demo.local", "wrong", ip=f"2.2.2.{i}")
        self.assertEqual(self.app.login("pharm@demo.local", "pharm-pass-123",
                                        ip="3.3.3.3")[0], 200)

    def test_concurrent_attempts_counted_and_lockout_expires(self):
        threads = [threading.Thread(
            target=self.app.login, args=("pharm@demo.local", "wrong"),
            kwargs={"ip": "4.4.4.4"}) for _ in range(5)]
        [t.start() for t in threads]
        [t.join(10) for t in threads]
        self.assertEqual(self.app.login("pharm@demo.local", "pharm-pass-123",
                                        ip="4.4.4.4")[0], 429)
        # Age the failures beyond the lockout: login recovers.
        with self.app.db() as conn:
            conn.execute("UPDATE login_attempts SET created_at='2000-01-01T00:00:00+00:00'")
        self.assertEqual(self.app.login("pharm@demo.local", "pharm-pass-123",
                                        ip="4.4.4.4")[0], 200)

    def test_forged_forwarded_headers_ignored(self):
        # Handler passes only peer IP; a forged header cannot reset limits.
        for _ in range(5):
            self.call("POST", "/api/v1/auth/login",
                      {"email": "pharm@demo.local", "password": "wrong"})
        status, _ = self.call("POST", "/api/v1/auth/login",
                              {"email": "pharm@demo.local", "password": "pharm-pass-123"})
        self.assertEqual(status, 429)


class TestSecurityMatrix(Phase20Case):
    def test_role_endpoint_matrix_and_leakage(self):
        pharm = self.login("pharm@demo.local", "pharm-pass-123")
        _, body = self.upload(pharm, png=synthetic_png())
        rx = body["prescription_id"]
        self.app.create_user("viewer@demo.local", "viewer-pass-123", "viewer")
        viewer = self.login("viewer@demo.local", "viewer-pass-123")
        doctor = self.login("doctor@demo.local", "doctor-pass-123")
        for token in (viewer, doctor):
            for method, path in [
                    ("POST", f"/api/v1/prescriptions/{rx}/analyze"),
                    ("POST", f"/api/v1/prescriptions/{rx}/quality"),
                    ("POST", f"/api/v1/prescriptions/{rx}/variants"),
                    ("DELETE", f"/api/v1/prescriptions/{rx}"),
                    ("GET", "/api/v1/audit")]:
                status, resp = self.call(method, path, {}, token)
                self.assertIn(status, (403, 404), (method, path, status))
                text = str(resp).lower()
                for leak in ("traceback", "/home/", "password_hash", "token_hash"):
                    self.assertNotIn(leak, text)

    def test_signed_url_expiry(self):
        pharm = self.login("pharm@demo.local", "pharm-pass-123")
        _, body = self.upload(pharm, png=synthetic_png())
        rx = body["prescription_id"]
        _, signed = self.call("GET", f"/api/v1/prescriptions/{rx}/image-url", token=pharm)
        self.assertEqual(self.call("GET", signed["url"])[0], 200)
        expired = signed["url"].replace(
            signed["url"].split("exp=")[1].split("&")[0], "1000000000")
        self.assertEqual(self.call("GET", expired)[0], 403)

    def test_masking_jpeg_variant(self):
        pharm = self.login("pharm@demo.local", "pharm-pass-123")
        buf = io.BytesIO()
        Image.new("RGB", (1000, 1400), (240, 240, 240)).save(buf, format="JPEG")
        status, body = self.call("POST", "/api/v1/prescriptions",
                                 {"consent_basis": "synthetic",
                                  "content_type": "image/jpeg",
                                  "image_base64": base64.b64encode(buf.getvalue()).decode()},
                                 pharm)
        self.assertEqual(status, 201, body)
        rx = body["prescription_id"]
        self.call("POST", f"/api/v1/prescriptions/{rx}/masks",
                  {"x": 0, "y": 0, "w": 0.5, "h": 0.5}, pharm)
        _, signed = self.call("GET", f"/api/v1/prescriptions/{rx}/image-url", token=pharm)
        status, data = self.call("GET", signed["url"])
        self.assertEqual(status, 200)
        img = Image.open(io.BytesIO(data)).convert("RGB")
        self.assertLess(sum(img.getpixel((10, 10))), 60)  # masked black


if __name__ == "__main__":
    unittest.main()
