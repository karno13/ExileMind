"""Stage E03: Autonomous offline night runner, resume/stop coordinator, and report generator."""
from __future__ import annotations

import csv
import json
import os
import signal
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Protocol

from exilemind.adapter import EvaluationRequest, EvaluationResult, PoB2Adapter, sha256_bytes
from exilemind.db import LeasedJob, ResearchDatabase, canonical_job_key
from exilemind.characters.parser import parse_character_xml, select_main_group
from exilemind.gems import GemCatalog, extract_xml_socket_groups
from exilemind.optimizer import prevalidate_support_swap, relative_and_abs_delta
from exilemind.paths import LOCAL_REPORTS_DIR, POB2_ROOT, PROJECT_ROOT, RESEARCH_DB_PATH
from exilemind.win_runtime import OfflineNetworkGuard, PreventWindowsSleep, RuntimeControlFiles
from exilemind.worker import PersistentPoB2Worker, verify_aba_isolation


class EvaluatorProtocol(Protocol):
    def evaluate(self, req: EvaluationRequest) -> EvaluationResult: ...
    def close(self) -> None: ...


class _IsolatedEvaluatorWrapper:
    def __init__(self, adapter: PoB2Adapter) -> None:
        self._adapter = adapter

    def evaluate(self, req: EvaluationRequest) -> EvaluationResult:
        return self._adapter.evaluate(req)

    def close(self) -> None:
        pass


def load_profile_config() -> dict[str, Any]:
    cfg_path = PROJECT_ROOT / "config" / "profile.json"
    if cfg_path.is_file():
        return json.loads(cfg_path.read_text(encoding="utf-8"))
    return {"profile": "default", "runtime_seconds": 28800, "seed": 42, "workers": 1}


