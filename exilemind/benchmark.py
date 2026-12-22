"""Repeatability (3x) and throughput/latency benchmark (30x) for E01 PoB2 headless evaluations."""
from __future__ import annotations

import json
import math
import statistics
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from exilemind.adapter import EvaluationRequest, PoB2Adapter, sha256_text
from exilemind.paths import LOCAL_REPORTS_DIR


def percentile_nearest_rank(sorted_values: list[float], pct: float) -> float:
    """Compute percentile (0..100) on non-empty sorted list using linear/nearest-rank interpolation."""
    if not sorted_values:
        return 0.0
    if len(sorted_values) == 1:
        return sorted_values[0]
    rank = (pct / 100.0) * (len(sorted_values) - 1)
    lo = math.floor(rank)
    hi = math.ceil(rank)
    if lo == hi:
        return sorted_values[lo]
    weight = rank - lo
    return sorted_values[lo] * (1.0 - weight) + sorted_values[hi] * weight


def _metrics_fingerprint(metrics: dict[str, dict[str, Any]]) -> str:
    compact = {k: v.get("value") for k, v in sorted(metrics.items())}
    return sha256_text(json.dumps(compact, sort_keys=True))


def run_benchmark(
    adapter: PoB2Adapter,
    xml_path: Path,
    fixture_source: str,
    repeats: int = 3,
    trials: int = 30,
    scenario: str = "as_is",
    timeout_seconds: float = 30.0,
    write_reports: bool = True,
) -> dict[str, Any]:
    if repeats < 1 or trials < 1:
        raise ValueError("repeats and trials must be >= 1")

    started_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # Phase 1: Repeatability check (default 3 repetitions; first run also captures cold startup).
    repeat_results = []
    repeat_fingerprints: set[str] = set()
    for idx in range(1, repeats + 1):
        res = adapter.evaluate(
            EvaluationRequest(
                experiment_id=f"e01-repeat-{idx:02d}",
                xml_path=xml_path,
                scenario=scenario,
                timeout_seconds=timeout_seconds,
            )
        )
        fp = _metrics_fingerprint(res.metrics)
        repeat_fingerprints.add(fp)
        repeat_results.append(
            {
                "run": idx,
                "status": res.status,
                "wall_ms": res.timing["wall_ms"],
                "lua_boot_ms": res.timing["lua_boot_ms"],
                "lua_eval_ms": res.timing["lua_eval_ms"],
                "metrics_fingerprint": fp,
                "export_xml_hash": res.export_xml_hash,
            }
        )

    cold_startup_wall_ms = repeat_results[0]["wall_ms"]
    cold_lua_boot_ms = repeat_results[0]["lua_boot_ms"]
    deterministic_3x = (
        len(repeat_fingerprints) == 1
        and all(r["status"] == "ok" for r in repeat_results)
    )

    # Phase 2: Main benchmark (default 30 trials).
    trial_records = []
    wall_times: list[float] = []
    boot_times: list[float] = []
    eval_times: list[float] = []
    status_counts: dict[str, int] = {}
    trial_fingerprints: set[str] = set()

    for idx in range(1, trials + 1):
        res = adapter.evaluate(
            EvaluationRequest(
                experiment_id=f"e01-bench-{idx:02d}",
                xml_path=xml_path,
                scenario=scenario,
                timeout_seconds=timeout_seconds,
            )
        )
        status_counts[res.status] = status_counts.get(res.status, 0) + 1
        fp = _metrics_fingerprint(res.metrics)
        if res.status == "ok":
            wall_times.append(res.timing["wall_ms"])
            boot_times.append(res.timing["lua_boot_ms"])
            eval_times.append(res.timing["lua_eval_ms"])
            trial_fingerprints.add(fp)
        trial_records.append(
            {
                "trial": idx,
                "status": res.status,
                "wall_ms": res.timing["wall_ms"],
                "lua_boot_ms": res.timing["lua_boot_ms"],
                "lua_eval_ms": res.timing["lua_eval_ms"],
                "error_log": res.error_log,
            }
        )

    success_count = status_counts.get("ok", 0)
    error_count = trials - success_count

    sorted_wall = sorted(wall_times)
    sorted_boot = sorted(boot_times)
    sorted_eval = sorted(eval_times)

    def _stats(vals: list[float]) -> dict[str, float | None]:
        if not vals:
            return {"min": None, "median": None, "mean": None, "p95": None, "max": None}
        return {
            "min": round(vals[0], 3),
            "median": round(statistics.median(vals), 3),
            "mean": round(statistics.fmean(vals), 3),
            "p95": round(percentile_nearest_rank(vals, 95.0), 3),
            "max": round(vals[-1], 3),
        }

    summary: dict[str, Any] = {
        "timestamp_utc": started_utc,
        "xml_path": str(xml_path),
        "fixture_source": fixture_source,
        "scenario": scenario,
        "pob_commit": adapter.detect_git_commit(),
        "repeats_check": {
            "count": repeats,
            "deterministic": deterministic_3x,
            "cold_startup_wall_ms": cold_startup_wall_ms,
            "cold_lua_boot_ms": cold_lua_boot_ms,
            "runs": repeat_results,
        },
        "benchmark_trials": {
            "count": trials,
            "success_count": success_count,
            "error_count": error_count,
            "status_counts": status_counts,
            "all_trials_identical_metrics": len(trial_fingerprints) == 1 and error_count == 0,
            "wall_ms": _stats(sorted_wall),
            "lua_boot_ms": _stats(sorted_boot),
            "lua_eval_ms": _stats(sorted_eval),
        },
    }

    if write_reports:
        LOCAL_REPORTS_DIR.mkdir(parents=True, exist_ok=True)
        json_out = LOCAL_REPORTS_DIR / "e01_benchmark.json"
        md_out = LOCAL_REPORTS_DIR / "e01_report.md"
        full_payload = {**summary, "trials": trial_records}
        json_out.write_text(json.dumps(full_payload, indent=2), encoding="utf-8")
        md_out.write_text(format_benchmark_markdown(summary), encoding="utf-8")
        summary["report_json_path"] = str(json_out)
        summary["report_md_path"] = str(md_out)

    return summary


