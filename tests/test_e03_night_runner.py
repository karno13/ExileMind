"""Unit and integration tests for Stage E03 (Night Runner, simulated clock, lease recovery, offline guard, CLI)."""
from __future__ import annotations

import io
import json
import socket
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Callable

from exilemind.__main__ import main as cli_main
from exilemind.adapter import CANONICAL_METRICS, EvaluationRequest, EvaluationResult, sha256_text
from exilemind.db import ResearchDatabase
from exilemind.paths import POB2_ROOT, UPSTREAM_EXAMPLE_XML
from exilemind.runner import NightRunner
from exilemind.win_runtime import OfflineNetworkGuard, PreventWindowsSleep


class FakeClock:
    def __init__(self, initial_epoch: float = 1_800_000_000.0) -> None:
        self.mono = 1000.0
        self.epoch = initial_epoch

    def advance(self, seconds: float) -> None:
        self.mono += seconds
        self.epoch += seconds

    def monotonic(self) -> float:
        return self.mono

    def utc_epoch(self) -> float:
        return self.epoch


class FakeEvaluator:
    """Deterministic fake evaluator advancing FakeClock without spawning PoB2 for simulated-clock tests."""

    def __init__(
        self,
        clock: FakeClock,
        step_seconds: float = 20.0,
        hook: Callable[[int, EvaluationRequest], tuple[str, str | None] | None] | None = None,
    ) -> None:
        self.clock = clock
        self.step_seconds = step_seconds
        self.hook = hook
        self.calls = 0
        self.closed = False

    def evaluate(self, req: EvaluationRequest) -> EvaluationResult:
        self.calls += 1
        self.clock.advance(self.step_seconds)

        status = "ok"
        rej = None
        if self.hook is not None:
            override = self.hook(self.calls, req)
            if override is not None:
                status, rej = override

        dps = 180.0 + (25.0 * len(req.changes)) + self.calls
        metrics: dict[str, dict[str, Any]] = {}
        for m in CANONICAL_METRICS:
            val: float | None = None
            if status == "ok":
                if m.pob_field == "CombinedDPS":
                    val = dps
                elif m.pob_field == "TotalDPS":
                    val = dps - 1.0
                elif m.pob_field == "AverageHit":
                    val = 200.0
                elif m.pob_field == "Speed":
                    val = 1.0
                elif m.pob_field == "ManaCost":
                    val = 50.0
                elif m.pob_field == "ManaPerSecondCost":
                    val = 50.0
                elif m.pob_field == "ManaRegenRecovery":
                    val = 37.2
                elif m.pob_field == "TotalEHP":
                    val = 820.0
                elif m.pob_field == "PhysicalMaximumHitTaken":
                    val = 1008.0
            metrics[m.pob_field] = {
                "value": val,
                "unit": m.unit,
                "pob_field": m.pob_field,
                "gui_label": m.gui_label,
                "category": m.category,
            }

        xml_out = "<PathOfBuilding2><Build level='65'/></PathOfBuilding2>" if status == "ok" else None
        return EvaluationResult(
            experiment_id=req.experiment_id,
            status=status,
            pob_version="0.27.0",
            pob_commit="fe64d19f40608af7595d4a737441c7651aa33e2f",
            data_version="target_0_1_tree_1_0",
            scenario=req.scenario,
            seed=req.seed,
            input_xml_hash="fake_in_hash",
            export_xml_hash=sha256_text(xml_out) if xml_out else None,
            build_summary={"class_name": "Sorceress"},
            metrics=metrics,
            unsupported_mods=[],
            warnings=[],
            timing={"wall_ms": self.step_seconds * 1000.0, "lua_boot_ms": 0.0, "lua_eval_ms": 10.0},
            error_log="" if status == "ok" else f"Simulated {status}",
            rejection_reason=rej,
            exported_xml=xml_out,
        )

    def close(self) -> None:
        self.closed = True


class NightRunnerSimulatedTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp_dir = Path(self._tmp.name)
        self.db_path = self.tmp_dir / "research_test.sqlite3"
        self.clock = FakeClock()

    def test_time_budget_and_resume_subtracts_elapsed_without_duplicates(self) -> None:
        fake_eval = FakeEvaluator(self.clock, step_seconds=25.0)
        runner = NightRunner(
            db_path=self.db_path,
            pob_root=POB2_ROOT,
            monotonic_fn=self.clock.monotonic,
            utc_epoch_fn=self.clock.utc_epoch,
            evaluator_factory=lambda _mode: fake_eval,
            prevent_sleep=False,
        )

        # Session 1: pause after 2 jobs (50s consumed out of 90s budget)
        st1 = runner.start_new_run(
            xml_path=UPSTREAM_EXAMPLE_XML,
            budget_seconds=90.0,
            slot_indices=[3],
            candidate_names=["Fire Attunement", "Considered Casting", "Rapid Casting I", "Efficiency II"],
            max_jobs=2,
        )
        self.assertEqual(st1["run"]["status"], "paused")
        self.assertAlmostEqual(st1["run"]["elapsed_seconds"], 50.0, places=2)
        self.assertAlmostEqual(st1["run"]["remaining_seconds"], 40.0, places=2)
        self.assertEqual(st1["jobs"]["done"], 2)
        self.assertTrue(fake_eval.closed)

        # Session 2: resume subtracts already consumed 50s -> after 2 more jobs (50s + 50s = 100s >= 90s), stops!
        st2 = runner.resume_run()
        self.assertEqual(st2["run"]["status"], "completed")
        self.assertAlmostEqual(st2["run"]["elapsed_seconds"], 100.0, places=2)
        self.assertEqual(st2["jobs"]["done"], 4)
        self.assertEqual(st2["jobs"]["queued"], 1)  # 5th job (BASE + 4 swaps = 5) left queued when budget hit

    def test_empty_queue_exhausted_never_repeats_measurements(self) -> None:
        fake_eval = FakeEvaluator(self.clock, step_seconds=2.0)
        runner = NightRunner(
            db_path=self.db_path,
            pob_root=POB2_ROOT,
            monotonic_fn=self.clock.monotonic,
            utc_epoch_fn=self.clock.utc_epoch,
            evaluator_factory=lambda _mode: fake_eval,
            prevent_sleep=False,
        )

        # Huge 8-hour budget (28800s) with only 1BASE + 2 swaps -> must finish at 6s as 'exhausted'!
        st = runner.start_new_run(
            xml_path=UPSTREAM_EXAMPLE_XML,
            budget_seconds=28800.0,
            slot_indices=[3],
            candidate_names=["Fire Attunement", "Considered Casting"],
        )
        self.assertEqual(st["run"]["status"], "exhausted")
        self.assertAlmostEqual(st["run"]["elapsed_seconds"], 6.0, places=2)
        self.assertEqual(st["jobs"]["done"], 3)
        self.assertEqual(fake_eval.calls, 3)

    def test_stop_signal_expired_lease_recovery_and_retry_rules(self) -> None:
        runner_ref: list[NightRunner] = []

        def _hook(call_no: int, req: EvaluationRequest) -> tuple[str, str | None] | None:
            # Call 1: BASE -> ok, and request stop right after BASE finishes!
            if call_no == 1:
                runner_ref[0].controls.request_stop("Unit test graceful stop")
                return ("ok", None)
            # Call 2 (after resume): validation failure -> MUST NOT retry!
            if call_no == 2:
                return ("invalid", "incompatible_skill_type")
            # Calls 3, 4, 5: transient timeout on 3rd job -> retried max 2 times (total 3 attempts) -> failed!
            if call_no in (3, 4, 5):
                return ("timeout", None)
            return ("ok", None)

        fake_eval = FakeEvaluator(self.clock, step_seconds=5.0, hook=_hook)
        runner = NightRunner(
            db_path=self.db_path,
            pob_root=POB2_ROOT,
            monotonic_fn=self.clock.monotonic,
            utc_epoch_fn=self.clock.utc_epoch,
            evaluator_factory=lambda _mode: fake_eval,
            prevent_sleep=False,
        )
        runner_ref.append(runner)

        st_stopped = runner.start_new_run(
            xml_path=UPSTREAM_EXAMPLE_XML,
            budget_seconds=500.0,
            slot_indices=[3],
            candidate_names=["Fire Attunement", "Considered Casting", "Efficiency II"],
        )
        self.assertEqual(st_stopped["run"]["status"], "stopped")
        self.assertEqual(st_stopped["jobs"]["done"], 1)

        # Simulate an orphaned crash lease on the next queued job with expired timestamp
        with ResearchDatabase(self.db_path, utc_epoch_fn=self.clock.utc_epoch) as db:
            leased = db.claim_next_job(lease_owner="crashed-pid-99999", lease_seconds=30.0)
            self.assertIsNotNone(leased)
        self.clock.advance(45.0)  # Lease is now expired

        # Resume without forcing run-wide recovery so time-based lease expiration itself is tested!
        st_resumed = runner.resume_run(force_recover_all_leases=False)
        self.assertEqual(st_resumed["run"]["status"], "exhausted")
        # Job 1 (BASE): done
        # Job 2 (orphaned lease -> recovered -> returned 'invalid'): invalid (0 retries after invalid!)
        # Job 3 (transient timeout): 3 total attempts (1 initial + 2 retries) -> failed!
        # Job 4: done!
        self.assertEqual(st_resumed["jobs"]["done"], 2)
        self.assertEqual(st_resumed["jobs"]["invalid"], 1)
        self.assertEqual(st_resumed["jobs"]["failed"], 1)

    def test_offline_guard_blocks_sockets_and_sleep_guard_safe(self) -> None:
        with PreventWindowsSleep(enabled=True), OfflineNetworkGuard(enabled=True) as guard:
            with self.assertRaises(RuntimeError):
                socket.create_connection(("example.com", 80), timeout=0.5)
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            try:
                with self.assertRaises(RuntimeError):
                    s.connect(("93.184.216.34", 80))
            finally:
                s.close()
            self.assertEqual(len(guard.blocked_attempts), 2)


