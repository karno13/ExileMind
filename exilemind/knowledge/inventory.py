"""Source file inventory and data audit for pinned vendor/pob2 (Stage E04A)."""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
from pathlib import Path
from typing import Any

from exilemind.knowledge.schema import CATEGORY_SPECS
from exilemind.paths import PINNED_POB2_COMMIT, PINNED_POB2_TAG, POB2_ROOT

LEGACY_POE1_FILES: set[str] = {
    "src/Data/Bosses.lua",
    "src/Data/BossSkills.lua",
    "src/Data/Pantheons.lua",
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(65536):
            h.update(chunk)
    return h.hexdigest()


def detect_pob2_versions(pob_root: Path = POB2_ROOT) -> dict[str, Any]:
    pob_root = Path(pob_root).resolve()
    src_dir = pob_root / "src"

    commit = "unknown"
    tree_clean: bool | None = None
    if (pob_root / ".git").exists():
        try:
            rev = subprocess.run(
                ["git", "-C", str(pob_root), "rev-parse", "HEAD"],
                capture_output=True,
                text=True,
                timeout=5.0,
                shell=False,
                check=False,
            )
            if rev.returncode == 0 and rev.stdout.strip():
                commit = rev.stdout.strip()
            st = subprocess.run(
                ["git", "-C", str(pob_root), "status", "--porcelain"],
                capture_output=True,
                text=True,
                timeout=5.0,
                shell=False,
                check=False,
            )
            if st.returncode == 0:
                tree_clean = st.stdout.strip() == ""
        except OSError:
            pass

    pob_version = PINNED_POB2_TAG.lstrip("v")
    manifest_xml = pob_root / "manifest.xml"
    if manifest_xml.is_file():
        head = manifest_xml.read_text(encoding="utf-8", errors="replace")[:1000]
        m_ver = re.search(r'Version\s+number="([^"]+)"', head)
        if m_ver:
            pob_version = m_ver.group(1)

    live_target = "unknown"
    tree_versions: list[str] = []
    latest_tree = "unknown"
    gv_lua = src_dir / "GameVersions.lua"
    if gv_lua.is_file():
        gv_text = gv_lua.read_text(encoding="utf-8", errors="replace")
        m_target = re.search(r'liveTargetVersion\s*=\s*"([^"]+)"', gv_text)
        if m_target:
            live_target = m_target.group(1)
        m_list = re.search(r"treeVersionList\s*=\s*\{([^}]+)\}", gv_text)
        if m_list:
            tree_versions = re.findall(r'"([^"]+)"', m_list.group(1))
            if tree_versions:
                latest_tree = tree_versions[-1]

    # PoB2 does not store an authoritative GGG client build number; record honestly.
    game_version = f"poe2_pob_target_{live_target}_tree_{latest_tree}"
    return {
        "pob_root": str(pob_root),
        "pob_version": pob_version,
        "pob_tag_expected": PINNED_POB2_TAG,
        "pob_commit": commit,
        "pob_commit_expected": PINNED_POB2_COMMIT,
        "commit_matches_pin": commit == PINNED_POB2_COMMIT,
        "vendor_tree_unmodified": tree_clean,
        "live_target_version": live_target,
        "tree_versions_available": tree_versions,
        "latest_tree_version": latest_tree,
        "game_version": game_version,
        "game_version_confirmed": False,
        "game_version_note": (
            "PoB2 v0.27.0 exposes liveTargetVersion='0_1' and treeVersionList up to '1_0' "
            "plus item variant labels (e.g. 'Pre 0.2.0', 'Pre 0.4.0'), without a pinned GGG client patch build."
        ),
    }


def _classify_lua_or_json_file(rel_posix: str, full_path: Path) -> tuple[str, str]:
    size = full_path.stat().st_size
    if rel_posix in LEGACY_POE1_FILES:
        return "legacy_poe1_carryover", "Contains legacy PoE1 presets retained in upstream PoB2 v0.27.0 fork."
    if size <= 130 and rel_posix.startswith(("src/Data/Uniques/", "src/Data/Mod")):
        text = full_path.read_text(encoding="utf-8", errors="replace")
        stripped = re.sub(r"--[^\n]*", "", text)
        stripped = re.sub(r"\s+", "", stripped)
        if stripped in ("return{}", ""):
            return "empty_placeholder", "Upstream empty table placeholder (0 records in PoB2 v0.27.0)."
    return "populated", "Structured upstream PoB2 data module."


def scan_knowledge_source_files(pob_root: Path = POB2_ROOT) -> list[dict[str, Any]]:
    """Scan all relevant data/code sources in vendor/pob2 without modifying anything."""
    pob_root = Path(pob_root).resolve()
    src_dir = pob_root / "src"
    if not src_dir.is_dir():
        return []

    candidates: list[Path] = []
    explicit_files = [
        src_dir / "GameVersions.lua",
        src_dir / "Modules" / "Data.lua",
        src_dir / "Modules" / "ConfigOptions.lua",
        src_dir / "Modules" / "CalcTriggers.lua",
        src_dir / "TreeData" / "1_0" / "tree.json",
    ]
    for ef in explicit_files:
        if ef.is_file():
            candidates.append(ef)

    data_dir = src_dir / "Data"
    if data_dir.is_dir():
        for path in sorted(data_dir.rglob("*")):
            if not path.is_file():
                continue
            if path.suffix.lower() not in (".lua", ".json"):
                continue
            rel_data = path.relative_to(data_dir).as_posix()
            # Skip 4.6MB raw localization strings & ModCache internal bytecode cache in source manifest
            # unless directly needed; ModCache is used by HeadlessWrapper at runtime.
            if rel_data.startswith("StatDescriptions/"):
                continue
            if rel_data in ("ModCache.lua", "QueryMods.lua", "TradeSiteStats.lua"):
                continue
            candidates.append(path)

    seen: set[str] = set()
    sources: list[dict[str, Any]] = []
    for path in sorted(candidates, key=lambda p: p.relative_to(pob_root).as_posix()):
        rel_posix = path.relative_to(pob_root).as_posix()
        if rel_posix in seen:
            continue
        seen.add(rel_posix)
        status, note = _classify_lua_or_json_file(rel_posix, path)
        kind = "pob2_json" if path.suffix.lower() == ".json" else "pob2_lua"
        sources.append(
            {
                "source_id": f"pob2:{rel_posix}",
                "source_kind": kind,
                "relative_path": rel_posix,
                "sha256": sha256_file(path),
                "byte_size": path.stat().st_size,
                "completeness_status": status,
                "notes": note,
            }
        )
    return sources


def compute_manifest_hash(sources: list[dict[str, Any]]) -> str:
    canonical = [
        {"source_id": s["source_id"], "sha256": s["sha256"], "byte_size": s["byte_size"]}
        for s in sorted(sources, key=lambda x: x["source_id"])
    ]
    raw = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def inventory_pob2_sources(pob_root: Path = POB2_ROOT) -> dict[str, Any]:
    """Build complete data source inventory and category audit for CLI/Panel/Docs."""
    pob_root = Path(pob_root).resolve()
    versions = detect_pob2_versions(pob_root)
    sources = scan_knowledge_source_files(pob_root)
    manifest_hash = compute_manifest_hash(sources)

    populated = [s for s in sources if s["completeness_status"] == "populated"]
    empty_placeholders = [s["relative_path"] for s in sources if s["completeness_status"] == "empty_placeholder"]
    legacy_files = [s["relative_path"] for s in sources if s["completeness_status"] == "legacy_poe1_carryover"]

    tree_summary: dict[str, Any] = {}
    tree_json = pob_root / "src" / "TreeData" / "1_0" / "tree.json"
    if tree_json.is_file():
        tdata = json.loads(tree_json.read_text(encoding="utf-8"))
        nodes = tdata.get("nodes") or {}
        classes = tdata.get("classes") or []
        asc_total = sum(len(c.get("ascendancies") or []) for c in classes)
        tree_summary = {
            "tree_version": "1_0",
            "raw_nodes_count": len(nodes),
            "classes_count": len(classes),
            "ascendancies_count": asc_total,
            "jewel_slots_count": len(tdata.get("jewelSlots") or []),
        }

    categories_audit = [
        {
            "category": spec.slug,
            "label_en": spec.label_en,
            "label_pl": spec.label_pl,
            "group": spec.group_name,
            "pob2_availability": spec.pob2_availability,
            "notes": spec.notes,
        }
        for spec in CATEGORY_SPECS
    ]

    missing_outside_pob2 = [
        {
            "domain": "market_prices_and_economy",
            "status": "missing_in_pob2",
            "reason": "PoB2 contains no market/trade prices for uniques, currencies, or rare item templates.",
        },
        {
            "domain": "drop_tables_and_acquisition",
            "status": "missing_in_pob2",
            "reason": "Only occasional 'League:' tags exist on uniques; boss drop tables, quest rewards, and uncut gem tiers by act are absent.",
        },
        {
            "domain": "affix_spawn_weights_and_crafting_odds",
            "status": "partial_boolean_only",
            "reason": "Data/ModItem.lua stores boolean 1/0 spawn flags in weightVal rather than true GGG datamined spawn weights.",
        },
        {
            "domain": "poe2_pinnacle_boss_presets",
            "status": "legacy_poe1_carryover",
            "reason": "Data/Bosses.lua and Data/BossSkills.lua still list PoE1 bosses (Shaper, Sirus, Maven, Venarius) in PoB2 v0.27.0.",
        },
        {
            "domain": "spatial_animation_and_combat_geometry",
            "status": "missing_in_pob2",
            "reason": "Animation wind-ups, projectile hitbox overlap, combo windows, and pack clearing speed are not modeled in PoB2.",
        },
    ]

    return {
        "status": "ok" if sources else "missing_vendor_pob2",
        "versions": versions,
        "manifest_sha256": manifest_hash,
        "source_counts": {
            "total_scanned_files": len(sources),
            "populated_files": len(populated),
            "empty_placeholder_files": len(empty_placeholders),
            "legacy_poe1_carryover_files": len(legacy_files),
            "total_bytes": sum(s["byte_size"] for s in sources),
        },
        "empty_placeholders": empty_placeholders,
        "legacy_poe1_carryover_files": legacy_files,
        "tree_1_0_preview": tree_summary,
        "categories": categories_audit,
        "missing_or_incomplete_domains": missing_outside_pob2,
        "sources": sources,
    }
