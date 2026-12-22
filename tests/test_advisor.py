import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from exilemind.characters.advisor import candidates, diagnose, matching_paths, optimize


class AdvisorTests(unittest.TestCase):
    def setUp(self):
        self.info = {
            "selected_group": 7, "archetypes": [], "equipment_overview": {},
            "knowledge": {"support_hypotheses": ["Ice Bite I", "Cold Attunement"]},
            "skills": {"main_skill": {"name": "Ice Shot", "skill_types": ["Cold", "Attack"],
                                      "active_supports": [{"name": "Ice Bite I", "gem_index": 3}]}},
        }
        self.stats = {"offence": {}, "resources": {}, "defence": {"FireResist": {"value": 0}},
                      "unsupported_mods": ["partial"]}
        self.store = Mock()
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store.db_path = Path(temp.name) / "test.db"

    def run_advisor(self):
        optimize(self.store, "id", 1, "<copy/>", dict(intelligence=self.info, stats=self.stats, measurement_id=8))
        return self.store.save_recommendations.call_args.args[3:]

    def test_skill_and_resistance(self):
        self.assertEqual(candidates(self.info), ["Cold Attunement"])
        self.assertIn("ogień 0%", diagnose(self.info, self.stats)[0])
        self.assertEqual(matching_paths([{"stats": ["Speed with Lightning Skills"]}], ["Cold"]), [])

    @patch("exilemind.characters.advisor.run_support_optimization")
    def test_missing_knowledge_and_error(self, run):
        run.side_effect = RuntimeError("no winner")
        verified, report, suggestions = self.run_advisor()
        self.assertFalse(verified)
        self.assertTrue(report["failed"])
        self.assertFalse(suggestions)
        self.info["knowledge"] = None
        self.assertEqual(self.run_advisor()[1]["tested"], 0)
        run.assert_called_once()

    @patch("exilemind.characters.advisor.run_support_optimization")
    def test_partial_and_no_gain(self, run):
        row = dict(is_baseline=False, label="Cold Attunement", status="ok", metrics={"CombinedDPS": 110},
                   deltas_pct={"CombinedDPS": 10, "ManaPerSecondCost": None, "TotalEHP": 0})
        run.return_value = dict(baseline_gaps=["partial"], outcomes=[row], winner={"label": row["label"]})
        verified, report, suggestions = self.run_advisor()
        self.assertFalse(verified)
        self.assertEqual(report["tested"], 1)
        self.assertIsNone(suggestions[0]["mana"])
        row["deltas_pct"]["CombinedDPS"] = 0
        self.assertEqual(self.run_advisor()[2], [])
        row["status"] = "unsupported"
        row["rejection_reason"] = "new_unsupported_modifier"
        self.assertEqual(self.run_advisor()[1]["tested"], 0)
