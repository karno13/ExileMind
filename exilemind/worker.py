"""Persistent LuaJIT-PoB2 worker with background stderr draining, auto-recycling, and A->B->A parity proof."""
from __future__ import annotations

import collections
import json
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from exilemind.adapter import (
    CANONICAL_METRICS,
    LUA_HOST_SCRIPT,
    METRIC_SPECS_BY_FIELD,
    VALID_SCENARIOS,
    VALID_STATUSES,
    EvaluationRequest,
    EvaluationResult,
    MetricSpec,
    PoB2Adapter,
    sha256_bytes,
    sha256_text,
)
from exilemind.paths import LUA_BRIDGE_PATH, POB2_ROOT

PROTOCOL_PREFIX = "EXILEMIND_JSONL:"


class PersistentPoB2Worker:
    """Long-lived PoB2 subprocess communicating via framed JSONL lines over stdin/stdout."""

    def __init__(
        self,
        pob_root: Path = POB2_ROOT,
        bridge_path: Path = LUA_BRIDGE_PATH,
        python_executable: str | None = None,
        max_evals_before_recycle: int = 250,
        startup_timeout_seconds: float = 30.0,
    ) -> None:
        self.pob_root = Path(pob_root).resolve()
        self.bridge_path = Path(bridge_path).resolve()
        self.python_executable = python_executable or sys.executable
        self.max_evals_before_recycle = max(1, max_evals_before_recycle)
        self.startup_timeout_seconds = startup_timeout_seconds
        self._isolated_helper = PoB2Adapter(
            pob_root=self.pob_root,
            bridge_path=self.bridge_path,
            python_executable=self.python_executable,
        )
        self._pob_commit = self._isolated_helper.detect_git_commit()
        self._proc: subprocess.Popen[str] | None = None
        self._stdout_queue: queue.Queue[str | None] = queue.Queue()
        self._stderr_tail: collections.deque[str] = collections.deque(maxlen=100)
        self._eval_count_in_cycle = 0
        self._last_boot_ms = 0.0

    def __enter__(self) -> "PersistentPoB2Worker":
        self.ensure_started()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    def ensure_started(self) -> None:
        if self._proc is not None and self._proc.poll() is None:
            return
        self.close()

        src_cwd = self.pob_root / "src"
        self._stdout_queue = queue.Queue()
        self._stderr_tail.clear()
        self._eval_count_in_cycle = 0

        t0 = time.perf_counter()
        proc = subprocess.Popen(
            [
                self.python_executable,
                str(LUA_HOST_SCRIPT),
                "--daemon",
                str(self.pob_root),
                str(self.bridge_path),
            ],
            cwd=str(src_cwd),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            shell=False,
        )
        self._proc = proc

        t_out = threading.Thread(target=self._reader_stdout, args=(proc,), daemon=True)
        t_err = threading.Thread(target=self._reader_stderr, args=(proc,), daemon=True)
        t_out.start()
        t_err.start()

        ready_payload = self._read_next_protocol_json(self.startup_timeout_seconds)
        if ready_payload is None or ready_payload.get("status") != "ok":
            err_txt = "\n".join(self._stderr_tail)
            self.close()
            raise RuntimeError(f"Persistent PoB2 worker failed startup: {ready_payload} | {err_txt}")
        self._last_boot_ms = float(ready_payload.get("lua_boot_ms") or ((time.perf_counter() - t0) * 1000.0))

    def _reader_stdout(self, proc: subprocess.Popen[str]) -> None:
        assert proc.stdout is not None
        try:
            for line in proc.stdout:
                stripped = line.strip()
                if stripped.startswith(PROTOCOL_PREFIX):
                    self._stdout_queue.put(stripped[len(PROTOCOL_PREFIX) :])
                elif stripped:
                    self._stderr_tail.append(f"[stdout-log] {stripped}")
        finally:
            self._stdout_queue.put(None)

    def _reader_stderr(self, proc: subprocess.Popen[str]) -> None:
        assert proc.stderr is not None
        for line in proc.stderr:
            stripped = line.rstrip("\r\n")
            if stripped:
                self._stderr_tail.append(stripped)

    def _read_next_protocol_json(self, timeout_seconds: float) -> dict[str, Any] | None:
        raw = self._stdout_queue.get(timeout=timeout_seconds)
        if raw is None:
            return None
        return json.loads(raw)

    def close(self, grace_seconds: float = 2.0) -> None:
        proc = self._proc
        self._proc = None
        if proc is None:
            return
        try:
            if proc.poll() is None and proc.stdin is not None:
                try:
                    proc.stdin.write(json.dumps({"action": "shutdown"}) + "\n")
                    proc.stdin.flush()
                    proc.wait(timeout=grace_seconds)
                except Exception:
                    pass
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=1.0)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=1.0)
        finally:
            for stream in (proc.stdin, proc.stdout, proc.stderr):
                if stream is not None:
                    try:
                        stream.close()
                    except Exception:
                        pass

    def evaluate(self, req: EvaluationRequest) -> EvaluationResult:
        t0 = time.perf_counter()

        if req.scenario not in VALID_SCENARIOS:
            return self._isolated_helper._failure_result(
                req=req,
                status="invalid",
                pob_commit=self._pob_commit,
                input_hash=None,
                wall_ms=(time.perf_counter() - t0) * 1000.0,
                error_log=f"Unsupported scenario '{req.scenario}'.",
                rejection_reason="invalid_scenario",
            )

        xml_text: str | None = req.xml_text
        raw_bytes: bytes | None = None
        if xml_text is not None:
            raw_bytes = xml_text.encode("utf-8")
        elif req.xml_path is not None:
            p = Path(req.xml_path)
            if not p.is_file():
                return self._isolated_helper._failure_result(
                    req=req,
                    status="invalid",
                    pob_commit=self._pob_commit,
                    input_hash=None,
                    wall_ms=(time.perf_counter() - t0) * 1000.0,
                    error_log=f"XML file does not exist: {p}",
                )
            raw_bytes = p.read_bytes()
            xml_text = raw_bytes.decode("utf-8", errors="replace")
        else:
            return self._isolated_helper._failure_result(
                req=req,
                status="invalid",
                pob_commit=self._pob_commit,
                input_hash=None,
                wall_ms=(time.perf_counter() - t0) * 1000.0,
                error_log="Neither xml_path nor xml_text provided.",
            )

        input_hash = sha256_bytes(raw_bytes)
        ordered_fields: list[str] = [m.pob_field for m in CANONICAL_METRICS]
        for extra in req.extra_metrics:
            if extra not in METRIC_SPECS_BY_FIELD and extra not in ordered_fields:
                ordered_fields.append(extra)

        if self._eval_count_in_cycle >= self.max_evals_before_recycle:
            self.close()

        boot_before = 0.0
        try:
            was_running = self._proc is not None and self._proc.poll() is None
            self.ensure_started()
            if not was_running:
                boot_before = self._last_boot_ms
        except Exception as exc:
            return self._isolated_helper._failure_result(
                req=req,
                status="error",
                pob_commit=self._pob_commit,
                input_hash=input_hash,
                wall_ms=(time.perf_counter() - t0) * 1000.0,
                error_log=str(exc),
                ordered_fields=ordered_fields,
            )

        assert self._proc is not None and self._proc.stdin is not None
        wire_req = {
            "action": "evaluate",
            "experiment_id": req.experiment_id,
            "xml_text": xml_text,
            "main_skill": req.main_skill,
            "main_socket_group": req.main_socket_group,
            "scenario": req.scenario,
            "changes": req.changes,
            "seed": req.seed,
            "fields": ordered_fields,
            "fail_on_unsupported": req.fail_on_unsupported,
            "enforce_legality": req.enforce_legality,
            "enforce_requirements": req.enforce_requirements,
            "simulate_delay_ms": req.simulate_delay_ms,
        }

        try:
            self._proc.stdin.write(json.dumps(wire_req, separators=(",", ":")) + "\n")
            self._proc.stdin.flush()
            payload = self._read_next_protocol_json(req.timeout_seconds)
        except queue.Empty:
            wall_ms = (time.perf_counter() - t0) * 1000.0
            self.close(grace_seconds=0.1)
            return self._isolated_helper._failure_result(
                req=req,
                status="timeout",
                pob_commit=self._pob_commit,
                input_hash=input_hash,
                wall_ms=wall_ms,
                error_log=f"Persistent worker timed out after {req.timeout_seconds:.2f}s (worker killed & recycled).",
                ordered_fields=ordered_fields,
            )
        except Exception as exc:
            wall_ms = (time.perf_counter() - t0) * 1000.0
            self.close(grace_seconds=0.1)
            return self._isolated_helper._failure_result(
                req=req,
                status="error",
                pob_commit=self._pob_commit,
                input_hash=input_hash,
                wall_ms=wall_ms,
                error_log=f"Persistent worker IPC error: {exc}",
                ordered_fields=ordered_fields,
            )

        wall_ms = (time.perf_counter() - t0) * 1000.0
        if payload is None:
            err_tail = "\n".join(self._stderr_tail)
            self.close(grace_seconds=0.1)
            return self._isolated_helper._failure_result(
                req=req,
                status="error",
                pob_commit=self._pob_commit,
                input_hash=input_hash,
                wall_ms=wall_ms,
                error_log=f"Persistent worker exited unexpectedly.\n{err_tail}".strip(),
                ordered_fields=ordered_fields,
            )

        self._eval_count_in_cycle += 1

        status = payload.get("status", "error")
        if status not in VALID_STATUSES:
            status = "error"

        engine = payload.get("engine") or {}
        pob_ver = str(engine.get("pob_version") or req.pob_version)
        tree_ver = str(engine.get("latest_tree_version") or req.data_version)
        target_ver = str(engine.get("live_target_version") or "unknown")
        data_ver = f"target_{target_ver}_tree_{tree_ver}"

        raw_metrics = payload.get("raw_metrics") or {}
        structured_metrics: dict[str, dict[str, Any]] = {}
        for field_name in ordered_fields:
            spec = METRIC_SPECS_BY_FIELD.get(
                field_name,
                MetricSpec(field_name, field_name, "unknown", "custom"),
            )
            raw_val = raw_metrics.get(field_name, None)
            num_val = float(raw_val) if isinstance(raw_val, (int, float)) else None
            structured_metrics[field_name] = {
                "value": num_val,
                "unit": spec.unit,
                "pob_field": spec.pob_field,
                "gui_label": spec.gui_label,
                "category": spec.category,
            }

        exported_xml = payload.get("exported_xml")
        if not isinstance(exported_xml, str) or not exported_xml:
            exported_xml = None
        export_hash = sha256_text(exported_xml) if exported_xml else None

        lua_timing = payload.get("timing") or {}
        timing = {
            "wall_ms": round(wall_ms, 3),
            "lua_boot_ms": round(boot_before, 3),
            "lua_eval_ms": round(float(lua_timing.get("lua_eval_ms") or 0.0), 3),
        }

        err_msg = payload.get("error_message") or ""
        error_log = err_msg if isinstance(err_msg, str) and err_msg else ""
        rej_reason = payload.get("rejection_reason")
        if not isinstance(rej_reason, str) or not rej_reason:
            rej_reason = None

        return EvaluationResult(
            experiment_id=req.experiment_id,
            status=status,
            pob_version=pob_ver,
            pob_commit=self._pob_commit,
            data_version=data_ver,
            scenario=req.scenario,
            seed=req.seed,
            input_xml_hash=input_hash,
            export_xml_hash=export_hash,
            build_summary=payload.get("build_summary") or {},
            metrics=structured_metrics,
            unsupported_mods=list(payload.get("unsupported_mods") or []),
            warnings=list(payload.get("warnings") or []),
            timing=timing,
            error_log=error_log,
            rejection_reason=rej_reason,
            exported_xml=exported_xml,
        )


