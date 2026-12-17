"""Tests are isolated from the user's runs directory."""
import io
import json
from pathlib import Path
import tempfile
import unittest

from demo import ROOT, run
from workorders.adapters import Closure, read_batch, read_csv, read_jsonl
from workorders.reconcile import JOURNAL, load_csv, verify
from workorders.store import DDL, checkpoint, connection, enqueue, process_one


class Inputs(unittest.TestCase):
    def test_formats_describe_same_work(self):
        orders = []
        for n, length in [(1, 60), (2, 45)]:
            first = read_batch(ROOT / "fixtures", "A", n)[0]
            second = read_batch(ROOT / "fixtures", "B", n)[0]
            self.assertEqual(first, second)
            self.assertEqual(len(first), length)
            orders.extend(first)
        self.assertEqual(orders[55:60], orders[60:65])
        self.assertEqual(len(set(orders)), 100)

    def test_reject_wrong_csv_columns(self):
        with self.assertRaises(ValueError):
            list(read_csv(io.StringIO("order_id,version\nOS-010,1\n")))

    def test_reject_non_closure_and_boolean_ids(self):
        for order, code in [(True, "C"), (5, "OPEN")]:
            obj = {"order": {"id": order, "revision": 1},
                   "equipment": {"key": 3}, "state_code": code}
            with self.subTest(order=order), self.assertRaises(ValueError):
                list(read_jsonl(io.StringIO(json.dumps(obj))))

    def test_reject_changed_fixture(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "SHA256SUMS").write_text("invalid", encoding="ascii")
            (folder / "A_lote1.csv").write_text("changed", encoding="ascii")
            with self.assertRaisesRegex(ValueError, "Unexpected input bytes"):
                read_batch(folder, "A", 1)


class Worker(unittest.TestCase):
    def test_atomic_on_exception(self):
        def fail(_):
            raise RuntimeError("test interruption")
        with connection(":memory:") as db:
            db.executescript(DDL)
            enqueue(db, 1, [Closure("OS-001", "AT-01", "CLOSED", 1)])
            with self.assertRaises(RuntimeError):
                process_one(db, before_commit=fail)
            self.assertEqual(checkpoint(db), dict(orders=0, effects=0, inbox=1, pending=1))
            self.assertEqual(process_one(db), 1)
            self.assertIsNone(process_one(db))
            self.assertEqual(checkpoint(db)["effects"], 1)

    def test_changed_version_goes_to_review(self):
        with connection(":memory:") as db:
            db.executescript(DDL)
            enqueue(db, 1, [Closure("OS-001", "AT-01", "CLOSED", v) for v in (1, 2)])
            process_one(db)
            process_one(db)
            self.assertEqual(db.execute("SELECT version FROM orders").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT outcome FROM inbox WHERE seq=2").fetchone()[0],
                             "conflict")
            self.assertEqual(checkpoint(db)["effects"], 1)

    def test_duplicate_effect_without_duplicate_state_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "run"
            run(folder)
            with (folder / "A" / "efeitos_A.csv").open("a", encoding="utf-8") as f:
                f.write("OS-056\n")
            result = verify(folder / "A", "A")
            self.assertEqual(result["orders"], 100)
            self.assertEqual(result["issues"]["duplicate_effects"], ["OS-056"])
            self.assertFalse(result["passed"])


class Recovery(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.out = Path(scratch.name) / "new run"

    def test_restart_after_commit(self):
        result = run(self.out)
        self.assertTrue(result["passed"])
        self.assertTrue(result["equivalent_exports"])
        for fmt, summary in result["runs"].items():
            self.assertEqual(summary["stopped"]["orders"], 60)
            self.assertEqual(summary["queued"]["pending"], 45)
            self.assertEqual(summary["counts"], {"applied": 100, "replay": 5})
            self.assertEqual(summary["final"]["pending"], 0)
            self.assertEqual(summary["effects"], 100)
            rows = load_csv(self.out / fmt / "deliveries.csv", JOURNAL)
            self.assertEqual([r["outcome"] for r in rows if r["order_id"] == "OS-056"],
                             ["applied", "replay"])
        self.assertEqual(result, json.loads((self.out / "report.json").read_text(encoding="utf-8")))

    def test_process_exit_during_commit_boundary(self):
        result = run(self.out, stop=35, boundary="before")
        self.assertTrue(result["passed"])
        for summary in result["runs"].values():
            self.assertEqual(summary["stopped"]["orders"], 34)
            self.assertEqual(summary["stopped"]["effects"], 34)
            self.assertEqual(summary["queued"]["pending"], 71)
            self.assertEqual(summary["effects"], 100)

    def test_first_write_interrupted(self):
        result = run(self.out, stop=1, boundary="before")
        self.assertTrue(result["passed"])
        self.assertEqual(result["runs"]["B"]["stopped"]["orders"], 0)

    def test_run_directory_cannot_be_reused(self):
        self.out.mkdir()
        with self.assertRaises(FileExistsError):
            run(self.out)

    def test_bad_stop_is_rejected(self):
        for stop in (0, 61):
            with self.assertRaises(ValueError):
                run(self.out, stop=stop)
        self.assertFalse(self.out.exists())

    def check_negative(self, case, issue, order):
        report = run(self.out, case)
        self.assertFalse(report["passed"])
        for summary in report["runs"].values():
            self.assertIn(order, summary["issues"][issue])
        return report

    def test_missing(self):
        self.check_negative("missing", "missing_orders", "OS-100")

    def test_wrong_asset_even_when_counts_match(self):
        report = self.check_negative("wrong-asset", "record_mismatches", "OS-075")
        self.assertEqual(report["runs"]["A"]["orders"], 100)
        self.assertTrue(report["equivalent_exports"])

    def test_conflicting_replay_does_not_overwrite(self):
        report = self.check_negative("conflict", "conflicts", "OS-056")
        self.assertEqual(report["runs"]["B"]["effects"], 100)
        with connection(self.out / "B" / "queue.sqlite3") as db:
            asset = db.execute("SELECT asset_id FROM orders WHERE order_id='OS-056'").fetchone()[0]
            self.assertEqual(asset, "AT-06")


if __name__ == "__main__":
    unittest.main()
