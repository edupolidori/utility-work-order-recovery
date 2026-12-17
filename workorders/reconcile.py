"""Checks independent of both adapters and of the worker implementation."""
from collections import Counter
import csv
from hashlib import sha256
from pathlib import Path

SNAPSHOT = ["order_id", "asset_id", "status", "version"]
JOURNAL = ["seq", "batch", "order_id", "asset_id", "status", "version", "outcome"]


def expected_rows():
    # Fixed contract of this specific 100-order exercise, not a general business rule.
    return {f"OS-{n:03d}": (f"AT-{1 + (n - 1) % 25:02d}", "CLOSED", str(1 + (n - 1) // 25))
            for n in range(1, 101)}


def write_csv(path, headers, rows):
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(headers)
        writer.writerows(rows)


def export(db, folder, fmt):
    state = db.execute("SELECT order_id,asset_id,status,version FROM orders ORDER BY order_id")
    write_csv(folder / f"destino_{fmt}.csv", SNAPSHOT, state)
    effects = db.execute("SELECT order_id FROM effects ORDER BY event_no")
    write_csv(folder / f"efeitos_{fmt}.csv", ["order_id"], effects)
    inbox = db.execute("SELECT seq,batch,order_id,asset_id,status,version,outcome FROM inbox ORDER BY seq")
    write_csv(folder / "deliveries.csv", JOURNAL, inbox)


def load_csv(path, fields):
    with Path(path).open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, strict=True)
        if reader.fieldnames != fields:
            raise ValueError(f"Unexpected header in {path.name}")
        rows = list(reader)
    if any(None in row or not all(row.values()) for row in rows):
        raise ValueError(f"Malformed rows in {path.name}")
    return rows


def compare(rows, effects, deliveries):
    """Do not assume an UPSERT proves that only one business effect occurred."""
    expected = expected_rows()
    ids = Counter(r["order_id"] for r in rows)
    writes = Counter(r["order_id"] for r in effects)
    outcomes = Counter(r["outcome"] for r in deliveries)
    wrong = {r["order_id"] for r in rows if r["order_id"] in expected
             and tuple(r[k] for k in SNAPSHOT[1:]) != expected[r["order_id"]]}
    wanted_replays = [f"OS-{n:03d}" for n in range(56, 61)]
    replays = [r["order_id"] for r in deliveries if r["outcome"] == "replay"]
    flags = {
        "missing_orders": sorted(expected.keys() - ids.keys()),
        "extra_orders": sorted(ids.keys() - expected.keys()),
        "duplicate_rows": sorted(k for k, v in ids.items() if v > 1),
        "record_mismatches": sorted(wrong),
        "missing_effects": sorted(expected.keys() - writes.keys()),
        "extra_effects": sorted(writes.keys() - expected.keys()),
        "duplicate_effects": sorted(k for k, v in writes.items() if v > 1),
        "conflicts": [r["order_id"] for r in deliveries if r["outcome"] == "conflict"],
        "unresolved": [r["order_id"] for r in deliveries if r["outcome"] not in
                       ("applied", "replay", "conflict")],
    }
    if replays != wanted_replays:
        flags["replay_mismatch"] = ["Expected only OS-056 through OS-060 in that order"]
    if len(deliveries) != 105 or outcomes["applied"] != 100:
        flags["count_mismatch"] = ["Expected 105 deliveries and 100 applications"]
    if Counter(r["order_id"] for r in deliveries if r["outcome"] == "applied") != writes:
        flags["journal_mismatch"] = ["Applied deliveries differ from recorded effects"]
    flags = {k: v for k, v in flags.items() if v}
    return {
        "passed": not flags, "orders": len(ids), "effects": len(effects),
        "deliveries": len(deliveries), "replays": replays,
        "counts": dict(outcomes), "issues": flags,
    }


def verify(folder, fmt):
    files = [(folder / f"destino_{fmt}.csv", SNAPSHOT),
             (folder / f"efeitos_{fmt}.csv", ["order_id"]),
             (folder / "deliveries.csv", JOURNAL)]
    result = compare(*(load_csv(p, keys) for p, keys in files))
    result["export_sha256"] = {p.name: sha256(p.read_bytes()).hexdigest() for p, _ in files}
    return result
