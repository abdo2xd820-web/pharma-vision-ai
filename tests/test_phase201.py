"""Phase 2.0.1 security remediation tests (synthetic data only)."""
import base64
import os
import socket
import struct
import tempfile
import unittest
import unittest.mock
import zlib
from pathlib import Path

from pharma_vision.app.config import Config, InsecureConfigError
from pharma_vision.app.masking import _decode_png
from pharma_vision.db import apply_migrations
try:
    from tests.test_phase20 import Phase20Case, make_png
except ImportError:  # unittest discover loads tests as top-level modules
    from test_phase20 import Phase20Case, make_png


def white_png_with_black_dot():
    return make_png(20, 20)


class TestMaskingApplied(Phase20Case):
    def test_masked_output_blacks_region_original_preserved(self):
        pharm = self.login("pharm@demo.local", "pharm-pass-123")
        _, body = self.upload(pharm, png=white_png_with_black_dot())
        rx = body["prescription_id"]
        # Mask top-left quadrant.
        status, _ = self.call("POST", f"/api/v1/prescriptions/{rx}/masks",
                              {"x": 0.0, "y": 0.0, "w": 0.5, "h": 0.5}, pharm)
        self.assertEqual(status, 201)
        _, signed = self.call("GET", f"/api/v1/prescriptions/{rx}/image-url?purpose=masked",
                              token=pharm)
        status, data = self.call("GET", signed["url"])
        self.assertEqual(status, 200)
        width, height, depth, ctype, channels, rows, _, _ = _decode_png(data)
        # Pixel (2,2) inside mask is black; pixel (18,18) outside stays white.
        self.assertEqual(rows[2][2 * 3:2 * 3 + 3], b"\x00\x00\x00")
        self.assertEqual(rows[18][18 * 3:18 * 3 + 3], b"\xff\xff\xff")
        # Original preserved for authorized pharmacist review.
        _, signed_o = self.call("GET", f"/api/v1/prescriptions/{rx}/image-url?purpose=original",
                                token=pharm)
        status, original = self.call("GET", signed_o["url"])
        self.assertEqual(status, 200)
        _, _, _, _, _, orows, _, _ = _decode_png(original)
        self.assertEqual(orows[2][2 * 3:2 * 3 + 3], b"\xff\xff\xff")

    def test_viewer_cannot_get_original(self):
        pharm = self.login("pharm@demo.local", "pharm-pass-123")
        self.app.create_user("view@demo.local", "view-pass-123", "viewer")
        _, body = self.upload(pharm)
        rx = body["prescription_id"]
        viewer = self.login("view@demo.local", "view-pass-123")
        # Viewer is not owner: cannot even see it.
        self.assertEqual(self.call(
            "GET", f"/api/v1/prescriptions/{rx}/image-url?purpose=original", token=viewer)[0], 404)


class TestLimits(Phase20Case):
    def test_oversized_body_rejected_413(self):
        pharm = self.login("pharm@demo.local", "pharm-pass-123")
        self.app.config.max_request_bytes = 1024
        big = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"A" * 5000).decode()
        status, body = self.call("POST", "/api/v1/prescriptions",
                                 {"consent_basis": "synthetic", "content_type": "image/png",
                                  "image_base64": big}, pharm)
        self.assertEqual(status, 413)

    def test_malformed_content_length_rejected(self):
        with socket.create_connection(("127.0.0.1", self.port), timeout=5) as sock:
            sock.sendall(b"POST /api/v1/auth/login HTTP/1.1\r\nHost: x\r\n"
                         b"Content-Length: not-a-number\r\nConnection: close\r\n\r\n{}")
            response = sock.recv(4096).decode(errors="replace")
        self.assertIn("400", response.splitlines()[0])

    def test_image_dimension_limit(self):
        pharm = self.login("pharm@demo.local", "pharm-pass-123")
        # Crafted PNG header claiming 20000x20000.
        def chunk(kind, data):
            return (struct.pack(">I", len(data)) + kind + data
                    + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF))
        ihdr = struct.pack(">IIBBBBB", 20000, 20000, 8, 2, 0, 0, 0)
        png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IEND", b"")
        status, body = self.upload(pharm, png=png)
        self.assertEqual(status, 400)
        self.assertIn("dimensions", body["error"])


