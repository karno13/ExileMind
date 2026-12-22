"""End-to-end unit and integration tests for Stage E04A Knowledge Database (local/knowledge.sqlite3)."""
from __future__ import annotations

import contextlib
import io
import json
import shutil
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

from exilemind.__main__ import main as cli_main
from exilemind.knowledge import (
    CATEGORY_SPECS,
    KnowledgeDatabase,
    KnowledgeImporter,
    inventory_pob2_sources,
    run_luajit_knowledge_dump,
    validate_knowledge_db,
)
from exilemind.panel import Controller, serve
from exilemind.paths import POB2_ROOT
from exilemind.runner import NightRunner


class KnowledgeBaseE04ATests(unittest.TestCase):
    _tmp_dir: tempfile.TemporaryDirectory[str]
    _dump_dir: Path
    _fresh_db_path: Path
    _initial_import_summary: dict

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp_dir = tempfile.TemporaryDirectory(prefix="exilemind_test_e04a_")
        base = Path(cls._tmp_dir.name)
        cls._dump_dir = base / "pob2_dump"
        cls._fresh_db_path = base / "knowledge_fresh.sqlite3"

        dump_res = run_luajit_knowledge_dump(POB2_ROOT, cls._dump_dir)
        assert dump_res["status"] == "ok", f"Dump failed: {dump_res}"

        importer = KnowledgeImporter(db_path=cls._fresh_db_path, pob_root=POB2_ROOT)
        cls._initial_import_summary = importer.run_import(existing_dump_dir=cls._dump_dir)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp_dir.cleanup()

    def test_01_migrations_and_checksum_guard(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            db_p = Path(td) / "mig.sqlite3"
            with KnowledgeDatabase(db_p) as db:
                migs = db.get_applied_migrations()
                self.assertGreaterEqual(len(migs), 2)
                if db.fts5_enabled:
                    self.assertEqual([m["version"] for m in migs], [1, 2, 3, 4])
                # Re-running apply_migrations is a no-op
                self.assertEqual(db.apply_migrations(), [])

                # Tampering with checksum must be caught
                db.conn.execute("BEGIN IMMEDIATE")
                db.conn.execute("UPDATE schema_migrations SET checksum = 'corrupted' WHERE version = 1")
                db.conn.execute("COMMIT")
                with self.assertRaises(RuntimeError):
                    db.apply_migrations()

    def test_02_full_rebuild_from_zero_and_validator(self) -> None:
        self.assertEqual(self._initial_import_summary["status"], "completed")
        report = validate_knowledge_db(db_path=self._fresh_db_path, pob_root=POB2_ROOT)
        self.assertEqual(report["overall_status"], "ok", msg=json.dumps(report, indent=2))
        self.assertEqual(report["checks_passed"], report["checks_total"])

        with KnowledgeDatabase(self._fresh_db_path, readonly=True) as db:
            st = db.get_status_summary()
            self.assertTrue(st["fts5_enabled"])
            self.assertEqual(st["totals"]["categories_defined"], len(CATEGORY_SPECS))
            self.assertEqual(st["totals"]["categories_populated"], len(CATEGORY_SPECS))
            self.assertGreater(st["totals"]["active_entities"], 20000)
            self.assertGreater(st["totals"]["direct_relations"], 50000)
            self.assertGreater(st["totals"]["inferred_relations"], 100)

    def test_03_idempotent_reimport_no_duplicates(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            copy_db = Path(td) / "knowledge_copy.sqlite3"
            shutil.copy2(self._fresh_db_path, copy_db)

            with KnowledgeDatabase(copy_db, readonly=True) as db1:
                before = db1.get_status_summary()["totals"]

            importer = KnowledgeImporter(db_path=copy_db, pob_root=POB2_ROOT)
            second = importer.run_import(existing_dump_dir=self._dump_dir)
            self.assertEqual(second["status"], "completed")

            for st_info in second["stages"].values():
                self.assertEqual(st_info["added"], 0)
                self.assertEqual(st_info["modified"], 0)
                self.assertEqual(st_info["removed"], 0)
                self.assertGreater(st_info["unchanged"], 0)

            with KnowledgeDatabase(copy_db, readonly=True) as db2:
                after = db2.get_status_summary()["totals"]
                self.assertEqual(before["active_entities"], after["active_entities"])
                self.assertEqual(before["total_relations"], after["total_relations"])
                diff = db2.get_diff_report(snapshot_id=second["snapshot_id"])
                self.assertEqual(diff["counts_by_change_type"], {"added": 0, "modified": 0, "removed": 0})

    def test_04_change_detection_diff_and_removal_history(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tpath = Path(td)
            mod_dump = tpath / "dump_mutated"
            shutil.copytree(self._dump_dir, mod_dump)
            test_db = tpath / "diff_test.sqlite3"

            importer = KnowledgeImporter(db_path=test_db, pob_root=POB2_ROOT)
            s1 = importer.run_import(
                only_stages=["stage_2_skills_and_gems"],
                existing_dump_dir=mod_dump,
            )
            self.assertEqual(s1["status"], "completed")

            # Mutate gems.jsonl (+ matching skill in skills.jsonl): modify 1st gem, remove 2nd gem, add 1 synthetic test gem
            gems_file = mod_dump / "gems.jsonl"
            records = [json.loads(line) for line in gems_file.read_text(encoding="utf-8").splitlines() if line.strip()]
            modified_gem_id = records[0]["gem_id"]
            removed_gem_id = records[1]["gem_id"]
            removed_ge_id = records[1].get("granted_effect_id")
            records[0]["req_int"] = int(records[0].get("req_int") or 0) + 77
            del records[1]
            added_gem = dict(records[0])
            added_gem["gem_id"] = "Metadata/Items/Gems/SkillGemTestSyntheticDiffProbe"
            added_gem["name"] = "Diff Probe Bolt"
            records.append(added_gem)
            gems_file.write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")

            if removed_ge_id:
                skills_file = mod_dump / "skills.jsonl"
                sk_records = [
                    json.loads(line)
                    for line in skills_file.read_text(encoding="utf-8").splitlines()
                    if line.strip()
                ]
                sk_records = [s for s in sk_records if s.get("skill_id") != removed_ge_id]
                skills_file.write_text("\n".join(json.dumps(s) for s in sk_records) + "\n", encoding="utf-8")

            s2 = importer.run_import(
                only_stages=["stage_2_skills_and_gems"],
                existing_dump_dir=mod_dump,
            )
            st2 = s2["stages"]["stage_2_skills_and_gems"]
            self.assertEqual(st2["added"], 1)
            self.assertEqual(st2["modified"], 1)
            self.assertEqual(st2["removed"], 1)

            with KnowledgeDatabase(test_db, readonly=True) as db:
                diff = db.get_diff_report(snapshot_id=s2["snapshot_id"])
                self.assertEqual(diff["counts_by_change_type"], {"added": 1, "modified": 1, "removed": 1})
                mod_entries = [e for e in diff["entries"] if e["change_type"] == "modified"]
                self.assertEqual(len(mod_entries), 1)
                self.assertIn(modified_gem_id, mod_entries[0]["entity_id"])
                self.assertIn("requirements", mod_entries[0]["diff"])

                removed_ent = [
                    r
                    for r in db.conn.execute(
                        "SELECT entity_id, is_active FROM entities WHERE source_key = ?",
                        (removed_gem_id,),
                    ).fetchall()
                ]
                self.assertEqual(len(removed_ent), 1)
                self.assertEqual(int(removed_ent[0]["is_active"]), 0)

    def test_05_partial_error_resilience_and_resume(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tpath = Path(td)
            err_dump = tpath / "dump_err"
            shutil.copytree(self._dump_dir, err_dump)
            res_db = tpath / "resume_test.sqlite3"

            # Inject one broken record lacking required keys into uniques.jsonl
            ufile = err_dump / "uniques.jsonl"
            ufile.write_text(
                ufile.read_text(encoding="utf-8") + json.dumps({"broken_record_without_category": True}) + "\n",
                encoding="utf-8",
            )

            importer = KnowledgeImporter(db_path=res_db, pob_root=POB2_ROOT)
            snap_id = "KB-RESUME-TEST-001"
            part1 = importer.run_import(
                resume_snapshot_id=snap_id,
                only_stages=["stage_1_mechanics_and_enemies", "stage_3_items_and_bases"],
                existing_dump_dir=err_dump,
            )
            self.assertEqual(part1["status"], "completed")
            # Stage 3 tolerated the 1 broken unique record while importing all 507 valid uniques!
            self.assertEqual(part1["stages"]["stage_3_items_and_bases"]["errors"], 1)
            self.assertGreaterEqual(part1["stages"]["stage_3_items_and_bases"]["processed"], 507)

            # Now resume the remaining stages on the same snapshot_id
            part2 = importer.run_import(
                resume_snapshot_id=snap_id,
                existing_dump_dir=err_dump,
            )
            self.assertEqual(part2["status"], "completed")
            self.assertEqual(
                part2["stages"]["stage_1_mechanics_and_enemies"]["status"],
                "skipped_already_completed_on_resume",
            )
            self.assertEqual(
                part2["stages"]["stage_3_items_and_bases"]["status"],
                "skipped_already_completed_on_resume",
            )
            self.assertEqual(part2["stages"]["stage_5_passive_tree"]["status"], "done")

    def test_06_fts5_search_inspect_and_graph_relations(self) -> None:
        with KnowledgeDatabase(self._fresh_db_path, readonly=True) as db:
            srch = db.search("Fireball", limit=10)
            self.assertEqual(srch["engine"], "fts5")
            self.assertGreater(srch["count"], 0)
            self.assertEqual(srch["results"][0]["name"], "Fireball")
            self.assertEqual(srch["results"][0]["category"], "active_skill_gem")

            fb = db.inspect_entity("Fireball")
            self.assertIsNotNone(fb)
            assert fb is not None
            self.assertEqual(fb["source_id"], "pob2:src/Data/Gems.lua")
            fb_rels = db.get_relations(fb["entity_id"], limit=200)
            assert fb_rels is not None
            fb_rel_types = {r["relation_type"] for r in fb_rels["outgoing"]}
            self.assertTrue({"has_tag", "deals_damage_type", "requires_attribute", "has_resource_cost"} <= fb_rel_types)

            # Support gem mechanics & restrictions
            cd_rels = db.get_relations("Controlled Destruction", limit=200)
            assert cd_rels is not None
            cd_types = {r["relation_type"] for r in cd_rels["outgoing"]}
            self.assertIn("supports_mechanic", cd_types)
            self.assertIn("restricts_mechanic", cd_types)

            # Unique item -> base item & affected stats
            ast_rels = db.get_relations("Astramentis", limit=200)
            assert ast_rels is not None
            base_links = [r for r in ast_rels["outgoing"] if r["relation_type"] == "uses_base_item"]
            self.assertEqual(len(base_links), 1)
            self.assertEqual(base_links[0]["origin_kind"], "direct")
            self.assertIsNotNone(base_links[0]["target_entity_id"])

            # Keystone -> granted stats & connected passives
            mom_rels = db.get_relations("Mind Over Matter", limit=200)
            assert mom_rels is not None
            mom_types = {r["relation_type"] for r in mom_rels["outgoing"]}
            self.assertIn("grants_stat", mom_types)
            self.assertIn("passive_connected_to", mom_types)

            # Ascendancy -> passive nodes & incoming class_has_ascendancy
            sw_rels = db.get_relations("Stormweaver", limit=200)
            assert sw_rels is not None
            self.assertTrue(any(r["relation_type"] == "ascendancy_has_node" for r in sw_rels["outgoing"]))
            self.assertTrue(any(r["relation_type"] == "class_has_ascendancy" for r in sw_rels["incoming"]))

            # Anointable notable -> Distilled Emotions
            fat_rels = db.get_relations("Fast Acting Toxins", limit=200)
            assert fat_rels is not None
            anoint_links = [r for r in fat_rels["outgoing"] if r["relation_type"] == "anointed_with"]
            self.assertEqual(len(anoint_links), 3)
            self.assertTrue(all(r["target_entity_id"] is not None for r in anoint_links))

    def test_07_cli_commands_json_and_human(self) -> None:
        inv_data = inventory_pob2_sources(POB2_ROOT)
        self.assertEqual(inv_data["status"], "ok")

        cmds = [
            ["knowledge", "inventory", "--json"],
            ["knowledge", "status", "--db", str(self._fresh_db_path), "--json"],
            ["knowledge", "validate", "--db", str(self._fresh_db_path), "--json"],
            ["knowledge", "search", "Fireball", "--db", str(self._fresh_db_path), "--json"],
            ["knowledge", "inspect", "Fireball", "--db", str(self._fresh_db_path), "--no-raw", "--json"],
            ["knowledge", "relations", "Fireball", "--db", str(self._fresh_db_path), "--json"],
            ["knowledge", "diff", "--db", str(self._fresh_db_path), "--limit", "5", "--json"],
        ]
        for argv in cmds:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli_main(argv)
            self.assertEqual(rc, 0, msg=f"CLI failed for {argv}: {buf.getvalue()}")
            parsed = json.loads(buf.getvalue())
            self.assertIsInstance(parsed, dict)

        # Human output smoke test
        hbuf = io.StringIO()
        with contextlib.redirect_stdout(hbuf):
            rc = cli_main(["knowledge", "search", "Fireball", "--db", str(self._fresh_db_path), "--limit", "3"])
        self.assertEqual(rc, 0)
        self.assertIn("KNOWLEDGE SEARCH", hbuf.getvalue())
        self.assertIn("Fireball", hbuf.getvalue())

    @patch("exilemind.panel.subprocess.Popen")
    def test_08_panel_knowledge_endpoints_and_nonblocking_import(self, mock_popen) -> None:
        mock_popen.return_value.poll.return_value = None
        with tempfile.TemporaryDirectory() as td:
            ctrl = Controller(
                NightRunner(db_path=Path(td) / "research.db"),
                knowledge_db_path=self._fresh_db_path,
            )
            with serve(0) as server:
                server.controller = ctrl
                thread = threading.Thread(target=server.serve_forever)
                thread.start()
                try:
                    host, port = server.server_address
                    conn = HTTPConnection(host, port, timeout=5)

                    conn.request("GET", "/knowledge/status")
                    r1 = conn.getresponse()
                    self.assertEqual(r1.status, 200)
                    st_body = json.loads(r1.read())
                    self.assertTrue(st_body["db_exists"])
                    self.assertGreater(st_body["totals"]["active_entities"], 20000)

                    conn.request("GET", "/knowledge/search?q=Fireball&limit=5")
                    r2 = conn.getresponse()
                    self.assertEqual(r2.status, 200)
                    srch_body = json.loads(r2.read())
                    self.assertGreater(srch_body["count"], 0)
                    first_id = srch_body["results"][0]["entity_id"]

                    conn.request("GET", f"/knowledge/entity?id={first_id}")
                    r3 = conn.getresponse()
                    self.assertEqual(r3.status, 200)
                    ent_body = json.loads(r3.read())
                    self.assertEqual(ent_body["entity"]["entity_id"], first_id)
                    self.assertIn("outgoing", ent_body["relations"])

                    # Missing CSRF header -> 403
                    conn.request("POST", "/knowledge/import")
                    self.assertEqual(conn.getresponse().status, 403)
                    conn.close()

                    # Valid non-blocking background import trigger
                    conn2 = HTTPConnection(host, port, timeout=5)
                    hdrs = {"Origin": f"http://127.0.0.1:{port}", "X-Panel": "1"}
                    conn2.request("POST", "/knowledge/import", headers=hdrs)
                    r4 = conn2.getresponse()
                    self.assertEqual(r4.status, 200)
                    _ = r4.read()
                    mock_popen.assert_called_once()

                    # Duplicate import while running -> 409 Conflict
                    conn2.request("POST", "/knowledge/import", headers=hdrs)
                    r5 = conn2.getresponse()
                    self.assertEqual(r5.status, 409)
                    _ = r5.read()

                    # Experiment status remains completely responsive and unblocked!
                    conn2.request("GET", "/status")
                    r6 = conn2.getresponse()
                    self.assertEqual(r6.status, 200)
                    self.assertFalse(json.loads(r6.read())["busy"])
                    conn2.close()
                finally:
                    server.shutdown()
                    thread.join()


if __name__ == "__main__":
    unittest.main()
