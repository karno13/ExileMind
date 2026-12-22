"""Deep structural PoB2 XML parser supporting multi-set trees, items, weapon sets, runes, jewels, and skills."""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from typing import Any

from .codec import parse_and_validate_pob2_xml

STANDARD_EQUIPMENT_SLOTS: tuple[str, ...] = (
    "Weapon 1",
    "Weapon 2",
    "Helmet",
    "Body Armour",
    "Gloves",
    "Boots",
    "Amulet",
    "Ring 1",
    "Ring 2",
    "Belt",
)

SWAP_WEAPON_SLOTS: tuple[str, ...] = (
    "Weapon 1 Swap",
    "Weapon 2 Swap",
    "Weapon 1 Set 3",
    "Weapon 2 Set 3",
)

_POB_TAG_PREFIX_RE = re.compile(r"^(\{[^{}]*\})+")
_ANOINT_LINE_RE = re.compile(r"^Allocates\s+(.+)$", re.IGNORECASE)


def _bool_attr(elem: ET.Element, attr: str, default: bool = True) -> bool:
    val = elem.attrib.get(attr)
    if val is None:
        return default
    return val.strip().lower() not in {"false", "0", "nil", "no"}


def _int_attr(elem: ET.Element, attr: str, default: int = 0) -> int:
    val = elem.attrib.get(attr)
    if val is None:
        return default
    try:
        return int(float(val))
    except (ValueError, OverflowError):
        return default


def _select_active_child(parent: ET.Element | None, child_tag: str, active_attr: str) -> tuple[ET.Element | None, list[ET.Element], str | None]:
    if parent is None:
        return None, [], None
    children = parent.findall(child_tag)
    selected_id = parent.attrib.get(active_attr)
    if not children:
        return None, [], selected_id
    if selected_id is None:
        if len(children) > 1:
            raise ValueError(f"Missing {active_attr} for multiple {child_tag} entries")
        return children[0], children, children[0].get("id", "1")
    for idx, ch in enumerate(children, start=1):
        cid = ch.attrib.get("id") or str(idx)
        if cid == selected_id:
            return ch, children, selected_id
    raise ValueError(f"Unknown {active_attr}: {selected_id}")


