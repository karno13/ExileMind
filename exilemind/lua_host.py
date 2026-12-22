"""Subprocess host that executes pob2_bridge.lua using PoB2's bundled x64 lua51.dll (LuaJIT 2.1).

Modes:
  1. Single-shot: python lua_host.py <pob_root> <bridge_lua> <request_json> <response_json>
  2. Persistent daemon: python lua_host.py --daemon <pob_root> <bridge_lua>
"""
from __future__ import annotations

import ctypes
import os
import sys
from pathlib import Path


def _lua_escape(value: str) -> str:
    return (
        value.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\r", "\\r")
    )


def _execute_lua_bootstrap(pob_root: Path, bootstrap_lua: str) -> int:
    runtime_dir = (pob_root / "runtime").resolve()
    src_dir = (pob_root / "src").resolve()
    lua_dll = runtime_dir / "lua51.dll"
    if not lua_dll.is_file():
        sys.stderr.write(f"Missing LuaJIT runtime DLL: {lua_dll}\n")
        return 2
    if not (src_dir / "HeadlessWrapper.lua").is_file():
        sys.stderr.write(f"Missing HeadlessWrapper.lua in: {src_dir}\n")
        return 3

    if hasattr(os, "add_dll_directory"):
        os.add_dll_directory(str(runtime_dir))
    os.environ["PATH"] = str(runtime_dir) + os.pathsep + os.environ.get("PATH", "")
    os.chdir(src_dir)

    lua = ctypes.CDLL(str(lua_dll))
    lua.luaL_newstate.argtypes = []
    lua.luaL_newstate.restype = ctypes.c_void_p
    lua.luaL_openlibs.argtypes = [ctypes.c_void_p]
    lua.luaL_openlibs.restype = None
    lua.luaL_loadstring.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
    lua.luaL_loadstring.restype = ctypes.c_int
    lua.lua_pcall.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int]
    lua.lua_pcall.restype = ctypes.c_int
    lua.lua_tolstring.argtypes = [
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.POINTER(ctypes.c_size_t),
    ]
    lua.lua_tolstring.restype = ctypes.c_char_p
    lua.lua_close.argtypes = [ctypes.c_void_p]
    lua.lua_close.restype = None

    state = lua.luaL_newstate()
    if not state:
        sys.stderr.write("luaL_newstate() returned NULL\n")
        return 4

    try:
        lua.luaL_openlibs(state)
        encoded = bootstrap_lua.encode("utf-8")
        rc = lua.luaL_loadstring(state, encoded)
        if rc == 0:
            rc = lua.lua_pcall(state, 0, 0, 0)
        if rc != 0:
            size = ctypes.c_size_t()
            raw_err = lua.lua_tolstring(state, -1, ctypes.byref(size))
            msg = raw_err.decode("utf-8", errors="replace") if raw_err else f"Lua error code {rc}"
            sys.stderr.write(f"Lua execution failed ({rc}): {msg}\n")
            return 5
        return 0
    finally:
        lua.lua_close(state)


def run_bridge_in_process(
    pob_root: Path,
    bridge_script: Path,
    request_path: Path,
    response_path: Path,
) -> int:
    runtime_dir = (pob_root / "runtime").resolve()
    bootstrap = (
        f'EXILEMIND_DAEMON_MODE = false\n'
        f'EXILEMIND_RUNTIME_DIR = "{_lua_escape(runtime_dir.as_posix())}"\n'
        f'EXILEMIND_REQUEST_PATH = "{_lua_escape(request_path.resolve().as_posix())}"\n'
        f'EXILEMIND_RESPONSE_PATH = "{_lua_escape(response_path.resolve().as_posix())}"\n'
        f'dofile("{_lua_escape(bridge_script.resolve().as_posix())}")\n'
    )
    return _execute_lua_bootstrap(pob_root, bootstrap)


def run_daemon_in_process(pob_root: Path, bridge_script: Path) -> int:
    runtime_dir = (pob_root / "runtime").resolve()
    bootstrap = (
        f'EXILEMIND_DAEMON_MODE = true\n'
        f'EXILEMIND_RUNTIME_DIR = "{_lua_escape(runtime_dir.as_posix())}"\n'
        f'dofile("{_lua_escape(bridge_script.resolve().as_posix())}")\n'
    )
    return _execute_lua_bootstrap(pob_root, bootstrap)


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if len(args) == 3 and args[0] == "--daemon":
        return run_daemon_in_process(Path(args[1]), Path(args[2]))
    if len(args) == 4:
        pob_root, bridge_lua, request_json, response_json = (Path(a) for a in args)
        return run_bridge_in_process(pob_root, bridge_lua, request_json, response_json)
    sys.stderr.write(
        "Usage:\n"
        "  python lua_host.py <pob_root> <bridge_lua> <request_json> <response_json>\n"
        "  python lua_host.py --daemon <pob_root> <bridge_lua>\n"
    )
    return 64


if __name__ == "__main__":
    raise SystemExit(main())
