"""Integrity, source-parity, FTS5 performance, and migration validator for local/knowledge.sqlite3."""
from __future__ import annotations

import json
import statistics
import time
from pathlib import Path
from typing import Any

from exilemind.gems import GemCatalog
from exilemind.knowledge.db import KnowledgeDatabase
from exilemind.knowledge.inventory import detect_pob2_versions, scan_knowledge_source_files
from exilemind.knowledge.schema import CATEGORY_SPECS, EXTERNAL_MIGRATION, FTS5_MIGRATION, MIGRATIONS
from exilemind.paths import KNOWLEDGE_DB_PATH, POB2_ROOT

BENCHMARK_QUERIES: tuple[str, ...] = (
    "Fireball",
    "Controlled Destruction",
    "Mind Over Matter",
    "Astramentis",
    "Stormweaver",
    "Soul Core",
)


def validate_knowledge_db(
    db_path: Path = KNOWLEDGE_DB_PATH,
    pob_root: Path = POB2_ROOT,
    max_search_p95_ms: float = 100.0,
) -> dict[str, Any]:
    """Run comprehensive verification checks against local/knowledge.sqlite3 and pinned vendor/pob2."""
    db_path = Path(db_path).resolve()
    pob_root = Path(pob_root).resolve()

    if not db_path.is_file():
        return {
            "overall_status": "error",
            "db_path": str(db_path),
            "error": "Knowledge database file does not exist. Run 'python -m exilemind knowledge import' first.",
            "checks": [],
        }

    checks: list[dict[str, Any]] = []

    def _add_check(name: str, passed: bool, details: dict[str, Any]) -> None:
        checks.append({"name": name, "status": "ok" if passed else "failed", "details": details})

    with KnowledgeDatabase(db_path=db_path, readonly=True) as db:
        # 1. Migrations & checksum verification
        applied = db.get_applied_migrations()
        expected_migs = [*MIGRATIONS, EXTERNAL_MIGRATION] + ([FTS5_MIGRATION] if db.fts5_enabled else [])
        mig_map = {int(m["version"]): str(m["checksum"]) for m in applied}
        mig_ok = len(applied) == len(expected_migs) and all(
            mig_map.get(em.version) == em.checksum for em in expected_migs
        )
        _add_check(
            "schema_migrations",
            mig_ok,
            {
                "applied_count": len(applied),
                "expected_count": len(expected_migs),
                "fts5_enabled": db.fts5_enabled,
                "versions": [m["version"] for m in applied],
            },
        )

        # 2. SQLite foreign_key_check & quick_check
        fk_violations = db.conn.execute("PRAGMA foreign_key_check").fetchall()
        integrity_row = db.conn.execute("PRAGMA quick_check").fetchone()
        sqlite_ok = len(fk_violations) == 0 and (integrity_row is not None and str(integrity_row[0]) == "ok")
        _add_check(
            "sqlite_integrity_and_foreign_keys",
            sqlite_ok,
            {
                "quick_check": str(integrity_row[0]) if integrity_row else "unknown",
                "foreign_key_violations": len(fk_violations),
            },
        )

        # 3. Duplicate prevention & FTS5 parity
        total_rows = int(db.conn.execute("SELECT COUNT(*) FROM entities").fetchone()[0])
        distinct_ids = int(db.conn.execute("SELECT COUNT(DISTINCT entity_id) FROM entities").fetchone()[0])
        active_rows = int(db.conn.execute("SELECT COUNT(*) FROM entities WHERE is_active = 1").fetchone()[0])
        dup_source_keys = int(
            db.conn.execute(
                """
                SELECT COUNT(*) FROM (
                    SELECT category, source_key, COUNT(*) AS c
                    FROM entities WHERE is_active = 1
                    GROUP BY category, source_key HAVING c > 1
                )
                """
            ).fetchone()[0]
        )
        fts_rows = (
            int(db.conn.execute("SELECT COUNT(*) FROM entities_fts").fetchone()[0])
            if db.fts5_enabled
            else active_rows
        )
        no_dups_ok = (
            total_rows > 0
            and total_rows == distinct_ids
            and dup_source_keys == 0
            and fts_rows == active_rows
        )
        _add_check(
            "no_duplicates_and_fts_parity",
            no_dups_ok,
            {
                "total_entity_rows": total_rows,
                "distinct_entity_ids": distinct_ids,
                "active_entities": active_rows,
                "duplicate_category_source_keys": dup_source_keys,
                "fts5_indexed_rows": fts_rows,
            },
        )

        # 4. Category coverage check
        status_summary = db.get_status_summary()
        cat_counts = {c["category"]: int(c["count"]) for c in status_summary["categories"]}
        empty_cats = [spec.slug for spec in CATEGORY_SPECS if cat_counts.get(spec.slug, 0) == 0]
        _add_check(
            "all_categories_populated",
            len(empty_cats) == 0,
            {
                "defined_categories": len(CATEGORY_SPECS),
                "populated_categories": len(CATEGORY_SPECS) - len(empty_cats),
                "empty_categories": empty_cats,
            },
        )

        # 5. Direct source parity against vendor/pob2 files
        pob_src = pob_root / "src"
        source_parity_ok = True
        parity_details: dict[str, Any] = {}
        if (pob_src / "Data" / "Gems.lua").is_file():
            gem_cat = GemCatalog.load_from_pob_src(pob_src)
            expected_gems_total = len(gem_cat.by_pob_id)
            imported_gems_total = (
                cat_counts.get("active_skill_gem", 0)
                + cat_counts.get("spirit_gem", 0)
                + cat_counts.get("support_gem", 0)
            )
            gems_match = imported_gems_total == expected_gems_total
            source_parity_ok = source_parity_ok and gems_match
            parity_details["gems_lua_raw_blocks"] = len(gem_cat.all_gems)
            parity_details["gems_lua_unique_keys_expected"] = expected_gems_total
            parity_details["gems_imported_sum"] = imported_gems_total

        tree_json = pob_src / "TreeData" / "1_0" / "tree.json"
        if tree_json.is_file():
            tdata = json.loads(tree_json.read_text(encoding="utf-8"))
            raw_nodes = tdata.get("nodes") or {}
            expected_non_image_nodes = sum(
                1
                for k, v in raw_nodes.items()
                if k != "root" and isinstance(v, dict) and not v.get("isOnlyImage")
            )
            imported_tree_nodes = (
                cat_counts.get("keystone", 0)
                + cat_counts.get("notable", 0)
                + cat_counts.get("passive_node", 0)
            )
            expected_classes = len(tdata.get("classes") or [])
            expected_asc = sum(len(c.get("ascendancies") or []) for c in (tdata.get("classes") or []))
            # Note: keystone category may also include data.keystones entries absent from tree_1_0 nodes;
            # check tree-sourced nodes specifically.
            tree_sourced_nodes = int(
                db.conn.execute(
                    "SELECT COUNT(*) FROM entities "
                    "WHERE is_active = 1 AND category IN ('keystone', 'notable', 'passive_node') "
                    "AND source_id = 'pob2:src/TreeData/1_0/tree.json'"
                ).fetchone()[0]
            )
            tree_match = (
                tree_sourced_nodes == expected_non_image_nodes
                and cat_counts.get("character_class", 0) == expected_classes
                and cat_counts.get("ascendancy", 0) == expected_asc
            )
            source_parity_ok = source_parity_ok and tree_match
            parity_details["tree_allocatable_expected"] = expected_non_image_nodes
            parity_details["tree_allocatable_imported"] = tree_sourced_nodes
            parity_details["total_tree_category_entities"] = imported_tree_nodes
            parity_details["classes_expected"] = expected_classes
            parity_details["classes_imported"] = cat_counts.get("character_class", 0)
            parity_details["ascendancies_expected"] = expected_asc
            parity_details["ascendancies_imported"] = cat_counts.get("ascendancy", 0)

        scanned_sources = scan_knowledge_source_files(pob_root)
        db_sources_cnt = int(db.conn.execute("SELECT COUNT(*) FROM knowledge_sources").fetchone()[0])
        if scanned_sources:
            src_match = db_sources_cnt >= len(scanned_sources)
            source_parity_ok = source_parity_ok and src_match
            parity_details["scanned_source_files"] = len(scanned_sources)
            parity_details["db_registered_sources"] = db_sources_cnt

        _add_check("source_data_parity", source_parity_ok, parity_details)

        # 6. Relations integrity & direct/inferred provenance
        total_rels = int(db.conn.execute("SELECT COUNT(*) FROM entity_relations").fetchone()[0])
        direct_rels = int(
            db.conn.execute("SELECT COUNT(*) FROM entity_relations WHERE origin_kind = 'direct'").fetchone()[0]
        )
        inferred_rels = int(
            db.conn.execute("SELECT COUNT(*) FROM entity_relations WHERE origin_kind = 'inferred'").fetchone()[0]
        )
        orphan_source_rels = int(
            db.conn.execute(
                """
                SELECT COUNT(*) FROM entity_relations r
                LEFT JOIN entities e ON e.entity_id = r.source_entity_id
                WHERE e.entity_id IS NULL
                """
            ).fetchone()[0]
        )
        orphan_target_rels = int(
            db.conn.execute(
                """
                SELECT COUNT(*) FROM entity_relations r
                LEFT JOIN entities e ON e.entity_id = r.target_entity_id
                WHERE r.target_entity_id IS NOT NULL AND e.entity_id IS NULL
                """
            ).fetchone()[0]
        )
        unresolved_entity_refs = int(
            db.conn.execute(
                """
                SELECT COUNT(*) FROM entity_relations r
                JOIN entities e ON e.entity_id = r.target_ref AND e.is_active = 1
                WHERE r.target_entity_id IS NULL
                """
            ).fetchone()[0]
        )
        rels_ok = (
            total_rels > 0
            and direct_rels > 0
            and orphan_source_rels == 0
            and orphan_target_rels == 0
            and unresolved_entity_refs == 0
        )
        _add_check(
            "relations_integrity",
            rels_ok,
            {
                "total_relations": total_rels,
                "direct_relations": direct_rels,
                "inferred_relations": inferred_rels,
                "orphan_source_relations": orphan_source_rels,
                "orphan_target_relations": orphan_target_rels,
                "unresolved_entity_refs": unresolved_entity_refs,
            },
        )

        # 7. Missing/incomplete data transparency check
        empty_src_cnt = int(
            db.conn.execute(
                "SELECT COUNT(*) FROM knowledge_sources WHERE completeness_status = 'empty_placeholder'"
            ).fetchone()[0]
        )
        partial_entities_cnt = int(
            db.conn.execute(
                "SELECT COUNT(*) FROM entities WHERE is_active = 1 AND completeness_status != 'complete'"
            ).fetchone()[0]
        )
        missing_transparency_ok = empty_src_cnt > 0 and partial_entities_cnt > 0
        _add_check(
            "missing_and_partial_data_tracking",
            missing_transparency_ok,
            {
                "empty_placeholder_sources_tracked": empty_src_cnt,
                "partial_or_legacy_entities_flagged": partial_entities_cnt,
                "vendor_versions": detect_pob2_versions(pob_root),
            },
        )

        # 8. Search latency & recall benchmark
        latencies_ms: list[float] = []
        missing_queries: list[str] = []
        for q in BENCHMARK_QUERIES:
            t0 = time.perf_counter()
            res = db.search(q, limit=10)
            dt_ms = (time.perf_counter() - t0) * 1000.0
            latencies_ms.append(dt_ms)
            if res["count"] == 0:
                missing_queries.append(q)

        sorted_lat = sorted(latencies_ms)
        p95_idx = min(len(sorted_lat) - 1, max(0, int(round(0.95 * (len(sorted_lat) - 1)))))
        p95_ms = sorted_lat[p95_idx]
        search_ok = len(missing_queries) == 0 and p95_ms <= max_search_p95_ms
        _add_check(
            "search_performance_and_recall",
            search_ok,
            {
                "queries_tested": list(BENCHMARK_QUERIES),
                "zero_hit_queries": missing_queries,
                "median_ms": round(statistics.median(latencies_ms), 3),
                "p95_ms": round(p95_ms, 3),
                "max_ms": round(max(latencies_ms), 3),
                "threshold_p95_ms": max_search_p95_ms,
            },
        )

    all_passed = all(c["status"] == "ok" for c in checks)
    return {
        "overall_status": "ok" if all_passed else "failed",
        "db_path": str(db_path),
        "checks_passed": sum(1 for c in checks if c["status"] == "ok"),
        "checks_total": len(checks),
        "checks": checks,
        "scope_note": (
            "Walidacja potwierdza zgodność i kompletność względem lokalnego repozytorium "
            "vendor/pob2 (v0.27.0), bez deklarowania pełnego pokrycia wszystkich mechanik klienta Path of Exile 2."
        ),
    }
