"""SQLite WAL persistence, FTS5 search, versioning, diffing, and graph queries for local/knowledge.sqlite3."""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from exilemind.knowledge.schema import CATEGORY_BY_SLUG, CATEGORY_SPECS, EXTERNAL_MIGRATION, FTS5_MIGRATION, MIGRATIONS
from exilemind.paths import KNOWLEDGE_DB_PATH


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def compute_data_hash(payload: Any) -> str:
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


@dataclass
class EntityRecord:
    entity_id: str
    category: str
    name: str
    source_key: str
    source_id: str
    normalized: dict[str, Any]
    raw: Any
    sub_category: str | None = None
    summary: str = ""
    search_tags: list[str] = field(default_factory=list)
    body_text: str = ""
    completeness_status: str = "complete"
    attributes: list[tuple[str, float | None, str | None, str | None]] = field(default_factory=list)


@dataclass
class RelationRecord:
    source_entity_id: str
    relation_type: str
    target_ref: str
    origin_kind: str  # "direct" | "inferred"
    evidence_source: str
    target_entity_id: str | None = None
    confidence: float = 1.0
    details: dict[str, Any] = field(default_factory=dict)


def _compute_field_diff(old_norm: dict[str, Any], new_norm: dict[str, Any]) -> dict[str, Any]:
    changed: dict[str, dict[str, Any]] = {}
    all_keys = sorted(set(old_norm.keys()) | set(new_norm.keys()))
    for k in all_keys:
        ov = old_norm.get(k)
        nv = new_norm.get(k)
        if ov != nv:
            changed[k] = {"before": ov, "after": nv}
    return changed


def _build_fts_match_query(raw_query: str) -> str:
    tokens = re.findall(r"[A-Za-z0-9_+%'-]+", raw_query)
    clean_tokens = [re.sub(r"[^A-Za-z0-9_]", "", t) for t in tokens]
    clean_tokens = [t for t in clean_tokens if t]
    if not clean_tokens:
        return ""
    if len(clean_tokens) == 1:
        tok = clean_tokens[0]
        return f'"{tok}" OR {tok}*'
    phrase = " ".join(clean_tokens)
    and_part = " AND ".join(f"{t}*" for t in clean_tokens)
    return f'"{phrase}" OR ({and_part})'


