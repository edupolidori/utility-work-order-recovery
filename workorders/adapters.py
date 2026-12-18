"""Read both input formats into the same immutable business event."""
import csv
import io
import json
import re
from dataclasses import dataclass
from hashlib import sha256


@dataclass(frozen=True)
class Closure:
    order_id: str
    asset_id: str
    status: str
    version: int
    completion_code: str = "UNSPECIFIED"

    def __post_init__(self):
        if not isinstance(self.order_id, str) or not re.fullmatch(r"OS-[0-9]{3}", self.order_id):
            raise ValueError("Expected OS- followed by three digits")
        if not isinstance(self.asset_id, str) or not re.fullmatch(r"AT-[0-9]{2}", self.asset_id):
            raise ValueError("Expected AT- followed by two digits")
        if self.status != "CLOSED" or type(self.version) is not int or not 1 <= self.version <= 2**63 - 1:
            raise ValueError("Expected a closure with a positive SQLite integer version")
        if self.completion_code not in ("UNSPECIFIED", "INSPECTED", "REPAIRED", "REPLACED"):
            raise ValueError("Unexpected completion code")


def read_csv(stream):
    rows = csv.DictReader(stream, strict=True)
    base = ["order_id", "asset_id", "status", "version"]
    if rows.fieldnames not in (base, base + ["completion_code"]):
        raise ValueError("Unexpected CSV header")
    for row in rows:
        if None in row or not re.fullmatch("[1-9][0-9]*", row.get("version") or ""):
            raise ValueError("Malformed CSV record or version")
        yield Closure(row["order_id"], row["asset_id"], row["status"], int(row["version"]),
                      row.get("completion_code", "UNSPECIFIED"))


def read_jsonl(stream):
    for line in stream:
        raw = json.loads(line)
        number = raw["order"]["id"]
        asset = raw["equipment"]["key"]
        if type(number) is not int or type(asset) is not int or raw["state_code"] != "C":
            raise ValueError("Invalid order, equipment or state code")
        yield Closure(f"OS-{number:03d}", f"AT-{asset:02d}", "CLOSED", raw["order"]["revision"],
                      raw.get("completion_code", "UNSPECIFIED"))


def read_batch(folder, fmt, batch):
    extension, decoder = {"A": ("csv", read_csv), "B": ("jsonl", read_jsonl)}[fmt]
    name = f"{fmt}_lote{batch}.{extension}"
    data = (folder / name).read_bytes()
    digest = sha256(data).hexdigest()
    checksums = (folder / "SHA256SUMS").read_text(encoding="ascii").splitlines()
    if f"{digest}  {name}" not in checksums:
        raise ValueError(f"Unexpected input bytes in {name}. Check the fixture and line endings.")
    try:
        events = list(decoder(io.StringIO(data.decode("utf-8-sig"), newline="")))
    except (KeyError, csv.Error, TypeError, ValueError) as exc:
        raise ValueError(f"Invalid {name}: {exc}") from exc
    return events, {name: digest}