class TestSessions(Phase20Case):
    def test_logout_revokes_session(self):
        pharm = self.login("pharm@demo.local", "pharm-pass-123")
        self.assertEqual(self.call("GET", "/api/v1/me", token=pharm)[0], 200)
        self.assertEqual(self.call("POST", "/api/v1/auth/logout", {}, pharm)[0], 200)
        self.assertEqual(self.call("GET", "/api/v1/me", token=pharm)[0], 401)

    def test_expired_and_revoked_sessions_rejected(self):
        pharm = self.login("pharm@demo.local", "pharm-pass-123")
        with self.app.db() as conn:
            conn.execute("UPDATE sessions SET expires_at='2000-01-01T00:00:00+00:00'")
        self.assertEqual(self.call("GET", "/api/v1/me", token=pharm)[0], 401)
        pharm2 = self.login("pharm@demo.local", "pharm-pass-123")
        with self.app.db() as conn:
            conn.execute("UPDATE sessions SET revoked_at='2026-12-15T00:00:00+00:00' "
                         "WHERE revoked_at IS NULL")
        self.assertEqual(self.call("GET", "/api/v1/me", token=pharm2)[0], 401)


class TestAuditActorAndDecisions(Phase20Case):
    def test_audit_records_actual_actor_not_owner(self):
        pharm = self.login("pharm@demo.local", "pharm-pass-123")
        admin = self.login("admin@demo.local", "admin-pass-123")
        _, body = self.upload(pharm)
        rx = body["prescription_id"]
        _, signed = self.call("GET", f"/api/v1/prescriptions/{rx}/image-url", token=admin)
        self.assertEqual(self.call("GET", signed["url"])[0], 200)
        _, audit = self.call("GET", "/api/v1/audit", token=admin)
        views = [a for a in audit["audit"] if a["action"] == "image.view"]
        self.assertTrue(views)
        # Actor is the admin who viewed, not the pharmacist owner.
        with self.app.db() as conn:
            admin_id = conn.execute("SELECT user_id FROM users WHERE role='admin'").fetchone()[0]
            owner_id = conn.execute("SELECT uploaded_by FROM prescriptions").fetchone()[0]
        self.assertEqual(views[0]["actor_id"], admin_id)
        self.assertNotEqual(views[0]["actor_id"], owner_id)
        self.assertIn('"actor_role": "admin"', views[0]["details_json"])

    def test_unauthorized_signed_url_access(self):
        pharm = self.login("pharm@demo.local", "pharm-pass-123")
        _, body = self.upload(pharm)
        rx, image_id = body["prescription_id"], body["image_id"]
        _, signed = self.call("GET", f"/api/v1/prescriptions/{rx}/image-url", token=pharm)
        tampered = signed["url"].replace("purpose=masked", "purpose=original")
        self.assertEqual(self.call("GET", tampered)[0], 403)
        self.assertEqual(self.call("GET", f"/api/v1/images/{image_id}")[0], 403)

    def test_invalid_item_and_candidate_rejected(self):
        pharm = self.login("pharm@demo.local", "pharm-pass-123")
        # 2.1.1: quality report bound to current image required first.
        import importlib.util
        from pathlib import Path as _P
        spec = importlib.util.spec_from_file_location(
            "quality_matrix", _P(__file__).resolve().parents[1] / "scripts" / "quality_matrix.py")
        qm = importlib.util.module_from_spec(spec); spec.loader.exec_module(qm)
        _, body = self.upload(pharm, png=qm.to_bytes(qm.base_image()))
        rx = body["prescription_id"]
        self.call("POST", f"/api/v1/prescriptions/{rx}/quality", {}, pharm)
        _, analysis = self.call("POST", f"/api/v1/prescriptions/{rx}/analyze", {}, pharm)
        # Invalid item id.
        self.assertEqual(self.call(
            "POST", f"/api/v1/prescriptions/{rx}/items/99/decision",
            {"decision": "confirmed"}, pharm)[0], 404)
        # Fabricated candidate id.
        self.assertEqual(self.call(
            "POST", f"/api/v1/prescriptions/{rx}/items/1/decision",
            {"decision": "alternative_chosen", "candidate_id": "cand_fabricated"}, pharm)[0], 400)
        # Candidate from another item.
        other_item_candidate = analysis["items"][1]["candidates"][0]["candidate_id"]
        self.assertEqual(self.call(
            "POST", f"/api/v1/prescriptions/{rx}/items/1/decision",
            {"decision": "alternative_chosen", "candidate_id": other_item_candidate}, pharm)[0], 400)
        # Valid candidate for its own item succeeds.
        valid = analysis["items"][0]["candidates"][1]["candidate_id"]
        self.assertEqual(self.call(
            "POST", f"/api/v1/prescriptions/{rx}/items/1/decision",
            {"decision": "alternative_chosen", "candidate_id": valid}, pharm)[0], 200)


