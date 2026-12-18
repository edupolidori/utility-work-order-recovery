"""Track deliveries, accepted states and closure effects in one local transaction."""
import sqlite3
from contextlib import contextmanager
from dataclasses import astuple

DDL = """
CREATE TABLE inbox (
    seq INTEGER PRIMARY KEY,
    batch INTEGER NOT NULL,
    order_id TEXT NOT NULL, asset_id TEXT NOT NULL,
    status TEXT NOT NULL, version INTEGER NOT NULL, completion_code TEXT NOT NULL,
    outcome TEXT NOT NULL DEFAULT 'pending'
        CHECK(outcome IN ('pending','applied','revised','replay','stale','conflict','gap')),
    reason TEXT NOT NULL DEFAULT 'awaiting processing'
);
CREATE INDEX by_outcome ON inbox(outcome, seq);
CREATE TABLE orders (
    order_id TEXT PRIMARY KEY,
    asset_id TEXT NOT NULL, status TEXT NOT NULL, version INTEGER NOT NULL,
    completion_code TEXT NOT NULL,
    delivery INTEGER NOT NULL UNIQUE REFERENCES inbox(seq)
);
CREATE TABLE effects (
    event_no INTEGER PRIMARY KEY,
    order_id TEXT NOT NULL UNIQUE REFERENCES orders(order_id),
    delivery INTEGER NOT NULL UNIQUE REFERENCES inbox(seq)
);
CREATE TABLE history (
    delivery INTEGER PRIMARY KEY REFERENCES inbox(seq),
    order_id TEXT NOT NULL REFERENCES orders(order_id),
    asset_id TEXT NOT NULL, status TEXT NOT NULL, version INTEGER NOT NULL,
    completion_code TEXT NOT NULL,
    UNIQUE(order_id, version)
);
-- A correction adds a history entry without creating another closure.
CREATE TRIGGER record_closure AFTER INSERT ON orders
BEGIN
    INSERT INTO effects(order_id, delivery) VALUES (new.order_id, new.delivery);
    INSERT INTO history(delivery, order_id, asset_id, status, version, completion_code)
    VALUES (new.delivery, new.order_id, new.asset_id, new.status, new.version, new.completion_code);
END;
CREATE TRIGGER record_revision AFTER UPDATE ON orders
BEGIN
    INSERT INTO history(delivery, order_id, asset_id, status, version, completion_code)
    VALUES (new.delivery, new.order_id, new.asset_id, new.status, new.version, new.completion_code);
END;
"""


@contextmanager
def connection(path):
    db = sqlite3.connect(str(path), timeout=10, isolation_level=None)
    try:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("PRAGMA synchronous = FULL")
        yield db
    finally:
        db.close()


@contextmanager
def transaction(db):
    db.execute("BEGIN IMMEDIATE")
    try:
        yield
        db.commit()
    except BaseException:
        db.rollback()
        raise


def enqueue(db, batch, events):
    with transaction(db):
        db.executemany(
            "INSERT INTO inbox(batch,order_id,asset_id,status,version,completion_code) "
            "VALUES (?,?,?,?,?,?)",
            ((batch,) + astuple(event) for event in events),
        )


def classify(row, prior):
    """Example policy for corrections to a closed order. The asset stays fixed."""
    if prior is None:
        return "applied", "first closure"
    if row["asset_id"] != prior["asset_id"] or row["status"] != prior["status"]:
        return "conflict", "asset or state changed"
    delta = row["version"] - prior["version"]
    if delta < 0:
        return "stale", "older than current version"
    if delta == 0:
        if row["completion_code"] == prior["completion_code"]:
            return "replay", "identical current version"
        return "conflict", "different data at same version"
    if delta > 1:
        return "gap", "missing intermediate version"
    if row["completion_code"] == "UNSPECIFIED" or row["completion_code"] == prior["completion_code"]:
        return "conflict", "no explicit change to completion code"
    return "revised", "next version corrects completion code"


def process_one(db, before_commit=None):
    """Consume the oldest pending delivery. Review items are never auto-applied."""
    with transaction(db):
        row = db.execute(
            "SELECT * FROM inbox WHERE outcome='pending' ORDER BY seq LIMIT 1"
        ).fetchone()
        if row is None:
            return None
        seq = row["seq"]
        prior = db.execute(
            "SELECT * FROM orders WHERE order_id=?", (row["order_id"],)
        ).fetchone()
        outcome, reason = classify(row, prior)
        if outcome == "applied":
            db.execute(
                "INSERT INTO orders(order_id,asset_id,status,version,completion_code,delivery) "
                "VALUES (:order_id,:asset_id,:status,:version,:completion_code,:seq)", dict(row)
            )
        elif outcome == "revised":
            db.execute(
                "UPDATE orders SET version=:version, completion_code=:completion_code, "
                "delivery=:seq WHERE order_id=:order_id", dict(row)
            )
        db.execute("UPDATE inbox SET outcome=?, reason=? WHERE seq=?", (outcome, reason, seq))
        if before_commit:
            before_commit(seq)
        return seq


def checkpoint(db):
    return {
        table: db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
        for table in ("orders", "effects", "inbox")
    } | {"pending": db.execute("SELECT count(*) FROM inbox WHERE outcome='pending'").fetchone()[0]}