def parse_raw_item_block(item_id: str, raw_text: str) -> dict[str, Any]:
    """Parse PoB2 <Item> text block into rarity, name, base_type, flags, implicits, and explicits."""
    lines = [ln.strip() for ln in (raw_text or "").splitlines() if ln.strip()]
    if not lines:
        return {
            "item_id": item_id,
            "rarity": "UNKNOWN",
            "name": f"Item #{item_id}",
            "base_type": None,
            "quality": 0,
            "level_req": 0,
            "item_level": None,
            "corrupted": False,
            "mirrored": False,
            "fractured": False,
            "anointed_notable": None,
            "implicits": [],
            "explicits": [],
            "raw_lines": [],
        }

    idx = 0
    rarity = "NORMAL"
    if lines[0].startswith("Rarity:"):
        rarity = lines[0].split(":", 1)[1].strip().upper()
        idx = 1

    name = lines[idx] if idx < len(lines) else f"Item #{item_id}"
    idx += 1
    base_type: str | None = None
    if rarity in {"RARE", "UNIQUE", "RELIC"} and idx < len(lines) and ":" not in lines[idx]:
        base_type = lines[idx]
        idx += 1
    else:
        # For NORMAL / MAGIC items, PoB2 either puts base_type on the single name line or next line
        base_type = name

    quality = 0
    level_req = 0
    item_level: int | None = None
    spirit_base: int | None = None
    charm_slots: int | None = None
    sockets_str: str | None = None
    implicit_count: int | None = None

    while idx < len(lines):
        ln = lines[idx]
        if ln.startswith("Implicits:"):
            try:
                implicit_count = int(ln.split(":", 1)[1].strip())
            except (ValueError, OverflowError):
                implicit_count = 0
            idx += 1
            break
        if ln.startswith("Quality:"):
            m = re.search(r"(\d+)", ln)
            quality = int(m.group(1)) if m else 0
        elif ln.startswith("LevelReq:"):
            m = re.search(r"(\d+)", ln)
            level_req = int(m.group(1)) if m else 0
        elif ln.startswith("Item Level:"):
            m = re.search(r"(\d+)", ln)
            item_level = int(m.group(1)) if m else None
        elif ln.startswith("Spirit:"):
            m = re.search(r"(\d+)", ln)
            spirit_base = int(m.group(1)) if m else None
        elif ln.startswith("Charm Slots:"):
            m = re.search(r"(\d+)", ln)
            charm_slots = int(m.group(1)) if m else None
        elif ln.startswith("Sockets:"):
            sockets_str = ln.split(":", 1)[1].strip()
        idx += 1

    corrupted = False
    mirrored = False
    fractured = False
    anointed_notable: str | None = None
    implicits: list[dict[str, Any]] = []
    explicits: list[dict[str, Any]] = []

    mod_lines = lines[idx:] if implicit_count is not None else []
    taken_implicits = 0
    for raw_mod in mod_lines:
        if raw_mod == "Corrupted":
            corrupted = True
            continue
        if raw_mod == "Mirrored":
            mirrored = True
            continue
        if raw_mod in {"--------", "Unidentified"}:
            continue
        if raw_mod.startswith("Variant:") or raw_mod.startswith("Selected Variant:") or raw_mod.startswith("League:"):
            continue

        tags_found = re.findall(r"\{([^{}]*)\}", raw_mod)
        clean_line = _POB_TAG_PREFIX_RE.sub("", raw_mod).strip()
        clean_line = re.sub(r"\{range:[0-9.]+\}", "", clean_line).strip()
        if not clean_line:
            continue

        is_enchant = any(t.startswith("enchant") for t in tags_found)
        is_rune = any(t.startswith("rune") for t in tags_found)
        is_fractured = any(t.startswith("fractured") for t in tags_found)
        is_desecrated = any("desecrated" in t or "veiled" in t for t in tags_found)
        is_corrupted_mod = any("corrupted" in t for t in tags_found)
        if is_fractured:
            fractured = True

        m_anoint = _ANOINT_LINE_RE.match(clean_line)
        if m_anoint:
            anointed_notable = m_anoint.group(1).strip()

        entry = {
            "raw": raw_mod,
            "text": clean_line,
            "is_enchant": is_enchant,
            "is_rune": is_rune,
            "is_fractured": is_fractured,
            "is_desecrated": is_desecrated,
            "is_corrupted_mod": is_corrupted_mod,
        }
        if implicit_count is not None and taken_implicits < implicit_count:
            entry["section"] = "enchant" if is_enchant else ("rune" if is_rune else "implicit")
            implicits.append(entry)
            taken_implicits += 1
        else:
            entry["section"] = "Fractured" if is_fractured else "explicit"
            explicits.append(entry)

    return {
        "item_id": item_id,
        "rarity": rarity,
        "name": name,
        "base_type": base_type,
        "quality": quality,
        "level_req": level_req,
        "item_level": item_level,
        "spirit_base": spirit_base,
        "charm_slots": charm_slots,
        "sockets": sockets_str,
        "corrupted": corrupted,
        "mirrored": mirrored,
        "fractured": fractured,
        "anointed_notable": anointed_notable,
        "implicit_section_present": implicit_count is not None,
        "implicits": implicits,
        "explicits": explicits,
        "raw_lines": lines,
    }


