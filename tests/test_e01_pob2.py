"""Unit and integration tests for Stage E01 (Python -> LuaJIT -> PoB2 headless bridge)."""
from __future__ import annotations

import io
import json
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

from exilemind.__main__ import main as cli_main
from exilemind.adapter import EvaluationRequest, PoB2Adapter
from exilemind.benchmark import percentile_nearest_rank
from exilemind.paths import POB2_ROOT, UPSTREAM_EXAMPLE_XML
from exilemind.reference import compare_with_reference


class PoB2BridgeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.adapter = PoB2Adapter(pob_root=POB2_ROOT)
        cls.valid_xml = UPSTREAM_EXAMPLE_XML

    def test_valid_xml_and_roundtrip_export(self) -> None:
        res = self.adapter.evaluate(
            EvaluationRequest(
                experiment_id="test-valid-01",
                xml_path=self.valid_xml,
            )
        )
        self.assertEqual(res.status, "ok", msg=res.error_log)
        self.assertEqual(res.pob_version, "0.27.0")
        self.assertEqual(res.build_summary.get("class_name"), "Sorceress")
        self.assertEqual(res.build_summary.get("ascendancy_name"), "Stormweaver")
        self.assertEqual(res.build_summary.get("active_skill_name"), "Fireball")
        self.assertEqual(res.unsupported_mods, [])
        self.assertEqual(res.warnings, [])

        total_dps = res.metric_value("TotalDPS")
        avg_hit = res.metric_value("AverageHit")
        life = res.metric_value("Life")
        spirit = res.metric_value("Spirit")
        intel = res.metric_value("Int")
        req_int = res.metric_value("ReqInt")

        self.assertIsNotNone(total_dps)
        self.assertIsNotNone(avg_hit)
        self.assertGreater(total_dps, 100.0)
        self.assertGreater(avg_hit, 100.0)
        # Ensure single-hit damage and DPS have distinct units/categories and are never mixed
        self.assertEqual(res.metrics["TotalDPS"]["unit"], "dps")
        self.assertEqual(res.metrics["AverageHit"]["unit"], "damage_per_hit")
        self.assertNotAlmostEqual(total_dps, avg_hit, places=2)
        self.assertGreater(life, 100.0)
        self.assertEqual(spirit, 100.0)
        self.assertGreaterEqual(intel, req_int)

        # Round-trip re-import of exported XML must yield identical metrics
        self.assertIsNotNone(res.exported_xml)
        res_reimport = self.adapter.evaluate(
            EvaluationRequest(
                experiment_id="test-valid-roundtrip",
                xml_text=res.exported_xml,
            )
        )
        self.assertEqual(res_reimport.status, "ok")
        self.assertAlmostEqual(res.metric_value("TotalDPS"), res_reimport.metric_value("TotalDPS"), places=6)
        self.assertAlmostEqual(res.metric_value("TotalEHP"), res_reimport.metric_value("TotalEHP"), places=6)

    def test_invalid_xml_malformed_and_wrong_root(self) -> None:
        malformed = self.adapter.evaluate(
            EvaluationRequest(
                experiment_id="test-bad-syntax",
                xml_text="<PathOfBuilding2><Build level='10'>",
            )
        )
        self.assertEqual(malformed.status, "invalid")
        self.assertTrue(len(malformed.error_log) > 0)
        self.assertIsNone(malformed.metric_value("TotalDPS"))

        poe1_root = self.adapter.evaluate(
            EvaluationRequest(
                experiment_id="test-poe1-root",
                xml_text="<PathOfBuilding><Build level='10' targetVersion='3_0'/></PathOfBuilding>",
            )
        )
        self.assertEqual(poe1_root.status, "invalid")
        self.assertIn("PathOfBuilding2", poe1_root.error_log)

    def test_unsupported_modifier_detected(self) -> None:
        raw_xml = self.valid_xml.read_text(encoding="utf-8")
        injected_xml = raw_xml.replace(
            "45% increased Spell Damage",
            "45% increased Spell Damage\n999% increased Imaginary Quantum Flux Damage",
            1,
        )
        res = self.adapter.evaluate(
            EvaluationRequest(
                experiment_id="test-unsupported-mod",
                xml_text=injected_xml,
                fail_on_unsupported=True,
            )
        )
        self.assertEqual(res.status, "unsupported")
        self.assertTrue(
            any("Imaginary Quantum Flux" in item for item in res.unsupported_mods),
            msg=f"Expected unsupported mod not found in {res.unsupported_mods}",
        )

    def test_missing_metrics_serialized_as_null(self) -> None:
        res = self.adapter.evaluate(
            EvaluationRequest(
                experiment_id="test-missing-metric",
                xml_path=self.valid_xml,
                extra_metrics=["NonExistentMetricFieldXYZ", "ReloadTime"],
            )
        )
        self.assertEqual(res.status, "ok")
        self.assertIn("NonExistentMetricFieldXYZ", res.metrics)
        self.assertIsNone(res.metrics["NonExistentMetricFieldXYZ"]["value"])
        # Fireball wand build has no crossbow ReloadTime -> must be null
        self.assertIsNone(res.metrics["ReloadTime"]["value"])

        serialized = json.dumps(res.to_dict())
        decoded = json.loads(serialized)
        self.assertIsNone(decoded["metrics"]["NonExistentMetricFieldXYZ"]["value"])
        self.assertIsNone(decoded["metrics"]["ReloadTime"]["value"])

    def test_timeout_enforced(self) -> None:
        res = self.adapter.evaluate(
            EvaluationRequest(
                experiment_id="test-timeout",
                xml_path=self.valid_xml,
                timeout_seconds=0.35,
                simulate_delay_ms=2000,
            )
        )
        self.assertEqual(res.status, "timeout")
        self.assertIn("timed out", res.error_log.lower())
        self.assertIsNone(res.metric_value("TotalDPS"))

    def test_reference_comparison_missing_and_matching(self) -> None:
        res = self.adapter.evaluate(
            EvaluationRequest(experiment_id="test-ref", xml_path=self.valid_xml)
        )
        with TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            missing_cmp = compare_with_reference(res, tmp_dir / "nonexistent_ref.md")
            self.assertEqual(missing_cmp["status"], "open_missing_reference")

            ref_file = tmp_dir / "reference.md"
            dps = res.metric_value("TotalDPS")
            life = res.metric_value("Life")
            ref_file.write_text(
                f"# GUI Ref\n- TotalDPS: {dps:.1f}\n- Life: {int(round(life))}\n",
                encoding="utf-8",
            )
            matched_cmp = compare_with_reference(res, ref_file)
            self.assertEqual(matched_cmp["status"], "matched")
            self.assertEqual(matched_cmp["compared_fields"], 2)

            ref_file.write_text("# GUI Ref\n- TotalDPS: 999999.9\n", encoding="utf-8")
            mismatch_cmp = compare_with_reference(res, ref_file)
            self.assertEqual(mismatch_cmp["status"], "mismatch")

    def test_cli_commands_doctor_evaluate_benchmark(self) -> None:
        # 1. doctor --json
        buf_doc = io.StringIO()
        with redirect_stdout(buf_doc):
            rc_doc = cli_main(["doctor", "--json"])
        self.assertEqual(rc_doc, 0)
        doc_data = json.loads(buf_doc.getvalue())
        self.assertEqual(doc_data["overall_status"], "ok")
        self.assertTrue(doc_data["vendor_pob2"]["upstream_tree_unmodified"])

        # 2. evaluate --repeats 1 --json
        buf_eval = io.StringIO()
        with redirect_stdout(buf_eval):
            rc_eval = cli_main(["evaluate", "--xml", str(self.valid_xml), "--repeats", "1", "--json"])
        self.assertEqual(rc_eval, 0)
        eval_data = json.loads(buf_eval.getvalue())
        self.assertEqual(eval_data["result"]["status"], "ok")

        # 3. benchmark --repeats 1 --trials 2 --no-report --json
        buf_bench = io.StringIO()
        with redirect_stdout(buf_bench):
            rc_bench = cli_main(
                [
                    "benchmark",
                    "--xml",
                    str(self.valid_xml),
                    "--repeats",
                    "1",
                    "--trials",
                    "2",
                    "--no-report",
                    "--json",
                ]
            )
        self.assertEqual(rc_bench, 0)
        bench_data = json.loads(buf_bench.getvalue())
        self.assertEqual(bench_data["benchmark_trials"]["success_count"], 2)
        self.assertEqual(bench_data["benchmark_trials"]["error_count"], 0)
        self.assertIsNotNone(bench_data["benchmark_trials"]["wall_ms"]["p95"])

    def test_percentile_helper(self) -> None:
        self.assertAlmostEqual(percentile_nearest_rank([10.0, 20.0, 30.0], 50.0), 20.0)
        self.assertAlmostEqual(percentile_nearest_rank([42.0], 95.0), 42.0)


if __name__ == "__main__":
    unittest.main()
