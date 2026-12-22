"""SQLite WAL storage for My Characters: immutable base exports, versions, measurements, diagnoses, recommendations."""
from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from exilemind.paths import CHARACTERS_DB_PATH, PINNED_POB2_COMMIT, PINNED_POB2_TAG

from .codec import encode_pob2_code, load_import_payload, parse_and_validate_pob2_xml
from .parser import parse_character_xml
from .preferences import DEFAULT_PREFERENCES, normalize_preferences


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


CHARACTERS_SCHEMA_V1 = """
CREATE TABLE IF NOT EXISTS character_schema_migrations (
    version INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    applied_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS characters (
    character_id TEXT PRIMARY KEY,
    display_name TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    class_name TEXT NOT NULL,
    ascendancy_name TEXT NOT NULL,
    character_level INTEGER NOT NULL,
    main_skill_name TEXT,
    archetypes_json TEXT NOT NULL DEFAULT '[]',
    original_xml TEXT NOT NULL,
    original_sha256 TEXT NOT NULL,
    import_kind TEXT NOT NULL,
    current_version_num INTEGER NOT NULL DEFAULT 1,
    preferences_json TEXT NOT NULL,
    pob_version TEXT NOT NULL,
    pob_commit TEXT NOT NULL,
    game_version TEXT,
    game_version_confirmed INTEGER NOT NULL DEFAULT 0,
    created_utc TEXT NOT NULL,
    updated_utc TEXT NOT NULL,
    last_analyzed_utc TEXT
);

CREATE INDEX IF NOT EXISTS idx_characters_status ON characters(status, updated_utc DESC);

CREATE TABLE IF NOT EXISTS character_versions (
    version_id INTEGER PRIMARY KEY AUTOINCREMENT,
    character_id TEXT NOT NULL REFERENCES characters(character_id) ON DELETE CASCADE,
    version_num INTEGER NOT NULL,
    label TEXT NOT NULL,
    parent_version_num INTEGER,
    xml_text TEXT NOT NULL,
    xml_sha256 TEXT NOT NULL,
    class_name TEXT NOT NULL,
    ascendancy_name TEXT NOT NULL,
    character_level INTEGER NOT NULL,
    main_skill_name TEXT,
    parsed_summary_json TEXT NOT NULL,
    source_kind TEXT NOT NULL,
    notes TEXT,
    created_utc TEXT NOT NULL,
    UNIQUE(character_id, version_num)
);

CREATE TABLE IF NOT EXISTS character_measurements (
    measurement_id INTEGER PRIMARY KEY AUTOINCREMENT,
    character_id TEXT NOT NULL REFERENCES characters(character_id) ON DELETE CASCADE,
    version_num INTEGER NOT NULL,
    scenario TEXT NOT NULL,
    pob_version TEXT NOT NULL,
    pob_commit TEXT NOT NULL,
    engine_status TEXT NOT NULL,
    stats_json TEXT NOT NULL,
    intelligence_json TEXT NOT NULL,
    created_utc TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_char_meas_lookup ON character_measurements(character_id, version_num, scenario, created_utc DESC);

CREATE TABLE IF NOT EXISTS character_diagnoses (
    diagnosis_set_id INTEGER PRIMARY KEY AUTOINCREMENT,
    character_id TEXT NOT NULL REFERENCES characters(character_id) ON DELETE CASCADE,
    version_num INTEGER NOT NULL,
    scenario TEXT NOT NULL,
    summary_counts_json TEXT NOT NULL,
    findings_json TEXT NOT NULL,
    created_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS character_recommendations (
    rec_set_id INTEGER PRIMARY KEY AUTOINCREMENT,
    character_id TEXT NOT NULL REFERENCES characters(character_id) ON DELETE CASCADE,
    version_num INTEGER NOT NULL,
    scenario TEXT NOT NULL,
    verified_with_pob2 INTEGER NOT NULL DEFAULT 0,
    winner_xml TEXT,
    winner_sha256 TEXT,
    rankings_json TEXT NOT NULL,
    recommendations_json TEXT NOT NULL,
    created_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS character_experiments (
    experiment_id TEXT PRIMARY KEY,
    character_id TEXT NOT NULL REFERENCES characters(character_id) ON DELETE CASCADE,
    version_num INTEGER NOT NULL,
    kind TEXT NOT NULL,
    scenario TEXT NOT NULL,
    status TEXT NOT NULL,
    summary_json TEXT NOT NULL,
    created_utc TEXT NOT NULL,
    finished_utc TEXT
);

CREATE TABLE IF NOT EXISTS character_app_state (
    state_key TEXT PRIMARY KEY,
    state_value_json TEXT NOT NULL,
    updated_utc TEXT NOT NULL
);
"""


