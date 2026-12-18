"""Test corrections, restart boundaries, held deliveries and independent checks."""
import io
import json
from dataclasses import replace
from pathlib import Path
import tempfile
import unittest

from demo import ROOT, run
from workorders.adapters import Closure, read_batch, read_csv, read_jsonl
from workorders.reconcile import CURRENT, HISTORY, JOURNAL, load_csv, verify
from workorders.store import DDL, connection, enqueue, process_one


INITIAL = Closure("OS-056", "AT-06", "CLOSED", 3)
CORRECTED = replace(INITIAL, version=4, completion_code="REPAIRED")


class RevisionPolicy(unittest.TestCase):
    def test_third_batch_in_both_formats(self):
        for fmt in ("A", "B"):
            events, _ = read_batch(ROOT / "fixtures", fmt, 3)
            self.assertEqual(events, [CORRECTED, CORRECTED, INITIAL])

    def test_reject_bad_versions_and_completion_codes(self):
        for version in (False, -1, 0, 1.1, 2**63):
            with self.subTest(version=version), self.assertRaises(ValueError):
                replace(INITIAL, version=version)
        for code in (None, "", "unknown", True, []):
            obj = {"order": {"id": 56, "revision": 4}, "equipment": {"key": 6},
                   "state_code": "C", "completion_code": code}
            with self.subTest(code=code), self.assertRaises(ValueError):
                list(read_jsonl(io.StringIO(json.dumps(obj))))
        with self.assertRaises(ValueError):
            list(read_csv(io.StringIO("order_id,asset_id,status,version,completion_code\n"
                                      "OS-056,AT-06,CLOSED,4,\n")))

    def exercise(self, events, outcomes, accepted):
        with connection(":memory:") as db:
            db.executescript(DDL)
            enqueue(db, 1, events)
            for pos in range(1, len(events)+1):
                self.assertEqual(process_one(db), pos)
            self.assertIsNone(process_one(db))
            self.assertEqual([r[0] for r in db.execute("SELECT outcome FROM inbox ORDER BY seq")],
                             outcomes)
            self.assertEqual([tuple(r) for r in db.execute(
                "SELECT delivery, version, completion_code FROM history ORDER BY delivery")], accepted)
            self.assertEqual(tuple(db.execute(
                "SELECT delivery, version, completion_code FROM orders").fetchone()), accepted[-1])
            self.assertEqual([tuple(r) for r in db.execute("SELECT order_id,delivery FROM effects")],
                             [("OS-056", 1)])

    def test_gap_remains_in_review_when_intermediate_version_arrives(self):
        later = replace(CORRECTED, version=5, completion_code="REPLACED")
        self.exercise([INITIAL, later, CORRECTED], ["applied", "gap", "revised"],
                      [(1, 3, "UNSPECIFIED"), (3, 4, "REPAIRED")])

    def test_changed_asset_cannot_move_an_order(self):
        self.exercise([INITIAL, replace(CORRECTED, asset_id="AT-99")],
                      ["applied", "conflict"], [(1, 3, "UNSPECIFIED")])

    def test_unchanged_or_erased_code_cannot_advance_version(self):
        self.exercise([CORRECTED, replace(CORRECTED, version=5), replace(INITIAL, version=5)],
                      ["applied", "conflict", "conflict"], [(1, 4, "REPAIRED")])

    def test_two_corrections_have_one_closure(self):
        next_change = replace(CORRECTED, version=5, completion_code="REPLACED")
        self.exercise([INITIAL, CORRECTED, next_change, next_change, CORRECTED],
                      ["applied", "revised", "revised", "replay", "stale"],
                      [(1, 3, "UNSPECIFIED"), (2, 4, "REPAIRED"), (3, 5, "REPLACED")])

    def test_exception_rolls_back_history_state_and_outcome(self):
        def interrupt(_):
            raise RuntimeError("simulated exception")
        with connection(":memory:") as db:
            db.executescript(DDL)
            enqueue(db, 1, [INITIAL, CORRECTED])
            process_one(db)
            with self.assertRaises(RuntimeError):
                process_one(db, before_commit=interrupt)
            self.assertEqual(db.execute("SELECT version FROM orders").fetchone()[0], 3)
            self.assertEqual(db.execute("SELECT count(*) FROM history").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT outcome FROM inbox WHERE seq=2").fetchone()[0],
                             "pending")
            self.assertEqual(process_one(db), 2)
            self.assertEqual(db.execute("SELECT count(*) FROM history").fetchone()[0], 2)
            self.assertEqual(db.execute("SELECT count(*) FROM effects").fetchone()[0], 1)


