"""Phase 2.1.4 self-review loop: deleting-state gate on every path."""
import unittest
from pathlib import Path

try:
    from tests.test_phase20 import Phase20Case
    from tests.test_phase21 import synthetic_png
except ImportError:
    from test_phase20 import Phase20Case
    from test_phase21 import synthetic_png


class TestDeletingGate(Phase20Case):
    def test_all_write_paths_rejected_while_deleting(self):
        pharm = self.login("pharm@demo.local", "pharm-pass-123")
        _, body = self.upload(pharm, png=synthetic_png())
        rx = body["prescription_id"]
        self.call("POST", f"/api/v1/prescriptions/{rx}/quality", {}, pharm)
        self.call("POST", f"/api/v1/prescriptions/{rx}/analyze", {}, pharm)
        _, signed = self.call("GET", f"/api/v1/prescriptions/{rx}/image-url", token=pharm)
        # Simulate deletion in progress.
        with self.app.db() as conn:
            conn.execute("UPDATE prescriptions SET status='deleting' WHERE prescription_id=?",
                         (rx,))
            conn.execute("INSERT INTO deletion_jobs(job_id,prescription_id,actor,reason,state) "
                         "VALUES ('del_test',?,'system:retention','retention_expired','pending')",
                         (rx,))
        self.assertEqual(self.call("POST", f"/api/v1/prescriptions/{rx}/quality",
                                   {}, pharm)[0], 409)
        self.assertEqual(self.call("POST", f"/api/v1/prescriptions/{rx}/variants",
                                   {}, pharm)[0], 409)
        self.assertEqual(self.call("POST", f"/api/v1/prescriptions/{rx}/analyze",
                                   {}, pharm)[0], 409)
        self.assertEqual(self.call(
            "POST", f"/api/v1/prescriptions/{rx}/items/1/decision",
            {"decision": "confirmed"}, pharm)[0], 409)
        self.assertIn(self.call("GET", signed["url"])[0], (403, 404))
        # Recovery completes deletion; no orphans, no decision events.
        self.assertEqual(self.app.recover_deletion_jobs(), 1)
        files = [p for p in Path(self.app.config.storage_dir).rglob("*") if p.is_file()]
        self.assertEqual(files, [])
        with self.app.db() as conn:
            events = conn.execute("SELECT COUNT(*) FROM verification_events "
                                  "WHERE prescription_id=?", (rx,)).fetchone()[0]
        self.assertEqual(events, 0)


if __name__ == "__main__":
    unittest.main()
