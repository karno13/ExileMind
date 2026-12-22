"""Import and query user-supplied, versioned offline knowledge snapshots."""
from __future__ import annotations

import csv
from datetime import datetime, timedelta, timezone
import hashlib
import io
import json
import math
from pathlib import Path
import re

from .db import canonical_json, compute_data_hash, utc_now_iso

SCHEMAS = {
    "prices": (("item_id", "league", "currency"), {"price": "number"}),
    "affix_weights": (("affix_id", "domain", "tag"), {"weight": "integer"}),
    "boss_profiles": (("boss_id", "difficulty", "stat", "unit"), {"value": "number"}),
    "mechanics": (("mechanic_id",), {"description": "text", "category": "text"}),
    "descriptions": (("entity_id", "language"), {"description": "text"}),
    "patch_notes": (("entry_id",), {"text": "text"}),
}
METADATA = {"schema_version", "kind", "source", "version", "game_version", "observed_utc", "license"}
MAX_BYTES = 16 * 1024 * 1024


def _read(path):
    with Path(path).open("rb") as stream:
        raw = stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("Snapshot input exceeds 16 MiB")
    return raw


def _timestamp(value):
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None or dt.utcoffset() != timedelta(0):
        raise ValueError("observed_utc must be UTC")
    return dt


def _text(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Expected non-empty text")
    return value.strip()


def _number(value, kind, from_csv):
    if isinstance(value, bool) or not (isinstance(value, (int, float)) or from_csv):
        raise ValueError("Expected numeric value")
    if kind == "integer":
        if from_csv and not re.fullmatch(r"[0-9]+", value):
            raise ValueError("Expected unsigned integer")
        if not from_csv and not isinstance(value, int):
            raise ValueError("Expected unsigned integer")
        return int(value)
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("Expected finite number")
    return number


def load_snapshot(path, manifest=None):
    raw = _read(path)
    suffix = Path(path).suffix.lower()
    if suffix == ".json" and manifest is None:
        document = json.loads(raw.decode("utf-8-sig"))
        if not isinstance(document, dict) or set(document) != METADATA | {"records"}:
            raise ValueError("Expected a JSON snapshot metadata object with records")
        records = document.pop("records")
        metadata = document
    elif suffix == ".csv" and manifest:
        metadata = json.loads(_read(manifest).decode("utf-8-sig"))
        reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
        try:
            headers = reader.fieldnames or []
            if len(set(headers)) != len(headers):
                raise ValueError("Duplicate CSV header")
            records = list(reader)
        except csv.Error as exc:
            raise ValueError(f"Invalid CSV at line {reader.line_num}: {exc}") from exc
    else:
        raise ValueError("Use JSON or CSV with a JSON manifest")
    if not isinstance(metadata, dict) or set(metadata) != METADATA:
        raise ValueError("Invalid snapshot metadata fields")
    if type(metadata["schema_version"]) is not int or metadata["schema_version"] != 1:
        raise ValueError("Unsupported snapshot schema_version")
    meta = {k: _text(v) for k, v in metadata.items() if k != "schema_version"}
    if meta["kind"] not in SCHEMAS:
        raise ValueError(f"Unknown kind: {meta['kind']}")
    observed = _timestamp(meta["observed_utc"])
    if observed > datetime.now(timezone.utc):
        raise ValueError("observation is in the future")
    meta["observed_utc"] = observed.isoformat(timespec="microseconds")
    keys, values = SCHEMAS[meta["kind"]]
    if not isinstance(records, list) or not records:
        raise ValueError("records must be a non-empty list")
    unique = {}
    for index, row in enumerate(records, 1):
        try:
            if not isinstance(row, dict) or set(row) != set(keys) | set(values):
                raise ValueError("Unexpected record fields")
            key = canonical_json([_text(row[k]) for k in keys])
            payload = {k: _text(row[k]) for k in keys}
            for field, kind in values.items():
                value = _text(row[field]) if kind == "text" else _number(row[field], kind, suffix == ".csv")
                if field in {"price", "weight"} and value < 0:
                    raise ValueError("Expected non-negative value")
                payload[field] = value
            existing = unique.setdefault(key, payload)
            if existing != payload:
                raise ValueError("Conflicting records under the same key")
        except (ValueError, TypeError, OverflowError) as exc:
            raise ValueError(f"Record {index}: {exc}") from exc
    return meta | {"schema_version": 1}, unique, hashlib.sha256(raw).hexdigest()


class SnapshotStore:
    def __init__(self, db):
        self.conn = db.conn

    def import_file(self, path, manifest=None):
        metadata, rows, raw_sha = load_snapshot(path, manifest)
        identity = compute_data_hash({"metadata": metadata, "records": rows})
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            prev = self.conn.execute("""
                SELECT id,rolled_back_utc FROM external_snapshots
                WHERE kind=? AND source=? AND version=? AND game_version=?
            """, tuple(metadata[k] for k in ("kind", "source", "version", "game_version"))).fetchone()
            if prev:
                if prev["id"] != identity:
                    raise ValueError("Snapshot version already exists with different content")
                result = "rolled_back" if prev["rolled_back_utc"] else "unchanged"
            else:
                self.conn.execute("""
                    INSERT INTO external_snapshots
                    (id,kind,source,version,game_version,observed_utc,license,raw_sha256,imported_utc)
                    VALUES (?,?,?,?,?,?,?,?,?)
                """, (identity, *(metadata[k] for k in ("kind", "source", "version", "game_version",
                        "observed_utc", "license")), raw_sha, utc_now_iso()))
                self.conn.executemany("INSERT INTO external_records VALUES (?,?,?)",
                                      ((identity, key, canonical_json(row)) for key, row in rows.items()))
                result = "imported"
            self.conn.execute("COMMIT")
        except Exception:
            self.conn.execute("ROLLBACK")
            raise
        return {"id": identity, "records": len(rows), "status": result}

    def rollback(self, identity):
        changed = self.conn.execute("""
            UPDATE external_snapshots SET rolled_back_utc=? WHERE id=? AND rolled_back_utc IS NULL
        """, (utc_now_iso(), identity)).rowcount
        if not changed and not self.conn.execute("SELECT 1 FROM external_snapshots WHERE id=?", (identity,)).fetchone():
            raise ValueError("Unknown snapshot")
        return {"id": identity, "status": "rolled_back", "changed": bool(changed)}

    def list(self):
        rows = self.conn.execute("""
            SELECT s.*,(SELECT count(*) FROM external_records r WHERE r.snapshot_id=s.id) AS records
            FROM external_snapshots s ORDER BY imported_utc DESC,id
        """)
        return [dict(row) | {"freshness": self.freshness(row)} for row in rows]

    @staticmethod
    def freshness(row):
        if row["rolled_back_utc"]:
            return "withdrawn"
        days = {"prices": 2, "affix_weights": 90, "boss_profiles": 90}.get(row["kind"], 180)
        return "stale" if datetime.now(timezone.utc) - _timestamp(row["observed_utc"]) > timedelta(days=days) else "fresh"

    def values(self, kind, game_version, key=None, *, limit=100):
        if kind not in SCHEMAS or not 1 <= limit <= 500:
            raise ValueError("Unknown snapshot kind or limit outside 1..500")
        if key is not None and (not isinstance(key, list) or len(key) != len(SCHEMAS[kind][0])):
            raise ValueError("Invalid record key")
        rows = self.conn.execute("""
            WITH candidates AS (
              SELECT s.*,r.record_key,r.payload,
                dense_rank() OVER (PARTITION BY s.source,r.record_key ORDER BY s.observed_utc DESC) AS rank
              FROM external_snapshots s JOIN external_records r ON s.id=r.snapshot_id
              WHERE s.kind=? AND s.game_version=? AND s.rolled_back_utc IS NULL
              AND (? IS NULL OR r.record_key=?)
            ), keys AS (
              SELECT DISTINCT record_key FROM candidates ORDER BY record_key LIMIT ?
            )
            SELECT c.* FROM candidates c JOIN keys k USING(record_key) WHERE rank=1
            ORDER BY record_key,source,id
        """, (kind, game_version, canonical_json(key) if key is not None else None,
              canonical_json(key) if key is not None else None, limit + 1))
        grouped = {}
        for row in rows:
            group = grouped.setdefault(row["record_key"], [])
            group.append({"record": json.loads(row["payload"]), "snapshot_id": row["id"],
                          "source": row["source"], "version": row["version"],
                          "observed_utc": row["observed_utc"], "license": row["license"],
                          "freshness": self.freshness(row), "status": "external_claim"})
        return {"results": [
            {"key": json.loads(k), "claims": claims,
             "conflict": len({canonical_json(c["record"]) for c in claims}) > 1}
            for k, claims in list(grouped.items())[:limit]
        ], "truncated": len(grouped) > limit, "status": "external_claim" if grouped else "unknown"}