class KnowledgeDatabase:
    """Explicit-transaction SQLite WAL store for PoE2 / PoB2 structural knowledge."""

    def __init__(self, db_path: Path = KNOWLEDGE_DB_PATH, readonly: bool = False) -> None:
        self.db_path = Path(db_path).resolve()
        self.readonly = readonly
        self.fts5_enabled = False
        if readonly:
            if not self.db_path.is_file():
                raise FileNotFoundError(f"Knowledge database does not exist: {self.db_path}")
            uri = self.db_path.as_uri() + "?mode=ro"
            self.conn = sqlite3.connect(uri, uri=True, timeout=10.0, isolation_level=None)
            self.conn.row_factory = sqlite3.Row
            self.fts5_enabled = self._table_exists("entities_fts")
        else:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            self.conn = sqlite3.connect(str(self.db_path), timeout=15.0, isolation_level=None)
            self.conn.row_factory = sqlite3.Row
            self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.execute("PRAGMA synchronous=NORMAL")
            self.conn.execute("PRAGMA foreign_keys=ON")
            self.conn.execute("PRAGMA busy_timeout=15000")
            self.apply_migrations()

    def close(self) -> None:
        if self.conn is not None:
            self.conn.close()

    def __enter__(self) -> "KnowledgeDatabase":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    def _begin_immediate(self) -> None:
        self.conn.execute("BEGIN IMMEDIATE")

    def _table_exists(self, table_name: str) -> bool:
        row = self.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type IN ('table', 'view') AND name = ?",
            (table_name,),
        ).fetchone()
        return row is not None

    def _detect_fts5_support(self) -> bool:
        try:
            opts = {r[0] for r in self.conn.execute("PRAGMA compile_options").fetchall()}
            if "ENABLE_FTS5" in opts:
                return True
            self.conn.execute("CREATE VIRTUAL TABLE temp._fts5_probe USING fts5(x)")
            self.conn.execute("DROP TABLE temp._fts5_probe")
            return True
        except sqlite3.OperationalError:
            return False

    def apply_migrations(self) -> list[int]:
        """Apply pending schema migrations atomically and verify applied checksums."""
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                checksum TEXT NOT NULL,
                applied_utc TEXT NOT NULL
            )
            """
        )
        applied_rows = self.conn.execute(
            "SELECT version, name, checksum FROM schema_migrations ORDER BY version ASC"
        ).fetchall()
        applied = {int(r["version"]): (str(r["name"]), str(r["checksum"])) for r in applied_rows}

        all_migrations = list(MIGRATIONS)
        fts5_supported = self._detect_fts5_support()
        if fts5_supported:
            all_migrations.append(FTS5_MIGRATION)

        all_migrations.append(EXTERNAL_MIGRATION)
        newly_applied: list[int] = []
        for mig in all_migrations:
            if mig.version in applied:
                prev_name, prev_sum = applied[mig.version]
                if prev_sum != mig.checksum:
                    raise RuntimeError(
                        f"Schema migration v{mig.version} ({prev_name}) checksum mismatch: "
                        f"expected {mig.checksum}, found {prev_sum}"
                    )
                continue
            self._begin_immediate()
            try:
                # Another writer may have applied the migration while we waited.
                current = self.conn.execute(
                    "SELECT checksum FROM schema_migrations WHERE version=?", (mig.version,)
                ).fetchone()
                if current is not None:
                    if current["checksum"] != mig.checksum:
                        raise RuntimeError(f"Schema migration v{mig.version} checksum mismatch")
                    self.conn.execute("COMMIT")
                    continue
                for stmt in [s.strip() for s in mig.sql.split(";") if s.strip()]:
                    self.conn.execute(stmt)
                self.conn.execute(
                    "INSERT INTO schema_migrations(version, name, checksum, applied_utc) VALUES (?, ?, ?, ?)",
                    (mig.version, mig.name, mig.checksum, utc_now_iso()),
                )
                self.conn.execute("COMMIT")
                newly_applied.append(mig.version)
            except Exception:
                self.conn.execute("ROLLBACK")
                raise

        self.fts5_enabled = fts5_supported and self._table_exists("entities_fts")
        return newly_applied

    def get_applied_migrations(self) -> list[dict[str, Any]]:
        if not self._table_exists("schema_migrations"):
            return []
        rows = self.conn.execute("SELECT * FROM schema_migrations ORDER BY version ASC").fetchall()
        return [dict(r) for r in rows]

    def create_or_resume_snapshot(
        self,
        snapshot_id: str,
        pob_version: str,
        pob_commit: str,
        tree_version: str,
        game_version: str,
        game_version_confirmed: bool,
        importer_version: str,
        source_manifest_hash: str,
        planned_stages: list[str],
    ) -> dict[str, Any]:
        existing = self.conn.execute(
            "SELECT * FROM knowledge_snapshots WHERE snapshot_id = ?",
            (snapshot_id,),
        ).fetchone()
        now = utc_now_iso()
        if existing:
            self._begin_immediate()
            try:
                self.conn.execute(
                    "UPDATE knowledge_snapshots SET status = 'running' WHERE snapshot_id = ?",
                    (snapshot_id,),
                )
                self.conn.execute("COMMIT")
            except Exception:
                self.conn.execute("ROLLBACK")
                raise
            return dict(
                self.conn.execute(
                    "SELECT * FROM knowledge_snapshots WHERE snapshot_id = ?",
                    (snapshot_id,),
                ).fetchone()
            )

        self._begin_immediate()
        try:
            self.conn.execute(
                """
                INSERT INTO knowledge_snapshots(
                    snapshot_id, status, pob_version, pob_commit, tree_version,
                    game_version, game_version_confirmed, importer_version,
                    source_manifest_hash, categories_planned_json, categories_completed_json,
                    summary_json, error_count, started_utc, finished_utc, duration_ms
                ) VALUES (?, 'running', ?, ?, ?, ?, ?, ?, ?, ?, '[]', '{}', 0, ?, NULL, NULL)
                """,
                (
                    snapshot_id,
                    pob_version,
                    pob_commit,
                    tree_version,
                    game_version,
                    1 if game_version_confirmed else 0,
                    importer_version,
                    source_manifest_hash,
                    canonical_json(planned_stages),
                    now,
                ),
            )
            self.conn.execute("COMMIT")
        except Exception:
            self.conn.execute("ROLLBACK")
            raise
        return dict(
            self.conn.execute(
                "SELECT * FROM knowledge_snapshots WHERE snapshot_id = ?",
                (snapshot_id,),
            ).fetchone()
        )

    def upsert_sources(
        self,
        sources: list[dict[str, Any]],
        pob_version: str,
        pob_commit: str,
        game_version: str,
    ) -> int:
        now = utc_now_iso()
        self._begin_immediate()
        try:
            for src in sources:
                self.conn.execute(
                    """
                    INSERT INTO knowledge_sources(
                        source_id, source_kind, relative_path, sha256, byte_size,
                        pob_version, pob_commit, game_version, completeness_status, notes, imported_utc
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(source_id) DO UPDATE SET
                        source_kind = excluded.source_kind,
                        relative_path = excluded.relative_path,
                        sha256 = excluded.sha256,
                        byte_size = excluded.byte_size,
                        pob_version = excluded.pob_version,
                        pob_commit = excluded.pob_commit,
                        game_version = excluded.game_version,
                        completeness_status = excluded.completeness_status,
                        notes = excluded.notes,
                        imported_utc = excluded.imported_utc
                    """,
                    (
                        src["source_id"],
                        src["source_kind"],
                        src["relative_path"],
                        src["sha256"],
                        int(src["byte_size"]),
                        pob_version,
                        pob_commit,
                        game_version,
                        src["completeness_status"],
                        src.get("notes"),
                        now,
                    ),
                )
            self.conn.execute("COMMIT")
            return len(sources)
        except Exception:
            self.conn.execute("ROLLBACK")
            raise

    def get_completed_stages(self, snapshot_id: str) -> set[str]:
        rows = self.conn.execute(
            "SELECT stage_name FROM import_stage_runs WHERE snapshot_id = ? AND status = 'done'",
            (snapshot_id,),
        ).fetchall()
        return {str(r["stage_name"]) for r in rows}

    def record_import_error(
        self,
        snapshot_id: str,
        stage_name: str,
        error_message: str,
        severity: str = "error",
        source_id: str | None = None,
        entity_key: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        now = utc_now_iso()
        self._begin_immediate()
        try:
            self.conn.execute(
                """
                INSERT INTO import_errors(
                    snapshot_id, stage_name, source_id, entity_key, severity,
                    error_message, details_json, created_utc
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    snapshot_id,
                    stage_name,
                    source_id,
                    entity_key,
                    severity,
                    error_message,
                    canonical_json(details or {}),
                    now,
                ),
            )
            self.conn.execute(
                "UPDATE knowledge_snapshots SET error_count = error_count + 1 WHERE snapshot_id = ?",
                (snapshot_id,),
            )
            self.conn.execute("COMMIT")
        except Exception:
            self.conn.execute("ROLLBACK")
            raise

    def persist_stage_batch(
        self,
        snapshot_id: str,
        stage_name: str,
        source_hash: str,
        entities: list[EntityRecord],
        relations: list[RelationRecord],
        owned_categories: list[str],
        pob_version: str,
        pob_commit: str,
        game_version: str,
        stage_errors: list[dict[str, Any]],
        duration_ms: float,
        detect_removals: bool = True,
    ) -> dict[str, int]:
        """Atomically persist one modular stage's entities, attributes, relations, FTS5 rows, and diffs."""
        now = utc_now_iso()
        added = 0
        modified = 0
        unchanged = 0
        removed = 0
        seen_ids: set[str] = set()

        existing_rows = {}
        if owned_categories:
            placeholders = ",".join("?" for _ in owned_categories)
            for row in self.conn.execute(
                f"SELECT rowid AS _rowid, entity_id, category, data_hash, version_num, is_active, normalized_json "
                f"FROM entities WHERE category IN ({placeholders})",
                owned_categories,
            ).fetchall():
                existing_rows[str(row["entity_id"])] = row
        for ent in entities:
            if ent.entity_id not in existing_rows:
                row = self.conn.execute(
                    "SELECT rowid AS _rowid, entity_id, category, data_hash, version_num, is_active, normalized_json "
                    "FROM entities WHERE entity_id = ?",
                    (ent.entity_id,),
                ).fetchone()
                if row is not None:
                    existing_rows[ent.entity_id] = row

        known_source_ids = {
            str(r[0]) for r in self.conn.execute("SELECT source_id FROM knowledge_sources").fetchall()
        }

        self._begin_immediate()
        try:
            fts_to_delete_rowids: list[tuple[int]] = []
            fts_to_insert_rows: list[tuple[int, str, str, str, str, str]] = []

            for ent in entities:
                if ent.entity_id in seen_ids:
                    continue
                seen_ids.add(ent.entity_id)

                if ent.source_id not in known_source_ids:
                    self.conn.execute(
                        """
                        INSERT OR IGNORE INTO knowledge_sources(
                            source_id, source_kind, relative_path, sha256, byte_size,
                            pob_version, pob_commit, game_version, completeness_status, notes, imported_utc
                        ) VALUES (?, 'pob2_lua', ?, 'dynamic', 0, ?, ?, ?, 'populated', 'Auto-registered source', ?)
                        """,
                        (
                            ent.source_id,
                            ent.source_id.replace("pob2:", ""),
                            pob_version,
                            pob_commit,
                            game_version,
                            now,
                        ),
                    )
                    known_source_ids.add(ent.source_id)

                norm_str = canonical_json(ent.normalized)
                raw_str = canonical_json(ent.raw)
                tags_str = " ".join(sorted({t.strip() for t in ent.search_tags if t and t.strip()}))
                d_hash = compute_data_hash(
                    {
                        "category": ent.category,
                        "sub_category": ent.sub_category,
                        "name": ent.name,
                        "summary": ent.summary,
                        "completeness_status": ent.completeness_status,
                        "normalized": ent.normalized,
                    }
                )

                prev = existing_rows.get(ent.entity_id)
                ent_rowid: int | None = None
                needs_fts_insert = False

                if prev is None:
                    added += 1
                    needs_fts_insert = True
                    cur = self.conn.execute(
                        """
                        INSERT INTO entities(
                            entity_id, category, sub_category, name, source_key, source_id,
                            summary, search_tags, normalized_json, raw_json, data_hash,
                            completeness_status, pob_version, pob_commit, game_version,
                            version_num, first_snapshot_id, last_snapshot_id,
                            first_imported_utc, updated_utc, is_active
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, 1)
                        """,
                        (
                            ent.entity_id,
                            ent.category,
                            ent.sub_category,
                            ent.name,
                            ent.source_key,
                            ent.source_id,
                            ent.summary,
                            tags_str,
                            norm_str,
                            raw_str,
                            d_hash,
                            ent.completeness_status,
                            pob_version,
                            pob_commit,
                            game_version,
                            snapshot_id,
                            snapshot_id,
                            now,
                            now,
                        ),
                    )
                    ent_rowid = int(cur.lastrowid)
                    self.conn.execute(
                        """
                        INSERT INTO entity_history(
                            snapshot_id, entity_id, category, change_type,
                            prev_hash, new_hash, prev_version_num, new_version_num,
                            diff_json, recorded_utc
                        ) VALUES (?, ?, ?, 'added', NULL, ?, NULL, 1, ?, ?)
                        """,
                        (
                            snapshot_id,
                            ent.entity_id,
                            ent.category,
                            d_hash,
                            canonical_json({"name": ent.name, "source_id": ent.source_id}),
                            now,
                        ),
                    )
                elif str(prev["data_hash"]) != d_hash or int(prev["is_active"]) == 0:
                    modified += 1
                    ent_rowid = int(prev["_rowid"])
                    fts_to_delete_rowids.append((ent_rowid,))
                    needs_fts_insert = True
                    old_ver = int(prev["version_num"])
                    new_ver = old_ver + 1
                    old_norm = json.loads(str(prev["normalized_json"]))
                    diff_obj = _compute_field_diff(old_norm, ent.normalized)
                    if int(prev["is_active"]) == 0:
                        diff_obj["_reactivated"] = {"before": False, "after": True}
                    self.conn.execute(
                        """
                        UPDATE entities
                        SET category = ?, sub_category = ?, name = ?, source_key = ?, source_id = ?,
                            summary = ?, search_tags = ?, normalized_json = ?, raw_json = ?,
                            data_hash = ?, completeness_status = ?, pob_version = ?, pob_commit = ?,
                            game_version = ?, version_num = ?, last_snapshot_id = ?, updated_utc = ?,
                            is_active = 1
                        WHERE entity_id = ?
                        """,
                        (
                            ent.category,
                            ent.sub_category,
                            ent.name,
                            ent.source_key,
                            ent.source_id,
                            ent.summary,
                            tags_str,
                            norm_str,
                            raw_str,
                            d_hash,
                            ent.completeness_status,
                            pob_version,
                            pob_commit,
                            game_version,
                            new_ver,
                            snapshot_id,
                            now,
                            ent.entity_id,
                        ),
                    )
                    self.conn.execute(
                        """
                        INSERT INTO entity_history(
                            snapshot_id, entity_id, category, change_type,
                            prev_hash, new_hash, prev_version_num, new_version_num,
                            diff_json, recorded_utc
                        ) VALUES (?, ?, ?, 'modified', ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            snapshot_id,
                            ent.entity_id,
                            ent.category,
                            str(prev["data_hash"]),
                            d_hash,
                            old_ver,
                            new_ver,
                            canonical_json(diff_obj),
                            now,
                        ),
                    )
                else:
                    unchanged += 1
                    self.conn.execute(
                        "UPDATE entities SET last_snapshot_id = ? WHERE entity_id = ?",
                        (snapshot_id, ent.entity_id),
                    )

                if prev is None or str(prev["data_hash"]) != d_hash or int(prev["is_active"]) == 0:
                    self.conn.execute("DELETE FROM entity_attributes WHERE entity_id = ?", (ent.entity_id,))
                    if ent.attributes:
                        dedup_attrs: dict[str, tuple[str, str, float | None, str | None, str | None]] = {}
                        for k, nv, tv, unit in ent.attributes:
                            dedup_attrs[k] = (ent.entity_id, k, nv, tv, unit)
                        self.conn.executemany(
                            "INSERT INTO entity_attributes(entity_id, attr_key, num_value, text_value, unit) "
                            "VALUES (?, ?, ?, ?, ?)",
                            list(dedup_attrs.values()),
                        )

                if self.fts5_enabled and needs_fts_insert and ent_rowid is not None:
                    body = ent.body_text or ent.summary or ent.name
                    fts_to_insert_rows.append(
                        (ent_rowid, ent.entity_id, ent.category, ent.name, tags_str, ent.summary or "", body)
                    )

            if detect_removals and owned_categories:
                for eid, row in existing_rows.items():
                    if str(row["category"]) in owned_categories and int(row["is_active"]) == 1 and eid not in seen_ids:
                        removed += 1
                        old_ver = int(row["version_num"])
                        self.conn.execute(
                            "UPDATE entities SET is_active = 0, version_num = ?, last_snapshot_id = ?, updated_utc = ? "
                            "WHERE entity_id = ?",
                            (old_ver + 1, snapshot_id, now, eid),
                        )
                        if self.fts5_enabled:
                            fts_to_delete_rowids.append((int(row["_rowid"]),))
                        self.conn.execute("DELETE FROM entity_relations WHERE source_entity_id = ?", (eid,))
                        self.conn.execute(
                            """
                            INSERT INTO entity_history(
                                snapshot_id, entity_id, category, change_type,
                                prev_hash, new_hash, prev_version_num, new_version_num,
                                diff_json, recorded_utc
                            ) VALUES (?, ?, ?, 'removed', ?, NULL, ?, ?, ?, ?)
                            """,
                            (
                                snapshot_id,
                                eid,
                                str(row["category"]),
                                str(row["data_hash"]),
                                old_ver,
                                old_ver + 1,
                                canonical_json({"reason": "absent_from_latest_source_import"}),
                                now,
                            ),
                        )

            if self.fts5_enabled:
                if fts_to_delete_rowids:
                    self.conn.executemany("DELETE FROM entities_fts WHERE rowid = ?", fts_to_delete_rowids)
                if fts_to_insert_rows:
                    self.conn.executemany(
                        "INSERT INTO entities_fts(rowid, entity_id, category, name, search_tags, summary, body_text) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?)",
                        fts_to_insert_rows,
                    )

            # Sync relations emitted by entities in this stage efficiently
            if seen_ids:
                rels_by_source: dict[str, dict[tuple[str, str, str, str], tuple[Any, ...]]] = {}
                for r in relations:
                    if r.source_entity_id not in seen_ids:
                        continue
                    key = (r.source_entity_id, r.relation_type, r.target_ref, r.origin_kind)
                    group = rels_by_source.setdefault(r.source_entity_id, {})
                    previous = group.get(key)
                    details = r.details
                    if previous is not None and (json.loads(previous[7]) != r.details or previous[6] != r.evidence_source):
                        previous_details = json.loads(previous[7])
                        variants = previous_details.get("alternatives") or [
                            {"details": previous_details, "source": previous[6]}
                        ]
                        candidate = {"details": r.details, "source": r.evidence_source}
                        if candidate not in variants:
                            variants.append(candidate)
                        details = {"alternatives": sorted(variants, key=canonical_json)}
                    det_json = canonical_json(details)
                    r_hash = compute_data_hash(
                        {
                            "s": r.source_entity_id,
                            "t": r.relation_type,
                            "r": r.target_ref,
                            "o": r.origin_kind,
                            "c": round(float(r.confidence), 4),
                            "d": details,
                            "evidence": r.evidence_source,
                        }
                    )
                    safe_target_eid = r.target_entity_id if (r.target_entity_id and r.target_entity_id in seen_ids) else None
                    group[key] = (
                        r.source_entity_id,
                        r.relation_type,
                        r.target_ref,
                        safe_target_eid,
                        r.origin_kind,
                        float(r.confidence),
                        r.evidence_source,
                        det_json,
                        r_hash,
                        snapshot_id,
                    )

                existing_rel_hashes: dict[str, set[str]] = {}
                seen_list = sorted(seen_ids)
                for offset in range(0, len(seen_list), 500):
                    chunk = seen_list[offset : offset + 500]
                    ph = ",".join("?" for _ in chunk)
                    for rr in self.conn.execute(
                        f"SELECT source_entity_id, data_hash FROM entity_relations "
                        f"WHERE source_entity_id IN ({ph})",
                        chunk,
                    ).fetchall():
                        existing_rel_hashes.setdefault(rr["source_entity_id"], set()).add(rr["data_hash"])

                # Determine which entities actually need relation rewrite
                changed_entity_ids = {
                    ent.entity_id
                    for ent in entities
                    if (
                        ent.entity_id not in existing_rows
                        or int(existing_rows[ent.entity_id]["is_active"]) == 0
                        or str(existing_rows[ent.entity_id]["data_hash"])
                        != compute_data_hash(
                            {
                                "category": ent.category,
                                "sub_category": ent.sub_category,
                                "name": ent.name,
                                "summary": ent.summary,
                                "completeness_status": ent.completeness_status,
                                "normalized": ent.normalized,
                            }
                        )
                    )
                }
                ids_to_sync_rels = [
                    eid
                    for eid in seen_list
                    if eid in changed_entity_ids
                    or existing_rel_hashes.get(eid, set()) != {row[8] for row in rels_by_source.get(eid, {}).values()}
                ]

                for offset in range(0, len(ids_to_sync_rels), 500):
                    chunk = ids_to_sync_rels[offset : offset + 500]
                    ph = ",".join("?" for _ in chunk)
                    self.conn.execute(f"DELETE FROM entity_relations WHERE source_entity_id IN ({ph})", chunk)

                rows_to_insert: list[tuple[Any, ...]] = []
                for eid in ids_to_sync_rels:
                    src_map = rels_by_source.get(eid)
                    if src_map:
                        rows_to_insert.extend(src_map.values())

                if rows_to_insert:
                    self.conn.executemany(
                        """
                        INSERT INTO entity_relations(
                            source_entity_id, relation_type, target_ref, target_entity_id,
                            origin_kind, confidence, evidence_source, details_json, data_hash, snapshot_id
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        rows_to_insert,
                    )

            for err in stage_errors:
                self.conn.execute(
                    """
                    INSERT INTO import_errors(
                        snapshot_id, stage_name, source_id, entity_key, severity,
                        error_message, details_json, created_utc
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        snapshot_id,
                        stage_name,
                        err.get("source_id"),
                        err.get("entity_key"),
                        err.get("severity", "warning"),
                        err["error_message"],
                        canonical_json(err.get("details") or {}),
                        now,
                    ),
                )
            if stage_errors:
                self.conn.execute(
                    "UPDATE knowledge_snapshots SET error_count = error_count + ? WHERE snapshot_id = ?",
                    (len(stage_errors), snapshot_id),
                )

            self.conn.execute(
                """
                INSERT INTO import_stage_runs(
                    snapshot_id, stage_name, source_hash, status,
                    entities_processed, relations_processed, errors_json, duration_ms, updated_utc
                ) VALUES (?, ?, ?, 'done', ?, ?, ?, ?, ?)
                ON CONFLICT(snapshot_id, stage_name) DO UPDATE SET
                    source_hash = excluded.source_hash,
                    status = 'done',
                    entities_processed = excluded.entities_processed,
                    relations_processed = excluded.relations_processed,
                    errors_json = excluded.errors_json,
                    duration_ms = excluded.duration_ms,
                    updated_utc = excluded.updated_utc
                """,
                (
                    snapshot_id,
                    stage_name,
                    source_hash,
                    len(seen_ids),
                    len(relations),
                    canonical_json(stage_errors),
                    round(float(duration_ms), 3),
                    now,
                ),
            )

            done_stages = sorted(
                str(r["stage_name"])
                for r in self.conn.execute(
                    "SELECT stage_name FROM import_stage_runs WHERE snapshot_id = ? AND status = 'done'",
                    (snapshot_id,),
                ).fetchall()
            )
            self.conn.execute(
                "UPDATE knowledge_snapshots SET categories_completed_json = ? WHERE snapshot_id = ?",
                (canonical_json(done_stages), snapshot_id),
            )
            self.conn.execute("COMMIT")
            return {
                "processed": len(seen_ids),
                "added": added,
                "modified": modified,
                "unchanged": unchanged,
                "removed": removed,
                "relations": len(relations),
                "errors": len(stage_errors),
            }
        except Exception:
            self.conn.execute("ROLLBACK")
            raise

    def resolve_cross_stage_relation_targets(self) -> int:
        """Link target_entity_id on entity_relations where target_ref matches an active entity_id."""
        self._begin_immediate()
        try:
            cur = self.conn.execute(
                """
                UPDATE entity_relations
                SET target_entity_id = target_ref
                WHERE target_entity_id IS NULL
                  AND EXISTS (
                      SELECT 1 FROM entities e
                      WHERE e.entity_id = entity_relations.target_ref AND e.is_active = 1
                  )
                """
            )
            updated = int(cur.rowcount or 0)
            self.conn.execute("COMMIT")
            return updated
        except Exception:
            self.conn.execute("ROLLBACK")
            raise

    def rebuild_fts_if_needed(self) -> int:
        """Ensure entities_fts matches active entities 1:1."""
        if not self.fts5_enabled:
            return 0
        active_cnt = int(
            self.conn.execute("SELECT COUNT(*) FROM entities WHERE is_active = 1").fetchone()[0]
        )
        fts_cnt = int(self.conn.execute("SELECT COUNT(*) FROM entities_fts").fetchone()[0])
        if active_cnt == fts_cnt:
            return fts_cnt
        self._begin_immediate()
        try:
            self.conn.execute("DELETE FROM entities_fts")
            self.conn.execute(
                """
                INSERT INTO entities_fts(rowid, entity_id, category, name, search_tags, summary, body_text)
                SELECT rowid, entity_id, category, name, search_tags, COALESCE(summary, ''), COALESCE(summary, name)
                FROM entities
                WHERE is_active = 1
                """
            )
            self.conn.execute("COMMIT")
            return active_cnt
        except Exception:
            self.conn.execute("ROLLBACK")
            raise

    def finalize_snapshot(
        self,
        snapshot_id: str,
        status: str,
        summary: dict[str, Any],
        duration_ms: float,
    ) -> None:
        now = utc_now_iso()
        self._begin_immediate()
        try:
            self.conn.execute(
                """
                UPDATE knowledge_snapshots
                SET status = ?, summary_json = ?, finished_utc = ?, duration_ms = ?
                WHERE snapshot_id = ?
                """,
                (status, canonical_json(summary), now, round(float(duration_ms), 3), snapshot_id),
            )
            self.conn.execute("COMMIT")
        except Exception:
            self.conn.execute("ROLLBACK")
            raise

    # ------------------------------------------------------------------
    # Read / Query / Search / Inspect / Relations / Diff APIs
    # ------------------------------------------------------------------

    def get_status_summary(self) -> dict[str, Any]:
        latest_snap = self.conn.execute(
            "SELECT * FROM knowledge_snapshots ORDER BY started_utc DESC, rowid DESC LIMIT 1"
        ).fetchone()
        snap_count = int(self.conn.execute("SELECT COUNT(*) FROM knowledge_snapshots").fetchone()[0])

        cat_rows = self.conn.execute(
            """
            SELECT category,
                   COUNT(*) AS count,
                   SUM(CASE WHEN completeness_status = 'complete' THEN 1 ELSE 0 END) AS complete_count,
                   SUM(CASE WHEN completeness_status != 'complete' THEN 1 ELSE 0 END) AS partial_count
            FROM entities
            WHERE is_active = 1
            GROUP BY category
            ORDER BY category ASC
            """
        ).fetchall()
        by_cat = {str(r["category"]): dict(r) for r in cat_rows}

        categories_list = []
        total_entities = 0
        total_complete = 0
        for spec in CATEGORY_SPECS:
            row = by_cat.get(spec.slug)
            cnt = int(row["count"]) if row else 0
            comp = int(row["complete_count"] or 0) if row else 0
            part = int(row["partial_count"] or 0) if row else 0
            total_entities += cnt
            total_complete += comp
            categories_list.append(
                {
                    "category": spec.slug,
                    "label_en": spec.label_en,
                    "label_pl": spec.label_pl,
                    "group": spec.group_name,
                    "pob2_availability": spec.pob2_availability,
                    "count": cnt,
                    "complete_count": comp,
                    "partial_count": part,
                }
            )
        # Include any dynamic extra categories not in CATEGORY_SPECS
        for slug, row in by_cat.items():
            if slug not in CATEGORY_BY_SLUG:
                cnt = int(row["count"])
                comp = int(row["complete_count"] or 0)
                total_entities += cnt
                total_complete += comp
                categories_list.append(
                    {
                        "category": slug,
                        "label_en": slug,
                        "label_pl": slug,
                        "group": "other",
                        "pob2_availability": "available",
                        "count": cnt,
                        "complete_count": comp,
                        "partial_count": int(row["partial_count"] or 0),
                    }
                )

        rel_rows = self.conn.execute(
            """
            SELECT relation_type, origin_kind, COUNT(*) AS cnt
            FROM entity_relations
            GROUP BY relation_type, origin_kind
            ORDER BY relation_type ASC, origin_kind ASC
            """
        ).fetchall()
        relations_by_type: dict[str, dict[str, int]] = {}
        total_relations = 0
        direct_relations = 0
        inferred_relations = 0
        for rr in rel_rows:
            rt = str(rr["relation_type"])
            ok = str(rr["origin_kind"])
            c = int(rr["cnt"])
            total_relations += c
            if ok == "direct":
                direct_relations += c
            else:
                inferred_relations += c
            entry = relations_by_type.setdefault(rt, {"direct": 0, "inferred": 0, "total": 0})
            entry[ok] = c
            entry["total"] += c

        src_count = int(self.conn.execute("SELECT COUNT(*) FROM knowledge_sources").fetchone()[0])
        err_rows = []
        if latest_snap:
            err_rows = [
                dict(r)
                for r in self.conn.execute(
                    "SELECT error_id, stage_name, source_id, entity_key, severity, error_message, created_utc "
                    "FROM import_errors WHERE snapshot_id = ? ORDER BY error_id DESC LIMIT 25",
                    (latest_snap["snapshot_id"],),
                ).fetchall()
            ]

        hist_counts = {"added": 0, "modified": 0, "removed": 0}
        if latest_snap:
            for hr in self.conn.execute(
                "SELECT change_type, COUNT(*) AS cnt FROM entity_history WHERE snapshot_id = ? GROUP BY change_type",
                (latest_snap["snapshot_id"],),
            ).fetchall():
                hist_counts[str(hr["change_type"])] = int(hr["cnt"])

        db_bytes = self.db_path.stat().st_size if self.db_path.is_file() else 0
        populated_categories = sum(1 for c in categories_list if c["count"] > 0)

        snap_dict = None
        if latest_snap:
            snap_dict = dict(latest_snap)
            snap_dict["categories_planned"] = json.loads(snap_dict.pop("categories_planned_json"))
            snap_dict["categories_completed"] = json.loads(snap_dict.pop("categories_completed_json"))
            snap_dict["summary"] = json.loads(snap_dict.pop("summary_json"))

        return {
            "db_path": str(self.db_path),
            "db_size_bytes": db_bytes,
            "fts5_enabled": self.fts5_enabled,
            "migrations_applied": len(self.get_applied_migrations()),
            "snapshots_count": snap_count,
            "latest_snapshot": snap_dict,
            "sources_count": src_count,
            "totals": {
                "active_entities": total_entities,
                "complete_entities": total_complete,
                "partial_or_legacy_entities": total_entities - total_complete,
                "entity_completeness_ratio": round(total_complete / total_entities, 4) if total_entities else 0.0,
                "categories_defined": len(categories_list),
                "categories_populated": populated_categories,
                "total_relations": total_relations,
                "direct_relations": direct_relations,
                "inferred_relations": inferred_relations,
            },
            "categories": categories_list,
            "relations_by_type": relations_by_type,
            "latest_history_counts": hist_counts,
            "recent_errors": err_rows,
            "coverage_disclaimer": (
                "Pokrycie odzwierciedla wyłącznie lokalne dane przypiętego PathOfBuilding-PoE2 "
                f"({snap_dict['pob_version'] if snap_dict else 'unknown'}), a nie pełny stan serwera gry Path of Exile 2."
            ),
        }

    def search(
        self,
        query: str,
        category: str | None = None,
        limit: int = 25,
    ) -> dict[str, Any]:
        t0 = time.perf_counter()
        q_clean = (query or "").strip()
        limit = max(1, min(int(limit), 200))

        if not q_clean:
            sql = (
                "SELECT entity_id, category, sub_category, name, source_key, source_id, "
                "summary, search_tags, completeness_status, version_num, updated_utc "
                "FROM entities WHERE is_active = 1"
            )
            params: list[Any] = []
            if category:
                sql += " AND category = ?"
                params.append(category)
            sql += " ORDER BY category ASC, name ASC LIMIT ?"
            params.append(limit)
            rows = [dict(r) for r in self.conn.execute(sql, params).fetchall()]
            return {
                "query": q_clean,
                "category_filter": category,
                "engine": "scan",
                "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 3),
                "count": len(rows),
                "results": rows,
            }

        fts_expr = _build_fts_match_query(q_clean)
        rows: list[dict[str, Any]] = []
        engine_used = "like_fallback"

        if self.fts5_enabled and fts_expr:
            try:
                sql = """
                SELECT e.entity_id, e.category, e.sub_category, e.name, e.source_key, e.source_id,
                       e.summary, e.search_tags, e.completeness_status, e.version_num, e.updated_utc,
                       bm25(entities_fts, 0.0, 1.5, 12.0, 5.0, 3.0, 1.0) AS fts_score
                FROM entities_fts
                JOIN entities e ON e.entity_id = entities_fts.entity_id
                WHERE entities_fts MATCH ?
                  AND e.is_active = 1
                """
                params = [fts_expr]
                if category:
                    sql += " AND e.category = ?"
                    params.append(category)
                sql += """
                ORDER BY
                    CASE
                        WHEN LOWER(e.name) = LOWER(?) THEN 0
                        WHEN LOWER(e.entity_id) = LOWER(?) THEN 1
                        WHEN LOWER(e.name) LIKE LOWER(?) THEN 2
                        ELSE 3
                    END ASC,
                    CASE e.category
                        WHEN 'active_skill_gem' THEN 0
                        WHEN 'spirit_gem' THEN 1
                        WHEN 'support_gem' THEN 2
                        WHEN 'unique_item' THEN 3
                        WHEN 'keystone' THEN 4
                        WHEN 'notable' THEN 5
                        WHEN 'ascendancy' THEN 6
                        WHEN 'character_class' THEN 7
                        WHEN 'base_item' THEN 8
                        WHEN 'rune' THEN 9
                        WHEN 'charm' THEN 10
                        WHEN 'flask' THEN 11
                        WHEN 'jewel' THEN 12
                        WHEN 'anointment' THEN 13
                        WHEN 'granted_skill' THEN 20
                        WHEN 'minion' THEN 21
                        WHEN 'item_modifier' THEN 22
                        ELSE 15
                    END ASC,
                    fts_score ASC,
                    LENGTH(e.name) ASC
                LIMIT ?
                """
                params.extend([q_clean, q_clean, f"{q_clean}%", limit])
                rows = [dict(r) for r in self.conn.execute(sql, params).fetchall()]
                engine_used = "fts5"
            except sqlite3.OperationalError:
                rows = []

        if not rows:
            like_pat = f"%{q_clean.lower()}%"
            sql = """
            SELECT entity_id, category, sub_category, name, source_key, source_id,
                   summary, search_tags, completeness_status, version_num, updated_utc
            FROM entities
            WHERE is_active = 1
              AND (
                  LOWER(name) LIKE ?
                  OR LOWER(entity_id) LIKE ?
                  OR LOWER(source_key) LIKE ?
                  OR LOWER(search_tags) LIKE ?
                  OR LOWER(COALESCE(summary, '')) LIKE ?
              )
            """
            params = [like_pat, like_pat, like_pat, like_pat, like_pat]
            if category:
                sql += " AND category = ?"
                params.append(category)
            sql += """
            ORDER BY
                CASE
                    WHEN LOWER(name) = LOWER(?) THEN 0
                    WHEN LOWER(name) LIKE LOWER(?) THEN 1
                    ELSE 2
                END ASC,
                LENGTH(name) ASC
            LIMIT ?
            """
            params.extend([q_clean, f"{q_clean}%", limit])
            rows = [dict(r) for r in self.conn.execute(sql, params).fetchall()]

        return {
            "query": q_clean,
            "category_filter": category,
            "engine": engine_used,
            "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 3),
            "count": len(rows),
            "results": rows,
        }

    def resolve_entity_id(self, identifier: str) -> str | None:
        ident = (identifier or "").strip()
        if not ident:
            return None
        exact = self.conn.execute(
            "SELECT entity_id FROM entities WHERE entity_id = ?",
            (ident,),
        ).fetchone()
        if exact:
            return str(exact["entity_id"])
        ci_id = self.conn.execute(
            "SELECT entity_id FROM entities WHERE LOWER(entity_id) = LOWER(?) LIMIT 1",
            (ident,),
        ).fetchone()
        if ci_id:
            return str(ci_id["entity_id"])
        by_src = self.conn.execute(
            "SELECT entity_id FROM entities WHERE source_key = ? AND is_active = 1 ORDER BY entity_id ASC LIMIT 1",
            (ident,),
        ).fetchone()
        if by_src:
            return str(by_src["entity_id"])
        by_name = self.conn.execute(
            """
            SELECT entity_id FROM entities
            WHERE LOWER(name) = LOWER(?) AND is_active = 1
            ORDER BY
                CASE category
                    WHEN 'active_skill_gem' THEN 0
                    WHEN 'spirit_gem' THEN 1
                    WHEN 'support_gem' THEN 2
                    WHEN 'unique_item' THEN 3
                    WHEN 'keystone' THEN 4
                    WHEN 'notable' THEN 5
                    ELSE 6
                END ASC,
                entity_id ASC
            LIMIT 1
            """,
            (ident,),
        ).fetchone()
        return str(by_name["entity_id"]) if by_name else None

    def inspect_entity(self, identifier: str, include_raw: bool = True) -> dict[str, Any] | None:
        eid = self.resolve_entity_id(identifier)
        if not eid:
            return None
        row = self.conn.execute("SELECT * FROM entities WHERE entity_id = ?", (eid,)).fetchone()
        if not row:
            return None
        src_row = self.conn.execute(
            "SELECT * FROM knowledge_sources WHERE source_id = ?",
            (row["source_id"],),
        ).fetchone()
        attrs = [
            dict(a)
            for a in self.conn.execute(
                "SELECT attr_key, num_value, text_value, unit FROM entity_attributes "
                "WHERE entity_id = ? ORDER BY attr_key ASC",
                (eid,),
            ).fetchall()
        ]
        history = [
            {
                "history_id": int(h["history_id"]),
                "snapshot_id": str(h["snapshot_id"]),
                "change_type": str(h["change_type"]),
                "prev_version_num": h["prev_version_num"],
                "new_version_num": h["new_version_num"],
                "prev_hash": h["prev_hash"],
                "new_hash": h["new_hash"],
                "diff": json.loads(str(h["diff_json"])),
                "recorded_utc": str(h["recorded_utc"]),
            }
            for h in self.conn.execute(
                "SELECT * FROM entity_history WHERE entity_id = ? ORDER BY history_id DESC LIMIT 20",
                (eid,),
            ).fetchall()
        ]
        out_cnt = int(
            self.conn.execute(
                "SELECT COUNT(*) FROM entity_relations WHERE source_entity_id = ?",
                (eid,),
            ).fetchone()[0]
        )
        in_cnt = int(
            self.conn.execute(
                "SELECT COUNT(*) FROM entity_relations WHERE target_entity_id = ? OR target_ref = ?",
                (eid, eid),
            ).fetchone()[0]
        )

        payload: dict[str, Any] = {
            "entity_id": str(row["entity_id"]),
            "category": str(row["category"]),
            "category_label_pl": CATEGORY_BY_SLUG[row["category"]].label_pl
            if row["category"] in CATEGORY_BY_SLUG
            else str(row["category"]),
            "sub_category": row["sub_category"],
            "name": str(row["name"]),
            "source_key": str(row["source_key"]),
            "source_id": str(row["source_id"]),
            "source": dict(src_row) if src_row else None,
            "summary": row["summary"],
            "search_tags": str(row["search_tags"]).split() if row["search_tags"] else [],
            "completeness_status": str(row["completeness_status"]),
            "data_hash": str(row["data_hash"]),
            "pob_version": str(row["pob_version"]),
            "pob_commit": str(row["pob_commit"]),
            "game_version": str(row["game_version"]),
            "version_num": int(row["version_num"]),
            "is_active": bool(row["is_active"]),
            "first_snapshot_id": str(row["first_snapshot_id"]),
            "last_snapshot_id": str(row["last_snapshot_id"]),
            "first_imported_utc": str(row["first_imported_utc"]),
            "updated_utc": str(row["updated_utc"]),
            "relation_counts": {"outgoing": out_cnt, "incoming": in_cnt},
            "attributes": attrs,
            "normalized": json.loads(str(row["normalized_json"])),
            "history": history,
        }
        if include_raw:
            payload["raw"] = json.loads(str(row["raw_json"]))
        return payload

    def get_relations(
        self,
        identifier: str,
        relation_type: str | None = None,
        origin_kind: str | None = None,
        limit: int = 200,
    ) -> dict[str, Any] | None:
        eid = self.resolve_entity_id(identifier)
        if not eid:
            return None
        ent = self.conn.execute(
            "SELECT entity_id, category, name, completeness_status FROM entities WHERE entity_id = ?",
            (eid,),
        ).fetchone()
        if not ent:
            return None

        out_sql = """
        SELECT r.relation_id, r.relation_type, r.target_ref, r.target_entity_id,
               r.origin_kind, r.confidence, r.evidence_source, r.details_json,
               te.name AS target_name, te.category AS target_category
        FROM entity_relations r
        LEFT JOIN entities te ON te.entity_id = r.target_entity_id
        WHERE r.source_entity_id = ?
        """
        out_params: list[Any] = [eid]
        if relation_type:
            out_sql += " AND r.relation_type = ?"
            out_params.append(relation_type)
        if origin_kind:
            out_sql += " AND r.origin_kind = ?"
            out_params.append(origin_kind)
        out_sql += " ORDER BY r.origin_kind ASC, r.relation_type ASC, r.target_ref ASC LIMIT ?"
        out_params.append(limit)

        outgoing = []
        for r in self.conn.execute(out_sql, out_params).fetchall():
            outgoing.append(
                {
                    "relation_id": int(r["relation_id"]),
                    "relation_type": str(r["relation_type"]),
                    "target_ref": str(r["target_ref"]),
                    "target_entity_id": r["target_entity_id"],
                    "target_name": r["target_name"],
                    "target_category": r["target_category"],
                    "origin_kind": str(r["origin_kind"]),
                    "confidence": float(r["confidence"]),
                    "evidence_source": str(r["evidence_source"]),
                    "details": json.loads(str(r["details_json"])),
                }
            )

        in_sql = """
        SELECT r.relation_id, r.source_entity_id, r.relation_type, r.target_ref,
               r.origin_kind, r.confidence, r.evidence_source, r.details_json,
               se.name AS source_name, se.category AS source_category
        FROM entity_relations r
        JOIN entities se ON se.entity_id = r.source_entity_id
        WHERE (r.target_entity_id = ? OR r.target_ref = ?)
        """
        in_params: list[Any] = [eid, eid]
        if relation_type:
            in_sql += " AND r.relation_type = ?"
            in_params.append(relation_type)
        if origin_kind:
            in_sql += " AND r.origin_kind = ?"
            in_params.append(origin_kind)
        in_sql += " ORDER BY r.origin_kind ASC, r.relation_type ASC, se.name ASC LIMIT ?"
        in_params.append(limit)

        incoming = []
        for r in self.conn.execute(in_sql, in_params).fetchall():
            incoming.append(
                {
                    "relation_id": int(r["relation_id"]),
                    "source_entity_id": str(r["source_entity_id"]),
                    "source_name": str(r["source_name"]),
                    "source_category": str(r["source_category"]),
                    "relation_type": str(r["relation_type"]),
                    "origin_kind": str(r["origin_kind"]),
                    "confidence": float(r["confidence"]),
                    "evidence_source": str(r["evidence_source"]),
                    "details": json.loads(str(r["details_json"])),
                }
            )

        return {
            "entity_id": str(ent["entity_id"]),
            "name": str(ent["name"]),
            "category": str(ent["category"]),
            "completeness_status": str(ent["completeness_status"]),
            "counts": {
                "outgoing_returned": len(outgoing),
                "outgoing_direct": sum(1 for x in outgoing if x["origin_kind"] == "direct"),
                "outgoing_inferred": sum(1 for x in outgoing if x["origin_kind"] == "inferred"),
                "incoming_returned": len(incoming),
            },
            "outgoing": outgoing,
            "incoming": incoming,
        }

    def get_diff_report(
        self,
        snapshot_id: str | None = None,
        category: str | None = None,
        limit: int = 100,
    ) -> dict[str, Any]:
        snaps = [
            dict(r)
            for r in self.conn.execute(
                "SELECT snapshot_id, status, pob_version, pob_commit, game_version, source_manifest_hash, started_utc, finished_utc "
                "FROM knowledge_snapshots ORDER BY started_utc DESC, rowid DESC LIMIT 10"
            ).fetchall()
        ]
        if not snaps:
            return {
                "snapshot_id": None,
                "snapshots": [],
                "counts_by_change_type": {"added": 0, "modified": 0, "removed": 0},
                "counts_by_category": {},
                "entries": [],
            }

        target_snap = snapshot_id or str(snaps[0]["snapshot_id"])
        cnt_rows = self.conn.execute(
            "SELECT change_type, COUNT(*) AS cnt FROM entity_history WHERE snapshot_id = ? GROUP BY change_type",
            (target_snap,),
        ).fetchall()
        by_type = {"added": 0, "modified": 0, "removed": 0}
        for r in cnt_rows:
            by_type[str(r["change_type"])] = int(r["cnt"])

        cat_rows = self.conn.execute(
            "SELECT category, change_type, COUNT(*) AS cnt FROM entity_history "
            "WHERE snapshot_id = ? GROUP BY category, change_type ORDER BY category ASC",
            (target_snap,),
        ).fetchall()
        by_cat: dict[str, dict[str, int]] = {}
        for r in cat_rows:
            c = str(r["category"])
            ct = str(r["change_type"])
            by_cat.setdefault(c, {"added": 0, "modified": 0, "removed": 0})[ct] = int(r["cnt"])

        sql = """
        SELECT h.history_id, h.snapshot_id, h.entity_id, h.category, h.change_type,
               h.prev_hash, h.new_hash, h.prev_version_num, h.new_version_num,
               h.diff_json, h.recorded_utc, e.name
        FROM entity_history h
        LEFT JOIN entities e ON e.entity_id = h.entity_id
        WHERE h.snapshot_id = ?
        """
        params: list[Any] = [target_snap]
        if category:
            sql += " AND h.category = ?"
            params.append(category)
        sql += """
        ORDER BY
            CASE h.change_type WHEN 'modified' THEN 0 WHEN 'removed' THEN 1 ELSE 2 END ASC,
            h.history_id DESC
        LIMIT ?
        """
        params.append(max(1, min(int(limit), 500)))

        entries = [
            {
                "history_id": int(r["history_id"]),
                "entity_id": str(r["entity_id"]),
                "name": r["name"] or str(r["entity_id"]),
                "category": str(r["category"]),
                "change_type": str(r["change_type"]),
                "prev_version_num": r["prev_version_num"],
                "new_version_num": r["new_version_num"],
                "prev_hash": r["prev_hash"],
                "new_hash": r["new_hash"],
                "diff": json.loads(str(r["diff_json"])),
                "recorded_utc": str(r["recorded_utc"]),
            }
            for r in self.conn.execute(sql, params).fetchall()
        ]

        return {
            "snapshot_id": target_snap,
            "snapshots": snaps,
            "counts_by_change_type": by_type,
            "counts_by_category": by_cat,
            "entries_returned": len(entries),
            "entries": entries,
        }
