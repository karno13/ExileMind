"""System, vendor runtime, and PoB2 environment diagnostics ('doctor' command)."""
from __future__ import annotations

import hashlib
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from exilemind.adapter import PoB2Adapter
from exilemind.paths import (
    PINNED_POB2_COMMIT,
    PINNED_POB2_TAG,
    POB2_ROOT,
    POB2_RUNTIME_DIR,
    POB2_SRC_DIR,
    PROJECT_ROOT,
    UPSTREAM_EXAMPLE_XML,
    USER_BASE_XML,
    USER_REFERENCE_MD,
)


def _file_sha256(path: Path) -> str | None:
    if not path.is_file():
        return None
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(65536):
            h.update(chunk)
    return h.hexdigest()


def _detect_git() -> dict[str, Any]:
    git_bin = shutil.which("git")
    if not git_bin:
        return {"status": "missing", "path": None, "version": None}
    try:
        proc = subprocess.run(
            [git_bin, "--version"],
            capture_output=True,
            text=True,
            timeout=5.0,
            shell=False,
            check=False,
        )
        return {
            "status": "ok" if proc.returncode == 0 else "error",
            "path": git_bin,
            "version": proc.stdout.strip() or None,
        }
    except OSError as exc:
        return {"status": "error", "path": git_bin, "version": None, "error": str(exc)}


def _detect_external_luajit() -> dict[str, Any]:
    luajit_bin = shutil.which("luajit")
    if not luajit_bin:
        return {
            "status": "not_in_path",
            "path": None,
            "note": "Using bundled vendor/pob2/runtime/lua51.dll (x64 LuaJIT 2.1) instead",
        }
    try:
        proc = subprocess.run(
            [luajit_bin, "-v"],
            capture_output=True,
            text=True,
            timeout=5.0,
            shell=False,
            check=False,
        )
        return {
            "status": "ok" if proc.returncode == 0 else "warning",
            "path": luajit_bin,
            "version": (proc.stdout or proc.stderr).strip() or None,
        }
    except OSError as exc:
        return {"status": "warning", "path": luajit_bin, "error": str(exc)}


