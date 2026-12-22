"""CLI entry point: `python -m exilemind {doctor,evaluate,benchmark,optimize-support,run,status,stop,resume,report}`."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from exilemind.adapter import EvaluationRequest, PoB2Adapter
from exilemind.benchmark import run_benchmark
from exilemind.doctor import format_doctor_human, run_doctor
from exilemind.knowledge.cli import register_knowledge_cli
from exilemind.optimizer import run_support_optimization
from exilemind.paths import (
    LOCAL_REPORTS_DIR,
    POB2_ROOT,
    PROJECT_ROOT,
    RESEARCH_DB_PATH,
    USER_REFERENCE_MD,
    resolve_default_xml,
)
from exilemind.reference import compare_with_reference, write_gui_verification_instructions
from exilemind.runner import NightRunner
from exilemind.win_runtime import RuntimeControlFiles, spawn_detached_console


def _cmd_doctor(args: argparse.Namespace) -> int:
    report = run_doctor(pob_root=Path(args.pob_root))
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(format_doctor_human(report))
    return 0 if report["overall_status"] == "ok" else 1


def _cmd_evaluate(args: argparse.Namespace) -> int:
    xml_path, source_kind = resolve_default_xml(args.xml)
    adapter = PoB2Adapter(pob_root=Path(args.pob_root))

    results = []
    for idx in range(1, args.repeats + 1):
        res = adapter.evaluate(
            EvaluationRequest(
                experiment_id=f"cli-eval-{idx:02d}",
                xml_path=xml_path,
                main_skill=args.main_skill,
                main_socket_group=args.skill_group,
                scenario=args.scenario,
                timeout_seconds=args.timeout,
                fail_on_unsupported=not args.allow_unsupported,
            )
        )
        results.append(res)

    primary = results[0]
    export_hashes = {r.export_xml_hash for r in results}
    metric_snapshots = {
        json.dumps({k: v["value"] for k, v in sorted(r.metrics.items())}, sort_keys=True)
        for r in results
    }
    deterministic = len(metric_snapshots) == 1 and len(export_hashes) == 1

    if args.export_xml and primary.exported_xml:
        out_path = Path(args.export_xml)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(primary.exported_xml, encoding="utf-8")

    ref_path = Path(args.reference) if args.reference else USER_REFERENCE_MD
    ref_comparison = compare_with_reference(primary, reference_path=ref_path)
    instructions_path: str | None = None
    if primary.status == "ok" and ref_comparison["status"].startswith("open_"):
        written = write_gui_verification_instructions(primary, xml_path=xml_path)
        instructions_path = str(written)

    if args.json:
        payload = {
            "fixture_path": str(xml_path),
            "fixture_source": source_kind,
            "repeats": args.repeats,
            "deterministic_across_repeats": deterministic,
            "result": primary.to_dict(include_exported_xml=False),
            "reference_comparison": ref_comparison,
            "gui_instructions_path": instructions_path,
        }
        print(json.dumps(payload, indent=2))
    else:
        bs = primary.build_summary
        print(
            f"EVALUATE | status={primary.status.upper()} | PoB2={primary.pob_version} "
            f"({primary.pob_commit[:12]}) | source={source_kind}"
        )
        if primary.status in ("ok", "unsupported"):
            print(
                f"- Build: {bs.get('class_name')}/{bs.get('ascendancy_name')} lvl={bs.get('character_level')} | "
                f"tree={bs.get('tree_version')} nodes={bs.get('allocated_nodes')} | "
                f"skill=#{bs.get('main_socket_group')} ({bs.get('active_skill_name')})"
            )
            key_fields = (
                "TotalDPS",
                "CombinedDPS",
                "FullDPS",
                "AverageHit",
                "Speed",
                "ManaCost",
                "ManaRegenRecovery",
                "Life",
                "Mana",
                "Spirit",
                "SpiritUnreserved",
                "TotalEHP",
                "PhysicalMaximumHitTaken",
            )
            parts = []
            for f in key_fields:
                val = primary.metric_value(f)
                parts.append(f"{f}={'null' if val is None else f'{val:.2f}'}")
            print("- Metrics: " + " | ".join(parts))
            print(
                f"- Repeatability ({args.repeats}x): deterministic={deterministic} | "
                f"wall={primary.timing['wall_ms']:.1f} ms "
                f"(boot={primary.timing['lua_boot_ms']:.1f} ms, eval={primary.timing['lua_eval_ms']:.1f} ms)"
            )
        else:
            print(f"- Error: {primary.error_log}")

        if primary.warnings:
            print(f"- Warnings ({len(primary.warnings)}): " + "; ".join(primary.warnings))
        print(
            f"- GUI Reference: {ref_comparison['status']}"
            + (f" -> see {instructions_path}" if instructions_path else "")
        )

    return 0 if primary.status == "ok" else 2


def _cmd_benchmark(args: argparse.Namespace) -> int:
    if args.repeats < 1 or args.trials < 1:
        print("Error: --repeats and --trials must be >= 1", file=sys.stderr)
        return 64
    xml_path, source_kind = resolve_default_xml(args.xml)
    adapter = PoB2Adapter(pob_root=Path(args.pob_root))
    summary = run_benchmark(
        adapter=adapter,
        xml_path=xml_path,
        fixture_source=source_kind,
        repeats=args.repeats,
        trials=args.trials,
        scenario=args.scenario,
        timeout_seconds=args.timeout,
        write_reports=not args.no_report,
    )
    if args.json:
        print(json.dumps(summary, indent=2))
    else:
        rep = summary["repeats_check"]
        tr = summary["benchmark_trials"]
        w = tr["wall_ms"]
        e = tr["lua_eval_ms"]
        print(
            f"BENCHMARK | repeats={rep['count']} (deterministic={rep['deterministic']}) | "
            f"trials={tr['count']} (ok={tr['success_count']}, errors={tr['error_count']})"
        )
        print(
            f"- Startup (cold run #1): wall={rep['cold_startup_wall_ms']} ms | lua_boot={rep['cold_lua_boot_ms']} ms"
        )
        print(
            f"- Process wall_ms ({tr['count']} trials): median={w['median']} ms | p95={w['p95']} ms | "
            f"min={w['min']} ms | max={w['max']} ms"
        )
        print(
            f"- In-Lua eval_ms  ({tr['count']} trials): median={e['median']} ms | p95={e['p95']} ms"
        )
        if summary.get("report_md_path"):
            print(f"- Report saved: {summary['report_md_path']} and {summary['report_json_path']}")
    return 0 if summary["benchmark_trials"]["error_count"] == 0 else 2


def _cmd_optimize_support(args: argparse.Namespace) -> int:
    xml_path, source_kind = resolve_default_xml(args.xml)
    adapter = PoB2Adapter(pob_root=Path(args.pob_root))
    candidates = [c.strip() for c in args.candidates.split(",") if c.strip()] if args.candidates else None
    out_dir = Path(args.output_dir) if args.output_dir else LOCAL_REPORTS_DIR

    summary = run_support_optimization(
        adapter=adapter,
        xml_path=xml_path,
        fixture_source=source_kind,
        socket_group=args.skill_group,
        slot_index=args.slot_index,
        candidate_names=candidates,
        include_negative_controls=not args.no_negative_controls,
        scenario=args.scenario,
        seed=args.seed,
        timeout_seconds=args.timeout,
        output_dir=out_dir,
        write_outputs=not args.no_report,
    )
    if args.json:
        print(json.dumps(summary, indent=2))
    else:
        ts = summary["target_slot"]
        win = summary["winner"]
        cnt = summary["counts"]
        print(
            f"OPTIMIZE-SUPPORT | PoB2={summary['pob_version']} ({summary['pob_commit'][:12]}) | "
            f"skill=#{ts['socket_group']} ({ts['active_skill']}) slot=#{ts['slot_index']} (base={ts['baseline_gem']})"
        )
        print(
            f"- Evaluated: total={cnt['total_evaluated_entries']} | legal_swaps={cnt['legal_swaps_count']} | "
            f"rejected={cnt['rejected_count']} {cnt['rejections_by_reason']}"
        )
        if win["baseline_wins"]:
            print(f"- Winner: BASELINE WINS ({win['label']}) | CombinedDPS={win['combined_dps']:.2f}")
        else:
            print(
                f"- Winner: {win['label']} | CombinedDPS={win['combined_dps']:.2f} "
                f"({win['combined_dps_delta_pct']:+.2f}% vs base) | "
                f"Mana/s={win['mana_per_sec_cost']:.2f} ({win['mana_per_sec_delta_pct']:+.2f}%) | "
                f"fresh_reimport_verified={win['fresh_reimport_verified']}"
            )
        print("- Pareto non-dominated: " + ", ".join(summary["pareto_frontier"]))
        if summary.get("report_md_path"):
            print(
                f"- Artifacts: CSV={summary['report_csv_path']} | MD={summary['report_md_path']} | "
                f"XML={win['winner_xml_path']}"
            )
    return 0


def _format_status_human(st: dict) -> str:
    if not st["db_exists"] or st["run"] is None:
        return f"STATUS | db={st['db_path']} | brak zarejestrowanych serii (active_process={st['active_process']})"
    r = st["run"]
    j = st["jobs"]
    pid_info = st["active_process"]
    pid_str = f"PID={pid_info['pid']} (alive={pid_info['alive']})" if pid_info else "brak aktywnego PID"
    lines = [
        f"STATUS | run_id={r['run_id']} | state={r['status'].upper()} | {pid_str} | stop_pending={st['stop_requested']}",
        f"- Time: elapsed={r['elapsed_seconds']:.2f}s / budget={r['budget_seconds']:.2f}s "
        f"(remaining={r['remaining_seconds']:.2f}s) | worker={r['worker_mode']}",
        f"- Queue: done={j['done']} | queued={j['queued']} | leased={j['leased']} | "
        f"unsupported={j['unsupported']} | invalid={j['invalid']} | failed={j['failed']} | total={j['total']} "
        f"(generator={r['generator_cursor']}/{r['generator_total_planned']})",
    ]
    if st.get("best_variant"):
        bv = st["best_variant"]
        d_str = f" ({bv['delta_vs_base_pct']:+.2f}% vs base)" if bv.get("delta_vs_base_pct") is not None else ""
        lines.append(f"- Best so far: {bv['candidate_label']} | CombinedDPS={bv['combined_dps']:.2f}{d_str}")
    return "\n".join(lines)


def _cmd_run(args: argparse.Namespace) -> int:
    db_path = Path(args.db).resolve()
    xml_path, _ = resolve_default_xml(args.xml)

    if args.spawn_window:
        fwd = [
            "--pob-root",
            str(args.pob_root),
            "run",
            "--db",
            str(db_path),
            "--xml",
            str(xml_path),
            *(["--skill-group", str(args.skill_group)] if args.skill_group is not None else []),
            "--scenario",
            str(args.scenario),
            "--worker-mode",
            str(args.worker_mode),
            "--lease-seconds",
            str(args.lease_seconds),
        ]
        if args.budget_seconds is not None:
            fwd.extend(["--budget-seconds", str(args.budget_seconds)])
        if args.slot_index is not None:
            fwd.extend(["--slot-index", str(args.slot_index)])
        if args.max_jobs is not None:
            fwd.extend(["--max-jobs", str(args.max_jobs)])
        if args.candidates is not None:
            fwd.extend(["--candidates", str(args.candidates)])
        ctrl = RuntimeControlFiles(db_path)
        log_path = ctrl.new_log_file("detached_spawn")
        child_pid = spawn_detached_console(fwd, cwd=PROJECT_ROOT, log_path=log_path)
        out = {"spawned_detached": True, "pid": child_pid, "db_path": str(db_path)}
        if args.json:
            print(json.dumps(out, indent=2))
        else:
            print(f"RUN | Uruchomiono w osobnym oknie terminala Windows (PID={child_pid}) | db={db_path}")
        return 0

    runner = NightRunner(db_path=db_path, pob_root=Path(args.pob_root))
    slots = [args.slot_index] if args.slot_index is not None else None
    cands = [c.strip() for c in args.candidates.split(",") if c.strip()] if args.candidates else None
    st = runner.start_new_run(
        xml_path=xml_path,
        budget_seconds=args.budget_seconds,
        socket_group=args.skill_group,
        slot_indices=slots,
        candidate_names=cands,
        scenario=args.scenario,
        seed=args.seed,
        worker_mode=args.worker_mode,
        lease_seconds=args.lease_seconds,
        max_jobs=args.max_jobs,
    )
    if args.json:
        print(json.dumps(st, indent=2))
    else:
        print(_format_status_human(st))
    return 0


def _cmd_status(args: argparse.Namespace) -> int:
    runner = NightRunner(db_path=Path(args.db), pob_root=Path(args.pob_root))
    st = runner.get_status(run_id=args.run_id)
    if args.json:
        print(json.dumps(st, indent=2))
    else:
        print(_format_status_human(st))
    return 0


def _cmd_stop(args: argparse.Namespace) -> int:
    runner = NightRunner(db_path=Path(args.db), pob_root=Path(args.pob_root))
    res = runner.request_stop(wait_seconds=args.wait_seconds)
    if args.json:
        print(json.dumps(res, indent=2))
    else:
        print(
            f"STOP | stop_file={res['stop_file']} | still_running={res['still_running']} "
            f"| waited={res['waited_seconds']}s"
        )
    return 0


def _cmd_resume(args: argparse.Namespace) -> int:
    db_path = Path(args.db).resolve()
    if args.spawn_window:
        fwd = [
            "--pob-root",
            str(args.pob_root),
            "resume",
            "--db",
            str(db_path),
            "--lease-seconds",
            str(args.lease_seconds),
        ]
        if args.run_id:
            fwd.extend(["--run-id", str(args.run_id)])
        if args.max_jobs is not None:
            fwd.extend(["--max-jobs", str(args.max_jobs)])
        ctrl = RuntimeControlFiles(db_path)
        log_path = ctrl.new_log_file("detached_resume")
        child_pid = spawn_detached_console(fwd, cwd=PROJECT_ROOT, log_path=log_path)
        if args.json:
            print(json.dumps({"spawned_detached": True, "pid": child_pid, "db_path": str(db_path)}, indent=2))
        else:
            print(f"RESUME | Wznowiono w osobnym oknie terminala Windows (PID={child_pid}) | db={db_path}")
        return 0

    runner = NightRunner(db_path=db_path, pob_root=Path(args.pob_root))
    st = runner.resume_run(
        run_id=args.run_id,
        lease_seconds=args.lease_seconds,
        max_jobs=args.max_jobs,
    )
    if args.json:
        print(json.dumps(st, indent=2))
    else:
        print(_format_status_human(st))
    return 0


def _cmd_report(args: argparse.Namespace) -> int:
    runner = NightRunner(db_path=Path(args.db), pob_root=Path(args.pob_root))
    out_dir = Path(args.output_dir) if args.output_dir else LOCAL_REPORTS_DIR
    summary = runner.generate_report(run_id=args.run_id, output_dir=out_dir)
    if args.json:
        print(json.dumps(summary, indent=2))
    else:
        print(
            f"REPORT | run_id={summary['run_id']} | status={summary['run_status']} | "
            f"elapsed={summary['elapsed_seconds']}s / {summary['budget_seconds']}s | "
            f"done={summary['jobs']['done']}/{summary['jobs']['total']}"
        )
        print(
            f"- Winner: {summary['winner_label']} | CombinedDPS={summary['winner_combined_dps']} "
            f"(baseline={summary['baseline_combined_dps']})"
        )
        print(
            f"- Files: MD={summary['report_md_path']} | CSV={summary['report_csv_path']} | "
            f"XML={summary['best_xml_path']}"
        )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m exilemind")
    parser.add_argument("--pob-root", default=str(POB2_ROOT), help="Path to pinned PathOfBuilding-PoE2 root")
    sub = parser.add_subparsers(dest="command", required=True)

    p_doc = sub.add_parser("doctor", help="Inspect Windows environment, LuaJIT DLLs, and PoB2 bridge")
    p_doc.add_argument("--json", action="store_true", help="Emit JSON output")
    p_doc.set_defaults(func=_cmd_doctor)

    p_eval = sub.add_parser("evaluate", help="Evaluate one PoB2 XML build")
    p_eval.add_argument("--xml", default=None, help="Path to PoB2 XML (defaults to local/fixtures/base.xml or upstream fixture)")
    p_eval.add_argument("--main-skill", default=None, help="Optional main active skill name to select")
    p_eval.add_argument("--skill-group", type=int, default=None, help="Optional 1-based mainSocketGroup index")
    p_eval.add_argument("--scenario", default="as_is", choices=["as_is", "mapping", "boss_sustained", "burst"])
    p_eval.add_argument("--repeats", type=int, default=3, help="Number of isolated repetitions (default: 3)")
    p_eval.add_argument("--timeout", type=float, default=30.0, help="Per-process timeout in seconds")
    p_eval.add_argument("--allow-unsupported", action="store_true", help="Keep status=ok even when unsupported mods exist")
    p_eval.add_argument("--export-xml", default=None, help="Optional path to save canonical re-exported XML")
    p_eval.add_argument("--reference", default=None, help="Optional path to reference.md")
    p_eval.add_argument("--json", action="store_true", help="Emit JSON output")
    p_eval.set_defaults(func=_cmd_evaluate)

    p_bench = sub.add_parser("benchmark", help="Measure repeatability (3x) and latency distribution (30x)")
    p_bench.add_argument("--xml", default=None, help="Path to PoB2 XML")
    p_bench.add_argument("--repeats", type=int, default=3, help="Initial determinism check repetitions (default: 3)")
    p_bench.add_argument("--trials", type=int, default=30, help="Number of timed trials (default: 30)")
    p_bench.add_argument("--scenario", default="as_is", choices=["as_is", "mapping", "boss_sustained", "burst"])
    p_bench.add_argument("--timeout", type=float, default=30.0, help="Per-process timeout in seconds")
    p_bench.add_argument("--no-report", action="store_true", help="Do not write report files to local/reports/")
    p_bench.add_argument("--json", action="store_true", help="Emit JSON output")
    p_bench.set_defaults(func=_cmd_benchmark)

    p_opt = sub.add_parser(
        "optimize-support",
        help="Stage E02: freeze build and compare legal single-slot support gem swaps against baseline",
    )
    p_opt.add_argument("--xml", default=None, help="Path to PoB2 XML")
    p_opt.add_argument("--skill-group", type=int, default=None, help="Override PoB2 mainSocketGroup")
    p_opt.add_argument("--slot-index", type=int, default=3, help="1-based gem slot index to vary (default: 3)")
    p_opt.add_argument(
        "--candidates",
        default=None,
        help="Optional comma-separated list of candidate support gem names or IDs",
    )
    p_opt.add_argument(
        "--no-negative-controls",
        action="store_true",
        help="Skip built-in negative control checks (duplicates, unsupported, incompatible)",
    )
    p_opt.add_argument("--scenario", default="as_is", choices=["as_is", "mapping", "boss_sustained", "burst"])
    p_opt.add_argument("--seed", type=int, default=42, help="Experiment seed (default: 42)")
    p_opt.add_argument("--timeout", type=float, default=30.0, help="Per-process timeout in seconds")
    p_opt.add_argument("--output-dir", default=None, help="Directory for CSV, Markdown report, and winner XML")
    p_opt.add_argument("--no-report", action="store_true", help="Do not write output files")
    p_opt.add_argument("--json", action="store_true", help="Emit JSON summary")
    p_opt.set_defaults(func=_cmd_optimize_support)

    p_run = sub.add_parser("run", help="Stage E03: start autonomous offline research run in local/research.sqlite3")
    p_run.add_argument("--db", default=str(RESEARCH_DB_PATH), help="Path to SQLite research DB")
    p_run.add_argument("--xml", default=None, help="Path to base PoB2 XML")
    p_run.add_argument("--budget-seconds", type=float, default=None, help="Monotonic time budget in seconds")
    p_run.add_argument("--skill-group", type=int, default=None, help="Override PoB2 mainSocketGroup")
    p_run.add_argument("--slot-index", type=int, default=None, help="Optional single support slot index (default: all support slots in group)")
    p_run.add_argument("--candidates", default=None, help="Optional comma-separated candidate gem names/IDs")
    p_run.add_argument("--scenario", default="as_is", choices=["as_is", "mapping", "boss_sustained", "burst"])
    p_run.add_argument("--seed", type=int, default=None, help="Optional seed override")
    p_run.add_argument("--worker-mode", default="auto", choices=["auto", "persistent", "isolated"])
    p_run.add_argument("--lease-seconds", type=float, default=60.0, help="Job lease TTL in seconds")
    p_run.add_argument("--max-jobs", type=int, default=None, help="Optional cap on jobs processed in this session")
    p_run.add_argument("--spawn-window", action="store_true", help="Start in a separate Windows console outside VS Code")
    p_run.add_argument("--json", action="store_true", help="Emit JSON output")
    p_run.set_defaults(func=_cmd_run)

    p_stat = sub.add_parser("status", help="Stage E03: show live status of research queue and active PID")
    p_stat.add_argument("--db", default=str(RESEARCH_DB_PATH), help="Path to SQLite research DB")
    p_stat.add_argument("--run-id", default=None, help="Optional specific run_id")
    p_stat.add_argument("--json", action="store_true", help="Emit JSON output")
    p_stat.set_defaults(func=_cmd_status)

    p_stop = sub.add_parser("stop", help="Stage E03: request graceful stop of active runner via stop file")
    p_stop.add_argument("--db", default=str(RESEARCH_DB_PATH), help="Path to SQLite research DB")
    p_stop.add_argument("--wait-seconds", type=float, default=10.0, help="Seconds to wait for active PID exit")
    p_stop.add_argument("--json", action="store_true", help="Emit JSON output")
    p_stop.set_defaults(func=_cmd_stop)

    p_res = sub.add_parser("resume", help="Stage E03: recover expired leases and resume remaining time budget")
    p_res.add_argument("--db", default=str(RESEARCH_DB_PATH), help="Path to SQLite research DB")
    p_res.add_argument("--run-id", default=None, help="Optional specific run_id to resume")
    p_res.add_argument("--lease-seconds", type=float, default=60.0, help="Job lease TTL in seconds")
    p_res.add_argument("--max-jobs", type=int, default=None, help="Optional cap on jobs processed in this session")
    p_res.add_argument("--spawn-window", action="store_true", help="Resume in a separate Windows console outside VS Code")
    p_res.add_argument("--json", action="store_true", help="Emit JSON output")
    p_res.set_defaults(func=_cmd_resume)

    for rep_cmd in ("report", "raport"):
        p_rep = sub.add_parser(rep_cmd, help="Stage E03: generate Markdown, CSV, and best XML from research DB")
        p_rep.add_argument("--db", default=str(RESEARCH_DB_PATH), help="Path to SQLite research DB")
        p_rep.add_argument("--run-id", default=None, help="Optional specific run_id")
        p_rep.add_argument("--output-dir", default=None, help="Output directory for report artifacts")
        p_rep.add_argument("--json", action="store_true", help="Emit JSON summary")
        p_rep.set_defaults(func=_cmd_report)

    register_knowledge_cli(sub)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