class RevisionRun(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.out = Path(scratch.name) / "revision trial"

    def assert_trace(self, fmt, wanted_version, wanted_outcomes):
        folder = self.out / fmt
        def for_order(filename, fields):
            return [r for r in load_csv(folder / filename, fields) if r["order_id"] == "OS-056"]
        state = for_order("current.csv", CURRENT)
        self.assertEqual(len(state), 1)
        self.assertEqual(state[0]["version"], wanted_version)
        self.assertEqual(state[0]["completion_code"],
                         "REPAIRED" if wanted_version == "4" else "UNSPECIFIED")
        rows = for_order("history.csv", HISTORY)
        self.assertEqual([r["delivery"] for r in rows],
                         ["56", "106"] if wanted_version == "4" else ["56"])
        self.assertEqual([r["outcome"] for r in for_order("deliveries.csv", JOURNAL)],
                         wanted_outcomes)

    def test_revisions(self):
        result = run(self.out, "revisions")
        self.assertTrue(result["passed"])
        self.assertTrue(result["equivalent_exports"])
        for fmt, summary in result["runs"].items():
            self.assertEqual(summary["counts"], {"applied": 100, "revised": 1, "replay": 6, "stale": 1})
            self.assertEqual(summary["history_entries"], 101)
            self.assertEqual(summary["effects"], 100)
            self.assertEqual(summary["review_required"], 0)
            self.assertEqual(summary["deliveries"], 108)
            self.assert_trace(fmt, "4", ["applied", "replay", "revised", "replay", "stale"])

    def test_process_exit_before_and_after_correction(self):
        for boundary in ("before", "after"):
            with self.subTest(boundary=boundary):
                report = run(self.out / boundary, "revisions", stop=35, boundary="before",
                             interrupt_revision=boundary)
                self.assertTrue(report["passed"])
                for summary in report["runs"].values():
                    self.assertEqual(summary["stopped"]["effects"], 34)
                    stopped = summary["revision_stop"]
                    self.assertEqual(stopped["version"], 3 if boundary == "before" else 4)
                    self.assertEqual(stopped["history_entries"], 100 if boundary == "before" else 101)
                    self.assertEqual(stopped["pending"], 3 if boundary == "before" else 2)
                    self.assertEqual(stopped["effects"], 100)
                    self.assertEqual(summary["final"]["pending"], 0)
                    self.assertEqual(summary["effects"], 100)

    def test_conflict_keeps_accepted_correction(self):
        report = run(self.out, "revision-conflict")
        self.assertFalse(report["passed"])
        for fmt, summary in report["runs"].items():
            self.assertEqual(summary["issues"], {"conflicts": ["OS-056"]})
            self.assertEqual(summary["review_required"], 1)
            self.assert_trace(fmt, "4", ["applied", "replay", "revised", "replay", "stale", "conflict"])

    def test_gap_keeps_original_state(self):
        report = run(self.out, "version-gap")
        self.assertFalse(report["passed"])
        for fmt, summary in report["runs"].items():
            self.assertEqual(summary["issues"], {"version_gaps": ["OS-056"]})
            self.assertEqual(summary["effects"], 100)
            self.assertEqual(summary["review_required"], 1)
            self.assert_trace(fmt, "3", ["applied", "replay", "gap"])

    def test_verifier_finds_changes_with_unchanged_totals(self):
        run(self.out, "revisions")
        folder = self.out / "A"
        for name, key in (("current", "current_mismatches"), ("history", "history_mismatches"),
                          ("deliveries", "delivery_mismatches")):
            path = folder / (name + ".csv")
            original = path.read_bytes()
            path.write_bytes(original.replace(b"REPAIRED", b"REPLACED", 1))
            result = verify(folder, "A", "revisions")
            self.assertFalse(result["passed"])
            self.assertEqual(result["issues"], {key: ["OS-056"]})
            path.write_bytes(original)

    def test_extra_stop_requires_revision_case(self):
        with self.assertRaises(ValueError):
            run(self.out, "normal", interrupt_revision="after")
        self.assertFalse(self.out.exists())


if __name__ == "__main__":
    unittest.main()
