import json
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from orderbridge.mock_api import make_server, ORDERS
from orderbridge.pipeline import run, normalize, classify

class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = Path(self.temp.name) / "orders.db"
        self.report = Path(self.temp.name) / "result.json"

    def execute(self, scenario):
        server = make_server(scenario, 0)
        worker = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": .01}, daemon=True)
        worker.start()
        try:
            return run(f"http://127.0.0.1:{server.server_port}/orders", self.db, self.report, sleep=lambda _: None)
        finally:
            server.shutdown()
            server.server_close()
            worker.join()

    def count(self, table):
        with sqlite3.connect(self.db) as conn:
            return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]

    def test_clean_and_pagination(self):
        result = self.execute("clean")
        self.assertEqual(result["pages"], 2)
        self.assertEqual(result["accepted_unique"], 3)
        self.assertEqual(result["applied"], 3)
        self.assertEqual(result["reconciliation"]["missing_ids"], [])
        self.assertEqual(self.count("orders"), 3)
        self.assertEqual(json.loads(self.report.read_text()), result)

    def test_idempotent_rerun(self):
        self.execute("clean")
        result = self.execute("clean")
        self.assertEqual(result["unchanged"], 3)
        self.assertEqual(result["applied"], 0)
        self.assertEqual(self.count("orders"), 3)
        self.assertEqual(self.count("runs"), 2)

    def test_mixed_and_quarantine(self):
        result = self.execute("mixed")
        self.assertEqual(result["status"], "completed_with_rejections")
        self.assertEqual(result["source_rows"], 6)
        self.assertEqual(result["rejected_rows"], 2)
        self.assertEqual(result["exact_duplicates"], 1)
        self.assertEqual(self.count("quarantine"), 2)

    def test_retry_success(self):
        result = self.execute("transient")
        self.assertEqual(result["status"], "completed")

    def test_unavailable_leaves_target_unchanged(self):
        self.execute("clean")
        result = self.execute("unavailable")
        self.assertEqual(result["status"], "failed")
        self.assertEqual(self.count("orders"), 3)
        self.assertEqual(self.count("runs"), 2)

    def test_cycle_does_not_write(self):
        result = self.execute("cycle")
        self.assertEqual(result["status"], "failed")
        self.assertEqual(self.count("orders"), 0)

    def test_conflicting_duplicates(self):
        result = self.execute("conflict")
        self.assertEqual(result["accepted_unique"], 2)
        self.assertEqual(result["rejected_rows"], 2)
        self.assertEqual(self.count("orders"), 2)

    def test_destination_conflict_rolls_back(self):
        self.execute("clean")
        with sqlite3.connect(self.db) as conn:
            conn.execute("UPDATE orders SET amount_cents=1 WHERE id='ORD-1003'")
            conn.execute("DELETE FROM orders WHERE id='ORD-1001'")
        result = self.execute("clean")
        self.assertEqual(result["status"], "failed")
        self.assertEqual(self.count("orders"), 2)  # ORD-1001 insert rolled back

    def test_stale_data_not_overwritten(self):
        self.execute("clean")
        with sqlite3.connect(self.db) as conn:
            conn.execute("UPDATE orders SET updated_at='2027-01-01T00:00:00.000000+00:00', amount_cents=42 WHERE id='ORD-1001'")
        result = self.execute("clean")
        self.assertEqual(result["stale"], 1)
        with sqlite3.connect(self.db) as conn:
            self.assertEqual(conn.execute("SELECT amount_cents FROM orders WHERE id='ORD-1001'").fetchone()[0], 42)

    def test_validation(self):
        for value in (True, -1, 1.5, None):
            with self.subTest(value=value), self.assertRaises(ValueError):
                normalize({**ORDERS[0], "amount_cents": value})
        with self.assertRaises(ValueError):
            normalize({**ORDERS[0], "updated_at": "2026-12-01T10:00:00"})

if __name__ == "__main__":
    unittest.main()