def _detect_windows_ac_sleep_seconds() -> int | None:
    if platform.system() != "Windows":
        return None
    try:
        proc = subprocess.run(
            ["powercfg", "/query", "SCHEME_CURRENT", "SUB_SLEEP", "STANDBYIDLE"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5.0,
            shell=False,
            check=False,
        )
        if proc.returncode != 0:
            return None
        match = re.search(r"Current AC Power Setting Index:\s*0x([0-9a-fA-F]+)", proc.stdout)
        if match:
            return int(match.group(1), 16)
    except OSError:
        return None
    return None


def _detect_user_pob2_gui(pob_root: Path) -> dict[str, Any]:
    candidates: list[Path] = []
    for env_key in ("APPDATA", "LOCALAPPDATA", "PROGRAMDATA"):
        val = os.environ.get(env_key)
        if val:
            candidates.append(Path(val) / "Path of Building Community (PoE2)")
            candidates.append(Path(val) / "Programs" / "Path of Building Community (PoE2)")
    found_user = [str(p) for p in candidates if p.exists()]
    vendor_gui = pob_root / "runtime" / "Path of Building-PoE2.exe"
    return {
        "user_gui_installations": found_user,
        "vendor_portable_gui_exe": str(vendor_gui) if vendor_gui.is_file() else None,
    }


def run_doctor(pob_root: Path = POB2_ROOT) -> dict[str, Any]:
    pob_root = Path(pob_root).resolve()
    runtime_dir = pob_root / "runtime"
    src_dir = pob_root / "src"

    in_venv = (PROJECT_ROOT / ".venv").resolve() in Path(sys.executable).resolve().parents
    python_info = {
        "status": "ok" if sys.version_info >= (3, 11) else "error",
        "executable": sys.executable,
        "version": platform.python_version(),
        "architecture": platform.architecture()[0],
        "isolated_in_project_venv": in_venv,
    }

    git_info = _detect_git()
    ext_luajit = _detect_external_luajit()

    lua51_dll = runtime_dir / "lua51.dll"
    luautf8_dll = runtime_dir / "lua-utf8.dll"
    headless_lua = src_dir / "HeadlessWrapper.lua"

    vendor_clean = None
    actual_commit = "unknown"
    if git_info["status"] == "ok" and (pob_root / ".git").exists():
        rev = subprocess.run(
            ["git", "-C", str(pob_root), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5.0,
            shell=False,
            check=False,
        )
        if rev.returncode == 0:
            actual_commit = rev.stdout.strip()
        dirty = subprocess.run(
            ["git", "-C", str(pob_root), "status", "--porcelain"],
            capture_output=True,
            text=True,
            timeout=5.0,
            shell=False,
            check=False,
        )
        if dirty.returncode == 0:
            vendor_clean = dirty.stdout.strip() == ""

    vendor_info: dict[str, Any] = {
        "pob_root": str(pob_root),
        "pinned_tag_expected": PINNED_POB2_TAG,
        "pinned_commit_expected": PINNED_POB2_COMMIT,
        "actual_commit": actual_commit,
        "commit_matches_pin": actual_commit == PINNED_POB2_COMMIT,
        "upstream_tree_unmodified": vendor_clean,
        "headless_wrapper_present": headless_lua.is_file(),
        "lua51_dll_present": lua51_dll.is_file(),
        "lua51_dll_sha256": _file_sha256(lua51_dll),
        "lua_utf8_dll_present": luautf8_dll.is_file(),
        "lua_utf8_dll_sha256": _file_sha256(luautf8_dll),
    }

    bridge_ping: dict[str, Any]
    if headless_lua.is_file() and lua51_dll.is_file():
        adapter = PoB2Adapter(pob_root=pob_root)
        bridge_ping = adapter.ping(timeout_seconds=25.0)
    else:
        bridge_ping = {"status": "missing", "error": "PoB2 runtime or HeadlessWrapper.lua missing"}

    ac_sleep_s = _detect_windows_ac_sleep_seconds()
    power_warning = None
    if ac_sleep_s is not None and 0 < ac_sleep_s < 28800:
        power_warning = (
            f"Windows AC sleep timeout is {ac_sleep_s}s ({ac_sleep_s // 60} min); "
            "8h overnight runs (E03) will require SetThreadExecutionState or power plan adjustment."
        )

    fixtures_info = {
        "user_base_xml": str(USER_BASE_XML) if USER_BASE_XML.is_file() else None,
        "upstream_example_xml": str(UPSTREAM_EXAMPLE_XML) if UPSTREAM_EXAMPLE_XML.is_file() else None,
        "user_reference_md": str(USER_REFERENCE_MD) if USER_REFERENCE_MD.is_file() else None,
    }

    ready = (
        python_info["status"] == "ok"
        and vendor_info["headless_wrapper_present"]
        and vendor_info["lua51_dll_present"]
        and vendor_info["lua_utf8_dll_present"]
        and bridge_ping.get("status") == "ok"
    )

    return {
        "overall_status": "ok" if ready else "blocked",
        "os": {
            "system": platform.system(),
            "release": platform.release(),
            "version": platform.version(),
            "machine": platform.machine(),
            "cpu_logical_cores": os.cpu_count(),
            "ac_sleep_timeout_seconds": ac_sleep_s,
            "power_warning": power_warning,
        },
        "python": python_info,
        "git": git_info,
        "external_luajit": ext_luajit,
        "vendor_pob2": vendor_info,
        "bridge_ping": bridge_ping,
        "gui_installations": _detect_user_pob2_gui(pob_root),
        "fixtures": fixtures_info,
    }


def format_doctor_human(report: dict[str, Any]) -> str:
    lines = [
        f"ExileMind Doctor | status={report['overall_status'].upper()}",
        f"- OS: {report['os']['system']} {report['os']['release']} ({report['os']['version']}), "
        f"cores={report['os']['cpu_logical_cores']}",
        f"- Python: {report['python']['version']} ({report['python']['architecture']}) | "
        f"venv={report['python']['isolated_in_project_venv']} | {report['python']['executable']}",
        f"- Git: {report['git']['status']} ({report['git'].get('version') or 'missing'})",
        f"- Vendor PoB2: commit={report['vendor_pob2']['actual_commit'][:12]} "
        f"(matches {report['vendor_pob2']['pinned_tag_expected']}: {report['vendor_pob2']['commit_matches_pin']}, "
        f"clean={report['vendor_pob2']['upstream_tree_unmodified']})",
    ]
    ping = report["bridge_ping"]
    if ping.get("status") == "ok":
        eng = ping.get("engine") or {}
        lines.append(
            f"- Headless Bridge: OK | {eng.get('luajit_version')} ({eng.get('luajit_arch')}) | "
            f"PoB2={eng.get('pob_version')} | tree={eng.get('latest_tree_version')} | "
            f"lua-utf8={eng.get('lua_utf8_loaded')} | wall={ping.get('wall_ms', 0):.1f} ms"
        )
    else:
        lines.append(f"- Headless Bridge: {ping.get('status')} | {ping.get('error')}")

    lines.append(
        f"- Fixtures: user_base.xml={'PRESENT' if report['fixtures']['user_base_xml'] else 'MISSING (using upstream fixture)'} | "
        f"reference.md={'PRESENT' if report['fixtures']['user_reference_md'] else 'MISSING (GUI check open)'}"
    )
    if report["os"].get("power_warning"):
        lines.append(f"- Power Warning: {report['os']['power_warning']}")
    return "\n".join(lines)