class CharacterStore:
    """Local SQLite store managing multiple characters, immutable base exports, and version history."""

    def __init__(self, db_path: Path = CHARACTERS_DB_PATH) -> None:
        self.db_path = Path(db_path).resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.db_path), timeout=10.0, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.execute("PRAGMA busy_timeout=10000")
        self._apply_migrations()

    def close(self) -> None:
        if self.conn is not None:
            self.conn.close()

    def __enter__(self) -> "CharacterStore":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    def _apply_migrations(self) -> None:
        self.conn.executescript(CHARACTERS_SCHEMA_V1)
        row = self.conn.execute(
            "SELECT version FROM character_schema_migrations WHERE version = 1"
        ).fetchone()
        if row is None:
            self.conn.execute(
                "INSERT INTO character_schema_migrations(version, name, applied_utc) VALUES (1, '001_character_doctor_e05a', ?)",
                (utc_now_iso(),),
            )

    @staticmethod
    def _infer_primary_skill_name(parsed: dict[str, Any]) -> str | None:
        groups = parsed["skills"]["socket_groups"]
        idx = parsed["skills"]["resolved_main_socket_group"]
        if 1 <= idx <= len(groups):
            g = groups[idx - 1]
            for gm in g["gems"]:
                if gm["enabled"] and gm["name_spec"]:
                    return gm["name_spec"]
        return None

    def import_character(
        self,
        source: str | Path,
        display_name: str | None = None,
        preferences: dict[str, Any] | None = None,
        pob_version: str = PINNED_POB2_TAG,
        pob_commit: str = PINNED_POB2_COMMIT,
        set_active: bool = True,
        notes: str | None = None,
    ) -> dict[str, Any]:
        xml_text, input_kind = load_import_payload(source)
        _, _, xml_sha = parse_and_validate_pob2_xml(xml_text)
        norm_prefs = normalize_preferences(preferences, base=self.get_global_preferences())
        parsed = parse_character_xml(
            xml_text,
            main_socket_group_override=norm_prefs.get("main_socket_group_override"),
            main_skill_override=norm_prefs.get("main_skill_override"),
        )
        ident = parsed["identity"]
        main_skill = self._infer_primary_skill_name(parsed)

        if not display_name or not display_name.strip():
            asc_label = ident["ascendancy_name"] if ident["ascendancy_name"] != "None" else ident["class_name"]
            skill_suffix = f" • {main_skill}" if main_skill else ""
            if isinstance(source, Path):
                display_name = f"{source.stem} ({asc_label} {ident['level']}{skill_suffix})"
            else:
                display_name = f"{asc_label} Lvl {ident['level']}{skill_suffix}"
        else:
            display_name = display_name.strip()

        char_id = f"char-{uuid.uuid4().hex[:12]}"
        now = utc_now_iso()
        game_ver = norm_prefs.get("game_version")
        game_ver_confirmed = 1 if game_ver else 0

        self.conn.execute("BEGIN IMMEDIATE")
        try:
            self.conn.execute(
                """
                INSERT INTO characters(
                    character_id, display_name, status, class_name, ascendancy_name, character_level,
                    main_skill_name, archetypes_json, original_xml, original_sha256, import_kind,
                    current_version_num, preferences_json, pob_version, pob_commit,
                    game_version, game_version_confirmed, created_utc, updated_utc, last_analyzed_utc
                ) VALUES (?, ?, 'active', ?, ?, ?, ?, '[]', ?, ?, ?, 1, ?, ?, ?, ?, ?, ?, ?, NULL)
                """,
                (
                    char_id,
                    display_name,
                    ident["class_name"],
                    ident["ascendancy_name"],
                    ident["level"],
                    main_skill,
                    xml_text,
                    xml_sha,
                    input_kind,
                    json.dumps(norm_prefs, sort_keys=True),
                    pob_version,
                    pob_commit,
                    game_ver,
                    game_ver_confirmed,
                    now,
                    now,
                ),
            )
            self.conn.execute(
                """
                INSERT INTO character_versions(
                    character_id, version_num, label, parent_version_num, xml_text, xml_sha256,
                    class_name, ascendancy_name, character_level, main_skill_name,
                    parsed_summary_json, source_kind, notes, created_utc
                ) VALUES (?, 1, 'v1 (Oryginalny import)', NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    char_id,
                    xml_text,
                    xml_sha,
                    ident["class_name"],
                    ident["ascendancy_name"],
                    ident["level"],
                    main_skill,
                    json.dumps(self._compact_parsed_summary(parsed), sort_keys=True),
                    input_kind,
                    notes or "Immutable initial import",
                    now,
                ),
            )
            if set_active:
                self._set_active_in_tx(char_id, now)
            self.conn.execute("COMMIT")
        except Exception:
            self.conn.execute("ROLLBACK")
            raise

        return self.get_character(char_id)

    @staticmethod
    def _compact_parsed_summary(parsed: dict[str, Any]) -> dict[str, Any]:
        return {
            "identity": parsed["identity"],
            "loadouts": parsed["loadouts"],
            "resolved_main_socket_group": parsed["skills"]["resolved_main_socket_group"],
            "main_skill_ambiguity": parsed["skills"]["main_skill_ambiguity"],
            "socket_groups_count": len(parsed["skills"]["socket_groups"]),
            "allocated_nodes_count": parsed["passive_tree"]["allocated_count"],
            "allocated_nodes": parsed["passive_tree"]["allocated_nodes"],
            "equipped_slot_names": sorted(parsed["equipment"]["equipped_slots"].keys()),
            "missing_standard_slots": parsed["equipment"]["missing_standard_slots"],
            "anointments": parsed["equipment"]["anointments"],
        }

    def _set_active_in_tx(self, character_id: str | None, now: str) -> None:
        self.conn.execute(
            """
            INSERT OR REPLACE INTO character_app_state(state_key, state_value_json, updated_utc)
            VALUES ('active_character_id', ?, ?)
            """,
            (json.dumps({"character_id": character_id}), now),
        )

    def set_active_character(self, character_id: str) -> dict[str, Any]:
        char = self.get_character(character_id)
        now = utc_now_iso()
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            self._set_active_in_tx(char["character_id"], now)
            self.conn.execute("COMMIT")
        except Exception:
            self.conn.execute("ROLLBACK")
            raise
        return self.get_character(char["character_id"])

    def get_active_character_id(self) -> str | None:
        row = self.conn.execute(
            "SELECT state_value_json FROM character_app_state WHERE state_key = 'active_character_id'"
        ).fetchone()
        if row:
            cid = json.loads(row["state_value_json"]).get("character_id")
            if cid:
                exists = self.conn.execute(
                    "SELECT character_id FROM characters WHERE character_id = ?", (cid,)
                ).fetchone()
                if exists:
                    return str(exists["character_id"])
        fallback = self.conn.execute(
            "SELECT character_id FROM characters WHERE status = 'active' ORDER BY updated_utc DESC LIMIT 1"
        ).fetchone()
        return str(fallback["character_id"]) if fallback else None

    def get_global_preferences(self) -> dict[str, Any]:
        row = self.conn.execute(
            "SELECT state_value_json FROM character_app_state WHERE state_key = 'global_preferences'"
        ).fetchone()
        if not row:
            return normalize_preferences()
        return normalize_preferences(json.loads(row["state_value_json"]))

    def set_global_preferences(self, updates: dict[str, Any]) -> dict[str, Any]:
        merged = normalize_preferences(updates, base=self.get_global_preferences())
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            self.conn.execute(
                """
                INSERT OR REPLACE INTO character_app_state(state_key, state_value_json, updated_utc)
                VALUES ('global_preferences', ?, ?)
                """,
                (json.dumps(merged, sort_keys=True), utc_now_iso()),
            )
            self.conn.execute("COMMIT")
        except Exception:
            self.conn.execute("ROLLBACK")
            raise
        return merged

    def resolve_character_id(self, identifier: str | None) -> str:
        if not identifier or identifier == "active":
            active = self.get_active_character_id()
            if not active:
                raise ValueError("Brak zaimportowanych postaci. Zaimportuj najpierw eksport PoB2 XML.")
            return active
        exact = self.conn.execute(
            "SELECT character_id FROM characters WHERE character_id = ?", (identifier,)
        ).fetchone()
        if exact:
            return str(exact["character_id"])
        prefix_rows = self.conn.execute(
            "SELECT character_id FROM characters WHERE character_id LIKE ? OR lower(display_name) = lower(?) ORDER BY updated_utc DESC LIMIT 2",
            (f"{identifier}%", identifier),
        ).fetchall()
        if len(prefix_rows) == 1:
            return str(prefix_rows[0]["character_id"])
        if len(prefix_rows) > 1:
            raise ValueError(f"Niejednoznaczny identyfikator postaci '{identifier}' — podaj pełne character_id.")
        raise ValueError(f"Nie znaleziono postaci: '{identifier}'.")

    def list_characters(self, include_archived: bool = False) -> list[dict[str, Any]]:
        active_id = self.get_active_character_id()
        if include_archived:
            rows = self.conn.execute(
                "SELECT * FROM characters ORDER BY (status = 'active') DESC, updated_utc DESC"
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT * FROM characters WHERE status != 'archived' ORDER BY updated_utc DESC"
            ).fetchall()
        return [self._row_to_character_summary(r, active_id) for r in rows]

    def _row_to_character_summary(self, row: sqlite3.Row, active_id: str | None) -> dict[str, Any]:
        cid = str(row["character_id"])
        v_count = self.conn.execute(
            "SELECT COUNT(*) FROM character_versions WHERE character_id = ?", (cid,)
        ).fetchone()[0]
        m_count = self.conn.execute(
            "SELECT COUNT(*) FROM character_measurements WHERE character_id = ?", (cid,)
        ).fetchone()[0]
        r_count = self.conn.execute(
            "SELECT COUNT(*) FROM character_recommendations WHERE character_id = ?", (cid,)
        ).fetchone()[0]
        e_count = self.conn.execute(
            "SELECT COUNT(*) FROM character_experiments WHERE character_id = ?", (cid,)
        ).fetchone()[0]
        return {
            "character_id": cid,
            "is_active": cid == active_id,
            "display_name": row["display_name"],
            "status": row["status"],
            "class_name": row["class_name"],
            "ascendancy_name": row["ascendancy_name"],
            "character_level": int(row["character_level"]),
            "main_skill_name": row["main_skill_name"],
            "archetypes": json.loads(row["archetypes_json"] or "[]"),
            "original_sha256": row["original_sha256"],
            "import_kind": row["import_kind"],
            "current_version_num": int(row["current_version_num"]),
            "versions_count": int(v_count),
            "measurements_count": int(m_count),
            "recommendations_count": int(r_count),
            "experiments_count": int(e_count),
            "preferences": json.loads(row["preferences_json"]),
            "pob_version": row["pob_version"],
            "pob_commit": row["pob_commit"],
            "game_version": row["game_version"],
            "game_version_confirmed": bool(row["game_version_confirmed"]),
            "created_utc": row["created_utc"],
            "updated_utc": row["updated_utc"],
            "last_analyzed_utc": row["last_analyzed_utc"],
        }

    def get_character(self, identifier: str | None = None, include_details: bool = True) -> dict[str, Any]:
        cid = self.resolve_character_id(identifier)
        row = self.conn.execute("SELECT * FROM characters WHERE character_id = ?", (cid,)).fetchone()
        assert row is not None
        summary = self._row_to_character_summary(row, self.get_active_character_id())
        if not include_details:
            return summary

        versions = [
            {
                "version_num": int(v["version_num"]),
                "label": v["label"],
                "parent_version_num": v["parent_version_num"],
                "xml_sha256": v["xml_sha256"],
                "class_name": v["class_name"],
                "ascendancy_name": v["ascendancy_name"],
                "character_level": int(v["character_level"]),
                "main_skill_name": v["main_skill_name"],
                "parsed_summary": json.loads(v["parsed_summary_json"]),
                "source_kind": v["source_kind"],
                "notes": v["notes"],
                "created_utc": v["created_utc"],
            }
            for v in self.conn.execute(
                "SELECT * FROM character_versions WHERE character_id = ? ORDER BY version_num DESC",
                (cid,),
            ).fetchall()
        ]

        cur_ver = summary["current_version_num"]
        latest_meas = self.get_latest_measurement(cid, version_num=cur_ver)
        latest_diag = self.get_latest_diagnosis(cid, version_num=cur_ver)
        latest_recs = self.get_latest_recommendations(cid, version_num=cur_ver)
        experiments = [
            {
                "experiment_id": e["experiment_id"],
                "version_num": int(e["version_num"]),
                "kind": e["kind"],
                "scenario": e["scenario"],
                "status": e["status"],
                "summary": json.loads(e["summary_json"]),
                "created_utc": e["created_utc"],
                "finished_utc": e["finished_utc"],
            }
            for e in self.conn.execute(
                "SELECT * FROM character_experiments WHERE character_id = ? ORDER BY created_utc DESC LIMIT 25",
                (cid,),
            ).fetchall()
        ]

        summary["versions"] = versions
        summary["latest_measurement"] = latest_meas
        summary["latest_diagnosis"] = latest_diag
        summary["latest_recommendations"] = latest_recs
        summary["experiments"] = experiments
        return summary

    def get_version_xml(self, identifier: str | None = None, version_num: int | None = None) -> tuple[str, int, str]:
        """Return (character_id, resolved_version_num, xml_text). v0 or original always returns original_xml."""
        cid = self.resolve_character_id(identifier)
        char_row = self.conn.execute(
            "SELECT current_version_num, original_xml FROM characters WHERE character_id = ?", (cid,)
        ).fetchone()
        assert char_row is not None
        if version_num == 0:
            return cid, 0, str(char_row["original_xml"])
        target_v = int(version_num if version_num is not None else char_row["current_version_num"])
        v_row = self.conn.execute(
            "SELECT xml_text FROM character_versions WHERE character_id = ? AND version_num = ?",
            (cid, target_v),
        ).fetchone()
        if v_row is None:
            raise ValueError(f"Postać {cid} nie posiada wersji v{target_v}.")
        return cid, target_v, str(v_row["xml_text"])

    def add_version(
        self,
        identifier: str,
        source: str | Path,
        label: str | None = None,
        notes: str | None = None,
        parent_version_num: int | None = None,
    ) -> dict[str, Any]:
        """Add a new version to an existing character without ever touching original_xml or v1."""
        cid = self.resolve_character_id(identifier)
        xml_text, input_kind = load_import_payload(source)
        _, _, xml_sha = parse_and_validate_pob2_xml(xml_text)

        char_row = self.conn.execute("SELECT * FROM characters WHERE character_id = ?", (cid,)).fetchone()
        assert char_row is not None
        prefs = json.loads(char_row["preferences_json"])
        parsed = parse_character_xml(
            xml_text,
            main_socket_group_override=prefs.get("main_socket_group_override"),
            main_skill_override=prefs.get("main_skill_override"),
        )
        ident = parsed["identity"]
        main_skill = self._infer_primary_skill_name(parsed)

        max_v = self.conn.execute(
            "SELECT COALESCE(MAX(version_num), 1) FROM character_versions WHERE character_id = ?", (cid,)
        ).fetchone()[0]
        next_v = int(max_v) + 1
        parent_v = int(parent_version_num if parent_version_num is not None else char_row["current_version_num"])
        ver_label = (label or f"v{next_v}").strip()
        now = utc_now_iso()

        self.conn.execute("BEGIN IMMEDIATE")
        try:
            self.conn.execute(
                """
                INSERT INTO character_versions(
                    character_id, version_num, label, parent_version_num, xml_text, xml_sha256,
                    class_name, ascendancy_name, character_level, main_skill_name,
                    parsed_summary_json, source_kind, notes, created_utc
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    cid,
                    next_v,
                    ver_label,
                    parent_v,
                    xml_text,
                    xml_sha,
                    ident["class_name"],
                    ident["ascendancy_name"],
                    ident["level"],
                    main_skill,
                    json.dumps(self._compact_parsed_summary(parsed), sort_keys=True),
                    input_kind,
                    notes,
                    now,
                ),
            )
            self.conn.execute(
                """
                UPDATE characters
                SET current_version_num = ?, class_name = ?, ascendancy_name = ?,
                    character_level = ?, main_skill_name = ?, archetypes_json = '[]', updated_utc = ?
                WHERE character_id = ?
                """,
                (next_v, ident["class_name"], ident["ascendancy_name"], ident["level"], main_skill, now, cid),
            )
            self.conn.execute("COMMIT")
        except Exception:
            self.conn.execute("ROLLBACK")
            raise

        return self.get_character(cid)

    def rename_character(self, identifier: str, new_name: str) -> dict[str, Any]:
        if not new_name or not new_name.strip():
            raise ValueError("Nazwa postaci nie może być pusta.")
        cid = self.resolve_character_id(identifier)
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            self.conn.execute(
                "UPDATE characters SET display_name = ?, updated_utc = ? WHERE character_id = ?",
                (new_name.strip(), utc_now_iso(), cid),
            )
            self.conn.execute("COMMIT")
        except Exception:
            self.conn.execute("ROLLBACK")
            raise
        return self.get_character(cid)

    def update_character_preferences(self, identifier: str, updates: dict[str, Any]) -> dict[str, Any]:
        cid = self.resolve_character_id(identifier)
        row = self.conn.execute(
            "SELECT preferences_json FROM characters WHERE character_id = ?", (cid,)
        ).fetchone()
        assert row is not None
        current = json.loads(row["preferences_json"])
        merged = normalize_preferences(updates, base=current)
        game_ver = merged.get("game_version")
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            self.conn.execute(
                """
                UPDATE characters
                SET preferences_json = ?, game_version = ?, game_version_confirmed = ?, updated_utc = ?
                WHERE character_id = ?
                """,
                (json.dumps(merged, sort_keys=True), game_ver, 1 if game_ver else 0, utc_now_iso(), cid),
            )
            self.conn.execute("COMMIT")
        except Exception:
            self.conn.execute("ROLLBACK")
            raise
        return self.get_character(cid)

    def duplicate_character(self, identifier: str, new_name: str | None = None, version_num: int | None = None) -> dict[str, Any]:
        cid, ver_num, xml_text = self.get_version_xml(identifier, version_num=version_num)
        orig = self.get_character(cid, include_details=False)
        dup_name = (new_name or f"{orig['display_name']} (Kopia v{ver_num})").strip()
        return self.import_character(
            source=xml_text,
            display_name=dup_name,
            preferences=orig["preferences"],
            pob_version=orig["pob_version"],
            pob_commit=orig["pob_commit"],
            set_active=False,
            notes=f"Duplicated from {cid} v{ver_num}",
        )

    def archive_character(self, identifier: str, archived: bool = True) -> dict[str, Any]:
        cid = self.resolve_character_id(identifier)
        new_status = "archived" if archived else "active"
        now = utc_now_iso()
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            self.conn.execute(
                "UPDATE characters SET status = ?, updated_utc = ? WHERE character_id = ?",
                (new_status, now, cid),
            )
            if archived and self.get_active_character_id() == cid:
                nxt = self.conn.execute(
                    "SELECT character_id FROM characters WHERE status = 'active' AND character_id != ? ORDER BY updated_utc DESC LIMIT 1",
                    (cid,),
                ).fetchone()
                self._set_active_in_tx(str(nxt["character_id"]) if nxt else None, now)
            self.conn.execute("COMMIT")
        except Exception:
            self.conn.execute("ROLLBACK")
            raise
        return self.get_character(cid)

    def delete_character(self, identifier: str, confirmed: bool = False) -> dict[str, Any]:
        if not confirmed:
            raise ValueError("Usunięcie postaci wymaga jawnego potwierdzenia użytkownika (confirmed=True).")
        cid = self.resolve_character_id(identifier)
        info = self.get_character(cid, include_details=False)
        now = utc_now_iso()
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            self.conn.execute("DELETE FROM characters WHERE character_id = ?", (cid,))
            if self.get_active_character_id() == cid:
                nxt = self.conn.execute(
                    "SELECT character_id FROM characters WHERE status = 'active' ORDER BY updated_utc DESC LIMIT 1"
                ).fetchone()
                self._set_active_in_tx(str(nxt["character_id"]) if nxt else None, now)
            self.conn.execute("COMMIT")
        except Exception:
            self.conn.execute("ROLLBACK")
            raise
        return {"deleted": True, "character_id": cid, "display_name": info["display_name"]}

    def export_character(
        self,
        identifier: str | None = None,
        version_num: int | None = None,
        as_code: bool = False,
        output_path: Path | None = None,
    ) -> dict[str, Any]:
        cid, ver, xml_text = self.get_version_xml(identifier, version_num=version_num)
        payload = encode_pob2_code(xml_text) if as_code else xml_text
        written_to: str | None = None
        if output_path is not None:
            out = Path(output_path).resolve()
            out.parent.mkdir(parents=True, exist_ok=True)
            with out.open("x", encoding="utf-8", newline="") as stream:
                stream.write(payload)
            written_to = str(out)
        return {
            "character_id": cid,
            "version_num": ver,
            "format": "pob2_code" if as_code else "xml",
            "output_path": written_to,
            "content": payload,
        }

    def history(self, character_id: str, version: int) -> dict:
        measurements = self.conn.execute(
            """SELECT measurement_id, scenario, pob_commit, engine_status, created_utc
               FROM character_measurements WHERE character_id=? AND version_num=?
               ORDER BY measurement_id DESC""", (character_id, version)
        )
        recommendations = self.conn.execute(
            """SELECT rec_set_id, scenario, verified_with_pob2, recommendations_json, created_utc
               FROM character_recommendations WHERE character_id=? AND version_num=?
               ORDER BY rec_set_id DESC""", (character_id, version)
        )
        rows = [dict(row) for row in recommendations]
        for row in rows:
            row["suggestions"] = json.loads(row.pop("recommendations_json"))
        return {"measurements": [dict(row) for row in measurements], "recommendations": rows}

    def save_measurement(
        self,
        character_id: str,
        version_num: int,
        scenario: str,
        pob_version: str,
        pob_commit: str,
        engine_status: str,
        stats: dict[str, Any],
        intelligence: dict[str, Any],
    ) -> int:
        now = utc_now_iso()
        archetype_labels = [a["id"] for a in (intelligence.get("archetypes") or [])]
        main_skill = (intelligence.get("skills") or {}).get("main_skill", {}).get("name")
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            cur = self.conn.execute(
                """
                INSERT INTO character_measurements(
                    character_id, version_num, scenario, pob_version, pob_commit,
                    engine_status, stats_json, intelligence_json, created_utc
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    character_id,
                    version_num,
                    scenario,
                    pob_version,
                    pob_commit,
                    engine_status,
                    json.dumps(stats, sort_keys=True),
                    json.dumps(intelligence, sort_keys=True),
                    now,
                ),
            )
            self.conn.execute(
                """
                UPDATE characters
                SET archetypes_json = ?, main_skill_name = COALESCE(?, main_skill_name),
                    last_analyzed_utc = ?, updated_utc = ?
                WHERE character_id = ? AND current_version_num = ?
                """,
                (json.dumps(archetype_labels), main_skill, now, now, character_id, version_num),
            )
            self.conn.execute("COMMIT")
            return int(cur.lastrowid)
        except Exception:
            self.conn.execute("ROLLBACK")
            raise

    def get_latest_measurement(
        self,
        character_id: str,
        version_num: int | None = None,
        scenario: str | None = None,
    ) -> dict[str, Any] | None:
        clauses = ["character_id = ?"]
        params: list[Any] = [character_id]
        if version_num is not None:
            clauses.append("version_num = ?")
            params.append(version_num)
        if scenario is not None:
            clauses.append("scenario = ?")
            params.append(scenario)
        row = self.conn.execute(
            f"SELECT * FROM character_measurements WHERE {' AND '.join(clauses)} ORDER BY created_utc DESC, measurement_id DESC LIMIT 1",
            params,
        ).fetchone()
        if not row:
            return None
        return {
            "measurement_id": int(row["measurement_id"]),
            "version_num": int(row["version_num"]),
            "scenario": row["scenario"],
            "pob_version": row["pob_version"],
            "pob_commit": row["pob_commit"],
            "engine_status": row["engine_status"],
            "stats": json.loads(row["stats_json"]),
            "intelligence": json.loads(row["intelligence_json"]),
            "created_utc": row["created_utc"],
        }

    def save_diagnosis(
        self,
        character_id: str,
        version_num: int,
        scenario: str,
        summary_counts: dict[str, Any],
        findings: list[dict[str, Any]],
    ) -> int:
        now = utc_now_iso()
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            cur = self.conn.execute(
                """
                INSERT INTO character_diagnoses(
                    character_id, version_num, scenario, summary_counts_json, findings_json, created_utc
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    character_id,
                    version_num,
                    scenario,
                    json.dumps(summary_counts, sort_keys=True),
                    json.dumps(findings, sort_keys=True),
                    now,
                ),
            )
            self.conn.execute(
                "UPDATE characters SET last_analyzed_utc = ?, updated_utc = ? WHERE character_id = ?",
                (now, now, character_id),
            )
            self.conn.execute("COMMIT")
            return int(cur.lastrowid)
        except Exception:
            self.conn.execute("ROLLBACK")
            raise

    def get_latest_diagnosis(
        self,
        character_id: str,
        version_num: int | None = None,
        scenario: str | None = None,
    ) -> dict[str, Any] | None:
        clauses = ["character_id = ?"]
        params: list[Any] = [character_id]
        if version_num is not None:
            clauses.append("version_num = ?")
            params.append(version_num)
        if scenario is not None:
            clauses.append("scenario = ?")
            params.append(scenario)
        row = self.conn.execute(
            f"SELECT * FROM character_diagnoses WHERE {' AND '.join(clauses)} ORDER BY created_utc DESC, diagnosis_set_id DESC LIMIT 1",
            params,
        ).fetchone()
        if not row:
            return None
        return {
            "diagnosis_set_id": int(row["diagnosis_set_id"]),
            "version_num": int(row["version_num"]),
            "scenario": row["scenario"],
            "summary_counts": json.loads(row["summary_counts_json"]),
            "findings": json.loads(row["findings_json"]),
            "created_utc": row["created_utc"],
        }

    def save_recommendations(
        self,
        character_id: str,
        version_num: int,
        scenario: str,
        verified_with_pob2: bool,
        rankings: dict[str, Any],
        recommendations: list[dict[str, Any]],
        winner_xml: str | None = None,
        winner_sha256: str | None = None,
    ) -> int:
        now = utc_now_iso()
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            cur = self.conn.execute(
                """
                INSERT INTO character_recommendations(
                    character_id, version_num, scenario, verified_with_pob2,
                    winner_xml, winner_sha256, rankings_json, recommendations_json, created_utc
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    character_id,
                    version_num,
                    scenario,
                    1 if verified_with_pob2 else 0,
                    winner_xml,
                    winner_sha256,
                    json.dumps(rankings, sort_keys=True),
                    json.dumps(recommendations, sort_keys=True),
                    now,
                ),
            )
            self.conn.execute(
                "UPDATE characters SET updated_utc = ? WHERE character_id = ?",
                (now, character_id),
            )
            self.conn.execute("COMMIT")
            return int(cur.lastrowid)
        except Exception:
            self.conn.execute("ROLLBACK")
            raise

    def get_latest_recommendations(
        self,
        character_id: str,
        version_num: int | None = None,
        scenario: str | None = None,
        include_winner_xml: bool = False,
    ) -> dict[str, Any] | None:
        clauses = ["character_id = ?"]
        params: list[Any] = [character_id]
        if version_num is not None:
            clauses.append("version_num = ?")
            params.append(version_num)
        if scenario is not None:
            clauses.append("scenario = ?")
            params.append(scenario)
        row = self.conn.execute(
            f"SELECT * FROM character_recommendations WHERE {' AND '.join(clauses)} ORDER BY created_utc DESC, rec_set_id DESC LIMIT 1",
            params,
        ).fetchone()
        if not row:
            return None
        out: dict[str, Any] = {
            "rec_set_id": int(row["rec_set_id"]),
            "version_num": int(row["version_num"]),
            "scenario": row["scenario"],
            "verified_with_pob2": bool(row["verified_with_pob2"]),
            "has_winner_xml": bool(row["winner_xml"]),
            "winner_sha256": row["winner_sha256"],
            "rankings": json.loads(row["rankings_json"]),
            "recommendations": json.loads(row["recommendations_json"]),
            "created_utc": row["created_utc"],
        }
        if include_winner_xml:
            out["winner_xml"] = row["winner_xml"]
        return out

    def record_experiment(
        self,
        character_id: str,
        version_num: int,
        kind: str,
        scenario: str,
        status: str,
        summary: dict[str, Any],
        experiment_id: str | None = None,
    ) -> str:
        eid = experiment_id or f"exp-{uuid.uuid4().hex[:10]}"
        now = utc_now_iso()
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            self.conn.execute(
                """
                INSERT OR REPLACE INTO character_experiments(
                    experiment_id, character_id, version_num, kind, scenario,
                    status, summary_json, created_utc, finished_utc
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    eid,
                    character_id,
                    version_num,
                    kind,
                    scenario,
                    status,
                    json.dumps(summary, sort_keys=True),
                    now,
                    now if status in {"completed", "failed"} else None,
                ),
            )
            self.conn.execute("COMMIT")
            return eid
        except Exception:
            self.conn.execute("ROLLBACK")
            raise

    def compare_characters_or_versions(
        self,
        ref_a: str,
        ref_b: str,
        version_a: int | None = None,
        version_b: int | None = None,
        scenario: str | None = None,
    ) -> dict[str, Any]:
        """Compare structural changes and verified PoB2 metrics between two characters or two versions."""
        cid_a, ver_a, xml_a = self.get_version_xml(ref_a, version_num=version_a)
        cid_b, ver_b, xml_b = self.get_version_xml(ref_b, version_num=version_b)
        char_a = self.get_character(cid_a, include_details=False)
        char_b = self.get_character(cid_b, include_details=False)

        parsed_a = parse_character_xml(xml_a)
        parsed_b = parse_character_xml(xml_b)

        nodes_a = set(parsed_a["passive_tree"]["allocated_nodes"])
        nodes_b = set(parsed_b["passive_tree"]["allocated_nodes"])

        slots_a = {
            k: (v["item"]["name"], v["item"]["base_type"])
            for k, v in parsed_a["equipment"]["equipped_slots"].items()
            if v.get("item")
        }
        slots_b = {
            k: (v["item"]["name"], v["item"]["base_type"])
            for k, v in parsed_b["equipment"]["equipped_slots"].items()
            if v.get("item")
        }
        changed_slots = []
        for s in sorted(set(slots_a) | set(slots_b)):
            if slots_a.get(s) != slots_b.get(s):
                changed_slots.append(
                    {
                        "slot": s,
                        "before": " / ".join(filter(None, slots_a[s])) if s in slots_a else None,
                        "after": " / ".join(filter(None, slots_b[s])) if s in slots_b else None,
                    }
                )

        gems_a = [
            f"G{g['group_index']}:{gm['name_spec']}({gm['level']}/{gm['quality']})"
            for g in parsed_a["skills"]["socket_groups"]
            if g["enabled"]
            for gm in g["gems"]
            if gm["enabled"]
        ]
        gems_b = [
            f"G{g['group_index']}:{gm['name_spec']}({gm['level']}/{gm['quality']})"
            for g in parsed_b["skills"]["socket_groups"]
            if g["enabled"]
            for gm in g["gems"]
            if gm["enabled"]
        ]

        meas_a = self.get_latest_measurement(cid_a, version_num=ver_a, scenario=scenario)
        meas_b = self.get_latest_measurement(cid_b, version_num=ver_b, scenario=scenario)

        metric_diffs: list[dict[str, Any]] = []
        scenario_mismatch = False
        if meas_a and meas_b:
            if (meas_a["scenario"] != meas_b["scenario"]
                    or meas_a["pob_commit"] != meas_b["pob_commit"]
                    or meas_a["intelligence"].get("selected_group") != meas_b["intelligence"].get("selected_group")):
                scenario_mismatch = True
            else:
                flat_a = (meas_a["stats"] or {}).get("flat") or {}
                flat_b = (meas_b["stats"] or {}).get("flat") or {}
                key_compare = (
                    "CombinedDPS",
                    "TotalDPS",
                    "AverageHit",
                    "Speed",
                    "CritChance",
                    "HitChance",
                    "IgniteDPS",
                    "PoisonDPS",
                    "BleedDPS",
                    "Life",
                    "EnergyShield",
                    "Armour",
                    "Evasion",
                    "EffectiveBlockChance",
                    "TotalEHP",
                    "PhysicalMaximumHitTaken",
                    "FireMaximumHitTaken",
                    "ColdMaximumHitTaken",
                    "LightningMaximumHitTaken",
                    "ChaosMaximumHitTaken",
                    "FireResist",
                    "ColdResist",
                    "LightningResist",
                    "ChaosResist",
                    "Mana",
                    "ManaUnreserved",
                    "ManaCost",
                    "ManaPerSecondCost",
                    "ManaRegenRecovery",
                    "NetManaRegen",
                    "Spirit",
                    "SpiritUnreserved",
                    "EffectiveMovementSpeedMod",
                    "Str",
                    "Dex",
                    "Int",
                )
                for k in key_compare:
                    ma = flat_a.get(k) or {}
                    mb = flat_b.get(k) or {}
                    va = ma.get("value")
                    vb = mb.get("value")
                    if va is None and vb is None:
                        continue
                    abs_d = (vb - va) if (isinstance(va, (int, float)) and isinstance(vb, (int, float))) else None
                    pct_d = (
                        round(100.0 * (vb - va) / va, 2)
                        if (abs_d is not None and abs(va) > 1e-12)
                        else None
                    )
                    metric_diffs.append(
                        {
                            "pob_field": k,
                            "label": mb.get("label") or ma.get("label") or k,
                            "unit": mb.get("unit") or ma.get("unit") or "",
                            "before": va,
                            "after": vb,
                            "abs_diff": round(abs_d, 4) if abs_d is not None else None,
                            "pct_diff": pct_d,
                        }
                    )

        return {
            "left": {
                "character_id": cid_a,
                "display_name": char_a["display_name"],
                "version_num": ver_a,
                "identity": parsed_a["identity"],
                "measurement_scenario": meas_a["scenario"] if meas_a else None,
            },
            "right": {
                "character_id": cid_b,
                "display_name": char_b["display_name"],
                "version_num": ver_b,
                "identity": parsed_b["identity"],
                "measurement_scenario": meas_b["scenario"] if meas_b else None,
            },
            "same_character": cid_a == cid_b,
            "scenario_mismatch": scenario_mismatch,
            "passive_diff": {
                "added_nodes": sorted(nodes_b - nodes_a),
                "removed_nodes": sorted(nodes_a - nodes_b),
                "count_before": len(nodes_a),
                "count_after": len(nodes_b),
            },
            "equipment_diff": changed_slots,
            "gems_diff": {
                "added": sorted(set(gems_b) - set(gems_a)),
                "removed": sorted(set(gems_a) - set(gems_b)),
            },
            "metric_diffs": metric_diffs,
        }