class TestViewerRole(unittest.TestCase):
    def test_viewer_migration_from_existing_db(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            migrations = Path(__file__).resolve().parents[1] / "db" / "migrations"
            old_dir = root / "old"
            old_dir.mkdir()
            for name in ("0001_core.sql", "0002_prescriptions_audit_cost.sql",
                         "0003_phase2_foundations.sql"):
                (old_dir / name).write_bytes((migrations / name).read_bytes())
            db = str(root / "db.sqlite3")
            apply_migrations(db, str(old_dir))
            import sqlite3
            conn = sqlite3.connect(db)
            conn.execute("INSERT INTO users(user_id,role,email) VALUES ('u1','pharmacist','a@b.c')")
            conn.commit(); conn.close()
            applied = apply_migrations(db, str(migrations))
            self.assertEqual(applied, ["0004_viewer_role.sql", "0005_phase21.sql", "0006_phase212.sql", "0007_phase213.sql", "0008_phase22.sql"])
            conn = sqlite3.connect(db)
            conn.execute("INSERT INTO users(user_id,role,email) VALUES ('u2','viewer','v@b.c')")
            rows = conn.execute("SELECT user_id,role FROM users ORDER BY user_id").fetchall()
            conn.close()
            self.assertEqual(rows, [("u1", "pharmacist"), ("u2", "viewer")])
            # Idempotent.
            self.assertEqual(apply_migrations(db, str(migrations)), [])


class TestViewerReadOnly(Phase20Case):
    def test_viewer_login_readonly(self):
        self.app.create_user("view@demo.local", "view-pass-123", "viewer")
        viewer = self.login("view@demo.local", "view-pass-123")
        self.assertEqual(self.call("GET", "/api/v1/me", token=viewer)[1]["role"], "viewer")
        self.assertEqual(self.upload(viewer)[0], 403)
        pharm = self.login("pharm@demo.local", "pharm-pass-123")
        _, body = self.upload(pharm)
        rx = body["prescription_id"]
        self.assertEqual(self.call("POST", f"/api/v1/prescriptions/{rx}/analyze", {}, viewer)[0], 403)
        self.assertEqual(self.call(
            "POST", f"/api/v1/prescriptions/{rx}/items/1/decision",
            {"decision": "confirmed"}, viewer)[0], 403)
        self.assertEqual(self.call("DELETE", f"/api/v1/prescriptions/{rx}", token=viewer)[0], 403)


class TestRetention(Phase20Case):
    def test_automatic_retention_purge_audited(self):
        pharm = self.login("pharm@demo.local", "pharm-pass-123")
        admin = self.login("admin@demo.local", "admin-pass-123")
        _, body = self.upload(pharm)
        rx = body["prescription_id"]
        with self.app.db() as conn:
            conn.execute("UPDATE prescriptions SET retention_delete_after="
                         "'2000-01-01T00:00:00+00:00' WHERE prescription_id=?", (rx,))
        self.assertEqual(self.app.purge_expired(), 1)
        self.assertEqual(self.call("GET", f"/api/v1/prescriptions/{rx}", token=pharm)[0], 404)
        self.assertEqual(list(Path(self.config.storage_dir).iterdir()), [])
        _, audit = self.call("GET", "/api/v1/audit", token=admin)
        retention = [a for a in audit["audit"]
                     if a["action"] == "prescription.delete.retention"]
        self.assertEqual(retention[0]["actor_id"], "system:retention")


class TestFrontendAndSecret(unittest.TestCase):
    def test_no_unsafe_innerhtml(self):
        app_js = (Path(__file__).resolve().parents[1] / "web" / "app.js").read_text()
        self.assertNotIn("innerHTML", app_js)
        self.assertIn("textContent", app_js)

    def test_production_secret_validation(self):
        with unittest.mock.patch.dict(os.environ, {"PHARMA_ENV": "production"}, clear=False):
            os.environ.pop("PHARMA_SECRET", None)
            with self.assertRaises(InsecureConfigError):
                Config.from_env()
        with unittest.mock.patch.dict(
                os.environ, {"PHARMA_ENV": "production", "PHARMA_SECRET": "short"}):
            with self.assertRaises(InsecureConfigError):
                Config.from_env()
        with unittest.mock.patch.dict(
                os.environ, {"PHARMA_ENV": "production",
                             "PHARMA_SECRET": "x" * 40,
                             "PHARMA_DB": "/tmp/pv-secret-test/db.sqlite3",
                             "PHARMA_STORAGE": "/tmp/pv-secret-test/private"}):
            cfg = Config.from_env()
            self.assertEqual(cfg.environment, "production")


if __name__ == "__main__":
    unittest.main()
