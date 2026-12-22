"""CLI commands for Stage E04A Knowledge Database (`python -m exilemind knowledge ...`)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from exilemind.knowledge.db import KnowledgeDatabase
from exilemind.knowledge.importers import KnowledgeImporter
from exilemind.knowledge.inventory import inventory_pob2_sources
from exilemind.knowledge.validator import validate_knowledge_db
from exilemind.paths import KNOWLEDGE_DB_PATH


def _wants_json(args: argparse.Namespace) -> bool:
    return bool(getattr(args, "json", False) or getattr(args, "parent_json", False))


def _cmd_kb_inventory(args: argparse.Namespace) -> int:
    inv = inventory_pob2_sources(pob_root=Path(args.pob_root))
    if _wants_json(args):
        print(json.dumps(inv, indent=2, ensure_ascii=False))
    else:
        v = inv["versions"]
        sc = inv["source_counts"]
        print(
            f"KNOWLEDGE INVENTORY | status={inv['status'].upper()} | PoB2={v['pob_version']} "
            f"({v['pob_commit'][:12]}) | game_version={v['game_version']} (confirmed={v['game_version_confirmed']})"
        )
        print(
            f"- Source files: total={sc['total_scanned_files']} | populated={sc['populated_files']} | "
            f"empty_placeholders={sc['empty_placeholder_files']} | legacy_carryover={sc['legacy_poe1_carryover_files']} | "
            f"bytes={sc['total_bytes']:,}"
        )
        print(f"- Manifest SHA-256: {inv['manifest_sha256']}")
        if inv.get("tree_1_0_preview"):
            tp = inv["tree_1_0_preview"]
            print(
                f"- Passive Tree {tp['tree_version']}: raw_nodes={tp['raw_nodes_count']} | "
                f"classes={tp['classes_count']} | ascendancies={tp['ascendancies_count']} | "
                f"jewel_slots={tp['jewel_slots_count']}"
            )
        print(f"- Categories defined ({len(inv['categories'])}):")
        for c in inv["categories"]:
            print(f"  * {c['category']:<23} [{c['pob2_availability']:<12}] {c['label_pl']}")
        if inv["empty_placeholders"]:
            print(f"- Empty upstream placeholders ({len(inv['empty_placeholders'])}): " + ", ".join(inv["empty_placeholders"]))
    return 0 if inv["status"] == "ok" else 1


def _cmd_kb_import(args: argparse.Namespace) -> int:
    importer = KnowledgeImporter(db_path=Path(args.db), pob_root=Path(args.pob_root))
    stages = [s.strip() for s in args.stages.split(",") if s.strip()] if args.stages else None
    summary = importer.run_import(
        resume_snapshot_id=args.resume_snapshot,
        only_stages=stages,
    )
    if _wants_json(args):
        print(json.dumps(summary, indent=2, ensure_ascii=False))
    else:
        tot = summary["totals"]
        print(
            f"KNOWLEDGE IMPORT | snapshot={summary['snapshot_id']} | status={summary['status'].upper()} | "
            f"duration={summary['duration_ms']:.1f} ms"
        )
        print(
            f"- Version: PoB2={summary['pob_version']} ({summary['pob_commit'][:12]}) | "
            f"game_version={summary['game_version']}"
        )
        print(
            f"- Totals: entities={tot['active_entities']:,} (categories={tot['categories_populated']}/{tot['categories_defined']}) | "
            f"relations={tot['total_relations']:,} (direct={tot['direct_relations']:,}, inferred={tot['inferred_relations']:,})"
        )
        for st_name, st_info in summary["stages"].items():
            if st_info.get("status") == "done":
                print(
                    f"  * {st_name}: processed={st_info['processed']} "
                    f"(+{st_info['added']} ~{st_info['modified']} ={st_info['unchanged']} -{st_info['removed']}) "
                    f"| rels={st_info['relations']} | {st_info['duration_ms']:.1f} ms"
                )
            else:
                print(f"  * {st_name}: {st_info}")
    return 0 if summary["status"] == "completed" else 2


def _cmd_kb_status(args: argparse.Namespace) -> int:
    db_path = Path(args.db).resolve()
    if not db_path.is_file():
        payload = {
            "db_exists": False,
            "db_path": str(db_path),
            "message": "Knowledge database has not been initialized yet. Run 'python -m exilemind knowledge import'.",
        }
        if _wants_json(args):
            print(json.dumps(payload, indent=2, ensure_ascii=False))
        else:
            print(f"KNOWLEDGE STATUS | db={db_path} | BRAK BAZY (uruchom: python -m exilemind knowledge import)")
        return 0

    with KnowledgeDatabase(db_path=db_path, readonly=True) as db:
        st = db.get_status_summary()
        st["db_exists"] = True

    if _wants_json(args):
        print(json.dumps(st, indent=2, ensure_ascii=False))
    else:
        snap = st["latest_snapshot"]
        tot = st["totals"]
        snap_str = (
            f"{snap['snapshot_id']} ({snap['status']}, PoB2={snap['pob_version']} / {snap['pob_commit'][:12]})"
            if snap
            else "none"
        )
        print(
            f"KNOWLEDGE STATUS | db={st['db_path']} ({st['db_size_bytes'] / (1024 * 1024):.2f} MB) | "
            f"FTS5={st['fts5_enabled']} | migrations={st['migrations_applied']}"
        )
        print(f"- Latest snapshot: {snap_str}")
        print(
            f"- Entities: {tot['active_entities']:,} (complete={tot['complete_entities']:,}, "
            f"partial/legacy={tot['partial_or_legacy_entities']:,}) across "
            f"{tot['categories_populated']}/{tot['categories_defined']} categories"
        )
        print(
            f"- Relations: {tot['total_relations']:,} (direct={tot['direct_relations']:,}, "
            f"inferred={tot['inferred_relations']:,})"
        )
        print("- Categories breakdown:")
        for c in st["categories"]:
            print(
                f"  * {c['category']:<23} {c['count']:>6,}  "
                f"(complete={c['complete_count']:>6,}, partial={c['partial_count']:>5,})  {c['label_pl']}"
            )
    return 0


def _cmd_kb_validate(args: argparse.Namespace) -> int:
    report = validate_knowledge_db(db_path=Path(args.db), pob_root=Path(args.pob_root))
    if _wants_json(args):
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(
            f"KNOWLEDGE VALIDATE | status={report['overall_status'].upper()} | "
            f"passed={report.get('checks_passed', 0)}/{report.get('checks_total', 0)} | db={report['db_path']}"
        )
        if report.get("error"):
            print(f"- Error: {report['error']}")
        for chk in report.get("checks") or []:
            print(f"  * [{chk['status'].upper():<6}] {chk['name']}: {json.dumps(chk['details'], ensure_ascii=False)}")
        if report.get("scope_note"):
            print(f"- Scope: {report['scope_note']}")
    return 0 if report["overall_status"] == "ok" else 2


def _cmd_kb_search(args: argparse.Namespace) -> int:
    db_path = Path(args.db).resolve()
    if not db_path.is_file():
        print(f"Error: Knowledge DB not found at {db_path}. Run 'knowledge import' first.", file=sys.stderr)
        return 1
    with KnowledgeDatabase(db_path=db_path, readonly=True) as db:
        res = db.search(query=args.query, category=args.category, limit=args.limit)
    if _wants_json(args):
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        print(
            f"KNOWLEDGE SEARCH | query={res['query']!r} | category={res['category_filter'] or 'ALL'} | "
            f"engine={res['engine']} | hits={res['count']} | {res['elapsed_ms']:.2f} ms"
        )
        for row in res["results"]:
            summ = (row.get("summary") or "")[:110]
            print(
                f"  - [{row['category']}] {row['name']}  ({row['entity_id']}) "
                f"[{row['completeness_status']}]\n    {summ}"
            )
    return 0


def _cmd_kb_inspect(args: argparse.Namespace) -> int:
    db_path = Path(args.db).resolve()
    if not db_path.is_file():
        print(f"Error: Knowledge DB not found at {db_path}. Run 'knowledge import' first.", file=sys.stderr)
        return 1
    with KnowledgeDatabase(db_path=db_path, readonly=True) as db:
        item = db.inspect_entity(args.entity_id, include_raw=args.include_raw)
    if item is None:
        if _wants_json(args):
            print(json.dumps({"status": "not_found", "query": args.entity_id}, indent=2, ensure_ascii=False))
        else:
            print(f"KNOWLEDGE INSPECT | Nie znaleziono encji: {args.entity_id!r}", file=sys.stderr)
        return 1

    if _wants_json(args):
        print(json.dumps(item, indent=2, ensure_ascii=False))
    else:
        print(
            f"KNOWLEDGE INSPECT | {item['name']} | id={item['entity_id']} | "
            f"category={item['category']} ({item.get('sub_category') or '-'})"
        )
        print(
            f"- Provenance: source={item['source_id']} | PoB2={item['pob_version']} ({item['pob_commit'][:12]}) | "
            f"game={item['game_version']} | status={item['completeness_status']}"
        )
        print(
            f"- Versioning: v{item['version_num']} | hash={item['data_hash'][:16]}... | "
            f"updated={item['updated_utc']} | relations(out={item['relation_counts']['outgoing']}, in={item['relation_counts']['incoming']})"
        )
        if item.get("summary"):
            print(f"- Summary: {item['summary']}")
        if item.get("attributes"):
            attr_parts = [
                f"{a['attr_key']}={a['num_value'] if a['num_value'] is not None else a['text_value']}"
                for a in item["attributes"]
            ]
            print("- Attributes: " + " | ".join(attr_parts))
        print("- Normalized data:")
        norm_preview = json.dumps(item["normalized"], indent=2, ensure_ascii=False)
        lines = norm_preview.splitlines()
        for ln in lines[:45]:
            print("  " + ln)
        if len(lines) > 45:
            print(f"  ... ({len(lines) - 45} more lines; use --json for complete payload)")
    return 0


def _cmd_kb_relations(args: argparse.Namespace) -> int:
    db_path = Path(args.db).resolve()
    if not db_path.is_file():
        print(f"Error: Knowledge DB not found at {db_path}. Run 'knowledge import' first.", file=sys.stderr)
        return 1
    with KnowledgeDatabase(db_path=db_path, readonly=True) as db:
        rels = db.get_relations(
            identifier=args.entity_id,
            relation_type=args.relation_type,
            origin_kind=args.origin,
            limit=args.limit,
        )
    if rels is None:
        if _wants_json(args):
            print(json.dumps({"status": "not_found", "query": args.entity_id}, indent=2, ensure_ascii=False))
        else:
            print(f"KNOWLEDGE RELATIONS | Nie znaleziono encji: {args.entity_id!r}", file=sys.stderr)
        return 1

    if _wants_json(args):
        print(json.dumps(rels, indent=2, ensure_ascii=False))
    else:
        c = rels["counts"]
        print(
            f"KNOWLEDGE RELATIONS | {rels['name']} ({rels['entity_id']}) | "
            f"outgoing={c['outgoing_returned']} (direct={c['outgoing_direct']}, inferred={c['outgoing_inferred']}) | "
            f"incoming={c['incoming_returned']}"
        )
        if rels["outgoing"]:
            print("- Outgoing relations:")
            for r in rels["outgoing"][:50]:
                t_disp = f"{r['target_name']} ({r['target_ref']})" if r.get("target_name") else r["target_ref"]
                print(
                    f"  -> [{r['origin_kind']:<8} conf={r['confidence']:.2f}] "
                    f"{r['relation_type']:<23} {t_disp}  (src: {r['evidence_source']})"
                )
        if rels["incoming"]:
            print("- Incoming relations:")
            for r in rels["incoming"][:30]:
                print(
                    f"  <- [{r['origin_kind']:<8} conf={r['confidence']:.2f}] "
                    f"{r['source_name']} ({r['source_entity_id']}) --{r['relation_type']}-->"
                )
    return 0


def _cmd_kb_diff(args: argparse.Namespace) -> int:
    db_path = Path(args.db).resolve()
    if not db_path.is_file():
        print(f"Error: Knowledge DB not found at {db_path}. Run 'knowledge import' first.", file=sys.stderr)
        return 1
    with KnowledgeDatabase(db_path=db_path, readonly=True) as db:
        diff = db.get_diff_report(
            snapshot_id=args.snapshot_id,
            category=args.category,
            limit=args.limit,
        )
    if _wants_json(args):
        print(json.dumps(diff, indent=2, ensure_ascii=False))
    else:
        ct = diff["counts_by_change_type"]
        print(
            f"KNOWLEDGE DIFF | snapshot={diff['snapshot_id']} | "
            f"added={ct['added']:,} | modified={ct['modified']:,} | removed={ct['removed']:,} "
            f"(snapshots_in_db={len(diff['snapshots'])})"
        )
        for entry in diff["entries"][:40]:
            print(
                f"  * [{entry['change_type'].upper():<8}] [{entry['category']}] "
                f"{entry['name']} ({entry['entity_id']}) v{entry['prev_version_num'] or 0}->v{entry['new_version_num']}"
            )
            if entry["change_type"] == "modified":
                print(f"    changed_fields={list(entry['diff'].keys())}")
    return 0


def register_knowledge_cli(subparsers: Any) -> None:
    p_kb = subparsers.add_parser(
        "knowledge",
        help="Stage E04A: inspect, import, validate, search, and diff local PoE2/PoB2 knowledge database",
    )
    p_kb.add_argument("--db", default=str(KNOWLEDGE_DB_PATH), help="Path to SQLite knowledge DB")
    p_kb.add_argument("--json", dest="parent_json", action="store_true", help="Emit JSON output")
    kb_sub = p_kb.add_subparsers(dest="knowledge_command", required=True)

    p_inv = kb_sub.add_parser("inventory", help="Audit all available data files and categories in vendor/pob2")
    p_inv.add_argument("--json", action="store_true", help="Emit JSON output")
    p_inv.set_defaults(func=_cmd_kb_inventory)

    p_imp = kb_sub.add_parser("import", help="Import all PoB2 categories and relations into local/knowledge.sqlite3")
    p_imp.add_argument("--db", default=str(KNOWLEDGE_DB_PATH), help="Path to SQLite knowledge DB")
    p_imp.add_argument("--resume-snapshot", default=None, help="Optional snapshot_id to resume interrupted import")
    p_imp.add_argument("--stages", default=None, help="Optional comma-separated stage names to execute")
    p_imp.add_argument("--json", action="store_true", help="Emit JSON output")
    p_imp.set_defaults(func=_cmd_kb_import)

    p_st = kb_sub.add_parser("status", help="Show knowledge database category counts, versions, and coverage")
    p_st.add_argument("--db", default=str(KNOWLEDGE_DB_PATH), help="Path to SQLite knowledge DB")
    p_st.add_argument("--json", action="store_true", help="Emit JSON output")
    p_st.set_defaults(func=_cmd_kb_status)

    p_val = kb_sub.add_parser("validate", help="Validate schema migrations, source parity, FTS5 latency, and relations")
    p_val.add_argument("--db", default=str(KNOWLEDGE_DB_PATH), help="Path to SQLite knowledge DB")
    p_val.add_argument("--json", action="store_true", help="Emit JSON output")
    p_val.set_defaults(func=_cmd_kb_validate)

    p_srch = kb_sub.add_parser("search", help="Full-text search (FTS5) across entities in knowledge database")
    p_srch.add_argument("query", help="Search phrase (e.g. 'Fireball')")
    p_srch.add_argument("--db", default=str(KNOWLEDGE_DB_PATH), help="Path to SQLite knowledge DB")
    p_srch.add_argument("--category", default=None, help="Optional category slug filter")
    p_srch.add_argument("--limit", type=int, default=20, help="Max results to return (default: 20)")
    p_srch.add_argument("--json", action="store_true", help="Emit JSON output")
    p_srch.set_defaults(func=_cmd_kb_search)

    p_insp = kb_sub.add_parser("inspect", help="Inspect normalized data, provenance, attributes, and history of an entity")
    p_insp.add_argument("entity_id", help="Entity ID, source key, or exact entity name")
    p_insp.add_argument("--db", default=str(KNOWLEDGE_DB_PATH), help="Path to SQLite knowledge DB")
    p_insp.add_argument("--include-raw", action="store_true", default=True, help="Include raw source payload in JSON")
    p_insp.add_argument("--no-raw", dest="include_raw", action="store_false", help="Omit raw payload")
    p_insp.add_argument("--json", action="store_true", help="Emit JSON output")
    p_insp.set_defaults(func=_cmd_kb_inspect)

    p_rel = kb_sub.add_parser("relations", help="Inspect outgoing and incoming graph relations (direct vs inferred)")
    p_rel.add_argument("entity_id", help="Entity ID, source key, or exact entity name")
    p_rel.add_argument("--db", default=str(KNOWLEDGE_DB_PATH), help="Path to SQLite knowledge DB")
    p_rel.add_argument("--relation-type", default=None, help="Optional relation_type filter")
    p_rel.add_argument("--origin", default=None, choices=["direct", "inferred"], help="Optional origin_kind filter")
    p_rel.add_argument("--limit", type=int, default=100, help="Max relations per direction")
    p_rel.add_argument("--json", action="store_true", help="Emit JSON output")
    p_rel.set_defaults(func=_cmd_kb_relations)

    p_diff = kb_sub.add_parser("diff", help="Show added, modified, and removed entities for a knowledge snapshot")
    p_diff.add_argument("--db", default=str(KNOWLEDGE_DB_PATH), help="Path to SQLite knowledge DB")
    p_diff.add_argument("--snapshot-id", default=None, help="Snapshot ID (defaults to latest)")
    p_diff.add_argument("--category", default=None, help="Optional category filter")
    p_diff.add_argument("--limit", type=int, default=50, help="Max diff entries to display")
    p_diff.add_argument("--json", action="store_true", help="Emit JSON output")
    p_diff.set_defaults(func=_cmd_kb_diff)

    from .e04b import register
    register(kb_sub)