def parse_character_xml(
    xml_text: str,
    main_socket_group_override: int | None = None,
    main_skill_override: str | None = None,
) -> dict[str, Any]:
    """Extract complete multi-set character structure from PoB2 XML without mutating it."""
    text, root, xml_hash = parse_and_validate_pob2_xml(xml_text)
    build_el = root.find("Build")
    assert build_el is not None

    class_name = build_el.attrib.get("className") or "Unknown"
    ascendancy_name = build_el.attrib.get("ascendClassName") or "None"
    if ascendancy_name in {"", "None"}:
        ascendancy_name = "None"
    level = _int_attr(build_el, "level", 1)
    target_version = build_el.attrib.get("targetVersion") or "unknown"
    xml_main_socket_group = _int_attr(build_el, "mainSocketGroup", 0)

    # Saved <PlayerStat> snapshot inside XML (if saved by PoB2)
    saved_player_stats: dict[str, float] = {}
    for ps in build_el.findall("PlayerStat"):
        st_name = ps.attrib.get("stat")
        st_val = ps.attrib.get("value")
        if st_name and st_val is not None:
            try:
                saved_player_stats[st_name] = float(st_val)
            except (ValueError, OverflowError):
                pass

    # 1. Skills & multiple SkillSets
    skills_el = root.find("Skills")
    active_skillset_el, all_skillsets, active_skillset_id = _select_active_child(
        skills_el, "SkillSet", "activeSkillSet"
    )
    skill_sets_meta = [
        {
            "id": ss.attrib.get("id") or str(i),
            "title": ss.attrib.get("title") or f"Skill Set {i}",
            "groups_count": len(ss.findall("Skill")),
            "is_active": (ss is active_skillset_el),
        }
        for i, ss in enumerate(all_skillsets, start=1)
    ]
    group_parent = active_skillset_el if active_skillset_el is not None else skills_el
    socket_groups: list[dict[str, Any]] = []
    for g_idx, sk_el in enumerate(group_parent.findall("Skill") if group_parent is not None else [], start=1):
        group_enabled = _bool_attr(sk_el, "enabled", True)
        include_full_dps = _bool_attr(sk_el, "includeInFullDPS", False)
        main_active_idx = _int_attr(sk_el, "mainActiveSkill", 1)
        slot_bound = sk_el.attrib.get("slot") or None
        label = sk_el.attrib.get("label") or ""
        set1 = _bool_attr(sk_el, "set1", True)
        set2 = _bool_attr(sk_el, "set2", True)

        gems: list[dict[str, Any]] = []
        for gem_idx, gem_el in enumerate(sk_el.findall("Gem"), start=1):
            gems.append(
                {
                    "gem_index": gem_idx,
                    "name_spec": gem_el.attrib.get("nameSpec") or "",
                    "gem_id": gem_el.attrib.get("gemId") or None,
                    "variant_id": gem_el.attrib.get("variantId") or None,
                    "skill_id": gem_el.attrib.get("skillId") or None,
                    "level": _int_attr(gem_el, "level", 1),
                    "quality": _int_attr(gem_el, "quality", 0),
                    "enabled": _bool_attr(gem_el, "enabled", True),
                    "corrupted": _bool_attr(gem_el, "corrupted", False),
                    "count": _int_attr(gem_el, "count", 1),
                }
            )

        socket_groups.append(
            {
                "group_index": g_idx,
                "label": label,
                "slot": slot_bound,
                "enabled": group_enabled,
                "include_in_full_dps": include_full_dps,
                "main_active_skill_index": main_active_idx,
                "weapon_set_1": set1,
                "weapon_set_2": set2,
                "weapon_set_3": _bool_attr(sk_el, "set3", True),
                "gems": gems,
            }
        )

    # Resolve main socket group without blindly assuming group #1
    resolved_group, main_skill_ambiguity = _resolve_main_socket_group(
        socket_groups=socket_groups,
        xml_main_group=xml_main_socket_group,
        group_override=main_socket_group_override,
        skill_override=main_skill_override,
    )

    # 2. Passive Tree & multiple Specs + Weapon Set passives + Jewel Sockets
    tree_el = root.find("Tree")
    active_spec_el, all_specs, active_spec_id = _select_active_child(tree_el, "Spec", "activeSpec")
    tree_specs_meta: list[dict[str, Any]] = []
    for i, sp in enumerate(all_specs, start=1):
        n_list = [int(x) for x in sp.attrib.get("nodes", "").split(",") if x.strip().isdigit()]
        tree_specs_meta.append(
            {
                "index": i,
                "title": sp.attrib.get("title") or f"Tree {i}",
                "tree_version": sp.attrib.get("treeVersion") or "unknown",
                "nodes_count": len(n_list),
                "is_active": (sp is active_spec_el),
            }
        )

    allocated_nodes: list[int] = []
    weapon_set_1_nodes: list[int] = []
    weapon_set_2_nodes: list[int] = []
    weapon_set_3_nodes: list[int] = []
    attribute_overrides: dict[str, list[int]] = {"str": [], "dex": [], "int": []}
    tree_jewel_sockets: list[dict[str, Any]] = []
    tree_version = "unknown"

    if active_spec_el is not None:
        tree_version = active_spec_el.attrib.get("treeVersion") or "unknown"
        allocated_nodes = [
            int(x) for x in active_spec_el.attrib.get("nodes", "").split(",") if x.strip().isdigit()
        ]
        ws1_raw = active_spec_el.attrib.get("nodesSet1") or active_spec_el.attrib.get("weaponSet1Nodes") or ""
        ws2_raw = active_spec_el.attrib.get("nodesSet2") or active_spec_el.attrib.get("weaponSet2Nodes") or ""
        def node_ids(index: int, fallback: str = "") -> str:
            child = active_spec_el.find(f"WeaponSet{index}")
            return child.get("nodes", fallback) if child is not None else fallback

        ws1_raw = node_ids(1, ws1_raw)
        ws2_raw = node_ids(2, ws2_raw)
        weapon_set_3_nodes = [int(x) for x in node_ids(3).split(",") if x.strip().isdigit()]
        weapon_set_1_nodes = [int(x) for x in ws1_raw.split(",") if x.strip().isdigit()]
        weapon_set_2_nodes = [int(x) for x in ws2_raw.split(",") if x.strip().isdigit()]

        ov_el = active_spec_el.find("Overrides")
        if ov_el is not None:
            ao = ov_el.find("AttributeOverride")
            if ao is not None:
                attribute_overrides["str"] = [int(x) for x in ao.attrib.get("strNodes", "").split(",") if x.strip().isdigit()]
                attribute_overrides["dex"] = [int(x) for x in ao.attrib.get("dexNodes", "").split(",") if x.strip().isdigit()]
                attribute_overrides["int"] = [int(x) for x in ao.attrib.get("intNodes", "").split(",") if x.strip().isdigit()]

        socks_el = active_spec_el.find("Sockets")
        if socks_el is not None:
            for s_el in socks_el.findall("Socket"):
                nid = _int_attr(s_el, "nodeId", 0)
                iid = s_el.attrib.get("itemId") or "0"
                if nid > 0 and iid != "0":
                    tree_jewel_sockets.append({"node_id": nid, "item_id": iid})

    # 3. Items, multiple ItemSets, Weapon Sets, Runes, Flasks, Charms, Jewels
    items_el = root.find("Items")
    items_by_id: dict[str, dict[str, Any]] = {}
    if items_el is not None:
        for it_el in items_el.findall("Item"):
            iid = it_el.attrib.get("id") or ""
            if iid:
                items_by_id[iid] = parse_raw_item_block(iid, it_el.text or "")

    active_itemset_el, all_itemsets, active_itemset_id = _select_active_child(
        items_el, "ItemSet", "activeItemSet"
    )
    item_sets_meta = [
        {
            "id": iset.attrib.get("id") or str(i),
            "title": iset.attrib.get("title") or f"Item Set {i}",
            "weapon_set": _int_attr(iset, "weaponSet", 1),
            "is_active": (iset is active_itemset_el),
        }
        for i, iset in enumerate(all_itemsets, start=1)
    ]

    slot_parent = active_itemset_el if active_itemset_el is not None else items_el
    active_weapon_set = _int_attr(
        active_itemset_el if active_itemset_el is not None else (items_el if items_el is not None else build_el),
        "weaponSet",
        1,
    )

    equipped_slots: dict[str, dict[str, Any]] = {}
    rune_slots: list[dict[str, Any]] = []
    if slot_parent is not None:
        for sl_el in slot_parent.findall("Slot"):
            sname = sl_el.attrib.get("name") or ""
            iid = sl_el.attrib.get("itemId") or "0"
            if not sname or iid == "0":
                continue
            item_obj = items_by_id.get(iid)
            equipped_slots[sname] = {
                "slot": sname,
                "item_id": iid,
                "active": _bool_attr(sl_el, "active", True),
                "item": item_obj,
            }
        for rs_el in slot_parent.findall("RuneSlot"):
            rname = rs_el.attrib.get("runeName") or "None"
            rs_slot = rs_el.attrib.get("slotName") or ""
            rune_slots.append(
                {
                    "slot_name": rs_slot,
                    "rune_name": rname,
                    "populated": rname not in {"", "None"},
                }
            )

    socketed_jewels: list[dict[str, Any]] = []
    for js in tree_jewel_sockets:
        it = items_by_id.get(js["item_id"])
        if it:
            socketed_jewels.append({"node_id": js["node_id"], "item_id": js["item_id"], "item": it})

    # 4. ConfigTab active ConfigSet inputs & custom modifiers
    config_el = root.find("Config")
    active_cfg_el, all_cfgs, _ = _select_active_child(config_el, "ConfigSet", "activeConfigSet")
    cfg_parent = active_cfg_el if active_cfg_el is not None else config_el
    config_inputs: dict[str, Any] = {}
    custom_modifiers: list[str] = []
    if cfg_parent is not None:
        for inp_el in cfg_parent.findall("Input"):
            iname = inp_el.attrib.get("name")
            if not iname:
                continue
            if "boolean" in inp_el.attrib:
                config_inputs[iname] = inp_el.attrib["boolean"].lower() == "true"
            elif "number" in inp_el.attrib:
                try:
                    config_inputs[iname] = float(inp_el.attrib["number"])
                except (ValueError, OverflowError):
                    config_inputs[iname] = inp_el.attrib["number"]
            elif "string" in inp_el.attrib:
                config_inputs[iname] = inp_el.attrib["string"]
        for cblock in cfg_parent.findall("CustomModifierBlock"):
            if _bool_attr(cblock, "enabled", True) and cblock.text:
                for ln in cblock.text.splitlines():
                    t = ln.strip()
                    if t and not t.startswith("#"):
                        custom_modifiers.append(t)

    missing_standard_slots = [s for s in STANDARD_EQUIPMENT_SLOTS if s not in equipped_slots]
    anointments = [
        {"slot": sname, "item_name": ed["item"]["name"], "notable": ed["item"]["anointed_notable"]}
        for sname, ed in equipped_slots.items()
        if ed.get("item") and ed["item"].get("anointed_notable")
    ]

    return {
        "xml_sha256": xml_hash,
        "identity": {
            "class_name": class_name,
            "ascendancy_name": ascendancy_name,
            "level": level,
            "target_version": target_version,
            "tree_version": tree_version,
        },
        "loadouts": {
            "skill_sets": skill_sets_meta,
            "active_skill_set_id": active_skillset_id,
            "tree_specs": tree_specs_meta,
            "active_tree_spec_id": active_spec_id,
            "item_sets": item_sets_meta,
            "active_item_set_id": active_itemset_id,
            "active_weapon_set": active_weapon_set,
        },
        "skills": {
            "xml_main_socket_group": xml_main_socket_group,
            "resolved_main_socket_group": resolved_group,
            "main_skill_ambiguity": main_skill_ambiguity,
            "socket_groups": socket_groups,
        },
        "passive_tree": {
            "tree_version": tree_version,
            "allocated_nodes": allocated_nodes,
            "allocated_count": len(allocated_nodes),
            "weapon_set_1_nodes": weapon_set_1_nodes,
            "weapon_set_2_nodes": weapon_set_2_nodes,
            "weapon_set_3_nodes": weapon_set_3_nodes,
            "attribute_overrides": attribute_overrides,
            "jewel_sockets_populated": socketed_jewels,
        },
        "equipment": {
            "total_items_in_pool": len(items_by_id),
            "equipped_slots": equipped_slots,
            "missing_standard_slots": missing_standard_slots,
            "swap_weapons_populated": [s for s in SWAP_WEAPON_SLOTS if s in equipped_slots],
            "rune_slots": rune_slots,
            "anointments": anointments,
        },
        "config": {
            "inputs": config_inputs,
            "custom_modifiers": custom_modifiers,
            "config_sets_count": len(all_cfgs),
        },
        "saved_player_stats": saved_player_stats,
    }


