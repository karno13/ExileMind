from datetime import datetime, timezone
import io
import json
from pathlib import Path
import tempfile
import unittest
from contextlib import redirect_stdout
from contextlib import closing
import sqlite3

from exilemind.__main__ import main
from exilemind.knowledge import db as database_module
from exilemind.knowledge.character import map_character
from exilemind.knowledge.db import KnowledgeDatabase
from exilemind.knowledge.query import KnowledgeQuery, quality, type_matches
from exilemind.knowledge.snapshots import SnapshotStore
from exilemind.paths import UPSTREAM_EXAMPLE_XML


class E04BTests(unittest.TestCase):
    def setUp(self):
        manager = tempfile.TemporaryDirectory()
        self.addCleanup(manager.cleanup)
        self.root = Path(manager.name)
        self.path = self.root / "knowledge.sqlite3"

    def test_v3_migration_and_snapshot_history(self):
        migration = database_module.EXTERNAL_MIGRATION
        # The previous release applies only the original core, indexes and FTS.
        with closing(sqlite3.connect(self.path)) as conn:
            conn.execute("CREATE TABLE schema_migrations(version INTEGER PRIMARY KEY,name TEXT,checksum TEXT,applied_utc TEXT)")
            for step in (*database_module.MIGRATIONS, database_module.FTS5_MIGRATION):
                conn.executescript(step.sql)
                conn.execute("INSERT INTO schema_migrations VALUES (?,?,?,?)",
                             (step.version, step.name, step.checksum, "initial"))
            conn.execute("""
                INSERT INTO knowledge_sources VALUES
                ('src','pob2','test','hash',1,'0.27.0','commit','unknown','complete',NULL,'time')
            """)
            conn.commit()
            conn.row_factory = sqlite3.Row
            before = [dict(r) for r in conn.execute("SELECT * FROM schema_migrations ORDER BY version")]

        with KnowledgeDatabase(self.path) as db:
            self.assertEqual(db.get_applied_migrations()[:-1], before)
            self.assertEqual(db.get_applied_migrations()[-1]["version"], migration.version)
            self.assertEqual(db.conn.execute("SELECT source_id FROM knowledge_sources").fetchone()[0], "src")
            self.assertEqual(db.apply_migrations(), [])
            store = SnapshotStore(db)
            meta = {"schema_version": 1, "kind": "prices", "source": "test fixture A", "version": "1",
                    "game_version": "test-patch", "observed_utc": datetime.now(timezone.utc).isoformat(),
                    "license": "test only"}
            row = {"item_id": "test-item", "league": "test-league", "currency": "test-currency", "price": 4}
            a = self.root / "test.json"
            a.write_text(json.dumps(meta | {"records": [row, row]}))
            one = store.import_file(a)
            self.assertEqual(one["records"], 1)
            self.assertEqual(store.import_file(a)["status"], "unchanged")
            a.write_text(json.dumps(meta | {"records": [row | {"price": 7}]}))
            with self.assertRaisesRegex(ValueError, "version already exists"):
                store.import_file(a)
            manifest = self.root / "manifest.json"
            manifest.write_text(json.dumps(meta | {"source": "test fixture B"}))
            b = self.root / "test.csv"
            b.write_text("item_id,league,currency,price\n test-item,test-league,test-currency,8\n")
            two = store.import_file(b, manifest)
            self.assertTrue(store.values("prices", "test-patch")["results"][0]["conflict"])
            self.assertEqual(store.values("prices", "other")["status"], "unknown")
            self.assertTrue(store.rollback(two["id"])["changed"])
            self.assertFalse(store.rollback(two["id"])["changed"])
            claim = store.values("prices", "test-patch")["results"][0]
            self.assertFalse(claim["conflict"])
            self.assertEqual(claim["claims"][0]["snapshot_id"], one["id"])
            self.assertEqual(len(store.list()), 2)
            self.assertEqual(store.import_file(b, manifest)["status"], "rolled_back")
            b.write_text("item_id,league,currency,price\n test-item,test-league,test-currency,NaN\n")
            with self.assertRaisesRegex(ValueError, "finite"):
                store.import_file(b, manifest)
            b.write_text('item_id,league,currency,price\n"unclosed\n')
            with self.assertRaisesRegex(ValueError, "Invalid CSV"):
                store.import_file(b, manifest)

    @staticmethod
    def add_entity(db, eid, name, category, key, normalized, status="complete"):
        db.conn.execute("""
            INSERT OR IGNORE INTO knowledge_sources VALUES
            ('src','pob2','test','hash',1,'0.27.0','commit','unknown','complete',NULL,'time')
        """)
        db.conn.execute("""
            INSERT INTO entities(entity_id, category, name, source_key, source_id,
              normalized_json, raw_json,data_hash,completeness_status,pob_version,pob_commit,
              game_version,first_snapshot_id,last_snapshot_id,first_imported_utc,updated_utc)
            VALUES (?,?,?,?,'src',?,'{}','hash',?,'0.27.0','commit','unknown','snap','snap','time','time')
        """, (eid, category, name, key, json.dumps(normalized), status))

    @staticmethod
    def link(db, first, kind, other, details=None):
        db.conn.execute("""
            INSERT INTO entity_relations
              (source_entity_id,relation_type,target_ref,origin_kind,evidence_source,details_json,data_hash,snapshot_id)
            VALUES (?,?,?,'direct','test fixture',?,'hash','snap')
        """, (first, kind, other, json.dumps(details or {})))

    def test_graph_explanation_false_synergy_and_conflict(self):
        with KnowledgeDatabase(self.path) as db:
            self.add_entity(db, "a", "One", "support_gem", "a", {})
            self.add_entity(db, "b", "Two", "support_gem", "b", {}, "partial")
            self.link(db, "a", "affects_stat", "stat:FireDamage", {"tags": [{"type": "Condition", "var": "One"}]})
            self.link(db, "b", "affects_stat", "stat:FireDamage")
            self.link(db, "a", "restricts_mechanic", "unique_gem_family:test")
            self.link(db, "b", "restricts_mechanic", "unique_gem_family:test")
            q = KnowledgeQuery(db)
            explain = q.explain("One", "Two")
            self.assertEqual(explain["status"], "hypothesis")
            self.assertEqual(explain["shared_scaling_candidates"][0][0]["details"]["tags"][0]["var"], "One")
            self.assertEqual(explain["conflicts"][0]["type"], "conflicts_with")
            self.assertEqual(q.paths("a", activation_only=True)["paths"], [])
            self.link(db, "a", "grants_skill", "b")
            self.link(db, "b", "grants_skill", "a")
            self.assertEqual(q.paths("a", activation_only=True)["status"], "hypothesis")
            self.assertEqual(quality(db)["unresolved"], 1)
            self.assertEqual(list(db.conn.execute("PRAGMA foreign_key_check")), [])

    def test_cli_operations(self):
        with KnowledgeDatabase(self.path) as db:
            self.add_entity(db, "a", "One", "active_skill_gem", "a", {"skill_types": ["Spell"]}, "partial")
            self.add_entity(db, "b", "Two", "support_gem", "b", {})
            self.link(db, "a", "affects_stat", "stat:FireDamage",
                      {"alternatives": [{"details": {"mod_type": "INC"}, "source": "test fixture"},
                                        {"details": {"mod_type": "MORE"}, "source": "test fixture"}]})

        def run(*args):
            output = io.StringIO()
            with redirect_stdout(output):
                self.assertEqual(main(["knowledge", "e04b", *args, "--db", str(self.path)]), 0)
            return json.loads(output.getvalue())

        self.assertEqual(len(run("audit", "--all")["records"]), 1)
        self.assertEqual(run("quality")["unresolved"], 1)
        self.assertEqual(run("missing", "partial")["matching"], 1)
        self.assertTrue(run("mechanics", "spirit")["mechanics"])
        self.assertEqual(run("relationships", "a")["direct"][0]["to"], "stat:FireDamage")
        synergy = run("synergies", "a")
        self.assertEqual(synergy["status"], "hypothesis")
        self.assertIn("stat:FireDamage", [entry["stat"] for entry in synergy["sources_of_scaling"]])
        self.assertEqual(run("synergies", "a", "b")["shared_scaling_candidates"], [])
        self.assertEqual(run("loops", "a")["paths"], [])
        self.assertEqual(run("stats", "FireDamage")["results"][0]["from"], "a")
        self.assertEqual(run("character", str(UPSTREAM_EXAMPLE_XML))["simulation"]["status"], "unknown")
        self.assertEqual(run("migrate")["migrations"][-1]["version"], 4)

        snapshot = self.root / "weights.json"
        snapshot.write_text(json.dumps({
            "schema_version": 1, "kind": "affix_weights", "source": "synthetic input", "version": "1",
            "game_version": "test-patch", "observed_utc": "2026-01-01T00:00:00Z", "license": "test only",
            "records": [{"affix_id": "test", "domain": "item", "tag": "default", "weight": 12}],
        }), encoding="utf-8")
        imported = run("snapshot-import", str(snapshot))
        self.assertEqual(imported["status"], "imported")
        claims = run("sources", "affix_weights", "test-patch")
        self.assertEqual(claims["results"][0]["claims"][0]["record"]["weight"], 12)
        self.assertEqual(run("snapshot-rollback", imported["id"])["status"], "rolled_back")
        self.assertEqual(run("sources", "affix_weights", "test-patch")["status"], "unknown")
        boss = json.loads(snapshot.read_text(encoding="utf-8"))
        boss["kind"] = "boss_profiles"
        boss["records"] = [{
            "boss_id": "test-boss", "difficulty": "test-tier", "stat": "resistance",
            "unit": "percent", "value": -12.5,
        }]
        snapshot.write_text(json.dumps(boss), encoding="utf-8")
        self.assertEqual(run("snapshot-import", str(snapshot))["records"], 1)
        claims = run("sources", "boss_profiles", "test-patch")
        self.assertEqual(claims["results"][0]["claims"][0]["record"], boss["records"][0])

    def test_postfix_support_types(self):
        self.assertTrue(type_matches(["Spell", "Attack", "NOT", "AND"], {"Spell"}))
        self.assertFalse(type_matches(["Spell", "Attack", "NOT", "AND"], {"Spell", "Attack"}))
        self.assertTrue(type_matches(["Spell", "Attack"], {"Attack"}))
        self.assertIsNone(type_matches(["Spell", "AND"], {"Spell"}))

    def test_character_exact_ids_and_ambiguous_modifier(self):
        with KnowledgeDatabase(self.path) as db:
            self.add_entity(db, "fireball", "Fireball", "active_skill_gem",
                            "Metadata/Items/Gems/SkillGemFireball",
                            {"game_id": "Metadata/Items/Gem/SkillGemFireball"})
            for number in range(2):
                self.add_entity(db, f"mod{number}", "Test affix", "item_modifier", str(number),
                                {"lines": ["(10-60)% increased Spell Damage"]})
            self.link(db, "fireball", "has_resource_cost", "cost_type:Mana", {"level_1": 10})
            result = map_character(db, UPSTREAM_EXAMPLE_XML)
            fireball = next(r for r in result["elements"] if r["input"] == "Fireball")
            self.assertEqual(fireball["status"], "matched")
            ambiguous = next(r for r in result["elements"] if r["input"] == "45% increased Spell Damage")
            self.assertEqual(ambiguous["status"], "ambiguous")
            self.assertEqual(result["resource_requirements"][0]["to"], "cost_type:Mana")
            self.assertEqual(result["active_mechanics"]["status"], "unknown")


    def test_panel_serves_evidence_views_over_http(self):
        from http.client import HTTPConnection
        from http.server import ThreadingHTTPServer
        from threading import Thread

        from exilemind.panel import Controller, Handler
        from exilemind.runner import NightRunner

        with KnowledgeDatabase(self.path) as db:
            self.add_entity(db, "gem:test", "Test Skill", "active_skill_gem", "test",
                            {"skill_types": ["Spell"]})
            self.link(db, "gem:test", "has_resource_cost", "cost_type:Mana", {"level_1": 10})
        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            server.controller = Controller(NightRunner(db_path=self.root / "research.sqlite3"), self.path)
            thread = Thread(target=server.serve_forever)
            thread.start()
            conn = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
            try:
                conn.request("GET", "/knowledge/explore?view=relationships&subject=gem:test")
                response = conn.getresponse()
                self.assertEqual(response.status, 200)
                relation = json.loads(response.read())["direct"][0]
                self.assertEqual(relation["source"], "test fixture")
                self.assertEqual(relation["type"], "consumes")
                conn.request("GET", "/knowledge/explore?view=sources")
                response = conn.getresponse()
                self.assertEqual(response.status, 200)
                self.assertEqual(json.loads(response.read())["snapshots"], [])
            finally:
                conn.close()
                server.shutdown()
                thread.join()
