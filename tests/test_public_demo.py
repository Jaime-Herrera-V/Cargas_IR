from io import BytesIO
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest

from openpyxl import load_workbook

from sandbox import ConflictError, Sandbox
from seed_local_demo import populate


class PublicDemoTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "demo.sqlite3"
        populate(self.path)
        self.sandbox = Sandbox(self.path, delay=0)

    def tearDown(self):
        self.sandbox.close()
        self.tmp.cleanup()

    def run_case(self, params, scenario):
        run = self.sandbox.start(params, scenario)
        deadline = time.monotonic() + 10
        while run["status"] == "running" and time.monotonic() < deadline:
            time.sleep(0.005)
            run = self.sandbox.get(run["id"])
        self.assertNotEqual(run["status"], "running")
        return run

    def test_seeded_variants_and_excel(self):
        for law in ("20921", "20986"):
            for phase in range(1, 5):
                for process in range(1, 12):
                    with self.subTest(law=law, phase=phase, process=process):
                        params = {"law": law, "phase": phase, "process": process,
                                  "application_year": 2025, "load_year": 2026,
                                  "load_month": 12, "process_date": "2026-12-16"}
                        run = self.run_case(params, "seeded")
                        self.assertEqual(run["status"], "completed", run["error"])
                        self.assertEqual(run["local_database_counts"], {
                            "source": 3, "destination": 3, "missing": 0, "extra": 0,
                        })
                        book = load_workbook(BytesIO(self.sandbox.excel(run["id"])), data_only=True)
                        self.assertEqual(book.active["B14"].value,
                                         sum(row["cantidad"] for row in run["results"]))
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM demo_source_rows").fetchone()[0], 264)

    def test_absence_and_mismatch_block_export(self):
        params = {"law": "20986", "phase": 3, "process": 10,
                  "application_year": 2025, "load_year": 2026,
                  "load_month": 12, "process_date": "2026-12-16"}
        for scenario, overrides in (("seeded", {"process_date": "2026-12-15"}),
                                    ("reconciliation_mismatch", {})):
            with self.subTest(scenario=scenario):
                run = self.run_case(params | overrides, scenario)
                self.assertEqual(run["status"], "blocked")
                with self.assertRaises(ConflictError):
                    self.sandbox.excel(run["id"])


if __name__ == "__main__":
    unittest.main()
