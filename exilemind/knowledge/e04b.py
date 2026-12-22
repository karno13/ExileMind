"""CLI and panel entry points for the E04B read and import interfaces."""
from __future__ import annotations

import json
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

from .character import map_character
from .db import KnowledgeDatabase
from .mechanics import mechanics
from .query import KnowledgeQuery, quality
from .snapshots import SnapshotStore
from ..paths import KNOWLEDGE_DB_PATH


def explore(db, view, subject="", target=""):
    query = KnowledgeQuery(db)
    if view == "quality":
        return quality(db)
    if view == "missing":
        rows = quality(db, include_records=True)
        if subject:
            rows["records"] = [r for r in rows["records"] if subject in (
                r["category"], r["completeness_status"], r["reason"])]
        return {"records": rows["records"][:100], "matching": len(rows["records"])}
    if view == "mechanics":
        return {"mechanics": [m for m in mechanics(db)
                              if not subject or subject.casefold() in (m["id"] + " " + m["name"]).casefold()]}
    if view == "sources":
        if not db._table_exists("external_snapshots"):
            return {"snapshots": [], "status": "migration_required"}
        sources = SnapshotStore(db)
        return sources.values(subject, target) if subject and target else {"snapshots": sources.list()}
    if view == "stats":
        return query.sources(subject)
    if view == "synergies":
        return query.explain(subject, target) if target else query.skill(subject)
    if view in {"relationships", "loops"}:
        ref = query.entity(subject)["entity_id"]
        other = query.entity(target)["entity_id"] if target else None
        return {"direct": query.edges(ref)} | query.paths(ref, other, activation_only=view == "loops")
    raise ValueError(f"Unknown knowledge view: {view}")


def _command(args):
    try:
        if not Path(args.db).is_file():
            raise ValueError("Knowledge database missing. Run knowledge import first.")
        writes = args.operation in {"snapshot-import", "snapshot-rollback", "migrate"}
        with KnowledgeDatabase(Path(args.db), readonly=not writes) as db:
            if args.operation == "audit":
                result = quality(db, include_records=args.all)
            elif args.operation == "character":
                if not args.subject:
                    raise ValueError("Provide a PoB2 XML path")
                result = map_character(db, args.subject)
                if args.simulate:
                    from ..adapter import EvaluationRequest, PoB2Adapter
                    from ..win_runtime import OfflineNetworkGuard
                    from .character import observed_mechanics, simulation_summary

                    with OfflineNetworkGuard():
                        result_measurement = PoB2Adapter().evaluate(EvaluationRequest(
                            experiment_id="character-knowledge", xml_path=Path(args.subject),
                            enforce_requirements=True, timeout_seconds=60,
                        ))
                    result["simulation"] = simulation_summary(result_measurement)
                    if result_measurement.status == "ok":
                        result["active_mechanics"]["status"] = "simulation"
                        result["active_mechanics"]["observations"] = observed_mechanics(result_measurement)
            elif args.operation == "snapshot-import":
                if not args.subject:
                    raise ValueError("Provide a JSON or CSV snapshot path")
                result = SnapshotStore(db).import_file(args.subject, args.target or None)
            elif args.operation == "snapshot-rollback":
                result = SnapshotStore(db).rollback(args.subject)
            elif args.operation == "migrate":
                result = {"migrations": db.get_applied_migrations()}
            else:
                result = explore(db, args.operation, args.subject, args.target)
        print(json.dumps(result, indent=2, ensure_ascii=True))
        return 0
    except (ValueError, OSError, TypeError, ET.ParseError) as exc:
        print(str(exc), file=sys.stderr)
        return 1


def register(parser):
    command = parser.add_parser("e04b", help="Audit, mechanics, graph, character mapping and offline snapshots")
    command.add_argument("operation", choices=(
        "audit", "quality", "missing", "mechanics", "relationships", "synergies", "loops", "stats",
        "character", "sources", "snapshot-import", "snapshot-rollback", "migrate",
    ))
    command.add_argument("subject", nargs="?", default="")
    command.add_argument("target", nargs="?", default="")
    command.add_argument("--db", default=str(KNOWLEDGE_DB_PATH))
    command.add_argument("--all", action="store_true", help="Include every gap record in audit")
    command.add_argument("--simulate", action="store_true", help="Run the PoB2 model for the character view")
    command.set_defaults(func=_command)