def select_main_group(skills: dict[str, Any], group: int | None = None) -> int:
    choice = skills["main_skill_ambiguity"]
    if group is None:
        if choice["is_ambiguous"]:
            raise ValueError("Select the main skill group explicitly (--skill-group).")
        group = skills["resolved_main_socket_group"]
    if type(group) is not int or group not in {g["group_index"] for g in choice["candidates"]}:
        raise ValueError("Select an enabled skill group.")
    return group


def _resolve_main_socket_group(
    socket_groups: list[dict[str, Any]],
    xml_main_group: int,
    group_override: int | None,
    skill_override: str | None,
) -> tuple[int, dict[str, Any]]:
    """Determine main socket group from overrides or PoB2 settings without assuming group #1."""
    if not socket_groups:
        return 1, {"is_ambiguous": False, "reason": "no_socket_groups", "candidates": []}

    if group_override is not None and 1 <= group_override <= len(socket_groups):
        return group_override, {
            "is_ambiguous": False,
            "method": "user_socket_group_override",
            "candidates": [],
        }

    if skill_override:
        target = skill_override.strip().lower()
        for g in socket_groups:
            for gem in g["gems"]:
                if gem["name_spec"].strip().lower() == target:
                    return g["group_index"], {
                        "is_ambiguous": False,
                        "method": "user_skill_name_override",
                        "candidates": [],
                    }

    enabled_groups = [
        g
        for g in socket_groups
        if g["enabled"] and any(gem["enabled"] for gem in g["gems"])
    ]
    full_dps_groups = [g for g in enabled_groups if g["include_in_full_dps"]]

    # Check if PoB2's explicit mainSocketGroup points to a valid enabled group
    xml_group_obj = (
        socket_groups[xml_main_group - 1]
        if 1 <= xml_main_group <= len(socket_groups)
        else None
    )

    candidate_summaries = [
        {
            "group_index": g["group_index"],
            "label": g["label"],
            "primary_gem": next((gm["name_spec"] for gm in g["gems"] if gm["enabled"]), ""),
            "links_count": sum(1 for gm in g["gems"] if gm["enabled"]),
            "include_in_full_dps": g["include_in_full_dps"],
        }
        for g in enabled_groups
    ]

    if xml_group_obj is not None and xml_group_obj["enabled"] and any(gm["enabled"] for gm in xml_group_obj["gems"]):
        # Flag ambiguity if another enabled group has MORE linked gems or includeInFullDPS while xml_main_group does not
        xml_links = sum(1 for gm in xml_group_obj["gems"] if gm["enabled"])
        stronger_rivals = [
            g
            for g in enabled_groups
            if g["group_index"] != xml_main_group
            and (
                (g["include_in_full_dps"] and not xml_group_obj["include_in_full_dps"])
                or sum(1 for gm in g["gems"] if gm["enabled"]) > xml_links + 1
            )
        ]
        return xml_main_group, {
            "is_ambiguous": bool(stronger_rivals) or len(full_dps_groups) > 1,
            "method": "pob2_xml_main_socket_group",
            "reason": (
                "Multiple FullDPS or higher-link groups detected alongside PoB2 mainSocketGroup"
                if (stronger_rivals or len(full_dps_groups) > 1)
                else "Selected directly from PoB2 Build.mainSocketGroup"
            ),
            "candidates": candidate_summaries,
        }

    # Fallback when xml_main_group points to a disabled/empty group: pick highest-linked FullDPS or enabled group
    pool = full_dps_groups if full_dps_groups else enabled_groups
    if pool:
        ranked = sorted(
            pool,
            key=lambda g: (
                1 if g["include_in_full_dps"] else 0,
                sum(1 for gm in g["gems"] if gm["enabled"]),
                -g["group_index"],
            ),
            reverse=True,
        )
        chosen = ranked[0]["group_index"]
        tied = len(ranked) > 1 and (
            sum(1 for gm in ranked[0]["gems"] if gm["enabled"])
            == sum(1 for gm in ranked[1]["gems"] if gm["enabled"])
        )
        return chosen, {
            "is_ambiguous": tied or len(pool) > 1,
            "method": "fallback_enabled_link_count",
            "reason": "PoB2 Build.mainSocketGroup pointed to an inactive/empty group; selected highest-link active group.",
            "candidates": candidate_summaries,
        }

    return 1, {"is_ambiguous": True, "method": "fallback_first", "reason": "No enabled gems found", "candidates": []}
