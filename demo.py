"""Run two independent local recovery exercises using the bundled synthetic inputs."""
import argparse
from dataclasses import replace
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import platform
import sqlite3
import subprocess
import sys
import webbrowser

from workorders import __version__
from workorders.adapters import read_batch
from workorders.reconcile import export, load_csv, JOURNAL, verify
from workorders.report import render
from workorders.store import DDL, checkpoint, connection, enqueue
from workorders.worker import STOP_CODE

ROOT = Path(__file__).resolve().parent
CASES = ("normal", "missing", "wrong-asset", "conflict")


def utc():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def inject(events, case):
    # Deliberately change the normalized second batch, never the source files.
    if case == "missing":
        return [e for e in events if e.order_id != "OS-100"]
    target = {"wrong-asset": "OS-075", "conflict": "OS-056"}.get(case)
    return [replace(e, asset_id="AT-99") if e.order_id == target else e for e in events]


def worker(database, stop=0, boundary="after"):
    command = [sys.executable, "-m", "workorders.worker", str(database),
               "--stop", str(stop), "--boundary", boundary]
    child = subprocess.run(command, cwd=str(ROOT), timeout=60)
    expected = STOP_CODE if stop else 0
    if child.returncode != expected:
        raise RuntimeError(f"Worker exited with {child.returncode}, expected {expected}")
    return child.returncode


def run_one(out, fmt, case, stop, boundary):
    folder = out / fmt
    folder.mkdir()
    database = folder / "queue.sqlite3"
    batch1, hash1 = read_batch(ROOT / "fixtures", fmt, 1)
    batch2, hash2 = read_batch(ROOT / "fixtures", fmt, 2)
    times = {"started": utc()}
    with connection(database) as db:
        db.executescript(DDL)
        enqueue(db, 1, batch1)
    code = worker(database, stop, boundary)
    times["worker_exit_observed"] = utc()
    with connection(database) as db:
        stopped = checkpoint(db)
        enqueue(db, 2, inject(batch2, case))
        queued = checkpoint(db)
    times["restart_requested"] = utc()
    restart_code = worker(database)
    with connection(database) as db:
        final = checkpoint(db)
        export(db, folder, fmt)
        integrity = db.execute("PRAGMA integrity_check").fetchone()[0]
    result = verify(folder, fmt)
    committed = stop - 1 if boundary == "before" else stop
    issues = result["issues"]
    if stopped != dict(orders=committed, effects=committed, inbox=60, pending=60-committed):
        issues["checkpoint_mismatch"] = ["Unexpected committed state at restart"]
    if integrity != "ok" or final["pending"]:
        issues["storage"] = [integrity, str(final["pending"]) + " pending"]
    times["verified"] = utc()
    result.update(passed=not issues, times_utc=times, input_sha256={**hash1, **hash2},
                  stopped=stopped, queued=queued, final=final,
                  first_worker_exit=code, restart_exit=restart_code, database_integrity=integrity)
    return result


def run(out, case="normal", stop=60, boundary="after"):
    if case not in CASES or boundary not in ("before", "after") or not 1 <= stop <= 60:
        raise ValueError("Invalid test settings")
    out = Path(out).resolve()
    out.mkdir(parents=True, exist_ok=False)
    runs = {fmt: run_one(out, fmt, case, stop, boundary) for fmt in ("A", "B")}
    same = all(runs["A"]["export_sha256"][f"{name}_A.csv"] ==
               runs["B"]["export_sha256"][f"{name}_B.csv"] for name in ("destino", "efeitos"))
    sources = [ROOT / "demo.py"] + sorted((ROOT / "workorders").glob("*.py"))
    report = {
        "version": __version__, "python": platform.python_version(), "sqlite": sqlite3.sqlite_version,
        "code_sha256": {f.relative_to(ROOT).as_posix(): sha256(f.read_bytes()).hexdigest()
                        for f in sources},
        "case": case, "stop": stop, "boundary": boundary, "synthetic": True,
        "runs": runs, "equivalent_exports": same, "passed": same and all(r["passed"] for r in runs.values()),
    }
    (out / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    events = {fmt: load_csv(out / fmt / "deliveries.csv", JOURNAL) for fmt in runs}
    (out / "report.html").write_text(render(report, events), encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=CASES, default="normal", help="Negative controls exit 1")
    parser.add_argument("--stop", type=int, default=60, help="First worker exit during batch 1 (1 to 60)")
    parser.add_argument("--boundary", choices=["before", "after"], default="after",
                        help="Exit immediately before or after the selected commit")
    parser.add_argument("--out", type=Path, help="New output directory (existing runs are preserved)")
    parser.add_argument("--open", action="store_true", help="Open the offline HTML report")
    args = parser.parse_args()
    name = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ")
    out = (args.out or ROOT / "runs" / (name + "_" + args.case)).resolve()
    try:
        report = run(out, args.case, args.stop, args.boundary)
    except FileExistsError:
        parser.error("Output already exists. Choose a new folder or omit --out.")
    except (OSError, ValueError, RuntimeError, sqlite3.Error, subprocess.TimeoutExpired) as exc:
        parser.error(str(exc))
    for fmt, item in report["runs"].items():
        print(f"{fmt}  {item['deliveries']} deliveries | {item['orders']} orders | "
              f"{len(item['replays'])} replays | {item['effects']} committed closures")
        if item["issues"]:
            print(json.dumps(item["issues"], indent=2))
    print("PASS" if report["passed"] else "CHECK FAILED", " /  synthetic run")
    print("Report:", out / "report.html")
    if args.open:
        webbrowser.open((out / "report.html").as_uri())
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
