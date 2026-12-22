"""Windows runtime helpers for Stage E03: sleep prevention, offline network guard, PID/stop files, detached start."""
from __future__ import annotations

import ctypes
import json
import os
import platform
import socket
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
STILL_ACTIVE = 259
CREATE_NEW_CONSOLE = 0x00000010


class PreventWindowsSleep:
    """Per-thread Win32 execution state assertion preventing system standby while computing.

    Does NOT modify Windows power plans or global registry settings; clears automatically when
    the context exits or if the process terminates abnormally.
    """

    def __init__(self, enabled: bool = True) -> None:
        self.enabled = enabled and (platform.system() == "Windows")
        self.active = False

    def __enter__(self) -> "PreventWindowsSleep":
        if self.enabled:
            try:
                prev = ctypes.windll.kernel32.SetThreadExecutionState(
                    ES_CONTINUOUS | ES_SYSTEM_REQUIRED
                )
                self.active = bool(prev)
            except Exception:
                self.active = False
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if self.enabled:
            try:
                ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS)
            except Exception:
                pass
        self.active = False


class OfflineNetworkGuard:
    """Blocks outbound socket connections during autonomous night calculations (zero network / zero AI)."""

    def __init__(self, enabled: bool = True) -> None:
        self.enabled = enabled
        self._orig_connect: Any = None
        self._orig_create_conn: Any = None
        self.blocked_attempts: list[str] = []

    def __enter__(self) -> "OfflineNetworkGuard":
        if not self.enabled:
            return self
        self._orig_connect = socket.socket.connect
        self._orig_create_conn = socket.create_connection
        guard_self = self

        def _blocked_connect(sock_obj: Any, address: Any) -> Any:
            guard_self.blocked_attempts.append(repr(address))
            raise RuntimeError(f"OfflineNetworkGuard blocked network connect to {address!r}")

        def _blocked_create_connection(address: Any, *args: Any, **kwargs: Any) -> Any:
            guard_self.blocked_attempts.append(repr(address))
            raise RuntimeError(f"OfflineNetworkGuard blocked network connection to {address!r}")

        socket.socket.connect = _blocked_connect  # type: ignore[method-assign]
        socket.create_connection = _blocked_create_connection  # type: ignore[assignment]
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if self.enabled and self._orig_connect is not None:
            socket.socket.connect = self._orig_connect  # type: ignore[method-assign]
            socket.create_connection = self._orig_create_conn  # type: ignore[assignment]


def is_pid_alive(pid: int | None) -> bool:
    if not pid or pid <= 0:
        return False
    if pid == os.getpid():
        return True
    if platform.system() == "Windows":
        handle = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not handle:
            return False
        try:
            exit_code = ctypes.c_ulong(0)
            ok = ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code))
            return bool(ok) and exit_code.value == STILL_ACTIVE
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
    try:
        os.kill(int(pid), 0)
        return True
    except OSError:
        return False


class RuntimeControlFiles:
    """PID, stop-signal, and log directory manager scoped to a database directory."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path).resolve()
        self.runtime_dir = self.db_path.parent / "runtime"
        self.logs_dir = self.db_path.parent / "logs"
        stem = self.db_path.stem
        self.pid_file = self.runtime_dir / f"{stem}.pid.json"
        self.stop_file = self.runtime_dir / f"{stem}.stop"

    def write_pid(self, run_id: str, log_path: Path | None = None) -> None:
        self.runtime_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "pid": os.getpid(),
            "run_id": run_id,
            "db_path": str(self.db_path),
            "log_path": str(log_path) if log_path else None,
            "started_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        self.pid_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def read_pid_info(self) -> dict[str, Any] | None:
        if not self.pid_file.is_file():
            return None
        try:
            data = json.loads(self.pid_file.read_text(encoding="utf-8"))
            data["alive"] = is_pid_alive(data.get("pid"))
            return data
        except Exception:
            return None

    def clear_pid_if_self(self) -> None:
        info = self.read_pid_info()
        if info and info.get("pid") == os.getpid():
            self.pid_file.unlink(missing_ok=True)

    def request_stop(self, reason: str = "User CLI stop request") -> Path:
        self.runtime_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "requested_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "reason": reason,
        }
        self.stop_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return self.stop_file

    def is_stop_requested(self) -> bool:
        return self.stop_file.is_file()

    def clear_stop(self) -> None:
        self.stop_file.unlink(missing_ok=True)

    def new_log_file(self, run_id: str) -> Path:
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        return self.logs_dir / f"{run_id}.log"


def spawn_detached_console(cli_args: list[str], cwd: Path, log_path: Path) -> int:
    """Spawn an independent Windows console process outside VS Code's process tree."""
    log_path.parent.mkdir(parents=True, exist_ok=True)
    flags = CREATE_NEW_CONSOLE if platform.system() == "Windows" else 0
    proc = subprocess.Popen(
        [sys.executable, "-m", "exilemind", *cli_args],
        cwd=str(cwd),
        creationflags=flags,
        close_fds=True,
        shell=False,
    )
    return int(proc.pid)
