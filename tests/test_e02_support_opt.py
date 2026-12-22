"""Unit and integration tests for Stage E02 (single-slot support gem comparison & negative validations)."""
from __future__ import annotations

import csv
import io
import json
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

from exilemind.__main__ import main as cli_main
from exilemind.adapter import EvaluationRequest, PoB2Adapter
from exilemind.gems import GemCatalog, extract_xml_socket_groups
from exilemind.optimizer import (
    CandidateOutcome,
    compute_pareto_nondominated,
    prevalidate_support_swap,
    relative_and_abs_delta,
)
from exilemind.paths import POB2_ROOT, UPSTREAM_EXAMPLE_XML


class SupportOptimizationUnitTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.catalog = GemCatalog.load_from_pob_src(POB2_ROOT / "src")
        cls.xml_text = UPSTREAM_EXAMPLE_XML.read_text(encoding="utf-8")
        cls.sockets = extract_xml_socket_groups(cls.xml_text)

    def test_catalog_and_prevalidation_rules(self) -> None:
        self.assertGreater(len(self.catalog.all_gems), 1000)
        self.assertTrue(len(self.catalog.source_sha256) == 64)

        # 1. Unknown gem rejected
        gem, reason, _ = prevalidate_support_swap(self.catalog, self.sockets, 1, 3, "NonExistentSupportXYZ")
        self.assertIsNone(gem)
        self.assertEqual(reason, "unknown_gem_id")

        # 2. Active skill in support slot rejected
        _, reason, _ = prevalidate_support_swap(self.catalog, self.sockets, 1, 3, "Leap Slam")
        self.assertEqual(reason, "not_a_support_gem")

        # 3. Overwriting active skill slot #1 rejected
        _, reason, _ = prevalidate_support_swap(self.catalog, self.sockets, 1, 1, "Considered Casting")
        self.assertEqual(reason, "target_slot_is_active_skill")

        # 4. Exact duplicate support rejected (Controlled Destruction is in slot #2)
        _, reason, _ = prevalidate_support_swap(self.catalog, self.sockets, 1, 3, "Controlled Destruction")
        self.assertEqual(reason, "duplicate_support_gem")

        # 5. Same gemFamily tier duplicate rejected (Efficiency II in slot #2 conflicts with Efficiency I in slot #3)
        _, reason, _ = prevalidate_support_swap(self.catalog, self.sockets, 1, 2, "Efficiency II")
        self.assertEqual(reason, "duplicate_support_family")

        # 6. Same gemFamily replacing its own slot #3 IS legal (Efficiency I -> Efficiency II in slot #3)
        gem_ok, reason_ok, _ = prevalidate_support_swap(self.catalog, self.sockets, 1, 3, "Efficiency II")
        self.assertIsNotNone(gem_ok)
        self.assertIsNone(reason_ok)

    def test_delta_and_pareto_logic(self) -> None:
        # Zero baseline returns None for percentage and exact absolute difference (RESEARCH_PROTOCOL.md pkt 5)
        pct, abs_d = relative_and_abs_delta(15.0, 0.0)
        self.assertIsNone(pct)
        self.assertEqual(abs_d, 15.0)

        pct2, abs_d2 = relative_and_abs_delta(150.0, 100.0)
        self.assertAlmostEqual(pct2, 50.0)
        self.assertAlmostEqual(abs_d2, 50.0)

        a = CandidateOutcome(
            candidate_label="HighDPS_HighMana",
            gem=None,
            is_baseline=False,
            precheck_rejected=False,
            status="ok",
            rejection_reason=None,
            error_detail="",
            metrics={"CombinedDPS": 250.0, "ManaPerSecondCost": 70.0, "TotalEHP": 800.0},
            deltas_pct={},
            deltas_abs={},
            warnings=[],
            wall_ms=1.0,
            export_xml_hash="h1",
        )
        b = CandidateOutcome(
            candidate_label="LowDPS_LowMana",
            gem=None,
            is_baseline=True,
            precheck_rejected=False,
            status="ok",
            rejection_reason=None,
            error_detail="",
            metrics={"CombinedDPS": 180.0, "ManaPerSecondCost": 40.0, "TotalEHP": 800.0},
            deltas_pct={},
            deltas_abs={},
            warnings=[],
            wall_ms=1.0,
            export_xml_hash="h2",
        )
        c = CandidateOutcome(
            candidate_label="StrictlyDominated",
            gem=None,
            is_baseline=False,
            precheck_rejected=False,
            status="ok",
            rejection_reason=None,
            error_detail="",
            metrics={"CombinedDPS": 170.0, "ManaPerSecondCost": 55.0, "TotalEHP": 800.0},
            deltas_pct={},
            deltas_abs={},
            warnings=[],
            wall_ms=1.0,
            export_xml_hash="h3",
        )
        compute_pareto_nondominated([a, b, c])
        self.assertTrue(a.pareto_nondominated)
        self.assertTrue(b.pareto_nondominated)
        self.assertFalse(c.pareto_nondominated)


