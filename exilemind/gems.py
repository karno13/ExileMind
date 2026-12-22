"""Deterministic offline parser for PoB2 src/Data/Gems.lua and XML socket groups (E02 / E04a foundation)."""
from __future__ import annotations

import hashlib
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

from exilemind.paths import PINNED_POB2_TAG, POB2_SRC_DIR

_ENTRY_HEADER_RE = re.compile(r'^\t\["([^"]+)"\]\s*=\s*\{\s*$')
_STR_FIELD_RE = re.compile(r'^\t\t([A-Za-z0-9_]+)\s*=\s*"([^"]*)",\s*$')
_INT_FIELD_RE = re.compile(r"^\t\t([A-Za-z0-9_]+)\s*=\s*(-?\d+),\s*$")
_TAG_LINE_RE = re.compile(r"^\t\t\t([A-Za-z0-9_]+)\s*=\s*true,\s*$")


@dataclass(frozen=True)
class GemEntry:
    pob_id: str
    name: str
    game_id: str
    variant_id: str
    granted_effect_id: str
    gem_type: str
    gem_family: str | None
    tags: tuple[str, ...]
    tag_string: str
    req_str: int
    req_dex: int
    req_int: int
    tier: int
    natural_max_level: int
    weapon_requirements: str | None = None

    @property
    def is_support(self) -> bool:
        return self.gem_type == "Support" or ("support" in self.tags and "grants_active_skill" not in self.tags)

    @property
    def is_lineage(self) -> bool:
        return "lineage" in self.tags


@dataclass(frozen=True)
class SocketedGemInfo:
    socket_group: int
    gem_index: int
    name_spec: str
    gem_id_attr: str | None
    variant_id_attr: str | None
    skill_id_attr: str | None
    level: int
    quality: int
    enabled: bool
    group_enabled: bool


class GemCatalog:
    """In-memory index of gems parsed directly from pinned vendor/pob2/src/Data/Gems.lua."""

    def __init__(
        self,
        gems: list[GemEntry],
        source_path: Path,
        source_sha256: str,
        pob_version: str = PINNED_POB2_TAG,
    ) -> None:
        self.source_path = source_path
        self.source_sha256 = source_sha256
        self.pob_version = pob_version
        self.all_gems: tuple[GemEntry, ...] = tuple(gems)
        self.by_pob_id: dict[str, GemEntry] = {g.pob_id: g for g in gems}
        self.by_game_and_variant: dict[tuple[str, str], GemEntry] = {
            (g.game_id, g.variant_id): g for g in gems if g.game_id and g.variant_id
        }
        self.by_game_id: dict[str, GemEntry] = {}
        for g in gems:
            if g.game_id and g.game_id not in self.by_game_id:
                self.by_game_id[g.game_id] = g
        self.by_granted_effect_id: dict[str, GemEntry] = {
            g.granted_effect_id: g for g in gems if g.granted_effect_id
        }
        self.by_name_lower: dict[str, list[GemEntry]] = {}
        for g in gems:
            self.by_name_lower.setdefault(g.name.lower(), []).append(g)

    @classmethod
    def load_from_pob_src(cls, pob_src_dir: Path = POB2_SRC_DIR) -> "GemCatalog":
        gems_lua = Path(pob_src_dir) / "Data" / "Gems.lua"
        raw_bytes = gems_lua.read_bytes()
        sha = hashlib.sha256(raw_bytes).hexdigest()
        text = raw_bytes.decode("utf-8", errors="replace")

        entries: list[GemEntry] = []
        cur_id: str | None = None
        str_fields: dict[str, str] = {}
        int_fields: dict[str, int] = {}
        tags: list[str] = []
        in_tags = False

        for line in text.splitlines():
            if cur_id is None:
                m_hdr = _ENTRY_HEADER_RE.match(line)
                if m_hdr:
                    cur_id = m_hdr.group(1)
                    str_fields = {}
                    int_fields = {}
                    tags = []
                    in_tags = False
                continue

            if line == "\t},":
                entries.append(
                    GemEntry(
                        pob_id=cur_id,
                        name=str_fields.get("name", ""),
                        game_id=str_fields.get("gameId", ""),
                        variant_id=str_fields.get("variantId", ""),
                        granted_effect_id=str_fields.get("grantedEffectId", ""),
                        gem_type=str_fields.get("gemType", ""),
                        gem_family=str_fields.get("gemFamily"),
                        tags=tuple(tags),
                        tag_string=str_fields.get("tagString", ""),
                        req_str=int_fields.get("reqStr", 0),
                        req_dex=int_fields.get("reqDex", 0),
                        req_int=int_fields.get("reqInt", 0),
                        tier=int_fields.get("Tier", 0),
                        natural_max_level=int_fields.get("naturalMaxLevel", 20),
                        weapon_requirements=str_fields.get("weaponRequirements"),
                    )
                )
                cur_id = None
                continue

            if line == "\t\ttags = {":
                in_tags = True
                continue
            if in_tags:
                if line == "\t\t},":
                    in_tags = False
                else:
                    m_tag = _TAG_LINE_RE.match(line)
                    if m_tag:
                        tags.append(m_tag.group(1))
                continue

            m_str = _STR_FIELD_RE.match(line)
            if m_str:
                str_fields[m_str.group(1)] = m_str.group(2)
                continue

            m_int = _INT_FIELD_RE.match(line)
            if m_int:
                int_fields[m_int.group(1)] = int(m_int.group(2))

        return cls(entries, source_path=gems_lua, source_sha256=sha)

    def resolve(self, identifier: str) -> GemEntry | None:
        """Resolve gem by exact PoB id, gameId, grantedEffectId, or case-insensitive display name."""
        if identifier in self.by_pob_id:
            return self.by_pob_id[identifier]
        if identifier in self.by_game_id:
            return self.by_game_id[identifier]
        if identifier in self.by_granted_effect_id:
            return self.by_granted_effect_id[identifier]
        matches = self.by_name_lower.get(identifier.strip().lower())
        if matches:
            for m in matches:
                if m.is_support:
                    return m
            return matches[0]
        return None

    def resolve_socketed(self, info: SocketedGemInfo) -> GemEntry | None:
        if info.gem_id_attr and info.variant_id_attr:
            exact = self.by_game_and_variant.get((info.gem_id_attr, info.variant_id_attr))
            if exact:
                return exact
        if info.gem_id_attr:
            by_gid = self.by_pob_id.get(info.gem_id_attr) or self.by_game_id.get(info.gem_id_attr)
            if by_gid:
                return by_gid
        if info.skill_id_attr and info.skill_id_attr in self.by_granted_effect_id:
            return self.by_granted_effect_id[info.skill_id_attr]
        if info.name_spec:
            return self.resolve(info.name_spec)
        return None

    def support_gems(self, include_lineage: bool = False) -> list[GemEntry]:
        out = [g for g in self.all_gems if g.is_support]
        if not include_lineage:
            out = [g for g in out if not g.is_lineage]
        return out