def _compare_metric_maps(
    m1: dict[str, dict[str, Any]],
    m2: dict[str, dict[str, Any]],
    tol: float = 1e-7,
) -> list[str]:
    diffs: list[str] = []
    all_keys = sorted(set(m1.keys()) | set(m2.keys()))
    for k in all_keys:
        v1 = (m1.get(k) or {}).get("value")
        v2 = (m2.get(k) or {}).get("value")
        if v1 is None and v2 is None:
            continue
        if (v1 is None) != (v2 is None):
            diffs.append(f"{k}: {v1} != {v2}")
        elif abs(float(v1) - float(v2)) > tol:
            diffs.append(f"{k}: {v1} != {v2} (diff={abs(float(v1)-float(v2))})")
    return diffs


def verify_aba_isolation(
    xml_path: Path,
    change_b: dict[str, Any],
    pob_root: Path = POB2_ROOT,
    scenario: str = "as_is",
) -> dict[str, Any]:
    """Verify docs/ARCHITECTURE.md A->B->A requirement before using persistent workers.

    Compares fresh isolated processes against sequential A1 -> B -> A2 inside one persistent worker.
    """
    isolated = PoB2Adapter(pob_root=pob_root)
    req_a = EvaluationRequest(
        experiment_id="aba-iso-A",
        xml_path=xml_path,
        scenario=scenario,
        changes=[],
        enforce_legality=True,
        enforce_requirements=True,
    )
    req_b = EvaluationRequest(
        experiment_id="aba-iso-B",
        xml_path=xml_path,
        scenario=scenario,
        changes=[change_b],
        enforce_legality=True,
        enforce_requirements=True,
    )

    iso_a = isolated.evaluate(req_a)
    iso_b = isolated.evaluate(req_b)

    with PersistentPoB2Worker(pob_root=pob_root) as worker:
        pers_a1 = worker.evaluate(
            EvaluationRequest(
                experiment_id="aba-pers-A1",
                xml_path=xml_path,
                scenario=scenario,
                changes=[],
                enforce_legality=True,
                enforce_requirements=True,
            )
        )
        pers_b = worker.evaluate(
            EvaluationRequest(
                experiment_id="aba-pers-B",
                xml_path=xml_path,
                scenario=scenario,
                changes=[change_b],
                enforce_legality=True,
                enforce_requirements=True,
            )
        )
        pers_a2 = worker.evaluate(
            EvaluationRequest(
                experiment_id="aba-pers-A2",
                xml_path=xml_path,
                scenario=scenario,
                changes=[],
                enforce_legality=True,
                enforce_requirements=True,
            )
        )

    diffs_a1 = _compare_metric_maps(iso_a.metrics, pers_a1.metrics)
    diffs_b = _compare_metric_maps(iso_b.metrics, pers_b.metrics)
    diffs_a2 = _compare_metric_maps(iso_a.metrics, pers_a2.metrics)
    diffs_a1_a2 = _compare_metric_maps(pers_a1.metrics, pers_a2.metrics)

    passed = (
        iso_a.status == "ok"
        and iso_b.status not in ("error", "timeout")
        and pers_a1.status == iso_a.status
        and pers_b.status == iso_b.status
        and pers_a2.status == iso_a.status
        and iso_b.rejection_reason == pers_b.rejection_reason
        and not diffs_a1
        and not diffs_b
        and not diffs_a2
        and not diffs_a1_a2
    )

    return {
        "passed": passed,
        "isolated_a_dps": iso_a.metric_value("CombinedDPS"),
        "isolated_b_dps": iso_b.metric_value("CombinedDPS"),
        "persistent_a1_dps": pers_a1.metric_value("CombinedDPS"),
        "persistent_b_dps": pers_b.metric_value("CombinedDPS"),
        "persistent_a2_dps": pers_a2.metric_value("CombinedDPS"),
        "isolated_a_wall_ms": iso_a.timing["wall_ms"],
        "persistent_b_wall_ms": pers_b.timing["wall_ms"],
        "persistent_a2_wall_ms": pers_a2.timing["wall_ms"],
        "speedup_ratio": round(
            iso_a.timing["wall_ms"] / max(1.0, pers_a2.timing["wall_ms"]),
            2,
        ),
        "mismatches": {
            "iso_A_vs_pers_A1": diffs_a1,
            "iso_B_vs_pers_B": diffs_b,
            "iso_A_vs_pers_A2": diffs_a2,
            "pers_A1_vs_pers_A2": diffs_a1_a2,
        },
    }