class NightRunnerLiveCLITest(unittest.TestCase):
    def test_live_cli_run_status_stop_resume_report_and_aba_evidence(self) -> None:
        with TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            db_path = tmp_dir / "live_e03.sqlite3"
            out_dir = tmp_dir / "reports"

            # 1. Start live run capped at 2 jobs (triggers live A->B->A isolation check + PersistentPoB2Worker)
            buf_run = io.StringIO()
            with redirect_stdout(buf_run):
                rc1 = cli_main(
                    [
                        "run",
                        "--db",
                        str(db_path),
                        "--xml",
                        str(UPSTREAM_EXAMPLE_XML),
                        "--slot-index",
                        "3",
                        "--candidates",
                        "Fire Attunement,Considered Casting",
                        "--budget-seconds",
                        "120",
                        "--max-jobs",
                        "2",
                        "--json",
                    ]
                )
            self.assertEqual(rc1, 0)
            run_data = json.loads(buf_run.getvalue())
            self.assertEqual(run_data["run"]["status"], "paused")
            self.assertEqual(run_data["jobs"]["done"], 2)
            self.assertEqual(run_data["jobs"]["queued"], 1)

            # 2. Check status CLI
            buf_stat = io.StringIO()
            with redirect_stdout(buf_stat):
                rc2 = cli_main(["status", "--db", str(db_path), "--json"])
            self.assertEqual(rc2, 0)
            stat_data = json.loads(buf_stat.getvalue())
            self.assertEqual(stat_data["jobs"]["done"], 2)

            # 3. Check stop CLI (idempotent when paused)
            buf_stop = io.StringIO()
            with redirect_stdout(buf_stop):
                rc3 = cli_main(["stop", "--db", str(db_path), "--wait-seconds", "0", "--json"])
            self.assertEqual(rc3, 0)

            # 4. Resume CLI to finish remaining 3rd job
            buf_res = io.StringIO()
            with redirect_stdout(buf_res):
                rc4 = cli_main(["resume", "--db", str(db_path), "--json"])
            self.assertEqual(rc4, 0)
            res_data = json.loads(buf_res.getvalue())
            self.assertEqual(res_data["run"]["status"], "exhausted")
            self.assertEqual(res_data["jobs"]["done"], 3)

            # 5. Generate report via 'raport' alias
            buf_rep = io.StringIO()
            with redirect_stdout(buf_rep):
                rc5 = cli_main(["raport", "--db", str(db_path), "--output-dir", str(out_dir), "--json"])
            self.assertEqual(rc5, 0)
            rep_data = json.loads(buf_rep.getvalue())
            self.assertEqual(rep_data["winner_label"], "G1S3:Fire Attunement")
            self.assertAlmostEqual(rep_data["winner_combined_dps"], 224.0631, places=3)
            self.assertTrue(Path(rep_data["report_md_path"]).is_file())
            self.assertTrue(Path(rep_data["report_csv_path"]).is_file())
            self.assertTrue(Path(rep_data["best_xml_path"]).is_file())

            # Verify A->B->A isolation check was recorded as verified in SQLite evidence table!
            with ResearchDatabase(db_path) as db:
                ev = db.get_evidence_for_run(rep_data["run_id"])
            kinds = {e["kind"]: e["verification_status"] for e in ev}
            self.assertEqual(kinds.get("aba_isolation_check"), "verified")
            self.assertEqual(kinds.get("offline_and_power_guard"), "verified")


if __name__ == "__main__":
    unittest.main()
