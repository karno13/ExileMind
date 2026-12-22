"""Map a PoB2 XML export to knowledge without modifying the build."""
from __future__ import annotations

from collections import Counter, defaultdict
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET

from .query import KnowledgeQuery

ITEM_CATEGORIES = ("base_item", "unique_item", "flask", "charm", "jewel")
GEM_CATEGORIES = ("active_skill_gem", "spirit_gem", "support_gem", "granted_skill")
METRICS = ("CombinedDPS", "IgniteDPS", "ManaCost", "ManaPerSecondCost", "ManaRegenRecovery", "Spirit")


def _template(line):
    return re.sub(r"\(\d+(?:\.\d+)?-\d+(?:\.\d+)?\)|\d+(?:\.\d+)?", "#", line.casefold().strip())


def _selected(parent, tag, field):
    if parent is None:
        return None
    parts = parent.findall(tag)
    selected = parent.get(field)
    if selected is None:
        return parts[0] if len(parts) == 1 else None
    return next((part for n, part in enumerate(parts, 1)
                 if (part.get("id") or str(n)) == selected), None)


def map_character(db, xml_path, *, measurement=None):
    """Return exact, ambiguous and unresolved links with original build context."""
    with Path(xml_path).open("rb") as stream:
        raw = stream.read(8 * 1024 * 1024 + 1)
    if len(raw) > 8 * 1024 * 1024 or b"<!DOCTYPE" in raw.replace(b"\0", b"").upper():
        raise ValueError("Unsupported XML size or DOCTYPE")
    root = ET.fromstring(raw)
    if root.tag not in {"PathOfBuilding2", "PathOfBuilding"} or root.find("Build") is None:
        raise ValueError("Expected a PoB2 PathOfBuilding export")
    build = root.find("Build")
    query = KnowledgeQuery(db)
    rows = []
    issues = []

    def candidates(categories, field, value):
        if not value:
            return []
        marks = ",".join("?" for _ in categories)
        return db.conn.execute(f"""
            SELECT entity_id,name,category,source_id,completeness_status
            FROM entities WHERE is_active=1 AND category IN ({marks}) AND {field} ORDER BY entity_id
        """, (*categories, value)).fetchall()

    def add(kind, label, matches, method, **context):
        item = {"kind": kind, "input": label, "method": method, **context,
                "status": "matched" if len(matches) == 1 else "ambiguous" if matches else "unmatched",
                "matches": [dict(m) for m in matches]}
        rows.append(item)
        return item

    for attr, kind in (("className", "character_class"), ("ascendClassName", "ascendancy")):
        name = build.get(attr)
        if name:
            add(kind, name, candidates((kind,), "lower(name)=lower(?)", name), "exact_name")

    skills = root.find("Skills")
    skillset = _selected(skills, "SkillSet", "activeSkillSet")
    if skillset is None and skills is not None and skills.find("Skill") is not None:
        skillset = skills
    if skillset is None:
        issues.append("active_skill_set_unknown")
    requirements = []
    for group_index, group in enumerate(skillset.findall("Skill") if skillset is not None else [], 1):
        for gem in group.findall("Gem"):
            gem_id = gem.get("gemId")
            matches = candidates(GEM_CATEGORIES, "source_key=?", gem_id)
            method = "pob_gem_id"
            if not matches:
                matches = candidates(GEM_CATEGORIES, "json_extract(normalized_json,'$.game_id')=?", gem_id)
                method = "game_gem_id"
            if not matches and gem.get("skillId"):
                matches = candidates(GEM_CATEGORIES, "json_extract(normalized_json,'$.granted_effect_id')=?", gem.get("skillId"))
                method = "granted_effect"
            if not matches:
                matches = candidates(GEM_CATEGORIES, "lower(name)=lower(?)", gem.get("nameSpec"))
                method = "exact_name"
            is_support = len(matches) == 1 and matches[0]["category"] == "support_gem"
            kind = "support_gem" if is_support else "active_skill" if len(matches) == 1 else "gem"
            enabled = group.get("enabled", "true") == "true" and gem.get("enabled", "true") == "true"
            add(kind, gem.get("nameSpec") or gem_id, matches, method, group=group_index,
                enabled=enabled, level=gem.get("level"))
            if enabled and len(matches) == 1:
                requirements.extend(e | {"socket_group": group_index, "gem_level": gem.get("level")}
                                    for e in query.edges(matches[0]["entity_id"], "out", 500)
                                    if e["type"] in {"requires", "consumes", "has_resource_cost", "restricts_mechanic", "reserves"})

    tree = _selected(root.find("Tree"), "Spec", "activeSpec")
    if tree is None or not tree.get("treeVersion"):
        issues.append("active_tree_or_version_unknown")
    else:
        version = tree.get("treeVersion")
        for node in filter(None, tree.get("nodes", "").split(",")):
            matches = [r for cat in ("passive_node", "notable", "keystone")
                       for r in candidates((cat,), "entity_id=?", f"{'passive' if cat == 'passive_node' else cat}:{version}:{node}")]
            add("passive_node", node, matches, "tree_version_and_node_id", tree_version=version)

    items = root.find("Items")
    itemset = _selected(items, "ItemSet", "activeItemSet")
    slots = itemset.findall("Slot") if itemset is not None else []
    if not slots and items is not None:
        slots = items.findall("Slot")
    if not slots:
        issues.append("equipped_slots_unknown")
    by_id = {item.get("id"): item for item in items.findall("Item")} if items is not None else {}
    modifiers = defaultdict(list)

    def index_modifiers():
        for row in db.conn.execute("""
            SELECT entity_id,name,category,source_id,completeness_status,normalized_json
            FROM entities WHERE is_active=1 AND category IN ('item_modifier','rune','unique_item','base_item')
        """):
            data = json.loads(row["normalized_json"])
            lines = list(data.get("lines") or [])
            if row["category"] == "rune":
                for slot in (data.get("slots") or {}).values():
                    lines.extend(slot.get("lines") or [])
            for field in ("explicits", "implicits", "parsed_implicits"):
                lines.extend(p["line"] for p in (data.get(field) or []) if isinstance(p, dict) and p.get("line"))
            for line in {_template(line) for line in lines if isinstance(line, str) and line.strip()}:
                modifiers[line].append({k: row[k] for k in row.keys() if k != "normalized_json"})

    if slots:
        index_modifiers()
    weapon_set = (items.get("weaponSet") or (itemset.get("weaponSet") if itemset is not None else None)) if items is not None else None
    for slot in slots:
        item_id = slot.get("itemId") or "0"
        if item_id == "0":
            continue
        slot_name = slot.get("name")
        item = by_id.get(item_id)
        lines = [line.strip() for line in (item.text or "").splitlines() if line.strip()] if item is not None else []
        if len(lines) < 2:
            add("equipment", slot_name, [], "item_reference", item_id=item_id)
            continue
        rarity = lines[0].removeprefix("Rarity: ").upper()
        name = lines[1] if rarity in {"UNIQUE", "RELIC", "NORMAL"} else (lines[2] if len(lines) > 2 else lines[1])
        cats = ("unique_item",) if rarity in {"UNIQUE", "RELIC"} else tuple(c for c in ITEM_CATEGORIES if c != "unique_item")
        add("equipment", name, candidates(cats, "lower(name)=lower(?)", name), "exact_name",
            slot=slot_name, weapon_set=weapon_set)
        split_at = next((i for i, line in enumerate(lines) if line.startswith("Implicits:")), None)
        if split_at is None:
            issues.append(f"modifier_section_unknown:{slot_name}")
            continue
        for line in lines[split_at + 1:]:
            add("item_modifier", line, modifiers.get(_template(line), []), "modifier_text_template",
                slot=slot_name, applicability="unknown")

    return {"build": {"level": build.get("level"), "tree_version": tree.get("treeVersion") if tree is not None else None},
            "counts": dict(Counter(row["status"] for row in rows)), "elements": rows,
            "issues": issues, "resource_requirements": requirements,
            "active_mechanics": {"status": "simulation" if measurement and measurement.status == "ok" else "unknown", "observations": observed_mechanics(measurement), "candidates": [
                {"id": ("mechanic:spirit" if e["type"] == "reserves" else "mechanic:skill-costs"), "evidence": e}
                for e in requirements if e["type"] in {"consumes", "has_resource_cost", "reserves"}]},
            "simulation": simulation_summary(measurement) if measurement else {"status": "unknown"}}


def simulation_summary(result):
    return {"status": "simulation" if result.status == "ok" else "unknown",
            "engine_status": result.status, "version": result.pob_version,
            "commit": result.pob_commit, "scenario": result.scenario,
            "input_sha256": result.input_xml_hash, "rejection_reason": result.rejection_reason,
            "metrics": {m: result.metrics.get(m) if result.status == "ok" else None for m in METRICS}}


def observed_mechanics(result):
    if result is None or result.status != "ok":
        return []
    metrics = {"skill-costs": "ManaCost", "ignite": "IgniteDPS",
               "recovery": "ManaRegenRecovery", "energy-shield": "EnergyShield"}
    return [{"id": "mechanic:" + mechanism, "metric": metric, "value": result.metrics[metric],
             "source": "PoB2 mainOutput", "status": "simulation", "commit": result.pob_commit,
             "scenario": result.scenario}
            for mechanism, metric in metrics.items() if (result.metric_value(metric) or 0) > 0]
