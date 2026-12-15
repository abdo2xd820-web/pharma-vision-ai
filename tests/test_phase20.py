"""Phase 2.0 tests: software/API correctness only.

Synthetic fixtures prove engineering behaviour; they are NOT evidence of
real-world handwriting or drug-identification accuracy.
"""
import base64
import json
import struct
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import zlib
from http.server import ThreadingHTTPServer
from pathlib import Path

from pharma_vision.app.config import Config
from pharma_vision.app.mock_provider import MockRecognitionProvider
from pharma_vision.app.security import sign_image_url, verify_image_signature
from pharma_vision.app.server import App, make_handler
from pharma_vision.app.storage import strip_jpeg_metadata, strip_png_metadata


def make_png(width=8, height=8, extra_chunks=()):
    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF))
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    raw = b"".join(b"\x00" + b"\xff\xff\xff" * width for _ in range(height))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + b"".join(chunk(k, v) for k, v in extra_chunks)
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


class Phase20Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.config = Config(db_path=str(root / "db.sqlite3"),
                             storage_dir=str(root / "private"), secret="test-secret")
        self.app = App(self.config)
        self.app.create_user("admin@demo.local", "admin-pass-123", "admin")
        self.app.create_user("pharm@demo.local", "pharm-pass-123", "pharmacist")
        self.app.create_user("other@demo.local", "other-pass-123", "pharmacist")
        self.app.create_user("doctor@demo.local", "doctor-pass-123", "doctor")
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.app))
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def call(self, method, path, body=None, token=None):
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}", method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={"Content-Type": "application/json",
                     **({"Authorization": "Bearer " + token} if token else {})})
        try:
            with urllib.request.urlopen(req) as res:
                raw = res.read()
                return res.status, (json.loads(raw) if raw[:1] in b"{[" else raw)
        except urllib.error.HTTPError as e:
            raw = e.read()
            try:
                return e.code, json.loads(raw)
            except Exception:
                return e.code, raw

    def login(self, email, password):
        status, body = self.call("POST", "/api/v1/auth/login",
                                 {"email": email, "password": password})
        self.assertEqual(status, 200, body)
        return body["token"]

    def upload(self, token, consent="synthetic", png=None):
        return self.call("POST", "/api/v1/prescriptions", {
            "consent_basis": consent, "content_type": "image/png",
            "image_base64": base64.b64encode(png or make_png()).decode()}, token)


class TestAuthAndIsolation(Phase20Case):
    def test_login_rejects_bad_password_and_unauthenticated(self):
        status, _ = self.call("POST", "/api/v1/auth/login",
                              {"email": "pharm@demo.local", "password": "wrong"})
        self.assertEqual(status, 401)
        status, _ = self.call("GET", "/api/v1/prescriptions")
        self.assertEqual(status, 401)

    def test_user_isolation_and_admin_read_all(self):
        pharm = self.login("pharm@demo.local", "pharm-pass-123")
        other = self.login("other@demo.local", "other-pass-123")
        admin = self.login("admin@demo.local", "admin-pass-123")
        status, body = self.upload(pharm)
        self.assertEqual(status, 201, body)
        rx = body["prescription_id"]
        self.assertEqual(self.call("GET", f"/api/v1/prescriptions/{rx}", token=other)[0], 404)
        self.assertEqual(self.call("GET", f"/api/v1/prescriptions/{rx}", token=admin)[0], 200)
        _, listing = self.call("GET", "/api/v1/prescriptions", token=other)
        self.assertEqual(listing["prescriptions"], [])

    def test_doctor_cannot_upload_or_review(self):
        viewer = self.login("doctor@demo.local", "doctor-pass-123")
        self.assertEqual(self.upload(viewer)[0], 403)


