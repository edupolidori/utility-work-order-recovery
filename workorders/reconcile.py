"""Fixture expectations independent of the worker, input adapters and database."""
from collections import Counter
import csv
from hashlib import sha256
from pathlib import Path

SNAPSHOT = ["order_id", "asset_id", "status", "version"]
CURRENT = SNAPSHOT + ["completion_code"]
HISTORY = ["delivery"] + CURRENT
JOURNAL = ["seq", "batch"] + CURRENT + ["outcome", "reason"]


def expected_rows():
    # The initial revision is a snapshot at the start of this exercise.
    return {f"OS-{n:03d}": (f"AT-{1 + (n - 1) % 25:02d}", "CLOSED", str(1 + (n - 1) // 25))
            for n in range(1, 101)}


def specification(case):
    """Describe the exact accepted states and delivery sequence for the fixed examples."""
    initial = {key: (*values, "UNSPECIFIED") for key, values in expected_rows().items()}
    final = initial.copy()
    deliveries = []
    history = []
    for batch, numbers in (("1", range(1, 61)), ("2", range(56, 101))):
        for n in numbers:
            key = f"OS-{n:03d}"
            seq = str(len(deliveries) + 1)
            outcome = "replay" if batch == "2" and n <= 60 else "applied"
            deliveries.append((seq, batch, key, *initial[key], outcome))
            if outcome == "applied":
                history.append((seq, key, *initial[key]))
    key = "OS-056"
    if case in ("revisions", "revision-conflict"):
        final[key] = ("AT-06", "CLOSED", "4", "REPAIRED")
        history.append(("106", key, *final[key]))
        deliveries.extend([
            ("106", "3", key, *final[key], "revised"),
            ("107", "3", key, *final[key], "replay"),
            ("108", "3", key, *initial[key], "stale"),
        ])
        if case == "revision-conflict":
            deliveries.append(("109", "3", key, "AT-06", "CLOSED", "4", "INSPECTED", "conflict"))
    elif case == "version-gap":
        deliveries.append(("106", "3", key, "AT-06", "CLOSED", "5", "REPAIRED", "gap"))
    return final, history, deliveries


def write_csv(path, headers, rows):
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(headers)
        writer.writerows(rows)


def export(db, folder, fmt):
    # Maintain the column layout of the original snapshot and closure exports.
    for name, fields, table, order in (
        (f"destino_{fmt}.csv", SNAPSHOT, "orders", "order_id"),
        (f"efeitos_{fmt}.csv", ["order_id"], "effects", "event_no"),
        ("current.csv", CURRENT, "orders", "order_id"),
        ("history.csv", HISTORY, "history", "delivery"),
        ("deliveries.csv", JOURNAL, "inbox", "seq"),
    ):
        rows = db.execute(f"SELECT {','.join(fields)} FROM {table} ORDER BY {order}")
        write_csv(folder / name, fields, rows)


def load_csv(path, fields):
    with Path(path).open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, strict=True)
        if reader.fieldnames != fields:
            raise ValueError(f"Unexpected header in {path.name}")
        rows = list(reader)
    if any(None in row or not all(row.values()) for row in rows):
        raise ValueError(f"Malformed rows in {path.name}")
    return rows


def mismatched_ids(expected, actual, key_column):
    """Compare rows including their order, so equal totals cannot hide a changed value."""
    bad = set()
    for index in range(max(len(expected), len(actual))):
        wanted, found = expected[index:index+1], actual[index:index+1]
        if wanted != found:
            bad.update(r[key_column] for r in wanted + found)
    return sorted(bad)


def compare(rows, effects, current, history, deliveries, case):
    expected, wanted_history, wanted_deliveries = specification(case)
    ids = Counter(r["order_id"] for r in rows)
    writes = Counter(r["order_id"] for r in effects)
    outcomes = Counter(r["outcome"] for r in deliveries)
    wrong = {r["order_id"] for r in rows if r["order_id"] in expected
             and tuple(r[k] for k in SNAPSHOT[1:]) != expected[r["order_id"]][:3]}
    replays = [r["order_id"] for r in deliveries if r["outcome"] == "replay"]
    wanted_current = [(key, *values) for key, values in expected.items()]
    actual_current = [tuple(r[k] for k in CURRENT) for r in current]
    actual_history = [tuple(r[k] for k in HISTORY) for r in history]
    actual_deliveries = [tuple(r[k] for k in JOURNAL[:-1]) for r in deliveries]
    flags = {
        "missing_orders": sorted(expected.keys() - ids.keys()),
        "extra_orders": sorted(ids.keys() - expected.keys()),
        "duplicate_rows": sorted(k for k, v in ids.items() if v > 1),
        "record_mismatches": sorted(wrong),
        "missing_effects": sorted(expected.keys() - writes.keys()),
        "extra_effects": sorted(writes.keys() - expected.keys()),
        "duplicate_effects": sorted(k for k, v in writes.items() if v > 1),
        "conflicts": [r["order_id"] for r in deliveries if r["outcome"] == "conflict"],
        "version_gaps": [r["order_id"] for r in deliveries if r["outcome"] == "gap"],
        "unresolved": [r["order_id"] for r in deliveries if r["outcome"] == "pending"],
        "current_mismatches": mismatched_ids(wanted_current, actual_current, 0),
        "history_mismatches": mismatched_ids(wanted_history, actual_history, 1),
        "delivery_mismatches": mismatched_ids(wanted_deliveries, actual_deliveries, 2),
    }
    if replays != [r[2] for r in wanted_deliveries if r[-1] == "replay"]:
        flags["replay_mismatch"] = ["Replay sequence does not match the scenario"]
    if len(deliveries) != len(wanted_deliveries) or outcomes["applied"] != 100:
        flags["count_mismatch"] = [f"Expected {len(wanted_deliveries)} deliveries and 100 applications"]
    if Counter(r["order_id"] for r in deliveries if r["outcome"] == "applied") != writes:
        flags["journal_mismatch"] = ["Applied deliveries differ from recorded effects"]
    flags = {k: v for k, v in flags.items() if v}
    return {
        "passed": not flags, "orders": len(ids), "effects": len(effects),
        "deliveries": len(deliveries), "replays": replays, "history_entries": len(history),
        "review_required": outcomes["gap"] + outcomes["conflict"],
        "counts": dict(outcomes), "issues": flags,
    }


def verify(folder, fmt, case="normal"):
    files = [(folder / f"destino_{fmt}.csv", SNAPSHOT),
             (folder / f"efeitos_{fmt}.csv", ["order_id"]),
             (folder / "current.csv", CURRENT),
             (folder / "history.csv", HISTORY),
             (folder / "deliveries.csv", JOURNAL)]
    result = compare(*(load_csv(p, keys) for p, keys in files), case=case)
    result["export_sha256"] = {p.name: sha256(p.read_bytes()).hexdigest() for p, _ in files}
    return result
