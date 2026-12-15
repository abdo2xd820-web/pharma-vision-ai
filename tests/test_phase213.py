"""Phase 2.1.3: deterministic barrier concurrency tests.

Delete vs Replace and Decide vs Replace races must never produce
orphaned files or decisions recorded against a superseded image.
Synthetic only.
"""
import base64
import threading
import time
import unittest
from pathlib import Path

try:
    from tests.test_phase20 import Phase20Case
    from tests.test_phase21 import synthetic_png
except ImportError:
    from test_phase20 import Phase20Case
    from test_phase21 import synthetic_png


def replace(case, token, rx):
    return case.call("POST", f"/api/v1/prescriptions/{rx}/replace-image",
                     {"consent_basis": "synthetic", "content_type": "image/png",
                      "image_base64": base64.b64encode(synthetic_png()).decode()}, token)


class TestDeleteVsReplace(Phase20Case):
    def test_replace_rejected_once_deletion_started_no_orphans(self):
        pharm = self.login("pharm@demo.local", "pharm-pass-123")
        _, body = self.upload(pharm, png=synthetic_png())
        rx = body["prescription_id"]
        barrier = threading.Barrier(2)
        original = self.app.storage.secure_delete
        deleting = threading.Event()
        def slow_delete(key):
            deleting.set()
            time.sleep(0.5)
            return original(key)
        self.app.storage.secure_delete = slow_delete
        results = {}
        def do_delete():
            barrier.wait()
            results["delete"] = self.call("DELETE", f"/api/v1/prescriptions/{rx}",
                                          token=pharm)
        def do_replace():
            barrier.wait()
            deleting.wait(5)  # deletion has started (gate closed)
            results["replace"] = replace(self, pharm, rx)
        threads = [threading.Thread(target=do_delete),
                   threading.Thread(target=do_replace)]
        [t.start() for t in threads]
        [t.join(15) for t in threads]
        self.app.storage.secure_delete = original
        self.assertEqual(results["delete"][0], 200, results)
        self.assertEqual(results["replace"][0], 409, results)
        files = [p for p in Path(self.app.config.storage_dir).rglob("*") if p.is_file()]
        self.assertEqual(files, [])  # no orphaned replacement file

    def test_replace_then_delete_covers_new_image(self):
        pharm = self.login("pharm@demo.local", "pharm-pass-123")
        _, body = self.upload(pharm, png=synthetic_png())
        rx = body["prescription_id"]
        barrier = threading.Barrier(2)
        results = {}
        def do_replace():
            barrier.wait()
            results["replace"] = replace(self, pharm, rx)
        def do_delete():
            barrier.wait()
            time.sleep(0.05)
            results["delete"] = self.call("DELETE", f"/api/v1/prescriptions/{rx}",
                                          token=pharm)
        threads = [threading.Thread(target=do_replace),
                   threading.Thread(target=do_delete)]
        [t.start() for t in threads]
        [t.join(15) for t in threads]
        # Either ordering is safe: no files remain afterwards.
        files = [p for p in Path(self.app.config.storage_dir).rglob("*") if p.is_file()]
        self.assertEqual(files, [], results)


class TestDecideVsReplace(Phase20Case):
    def _analyzed_rx(self, pharm):
        _, body = self.upload(pharm, png=synthetic_png())
        rx = body["prescription_id"]
        self.call("POST", f"/api/v1/prescriptions/{rx}/quality", {}, pharm)
        status, _ = self.call("POST", f"/api/v1/prescriptions/{rx}/analyze", {}, pharm)
        self.assertEqual(status, 200)
        return rx

    def test_decide_after_replace_rejected_no_event(self):
        pharm = self.login("pharm@demo.local", "pharm-pass-123")
        rx = self._analyzed_rx(pharm)
        self.assertEqual(replace(self, pharm, rx)[0], 201)
        status, _ = self.call("POST", f"/api/v1/prescriptions/{rx}/items/1/decision",
                              {"decision": "confirmed"}, pharm)
        self.assertEqual(status, 409)
        with self.app.db() as conn:
            count = conn.execute("SELECT COUNT(*) FROM verification_events "
                                 "WHERE prescription_id=?", (rx,)).fetchone()[0]
        self.assertEqual(count, 0)

    def test_concurrent_decide_replace_invariant(self):
        pharm = self.login("pharm@demo.local", "pharm-pass-123")
        for _ in range(8):
            rx = self._analyzed_rx(pharm)
            barrier = threading.Barrier(2)
            results = {}
            def do_decide():
                barrier.wait()
                results["decide"] = self.call(
                    "POST", f"/api/v1/prescriptions/{rx}/items/1/decision",
                    {"decision": "confirmed"}, pharm)
            def do_replace():
                barrier.wait()
                results["replace"] = replace(self, pharm, rx)
            threads = [threading.Thread(target=do_decide),
                       threading.Thread(target=do_replace)]
            [t.start() for t in threads]
            [t.join(15) for t in threads]
            with self.app.db() as conn:
                events = conn.execute(
                    "SELECT COUNT(*) FROM verification_events WHERE prescription_id=?",
                    (rx,)).fetchone()[0]
            # Invariant: a recorded decision exists iff decide returned 200,
            # and a 409 decide never leaves an event behind.
            if results["decide"][0] == 200:
                self.assertEqual(events, 1, results)
            else:
                self.assertEqual(results["decide"][0], 409, results)
                self.assertEqual(events, 0, results)


if __name__ == "__main__":
    unittest.main()