class TestPrivacyGateAndStorage(Phase20Case):
    def test_real_prescription_rejected(self):
        pharm = self.login("pharm@demo.local", "pharm-pass-123")
        status, body = self.upload(pharm, consent="patient_consent")
        self.assertEqual(status, 403)
        self.assertEqual(body["error"], "privacy_gate")

    def test_exif_and_png_metadata_stripped(self):
        png = make_png(extra_chunks=[(b"tEXt", b"Patient\x00John Doe"),
                                     (b"eXIf", b"MM\x00*secret")])
        cleaned = strip_png_metadata(png)
        self.assertNotIn(b"John Doe", cleaned)
        self.assertNotIn(b"secret", cleaned)
        jpeg = b"\xff\xd8\xff\xe1" + struct.pack(">H", 10) + b"Exif\x00\x00ab" \
            + b"\xff\xda\x00\x08scan-data"
        self.assertNotIn(b"Exif", strip_jpeg_metadata(jpeg))

    def test_signed_url_required_and_expires(self):
        pharm = self.login("pharm@demo.local", "pharm-pass-123")
        _, body = self.upload(pharm)
        rx, image_id = body["prescription_id"], body["image_id"]
        # No public URL: unsigned access fails.
        self.assertEqual(self.call("GET", f"/api/v1/images/{image_id}")[0], 403)
        _, signed = self.call("GET", f"/api/v1/prescriptions/{rx}/image-url", token=pharm)
        status, data = self.call("GET", signed["url"])
        self.assertEqual(status, 200)
        self.assertTrue(data.startswith(b"\x89PNG"))
        expired = sign_image_url("test-secret", image_id, ttl_seconds=-1)
        self.assertEqual(self.call("GET", expired)[0], 403)
        self.assertFalse(verify_image_signature("test-secret", image_id, "9999999999", "bad"))

    def test_secure_delete_and_audit(self):
        pharm = self.login("pharm@demo.local", "pharm-pass-123")
        admin = self.login("admin@demo.local", "admin-pass-123")
        _, body = self.upload(pharm)
        rx = body["prescription_id"]
        _, signed = self.call("GET", f"/api/v1/prescriptions/{rx}/image-url", token=pharm)
        self.call("GET", signed["url"])  # audited view
        self.assertEqual(self.call("DELETE", f"/api/v1/prescriptions/{rx}", token=pharm)[0], 200)
        self.assertEqual(self.call("GET", f"/api/v1/prescriptions/{rx}", token=pharm)[0], 404)
        self.assertEqual(self.call("GET", signed["url"])[0], 404)
        self.assertEqual(list(Path(self.config.storage_dir).iterdir()), [])
        _, audit = self.call("GET", "/api/v1/audit", token=admin)
        actions = [a["action"] for a in audit["audit"]]
        for expected in ("prescription.upload", "image.view", "prescription.delete.secure"):
            self.assertIn(expected, actions)
        # Non-admin cannot read audit.
        self.assertEqual(self.call("GET", "/api/v1/audit", token=pharm)[0], 403)

    def test_manual_masking(self):
        pharm = self.login("pharm@demo.local", "pharm-pass-123")
        _, body = self.upload(pharm)
        rx = body["prescription_id"]
        status, _ = self.call("POST", f"/api/v1/prescriptions/{rx}/masks",
                              {"x": 0.05, "y": 0.02, "w": 0.4, "h": 0.08}, pharm)
        self.assertEqual(status, 201)
        _, detail = self.call("GET", f"/api/v1/prescriptions/{rx}", token=pharm)
        self.assertEqual(len(detail["masks"]), 1)


class TestMockFlowAndCatalog(Phase20Case):
    def test_end_to_end_synthetic_review_flow(self):
        pharm = self.login("pharm@demo.local", "pharm-pass-123")
        # Phase 2.1.1: analysis requires a quality report bound to the
        # exact current image; use a quality-acceptable synthetic image.
        import importlib.util
        from pathlib import Path as _P
        spec = importlib.util.spec_from_file_location(
            "quality_matrix", _P(__file__).resolve().parents[1] / "scripts" / "quality_matrix.py")
        qm = importlib.util.module_from_spec(spec); spec.loader.exec_module(qm)
        _, body = self.upload(pharm, png=qm.to_bytes(qm.base_image()))
        rx = body["prescription_id"]
        qstatus, report = self.call("POST", f"/api/v1/prescriptions/{rx}/quality", {}, pharm)
        self.assertEqual(report["verdict"], "acceptable")
        status, analysis = self.call("POST", f"/api/v1/prescriptions/{rx}/analyze", {}, pharm)
        self.assertEqual(status, 200, analysis)
        self.assertFalse(analysis["external_provider_used"])
        self.assertEqual(analysis["cost_usd"], 0)
        items = {i["item_number"]: i for i in analysis["items"]}
        # Raw recognition separate from interpretation.
        self.assertIn("raw_recognition", items[1])
        self.assertIn("interpretation", items[1])
        self.assertIn("bbox", items[1])
        # Ambiguous LASA item abstains; nothing auto-confirmed.
        self.assertEqual(items[2]["state"], "ambiguous_abstain")
        names = [c["name"] for c in items[2]["candidates"]]
        self.assertTrue(any("Coversyl" in n for n in names))  # LASA shown
        for item in items.values():
            for cand in item["candidates"]:
                self.assertFalse(cand["confirmed"])
                self.assertIn("category_label", cand)
                self.assertIn("verification_status", cand)
        # US labeling candidate labelled with jurisdiction, never Egyptian.
        us = [c for c in items[1]["candidates"] if c["category"] == "us_fda_labeling"]
        self.assertEqual(us[0]["jurisdiction"], "United States")
        # Unreadable abstains with no candidates.
        self.assertEqual(items[3]["state"], "unreadable_abstain")
        self.assertEqual(items[3]["candidates"], [])
        # Pharmacist decision recorded; correction quarantined.
        status, _ = self.call(
            "POST", f"/api/v1/prescriptions/{rx}/items/2/decision",
            {"decision": "alternative_chosen",
             "candidate_id": items[2]["candidates"][0]["candidate_id"],
             "after": {"name": "Conventin 300 mg"}}, pharm)
        self.assertEqual(status, 200)
        with self.app.db() as conn:
            state = conn.execute("SELECT state FROM pharmacist_corrections").fetchone()[0]
        self.assertEqual(state, "submitted")  # not approved for training

    def test_mock_is_deterministic_and_offline(self):
        provider = MockRecognitionProvider()
        a, b = provider.analyze(b"synthetic"), provider.analyze(b"synthetic")
        self.assertEqual(a, b)
        self.assertFalse(provider.external)


if __name__ == "__main__":
    unittest.main()
