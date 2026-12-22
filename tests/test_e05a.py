import base64
import hashlib
import json
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import Mock

from exilemind.characters import CharacterStore, decode_pob2_code, encode_pob2_code
from exilemind.characters.codec import MAX_XML_BYTES, load_import_payload
from exilemind.characters.metrics import extract_character_statistics
from exilemind.characters.parser import parse_character_xml
from exilemind.characters.service import dispatch

XML = (Path(__file__).parent / "fixtures/upstream_poe2_fireball.xml").read_text(encoding="utf8")


class CharacterTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.store = CharacterStore(self.root / "characters.db")
        self.addCleanup(self.store.close)

    def call(self, action, **args):
        return dispatch(self.store, dict(action=action, **args), self.root / "missing.db")

    def test_roundtrip(self):
        raw = "\ufeff" + XML.replace("\n", "\r\n")
        self.assertEqual(raw, decode_pob2_code(encode_pob2_code(raw)))
        c = self.call("import", source=raw, name="Test")["character"]
        cid = c["character_id"]
        self.assertEqual(c["original_sha256"], hashlib.sha256(raw.encode()).hexdigest())
        self.call("version", id=cid, source=XML.replace('level="65"', 'level="66"'))
        self.assertEqual(raw, self.call("export", id=cid, version=1)["content"])
        self.assertEqual(raw, self.store.get_version_xml(cid, 0)[2])
        diff = self.call("compare", id=cid, version=1, other=2)
        self.assertEqual(diff["right"]["identity"]["level"], 66)
        self.assertFalse(diff["metric_diffs"])
        path = self.root / "original.xml"
        path.write_bytes(raw.encode())
        with self.assertRaises(FileExistsError):
            self.store.export_character(cid, output_path=path)
        with self.assertRaises(ValueError):
            load_import_payload(str(path))

    def test_lifecycle(self):
        cid = self.call("import", source=encode_pob2_code(XML))["character"]["character_id"]
        other = self.call("duplicate", id=cid)["character"]["character_id"]
        self.assertNotEqual(cid, other)
        self.call("activate", id=other)
        self.assertEqual(other, self.store.get_active_character_id())
        self.call("preferences", id=other, preferences={"league": "test"})
        self.assertIsNone(self.store.get_character(cid)["preferences"]["league"])
        self.call("rename", id=other, name="Renamed")
        self.call("archive", id=other, archived=True)
        self.assertEqual(cid, self.store.get_active_character_id())
        with self.assertRaises(ValueError):
            self.call("delete", id=other, confirmed="false")
        self.assertEqual(1, len(self.call("delete", id=other, confirmed=True)["rows"]))

    def test_bad_payloads(self):
        stream = zlib.compress(XML.encode())
        for data in (stream[:-1], stream + b"x", zlib.compress(b"x" * (MAX_XML_BYTES + 1))):
            with self.assertRaises(ValueError):
                decode_pob2_code(base64.b64encode(data).decode())
        for xml in ("<!DOCTYPE x>" + XML, "<PathOfBuilding/>", "<PathOfBuilding2/>"):
            with self.assertRaises(ValueError):
                self.call("import", source=xml)

    def test_sets_and_groups(self):
        xml = """<PathOfBuilding2><Build mainSocketGroup="2"/>
        <Tree activeSpec="2"><Spec nodes="9"/><Spec nodes="2,3"><WeaponSet3 nodes="3"/></Spec></Tree>
        <Items activeItemSet="8"><ItemSet id="5"/><ItemSet id="8" weaponSet="3"/></Items>
        <Skills><Skill><Gem nameSpec="A"/></Skill><Skill><Gem nameSpec="B"/></Skill></Skills>
        </PathOfBuilding2>"""
        parsed = parse_character_xml(xml)
        self.assertEqual(3, parsed["loadouts"]["active_weapon_set"])
        self.assertEqual([3], parsed["passive_tree"]["weapon_set_3_nodes"])
        self.assertEqual(2, parsed["skills"]["resolved_main_socket_group"])
        cid = self.call("import", source=xml.replace('mainSocketGroup="2"', ''))["character"]["character_id"]
        with self.assertRaises(ValueError):
            self.call("analyze", id=cid)
        with self.assertRaises(ValueError):
            parse_character_xml(xml.replace('activeSpec="2"', 'activeSpec="5"'))

    def test_recovery(self):
        values = dict(ManaRegenRecovery=5, ManaLeechGainRate=4, ManaOnHitRate=3, ManaPerSecondCost=10)
        result = Mock(metrics={k: {"value": v} for k, v in values.items()},
                      build_summary={}, warnings=[], unsupported_mods=[])
        stats = extract_character_statistics(result)
        self.assertEqual(-1, stats["derived"]["resource_sustainability"]["mana_balance_while_casting"])
        self.assertIsNone(stats["flat"]["Life"]["value"])

    def test_real_measurement(self):
        cid = self.call("import", source=XML)["character"]["character_id"]
        measured = self.call("analyze", id=cid)["measurement"]
        json.dumps(measured, allow_nan=False)
        self.assertEqual("Fireball", measured["intelligence"]["skills"]["main_skill"]["name"])
        self.assertTrue(measured["intelligence"]["archetypes"])
        self.assertGreater(measured["stats"]["flat"]["CombinedDPS"]["value"], 0)
        for record in measured["stats"]["flat"].values():
            self.assertTrue({"name", "value", "unit", "source", "scenario"} <= record.keys())
        self.assertEqual(XML, self.store.get_version_xml(cid)[2])
        result = self.call("experiment", id=cid, version=1, slot=3, candidate="Considered Casting")
        character = result["character"]
        self.assertEqual(character["experiments_count"], 1)
        self.assertEqual(character["recommendations_count"], 1)
        recommendation = character["latest_recommendations"]["recommendations"][0]
        self.assertGreater(recommendation["gain_pct"], 0)
        self.assertGreater(recommendation["mana_cost_change_pct"], 0)
        self.assertEqual(XML, self.store.get_version_xml(cid)[2])