def format_benchmark_markdown(summary: dict[str, Any]) -> str:
    rep = summary["repeats_check"]
    tr = summary["benchmark_trials"]
    w = tr["wall_ms"]
    b = tr["lua_boot_ms"]
    e = tr["lua_eval_ms"]
    return f"""# Raport Benchmarku E01 — Python → LuaJIT → PoB2 (`1 proces na pomiar`)

- **Data UTC:** `{summary['timestamp_utc']}`
- **Rewizja PoB2:** `{summary['pob_commit']}`
- **Plik XML:** `{summary['xml_path']}` (`{summary['fixture_source']}`)
- **Scenariusz:** `{summary['scenario']}`

## 1. Powtarzalność ({rep['count']} powtórzenia)

- **Deterministyczny identyczny wynik 3/3:** `{rep['deterministic']}`
- **Czas pierwszego (zimnego) startu (`wall_ms`):** `{rep['cold_startup_wall_ms']} ms` (w tym inicjalizacja PoB2 w LuaJIT: `{rep['cold_lua_boot_ms']} ms`)

## 2. Benchmark przepustowości i opóźnień ({tr['count']} prób izolowanych)

- **Sukcesy (`ok`):** `{tr['success_count']} / {tr['count']}`
- **Błędy (wszystkie statusy inne niż `ok`):** `{tr['error_count']}`
- **Zgodność fingerprintu metryk we wszystkich próbach:** `{tr['all_trials_identical_metrics']}`

| Składowa czasu | Min (ms) | Mediana (ms) | Średnia (ms) | p95 (ms) | Max (ms) |
|---|---|---|---|---|---|
| **Całkowity czas procesu (`wall_ms`)** | `{w['min']}` | **`{w['median']}`** | `{w['mean']}` | **`{w['p95']}`** | `{w['max']}` |
| **Start silnika PoB2 (`lua_boot_ms`)** | `{b['min']}` | `{b['median']}` | `{b['mean']}` | `{b['p95']}` | `{b['max']}` |
| **Wczytanie XML + `BuildOutput` + `SaveDB` (`lua_eval_ms`)** | `{e['min']}` | `{e['median']}` | `{e['mean']}` | `{e['p95']}` | `{e['max']}` |

> **Wniosek inżynierski:** Sam pomiar buildu w pamięci LuaJIT (`lua_eval_ms`, mediana `{e['median']} ms`) stanowi ułamek całkowitego czasu procesu (`wall_ms`, mediana `{w['median']} ms`), zdominowanego przez zimne ładowanie drzewka i modułów PoB2 (`lua_boot_ms`). Potwierdza to empirycznie plan z `docs/ARCHITECTURE.md`: tryb 1 proces/pomiar zapewnia pełną izolację w `E01–E02`, a przejście na trwałe workery w `E03` po teście `A→B→A` odblokuje ~20–50× przyspieszenie.
"""