class SupportOptimizationPoB2IntegrationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.adapter = PoB2Adapter(pob_root=POB2_ROOT)
        cls.catalog = GemCatalog.load_from_pob_src(POB2_ROOT / "src")
        cls.valid_xml = UPSTREAM_EXAMPLE_XML

    def test_negative_engine_rejections_incompatible_unsupported_and_unmet_req(self) -> None:
        # 1. Curse-only support ('Abiding Hex') on Fireball -> incompatible_skill_type
        abiding = self.catalog.resolve("Abiding Hex")
        self.assertIsNotNone(abiding)
        res_incomp = self.adapter.evaluate(
            EvaluationRequest(
                experiment_id="e02-neg-incomp",
                xml_path=self.valid_xml,
                changes=[{"type": "replace_support", "socket_group": 1, "gem_index": 3, "pob_gem_id": abiding.pob_id}],
                enforce_legality=True,
                enforce_requirements=True,
            )
        )
        self.assertEqual(res_incomp.status, "invalid")
        self.assertEqual(res_incomp.rejection_reason, "incompatible_skill_type")

        # 2. Support with unimplemented effect in PoB2 v0.27.0 ('Arcane Surge') -> status=unsupported
        arcane_surge = self.catalog.resolve("Arcane Surge")
        self.assertIsNotNone(arcane_surge)
        res_unsup = self.adapter.evaluate(
            EvaluationRequest(
                experiment_id="e02-neg-unsup",
                xml_path=self.valid_xml,
                changes=[{"type": "replace_support", "socket_group": 1, "gem_index": 3, "pob_gem_id": arcane_surge.pob_id}],
                enforce_legality=True,
                fail_on_unsupported=True,
            )
        )
        self.assertEqual(res_unsup.status, "unsupported")
        self.assertEqual(res_unsup.rejection_reason, "unsupported_effect")

        # 3. Unmet Intelligence requirement when +105 Int amulet mod is lowered to +5 Int -> unmet_requirements
        low_int_xml = self.valid_xml.read_text(encoding="utf-8").replace("+105 to Intelligence", "+5 to Intelligence", 1)
        considered = self.catalog.resolve("Considered Casting")
        res_unmet = self.adapter.evaluate(
            EvaluationRequest(
                experiment_id="e02-neg-unmet-int",
                xml_text=low_int_xml,
                changes=[{"type": "replace_support", "socket_group": 1, "gem_index": 3, "pob_gem_id": considered.pob_id}],
                enforce_legality=True,
                enforce_requirements=True,
            )
        )
        self.assertEqual(res_unmet.status, "invalid")
        self.assertEqual(res_unmet.rejection_reason, "unmet_requirements")

    def test_cli_optimize_support_end_to_end_and_reimport(self) -> None:
        with TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cli_main(
                    [
                        "optimize-support",
                        "--xml",
                        str(self.valid_xml),
                        "--skill-group",
                        "1",
                        "--slot-index",
                        "3",
                        "--candidates",
                        "Considered Casting,Fire Attunement,Brutality I,Controlled Destruction",
                        "--no-negative-controls",
                        "--output-dir",
                        str(out_dir),
                        "--json",
                    ]
                )
            self.assertEqual(rc, 0)
            data = json.loads(buf.getvalue())
            self.assertEqual(data["counts"]["legal_swaps_count"], 3)
            self.assertEqual(data["counts"]["rejected_count"], 1)
            self.assertIn("duplicate_support_gem", data["counts"]["rejections_by_reason"])
            self.assertTrue(data["winner"]["fresh_reimport_verified"])
            self.assertFalse(data["winner"]["baseline_wins"])
            self.assertGreater(data["winner"]["combined_dps"], 178.95)

            csv_file = out_dir / "e02_comparison.csv"
            md_file = out_dir / "e02_report.md"
            xml_file = out_dir / "e02_winner.xml"
            self.assertTrue(csv_file.is_file())
            self.assertTrue(md_file.is_file())
            self.assertTrue(xml_file.is_file())

            with csv_file.open("r", encoding="utf-8") as fh:
                rows = list(csv.DictReader(fh))
            self.assertEqual(len(rows), 5)  # 1 baseline + 3 legal + 1 duplicate rejected


if __name__ == "__main__":
    unittest.main()
