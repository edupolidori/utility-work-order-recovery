"""The inbox, destination, and effect journal share one SQLite transaction boundary."""
import sqlite3
from contextlib import contextmanager
from dataclasses import astuple

DDL = """
CREATE TABLE inbox (
    seq INTEGER PRIMARY KEY,
    batch INTEGER NOT NULL,
    order_id TEXT NOT NULL, asset_id TEXT NOT NULL,
    status TEXT NOT NULL, version INTEGER NOT NULL,
    outcome TEXT NOT NULL DEFAULT 'pending'
        CHECK(outcome IN ('pending','applied','replay','conflict'))
);
CREATE INDEX by_outcome ON inbox(outcome, seq);
CREATE TABLE orders (
    order_id TEXT PRIMARY KEY,
    asset_id TEXT NOT NULL, status TEXT NOT NULL, version INTEGER NOT NULL,
    delivery INTEGER NOT NULL UNIQUE REFERENCES inbox(seq)
);
CREATE TABLE effects (
    event_no INTEGER PRIMARY KEY,
    order_id TEXT NOT NULL REFERENCES orders(order_id),
    delivery INTEGER NOT NULL REFERENCES inbox(seq)
);
-- Count committed insert effects independently of any deduplicated snapshot.
CREATE TRIGGER record_closure AFTER INSERT ON orders
BEGIN
    INSERT INTO effects(order_id, delivery) VALUES (new.order_id, new.delivery);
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
            "INSERT INTO inbox(batch,order_id,asset_id,status,version) VALUES (?,?,?,?,?)",
            ((batch,) + astuple(event) for event in events),
        )


def process_one(db, before_commit=None):
    """Return the sequence consumed, or None if the inbox is empty."""
    with transaction(db):
        row = db.execute(
            "SELECT * FROM inbox WHERE outcome='pending' ORDER BY seq LIMIT 1"
        ).fetchone()
        if row is None:
            return None
        seq, order = row["seq"], row["order_id"]
        incoming = (row["asset_id"], row["status"], row["version"])
        prior = db.execute(
            "SELECT asset_id,status,version FROM orders WHERE order_id=?", (order,)
        ).fetchone()
        if prior is None:
            db.execute(
                "INSERT INTO orders(order_id,asset_id,status,version,delivery) VALUES(?,?,?,?,?)",
                (order,) + incoming + (seq,),
            )
            result = "applied"
        elif tuple(prior) == incoming:
            result = "replay"
        else:
            # In this example only one final closure is valid per order.
            # A changed revision is a conflict, never a silent overwrite.
            result = "conflict"
        db.execute("UPDATE inbox SET outcome=? WHERE seq=?", (result, seq))
        if before_commit:
            before_commit(seq)
        return seq


def checkpoint(db):
    return {
        table: db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
        for table in ("orders", "effects", "inbox")
    } | {"pending": db.execute("SELECT count(*) FROM inbox WHERE outcome='pending'").fetchone()[0]}
