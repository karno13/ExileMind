"""Workspace and vendor path resolution for ExileMind."""
from __future__ import annotations

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
VENDOR_DIR = PROJECT_ROOT / "vendor"
POB2_ROOT = VENDOR_DIR / "pob2"
POB2_SRC_DIR = POB2_ROOT / "src"
POB2_RUNTIME_DIR = POB2_ROOT / "runtime"

LOCAL_DIR = PROJECT_ROOT / "local"
LOCAL_FIXTURES_DIR = LOCAL_DIR / "fixtures"
USER_BASE_XML = LOCAL_FIXTURES_DIR / "base.xml"
USER_REFERENCE_MD = LOCAL_DIR / "reference.md"
GUI_INSTRUCTIONS_MD = LOCAL_DIR / "GUI_REFERENCE_INSTRUCTIONS.md"
LOCAL_REPORTS_DIR = LOCAL_DIR / "reports"
RESEARCH_DB_PATH = LOCAL_DIR / "research.sqlite3"
KNOWLEDGE_DB_PATH = LOCAL_DIR / "knowledge.sqlite3"
CHARACTERS_DB_PATH = LOCAL_DIR / "characters.sqlite3"
KNOWLEDGE_DB_PATH = LOCAL_DIR / "knowledge.sqlite3"

TESTS_FIXTURES_DIR = PROJECT_ROOT / "tests" / "fixtures"
UPSTREAM_EXAMPLE_XML = TESTS_FIXTURES_DIR / "upstream_poe2_fireball.xml"

LUA_BRIDGE_PATH = Path(__file__).resolve().parent / "lua" / "pob2_bridge.lua"
LUA_KNOWLEDGE_DUMP_PATH = Path(__file__).resolve().parent / "lua" / "pob2_knowledge_dump.lua"

PINNED_POB2_TAG = "v0.27.0"
PINNED_POB2_COMMIT = "fe64d19f40608af7595d4a737441c7651aa33e2f"


def resolve_default_xml(explicit_path: str | Path | None = None) -> tuple[Path, str]:
    """Return (xml_path, source_kind) preferring explicit path, then local/fixtures/base.xml, then upstream fixture."""
    if explicit_path is not None:
        return Path(explicit_path).resolve(), "explicit_path"
    if USER_BASE_XML.is_file():
        return USER_BASE_XML.resolve(), "local_user_base"
    return UPSTREAM_EXAMPLE_XML.resolve(), "upstream_spec_example"