def build_candidate_plan(
    catalog: GemCatalog,
    xml_text: str,
    socket_group: int | None = None,
    slot_indices: list[int] | None = None,
    candidate_names: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Build deterministic list of unique single-slot support swap candidates (baseline first).

    Never includes duplicate no-op swaps. Pre-filters active skills and duplicate supports/families
    using pinned Gems.lua so night CPU budget is spent on genuine PoB2 candidates.
    """
    if socket_group is None:
        socket_group = select_main_group(parse_character_xml(xml_text)['skills'])
    all_sockets = extract_xml_socket_groups(xml_text)
    if slot_indices is None:
        slot_indices = []
        for s in all_sockets:
            if s.socket_group == socket_group and s.enabled:
                g = catalog.resolve_socketed(s)
                if g and g.is_support:
                    slot_indices.append(s.gem_index)
        if not slot_indices:
            slot_indices = [3]

    if candidate_names:
        pool_identifiers = [c.strip() for c in candidate_names if c.strip()]
    else:
        # Prioritize relevant tags first (spell/fire/projectile/aoe/utility), then remaining non-lineage supports,
        # sorted deterministically by (priority_tier, Tier, name) so even short runs test high-signal gems first!
        group_active = next(
            (catalog.resolve_socketed(s) for s in all_sockets if s.socket_group == socket_group and s.gem_index == 1),
            None,
        )
        active_tags = set(group_active.tags) if group_active else set()

        supports = catalog.support_gems(include_lineage=False)

        def _sort_key(g: GemEntry) -> tuple[int, int, str]:
            gem_tags = set(g.tags) - {"support", "strength", "dexterity", "intelligence"}
            if not gem_tags:
                relevance = 1  # Generic universal supports (e.g. Efficiency, Elemental Focus)
            elif gem_tags & active_tags:
                relevance = 0  # Direct tag overlap with main active skill (e.g. spell, fire, projectile, area)
            else:
                relevance = 2
            return (relevance, g.tier if g.tier > 0 else 99, g.name)

        pool_identifiers = [g.pob_id for g in sorted(supports, key=_sort_key)]

    plan: list[dict[str, Any]] = [
        {
            "candidate_label": "BASE",
            "is_baseline": True,
            "changes": [],
        }
    ]

    for slot_idx in slot_indices:
        base_slot = next(
            (s for s in all_sockets if s.socket_group == socket_group and s.gem_index == slot_idx),
            None,
        )
        if base_slot is None:
            continue
        base_gem = catalog.resolve_socketed(base_slot)

        for ident in pool_identifiers:
            gem_entry, pre_reason, _ = prevalidate_support_swap(
                catalog=catalog,
                all_sockets=all_sockets,
                socket_group=socket_group,
                slot_index=slot_idx,
                candidate_identifier=ident,
            )
            if pre_reason is not None or gem_entry is None:
                continue
            if base_gem and gem_entry.pob_id == base_gem.pob_id:
                continue

            plan.append(
                {
                    "candidate_label": f"G{socket_group}S{slot_idx}:{gem_entry.name}",
                    "is_baseline": False,
                    "changes": [
                        {
                            "type": "replace_support",
                            "socket_group": socket_group,
                            "gem_index": slot_idx,
                            "pob_gem_id": gem_entry.pob_id,
                            "level": gem_entry.natural_max_level or 1,
                            "quality": 0,
                        }
                    ],
                }
            )
    return plan


class NightRunner:
    """Single-coordinator SQLite research runner with monotonic budget, lease recovery, and offline guard."""

    def __init__(
        self,
        db_path: Path = RESEARCH_DB_PATH,
        pob_root: Path = POB2_ROOT,
        monotonic_fn: Callable[[], float] = time.monotonic,
        utc_epoch_fn: Callable[[], float] | None = None,
        evaluator_factory: Callable[[str], EvaluatorProtocol] | None = None,
        prevent_sleep: bool = True,
        enforce_offline_guard: bool = True,
    ) -> None:
        self.db_path = Path(db_path).resolve()
        self.pob_root = Path(pob_root).resolve()
        self._monotonic = monotonic_fn
        self._utc_epoch = utc_epoch_fn or (lambda: datetime.now(timezone.utc).timestamp())
        self._evaluator_factory = evaluator_factory
        self._prevent_sleep = prevent_sleep
        self._enforce_offline_guard = enforce_offline_guard
        self.controls = RuntimeControlFiles(self.db_path)

    def _assert_no_concurrent_runner(self) -> None:
        pid_info = self.controls.read_pid_info()
        if pid_info and pid_info.get("alive") and pid_info.get("pid") != os.getpid():
            raise RuntimeError(
                f"Another NightRunner is already active on {self.db_path} "
                f"(PID={pid_info.get('pid')}, run_id={pid_info.get('run_id')})."
            )

    def _default_evaluator(
        self,
        db: ResearchDatabase,
        run_id: str,
        xml_path: Path,
        requested_mode: str,
        first_change_sample: dict[str, Any] | None,
    ) -> tuple[EvaluatorProtocol, str]:
        adapter = PoB2Adapter(pob_root=self.pob_root)
        if requested_mode == "isolated":
            return _IsolatedEvaluatorWrapper(adapter), "isolated"

        # Per docs/ARCHITECTURE.md: switch to persistent worker only after A->B->A parity check!
        existing_ev = [
            e
            for e in db.get_evidence_for_run(run_id)
            if e["kind"] == "aba_isolation_check" and e["verification_status"] == "verified"
        ]
        if not existing_ev and first_change_sample is not None:
            aba = verify_aba_isolation(
                xml_path=xml_path,
                change_b=first_change_sample,
                pob_root=self.pob_root,
            )
            db.record_evidence(
                run_id=run_id,
                kind="aba_isolation_check",
                source="PersistentPoB2Worker vs PoB2Adapter",
                verification_status="verified" if aba["passed"] else "failed",
                details=aba,
            )
            if not aba["passed"]:
                if requested_mode == "persistent":
                    raise RuntimeError(f"Persistent worker A->B->A isolation check failed: {aba}")
                return _IsolatedEvaluatorWrapper(adapter), "isolated_fallback"

        return PersistentPoB2Worker(pob_root=self.pob_root), "persistent"

    def start_new_run(
        self,
        xml_path: Path,
        budget_seconds: float | None = None,
        socket_group: int | None = None,
        slot_indices: list[int] | None = None,
        candidate_names: list[str] | None = None,
        scenario: str = "as_is",
        seed: int | None = None,
        worker_mode: str = "auto",
        lease_seconds: float = 60.0,
        max_jobs: int | None = None,
        batch_enqueue_size: int = 40,
        job_timeout_seconds: float = 30.0,
        max_transient_retries: int = 2,
    ) -> dict[str, Any]:
        self._assert_no_concurrent_runner()
        self.controls.clear_stop()

        profile = load_profile_config()
        effective_budget = float(
            budget_seconds if budget_seconds is not None else profile.get("runtime_seconds", 28800)
        )
        effective_seed = int(seed if seed is not None else profile.get("seed", 42))

        xml_path = Path(xml_path).resolve()
        raw_bytes = xml_path.read_bytes()
        base_hash = sha256_bytes(raw_bytes)
        xml_text = raw_bytes.decode("utf-8")
        socket_group = select_main_group(parse_character_xml(xml_text)["skills"], socket_group)

        adapter = PoB2Adapter(pob_root=self.pob_root)
        pob_commit = adapter.detect_git_commit()
        catalog = GemCatalog.load_from_pob_src(self.pob_root / "src")
        data_version = "target_0_1_tree_1_0"

        plan = build_candidate_plan(
            catalog=catalog,
            xml_text=xml_text,
            socket_group=socket_group,
            slot_indices=slot_indices,
            candidate_names=candidate_names,
        )

        ts_str = datetime.fromtimestamp(self._utc_epoch(), tz=timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        run_id = f"RUN-{ts_str}-S{effective_seed}"
        gen_state = {
            "evaluation_group": socket_group,
            "socket_group": socket_group,
            "slot_indices": slot_indices,
            "candidate_names": candidate_names,
            "cursor": 0,
            "total_planned": len(plan),
            "batch_enqueue_size": batch_enqueue_size,
        }

        with ResearchDatabase(self.db_path, utc_epoch_fn=self._utc_epoch) as db:
            db.create_run(
                run_id=run_id,
                profile=profile,
                pob_version=catalog.pob_version,
                pob_commit=pob_commit,
                data_version=data_version,
                gems_sha256=catalog.source_sha256,
                base_xml_path=str(xml_path),
                base_xml_hash=base_hash,
                scenario=scenario,
                seed=effective_seed,
                budget_seconds=effective_budget,
                generator_state=gen_state,
                pid=os.getpid(),
                worker_mode=worker_mode,
            )
            db.record_evidence(
                run_id=run_id,
                kind="gems_catalog_manifest",
                source=str(catalog.source_path),
                verification_status="verified",
                details={
                    "sha256": catalog.source_sha256,
                    "total_gems": len(catalog.all_gems),
                    "total_planned_candidates": len(plan),
                },
            )

        return self._execute_loop(
            run_id=run_id,
            plan=plan,
            lease_seconds=lease_seconds,
            max_jobs=max_jobs,
            job_timeout_seconds=job_timeout_seconds,
            max_transient_retries=max_transient_retries,
        )

    def resume_run(
        self,
        run_id: str | None = None,
        lease_seconds: float = 60.0,
        max_jobs: int | None = None,
        job_timeout_seconds: float = 30.0,
        max_transient_retries: int = 2,
        force_recover_all_leases: bool = True,
    ) -> dict[str, Any]:
        self._assert_no_concurrent_runner()
        self.controls.clear_stop()

        with ResearchDatabase(self.db_path, utc_epoch_fn=self._utc_epoch) as db:
            run_row = db.get_latest_run(run_id)
            if run_row is None:
                raise RuntimeError(f"No existing run found in {self.db_path} to resume.")
            target_run_id = str(run_row["run_id"])
            xml_path = Path(run_row["base_xml_path"])
            gen_state = json.loads(run_row["generator_state_json"])
            catalog = GemCatalog.load_from_pob_src(self.pob_root / "src")
            plan = build_candidate_plan(
                catalog=catalog,
                xml_text=xml_path.read_text(encoding="utf-8"),
                socket_group=int(gen_state.get("socket_group", 1)),
                slot_indices=gen_state.get("slot_indices"),
                candidate_names=gen_state.get("candidate_names"),
            )
            if force_recover_all_leases:
                db.recover_expired_leases(force_all_for_run=target_run_id)
            else:
                db.recover_expired_leases()

        return self._execute_loop(
            run_id=target_run_id,
            plan=plan,
            lease_seconds=lease_seconds,
            max_jobs=max_jobs,
            job_timeout_seconds=job_timeout_seconds,
            max_transient_retries=max_transient_retries,
        )

    def _top_up_queue(
        self,
        db: ResearchDatabase,
        run_row: dict[str, Any],
        plan: list[dict[str, Any]],
        gen_state: dict[str, Any],
        max_transient_retries: int,
    ) -> int:
        cursor = int(gen_state.get("cursor", 0))
        batch_size = int(gen_state.get("batch_enqueue_size", 40))
        if cursor >= len(plan):
            return 0

        slice_end = min(len(plan), cursor + batch_size)
        specs: list[dict[str, Any]] = []
        for item in plan[cursor:slice_end]:
            ckey = canonical_job_key(
                pob_commit=str(run_row["pob_commit"]),
                data_version=str(run_row["data_version"]),
                base_xml_hash=str(run_row["base_xml_hash"]),
                scenario=str(run_row["scenario"]),
                changes=item["changes"],
            )
            specs.append(
                {
                    "canonical_key": ckey,
                    "candidate_label": item["candidate_label"],
                    "is_baseline": item["is_baseline"],
                    "payload": {
                        "changes": item["changes"],
                        "scenario": str(run_row["scenario"]),
                        "seed": int(run_row["seed"]),
                    },
                }
            )

        inserted, _ = db.enqueue_jobs(
            run_id=str(run_row["run_id"]),
            job_specs=specs,
            max_transient_retries=max_transient_retries,
        )
        gen_state["cursor"] = slice_end
        gen_state["total_planned"] = len(plan)
        db.update_run_progress(
            run_id=str(run_row["run_id"]),
            elapsed_seconds=float(run_row["elapsed_seconds"]),
            generator_state=gen_state,
        )
        return inserted

    def _execute_loop(
        self,
        run_id: str,
        plan: list[dict[str, Any]],
        lease_seconds: float,
        max_jobs: int | None,
        job_timeout_seconds: float,
        max_transient_retries: int,
    ) -> dict[str, Any]:
        log_path = self.controls.new_log_file(run_id)
        self.controls.write_pid(run_id=run_id, log_path=log_path)

        interrupted_by_signal = False
        prev_sigint = signal.getsignal(signal.SIGINT)

        def _on_sigint(signum: int, frame: Any) -> None:
            nonlocal interrupted_by_signal
            interrupted_by_signal = True

        try:
            signal.signal(signal.SIGINT, _on_sigint)
        except ValueError:
            pass  # Non-main thread in tests

        evaluator: EvaluatorProtocol | None = None
        processed_this_session = 0
        final_status = "running"

        try:
            with (
                OfflineNetworkGuard(enabled=self._enforce_offline_guard) as net_guard,
                PreventWindowsSleep(enabled=self._prevent_sleep) as sleep_guard,
                ResearchDatabase(self.db_path, utc_epoch_fn=self._utc_epoch) as db,
            ):
                run_row = db.get_latest_run(run_id)
                assert run_row is not None
                base_elapsed = float(run_row["elapsed_seconds"])
                budget_seconds = float(run_row["budget_seconds"])
                xml_path = Path(run_row["base_xml_path"])
                gen_state = json.loads(run_row["generator_state_json"])
                requested_worker_mode = str(run_row["worker_mode"])

                if base_elapsed >= budget_seconds:
                    final_status = "completed"
                    db.update_run_progress(
                        run_id=run_id,
                        elapsed_seconds=base_elapsed,
                        status=final_status,
                        finished=True,
                    )
                    return self.get_status(run_id=run_id)

                first_change = next((p["changes"][0] for p in plan if p["changes"]), None)
                if self._evaluator_factory is not None:
                    evaluator = self._evaluator_factory(requested_worker_mode)
                    actual_mode = requested_worker_mode
                else:
                    evaluator, actual_mode = self._default_evaluator(
                        db=db,
                        run_id=run_id,
                        xml_path=xml_path,
                        requested_mode=requested_worker_mode,
                        first_change_sample=first_change,
                    )

                db.update_run_progress(
                    run_id=run_id,
                    elapsed_seconds=base_elapsed,
                    status="running",
                    pid=os.getpid(),
                )
                db.record_evidence(
                    run_id=run_id,
                    kind="offline_and_power_guard",
                    source="NightRunner",
                    verification_status="verified",
                    details={
                        "offline_guard_enabled": self._enforce_offline_guard,
                        "prevent_windows_sleep_active": sleep_guard.active,
                        "worker_mode": actual_mode,
                    },
                )

                session_t0 = self._monotonic()
                lease_owner = f"pid-{os.getpid()}"

                while True:
                    now_elapsed = base_elapsed + max(0.0, self._monotonic() - session_t0)

                    if interrupted_by_signal or self.controls.is_stop_requested():
                        final_status = "stopped"
                        db.update_run_progress(
                            run_id=run_id,
                            elapsed_seconds=now_elapsed,
                            status=final_status,
                        )
                        self.controls.clear_stop()
                        break

                    if now_elapsed >= budget_seconds:
                        final_status = "completed"
                        db.update_run_progress(
                            run_id=run_id,
                            elapsed_seconds=now_elapsed,
                            status=final_status,
                            finished=True,
                        )
                        break

                    if max_jobs is not None and processed_this_session >= max_jobs:
                        final_status = "paused"
                        db.update_run_progress(
                            run_id=run_id,
                            elapsed_seconds=now_elapsed,
                            status=final_status,
                        )
                        break

                    db.recover_expired_leases()
                    counts = db.get_job_counts(run_id)
                    if counts["queued"] == 0 and int(gen_state.get("cursor", 0)) < len(plan):
                        run_row["elapsed_seconds"] = now_elapsed
                        self._top_up_queue(db, run_row, plan, gen_state, max_transient_retries)

                    leased: LeasedJob | None = db.claim_next_job(
                        lease_owner=lease_owner,
                        lease_seconds=lease_seconds,
                        run_id=run_id,
                    )
                    if leased is None:
                        # Queue is completely empty and generator is exhausted -> do NOT repeat jobs!
                        final_status = "exhausted"
                        db.update_run_progress(
                            run_id=run_id,
                            elapsed_seconds=now_elapsed,
                            status=final_status,
                            finished=True,
                        )
                        break

                    # Compute outside any SQLite transaction!
                    remaining_for_call = max(1.0, min(job_timeout_seconds, (budget_seconds - now_elapsed) + 15.0))
                    req = EvaluationRequest(
                        experiment_id=f"{run_id}-job-{leased.job_id}-try-{leased.attempts}",
                        xml_path=xml_path,
                        main_socket_group=gen_state.get("evaluation_group"),
                        scenario=str(leased.payload.get("scenario", "as_is")),
                        changes=list(leased.payload.get("changes", [])),
                        seed=int(leased.payload.get("seed", 42)),
                        enforce_legality=True,
                        enforce_requirements=True,
                        fail_on_unsupported=True,
                        timeout_seconds=remaining_for_call,
                    )
                    res = evaluator.evaluate(req)

                    after_elapsed = base_elapsed + max(0.0, self._monotonic() - session_t0)
                    db.complete_job(
                        leased=leased,
                        eval_status=res.status,
                        rejection_reason=res.rejection_reason,
                        metrics=res.metrics,
                        warnings=res.warnings,
                        export_xml_hash=res.export_xml_hash,
                        exported_xml=res.exported_xml,
                        wall_ms=res.timing["wall_ms"],
                        error_log=res.error_log,
                        run_elapsed_seconds=after_elapsed,
                    )
                    processed_this_session += 1

                if net_guard.blocked_attempts:
                    db.record_evidence(
                        run_id=run_id,
                        kind="blocked_network_attempts",
                        source="OfflineNetworkGuard",
                        verification_status="failed",
                        details={"attempts": net_guard.blocked_attempts},
                    )
        finally:
            if evaluator is not None:
                evaluator.close()
            self.controls.clear_pid_if_self()
            try:
                signal.signal(signal.SIGINT, prev_sigint)
            except ValueError:
                pass

        st = self.get_status(run_id=run_id)
        st["processed_this_session"] = processed_this_session
        return st

    def get_status(self, run_id: str | None = None) -> dict[str, Any]:
        pid_info = self.controls.read_pid_info()
        stop_pending = self.controls.is_stop_requested()
        if not self.db_path.is_file():
            return {
                "db_exists": False,
                "db_path": str(self.db_path),
                "active_process": pid_info,
                "stop_requested": stop_pending,
                "run": None,
                "jobs": {"queued": 0, "leased": 0, "done": 0, "invalid": 0, "unsupported": 0, "failed": 0, "total": 0},
                "best_variant": None,
                "baseline": None,
            }

        with ResearchDatabase(self.db_path, utc_epoch_fn=self._utc_epoch) as db:
            run_row = db.get_latest_run(run_id)
            if run_row is None:
                return {
                    "db_exists": True,
                    "db_path": str(self.db_path),
                    "active_process": pid_info,
                    "stop_requested": stop_pending,
                    "run": None,
                    "jobs": db.get_job_counts(),
                    "best_variant": None,
                    "baseline": None,
                }

            rid = str(run_row["run_id"])
            counts = db.get_job_counts(rid)
            results = db.get_results_for_run(rid)

        baseline_row = next((r for r in results if r["is_baseline"] and r["eval_status"] == "ok"), None)
        ok_rows = [r for r in results if r["eval_status"] == "ok" and r["combined_dps"] is not None]
        best_row = max(ok_rows, key=lambda r: float(r["combined_dps"])) if ok_rows else None

        best_summary = None
        if best_row is not None:
            base_dps = float(baseline_row["combined_dps"]) if (baseline_row and baseline_row["combined_dps"]) else None
            pct, _ = relative_and_abs_delta(float(best_row["combined_dps"]), base_dps)
            best_summary = {
                "candidate_label": best_row["candidate_label"],
                "is_baseline": bool(best_row["is_baseline"]),
                "combined_dps": round(float(best_row["combined_dps"]), 4),
                "delta_vs_base_pct": pct,
                "mana_per_sec": best_row["mana_per_sec"],
                "total_ehp": best_row["total_ehp"],
            }

        gen_state = json.loads(run_row["generator_state_json"])
        budget = float(run_row["budget_seconds"])
        elapsed = float(run_row["elapsed_seconds"])

        return {
            "db_exists": True,
            "db_path": str(self.db_path),
            "active_process": pid_info,
            "stop_requested": stop_pending,
            "run": {
                "run_id": rid,
                "status": run_row["status"],
                "pob_version": run_row["pob_version"],
                "pob_commit": run_row["pob_commit"],
                "scenario": run_row["scenario"],
                "seed": run_row["seed"],
                "worker_mode": run_row["worker_mode"],
                "budget_seconds": budget,
                "elapsed_seconds": round(elapsed, 3),
                "remaining_seconds": round(max(0.0, budget - elapsed), 3),
                "generator_cursor": gen_state.get("cursor", 0),
                "generator_total_planned": gen_state.get("total_planned", 0),
                "updated_utc": run_row["updated_utc"],
                "finished_utc": run_row["finished_utc"],
            },
            "jobs": counts,
            "baseline": (
                {
                    "candidate_label": baseline_row["candidate_label"],
                    "combined_dps": round(float(baseline_row["combined_dps"]), 4),
                    "mana_per_sec": baseline_row["mana_per_sec"],
                    "total_ehp": baseline_row["total_ehp"],
                }
                if baseline_row and baseline_row["combined_dps"] is not None
                else None
            ),
            "best_variant": best_summary,
        }

    def request_stop(self, wait_seconds: float = 0.0) -> dict[str, Any]:
        stop_file = self.controls.request_stop()
        pid_info = self.controls.read_pid_info()
        waited = 0.0
        if wait_seconds > 0 and pid_info and pid_info.get("alive"):
            deadline = time.monotonic() + wait_seconds
            while time.monotonic() < deadline:
                time.sleep(0.2)
                waited = round(wait_seconds - max(0.0, deadline - time.monotonic()), 2)
                cur = self.controls.read_pid_info()
                if not cur or not cur.get("alive"):
                    break
        after_info = self.controls.read_pid_info()
        if not after_info or not after_info.get("alive"):
            # No live process -> clean up stop marker immediately so next start isn't blocked
            self.controls.clear_stop()
        return {
            "stop_file": str(stop_file),
            "previous_process": pid_info,
            "still_running": bool(after_info and after_info.get("alive")),
            "waited_seconds": waited,
        }

    def generate_report(
        self,
        run_id: str | None = None,
        output_dir: Path = LOCAL_REPORTS_DIR,
    ) -> dict[str, Any]:
        if not self.db_path.is_file():
            raise RuntimeError(f"Research database does not exist yet: {self.db_path}")

        with ResearchDatabase(self.db_path, utc_epoch_fn=self._utc_epoch) as db:
            run_row = db.get_latest_run(run_id)
            if run_row is None:
                raise RuntimeError(f"No run found in {self.db_path}")
            rid = str(run_row["run_id"])
            counts = db.get_job_counts(rid)
            rows = db.get_results_for_run(rid)
            evidence = db.get_evidence_for_run(rid)

        output_dir = Path(output_dir).resolve()
        output_dir.mkdir(parents=True, exist_ok=True)
        csv_path = output_dir / "e03_night_results.csv"
        md_path = output_dir / "e03_night_report.md"
        best_xml_path = output_dir / "e03_best.xml"

        baseline = next((r for r in rows if r["is_baseline"] and r["eval_status"] == "ok"), None)
        base_dps = float(baseline["combined_dps"]) if (baseline and baseline["combined_dps"] is not None) else None
        base_mana = float(baseline["mana_per_sec"]) if (baseline and baseline["mana_per_sec"] is not None) else None

        ok_rows = [r for r in rows if r["eval_status"] == "ok" and r["combined_dps"] is not None]
        ok_sorted = sorted(
            ok_rows,
            key=lambda r: (float(r["combined_dps"]), -(float(r["mana_per_sec"] or 0.0))),
            reverse=True,
        )
        winner = ok_sorted[0] if ok_sorted else None

        if winner and winner.get("exported_xml"):
            best_xml_path.write_text(str(winner["exported_xml"]), encoding="utf-8")
        else:
            best_xml_path = None  # type: ignore[assignment]

        # Write CSV
        with csv_path.open("w", encoding="utf-8", newline="") as fh:
            writer = csv.DictWriter(
                fh,
                fieldnames=[
                    "job_id",
                    "candidate_label",
                    "is_baseline",
                    "job_status",
                    "attempts",
                    "eval_status",
                    "rejection_reason",
                    "combined_dps",
                    "combined_dps_pct_vs_base",
                    "total_dps",
                    "average_hit",
                    "speed",
                    "mana_cost",
                    "mana_per_sec",
                    "mana_per_sec_pct_vs_base",
                    "total_ehp",
                    "phys_max_hit",
                    "wall_ms",
                    "export_xml_hash",
                ],
            )
            writer.writeheader()
            for r in rows:
                dps_pct, _ = relative_and_abs_delta(
                    float(r["combined_dps"]) if r["combined_dps"] is not None else None,
                    base_dps,
                )
                mana_pct, _ = relative_and_abs_delta(
                    float(r["mana_per_sec"]) if r["mana_per_sec"] is not None else None,
                    base_mana,
                )
                writer.writerow(
                    {
                        "job_id": r["job_id"],
                        "candidate_label": r["candidate_label"],
                        "is_baseline": bool(r["is_baseline"]),
                        "job_status": r["job_status"],
                        "attempts": r["attempts"],
                        "eval_status": r["eval_status"],
                        "rejection_reason": r["rejection_reason"] or "",
                        "combined_dps": r["combined_dps"],
                        "combined_dps_pct_vs_base": dps_pct,
                        "total_dps": r["total_dps"],
                        "average_hit": r["average_hit"],
                        "speed": r["speed"],
                        "mana_cost": r["mana_cost"],
                        "mana_per_sec": r["mana_per_sec"],
                        "mana_per_sec_pct_vs_base": mana_pct,
                        "total_ehp": r["total_ehp"],
                        "phys_max_hit": r["phys_max_hit"],
                        "wall_ms": r["wall_ms"],
                        "export_xml_hash": r["export_xml_hash"] or "",
                    }
                )

        # Build Markdown summary
        top_lines = []
        for idx, r in enumerate(ok_sorted[:15], start=1):
            dps_pct, _ = relative_and_abs_delta(float(r["combined_dps"]), base_dps)
            mana_pct, _ = relative_and_abs_delta(
                float(r["mana_per_sec"]) if r["mana_per_sec"] is not None else None,
                base_mana,
            )
            dps_d_str = f"{dps_pct:+.2f}%" if dps_pct is not None else "—"
            mana_d_str = f"{mana_pct:+.2f}%" if mana_pct is not None else "—"
            top_lines.append(
                f"| {idx} | **{r['candidate_label']}** | `{float(r['combined_dps']):.2f}` ({dps_d_str}) | "
                f"`{float(r['average_hit'] or 0):.2f}` | `{float(r['speed'] or 0):.3f}` | "
                f"`{float(r['mana_per_sec'] or 0):.2f}/s` ({mana_d_str}) | `{float(r['total_ehp'] or 0):.2f}` | `{float(r['wall_ms'] or 0):.1f} ms` |"
            )

        rej_by_reason: dict[str, int] = {}
        for r in rows:
            if r["eval_status"] and r["eval_status"] != "ok":
                key = str(r["rejection_reason"] or r["eval_status"])
                rej_by_reason[key] = rej_by_reason.get(key, 0) + 1

        ev_lines = [
            f"- `{e['kind']}` (`{e['verification_status']}`, źródło: `{e['source']}`)"
            for e in evidence
        ]

        gen_state = json.loads(run_row["generator_state_json"])
        md_content = f"""# Raport Silnika Nocnego E03 (`{rid}`)

## 1. Podsumowanie serii (`local/research.sqlite3`)

- **Run ID:** `{rid}` | **Status:** **`{run_row['status']}`**
- **Wersja PoB2 / Commit:** `{run_row['pob_version']}` (`{run_row['pob_commit']}`)
- **Dane / `Gems.lua` SHA-256:** `{run_row['data_version']}` / `{run_row['gems_sha256']}`
- **Plik bazowy XML:** `{run_row['base_xml_path']}` (SHA-256: `{run_row['base_xml_hash']}`)
- **Scenariusz / Seed / Tryb workera:** `{run_row['scenario']}` / `seed={run_row['seed']}` / `{run_row['worker_mode']}`
- **Budżet czasu / Zużyty czas:** `{float(run_row['elapsed_seconds']):.2f} s` / `{float(run_row['budget_seconds']):.2f} s`
- **Postęp generatora:** `{gen_state.get('cursor', 0)} / {gen_state.get('total_planned', 0)}` unikatowych kandydatów
- **Zadania w SQLite:** `done={counts['done']}`, `queued={counts['queued']}`, `leased={counts['leased']}`, `unsupported={counts['unsupported']}`, `invalid={counts['invalid']}`, `failed={counts['failed']}` (łącznie `{counts['total']}`)
- **Odrzucenia wg przyczyny:** `{json.dumps(rej_by_reason)}`
- **Ostatni zapis UTC:** `{run_row['updated_utc']}`

## 2. Dowody weryfikacyjne (`evidence`)

{chr(10).join(ev_lines) if ev_lines else "- *(brak wpisów)*"}

## 3. Top 15 legalnych wariantów według `CombinedDPS` (względem `BASE`)

| # | Wariant | `CombinedDPS` (`Δ%`) | `AverageHit` | `Speed` (`/s`) | `Mana/s` (`Δ%`) | `TotalEHP` | Czas pomiaru |
|---|---|---|---|---|---|---|---|
{chr(10).join(top_lines) if top_lines else "| — | *(brak ukończonych pomiarów ok)* | — | — | — | — | — | — |"}

## 4. Artefakty wyjściowe

- **Pełna tabela CSV:** `{csv_path}`
- **Eksport XML najlepszego wariantu:** `{best_xml_path if best_xml_path else 'brak'}`
"""
        md_path.write_text(md_content, encoding="utf-8")

        return {
            "run_id": rid,
            "run_status": run_row["status"],
            "elapsed_seconds": round(float(run_row["elapsed_seconds"]), 3),
            "budget_seconds": float(run_row["budget_seconds"]),
            "jobs": counts,
            "rejections_by_reason": rej_by_reason,
            "winner_label": winner["candidate_label"] if winner else None,
            "winner_combined_dps": round(float(winner["combined_dps"]), 4) if winner else None,
            "baseline_combined_dps": round(base_dps, 4) if base_dps is not None else None,
            "report_md_path": str(md_path),
            "report_csv_path": str(csv_path),
            "best_xml_path": str(best_xml_path) if best_xml_path else None,
        }