def extract_xml_socket_groups(xml_text: str) -> list[SocketedGemInfo]:
    """Extract all socketed gems across the active SkillSet in a PoB2 XML document."""
    root = ET.fromstring(xml_text)
    if root.tag != "PathOfBuilding2":
        raise ValueError(f"Expected PathOfBuilding2 root tag, got {root.tag}")

    skills_elem = root.find("Skills")
    if skills_elem is None:
        return []

    active_set_id = skills_elem.attrib.get("activeSkillSet", "1")
    target_container = None
    for sset in skills_elem.findall("SkillSet"):
        if sset.attrib.get("id") == active_set_id:
            target_container = sset
            break
    if target_container is None:
        skill_sets = skills_elem.findall("SkillSet")
        target_container = skill_sets[0] if skill_sets else skills_elem

    extracted: list[SocketedGemInfo] = []
    for g_idx, skill_node in enumerate(target_container.findall("Skill"), start=1):
        group_enabled = skill_node.attrib.get("enabled", "true").lower() != "false"
        for gem_idx, gem_node in enumerate(skill_node.findall("Gem"), start=1):
            gem_enabled = gem_node.attrib.get("enabled", "true").lower() != "false"
            extracted.append(
                SocketedGemInfo(
                    socket_group=g_idx,
                    gem_index=gem_idx,
                    name_spec=gem_node.attrib.get("nameSpec", ""),
                    gem_id_attr=gem_node.attrib.get("gemId"),
                    variant_id_attr=gem_node.attrib.get("variantId"),
                    skill_id_attr=gem_node.attrib.get("skillId"),
                    level=int(gem_node.attrib.get("level", "1")),
                    quality=int(gem_node.attrib.get("quality", "0")),
                    enabled=gem_enabled,
                    group_enabled=group_enabled,
                )
            )
    return extracted
