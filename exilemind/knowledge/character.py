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

_NUM_OR_RANGE_RE = re.compile(r"\((\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)\)|(\d+(?:\.\d+)?)")
_POB_TAG_PREFIX_RE = re.compile(r"^(\{[^{}]*\})+")
_ANOINT_RE = re.compile(r"^Allocates\s+(.+)$", re.IGNORECASE)


def _clean_mod_line(raw_line: str) -> tuple[str, list[str]]:
    tags = re.findall(r"\{([^{}]*)\}", raw_line)
    cleaned = _POB_TAG_PREFIX_RE.sub("", raw_line).strip()
    cleaned = re.sub(r"\{range:[0-9.]+\}", "", cleaned).strip()
    return cleaned, tags


def _template(line: str) -> str:
    return _NUM_OR_RANGE_RE.sub("#", line.casefold().strip())


def _line_matches_numeric_range(actual_line: str, pattern_line: str) -> bool:
    """Return True when actual_line shares pattern_line's template and every number lies inside [min, max]."""
    if _template(actual_line) != _template(pattern_line):
        return False
    actual_tokens = list(_NUM_OR_RANGE_RE.finditer(actual_line))
    pattern_tokens = list(_NUM_OR_RANGE_RE.finditer(pattern_line))
    if len(actual_tokens) != len(pattern_tokens):
        return False
    for act_m, pat_m in zip(actual_tokens, pattern_tokens):
        if act_m.group(1) is not None:
            act_lo = float(act_m.group(1))
            act_hi = float(act_m.group(2))
        else:
            act_lo = act_hi = float(act_m.group(3))

        if pat_m.group(1) is not None:
            lo = min(float(pat_m.group(1)), float(pat_m.group(2)))
            hi = max(float(pat_m.group(1)), float(pat_m.group(2)))
            if act_lo < lo - 1e-9 or act_hi > hi + 1e-9:
                return False
        else:
            exact = float(pat_m.group(3))
            if abs(act_lo - exact) > 1e-9 or abs(act_hi - exact) > 1e-9:
                return False
    return True


def _spawn_weights_compatible(spawn_weights: object, base_tags: set[str]) -> bool:
    if not base_tags or not isinstance(spawn_weights, dict) or not spawn_weights:
        return True
    positive_keys = {k for k, v in spawn_weights.items() if isinstance(v, (int, float)) and v > 0}
    if not positive_keys:
        return True
    return bool(positive_keys & (base_tags | {"default"}))


def _selected(parent, tag, field):
    if parent is None:
        return None
    parts = parent.findall(tag)
    selected = parent.get(field)
    if selected is None:
        return parts[0] if len(parts) == 1 else None
    return next(
        (part for n, part in enumerate(parts, 1) if (part.get("id") or str(n)) == selected),
        None,
    )


def map_character(db, xml_path, *, measurement=None):
    """Return exact, ambiguous and unresolved links with original build context."""
    if isinstance(xml_path, (str, Path)) and not str(xml_path).lstrip("\ufeff \r\n\t").startswith("<"):
        with Path(xml_path).open("rb") as stream:
            raw = stream.read(8 * 1024 * 1024 + 1)
    else:
        raw = str(xml_path).encode("utf-8")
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
        return db.conn.execute(
            f"""
            SELECT entity_id,name,category,source_id,completeness_status
            FROM entities WHERE is_active=1 AND category IN ({marks}) AND {field} ORDER BY entity_id
            """,
            (*categories, value),
        ).fetchall()

    def candidate_with_norm(categories, field, value):
        if not value:
            return []
        marks = ",".join("?" for _ in categories)
        return db.conn.execute(
            f"""
            SELECT entity_id,name,category,source_id,completeness_status,normalized_json
            FROM entities WHERE is_active=1 AND category IN ({marks}) AND {field} ORDER BY entity_id
            """,
            (*categories, value),
        ).fetchall()

    def strip_norm(row_dict):
        return {k: v for k, v in row_dict.items() if k != "normalized_json" and not k.startswith("_")}

    def add(kind, label, matches, method, **context):
        clean_matches = [strip_norm(dict(m)) for m in matches]
        item = {
            "kind": kind,
            "input": label,
            "method": method,
            **context,
            "status": "matched" if len(clean_matches) == 1 else "ambiguous" if clean_matches else "unmatched",
            "matches": clean_matches,
        }
        rows.append(item)
        return item

    for attr, kind in (("className", "character_class"), ("ascendClassName", "ascendancy")):
        name = build.get(attr)
        if name and name != "None":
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
                matches = candidates(
                    GEM_CATEGORIES,
                    "json_extract(normalized_json,'$.granted_effect_id')=?",
                    gem.get("skillId"),
                )
                method = "granted_effect"
            if not matches:
                matches = candidates(GEM_CATEGORIES, "lower(name)=lower(?)", gem.get("nameSpec"))
                method = "exact_name"
            is_support = len(matches) == 1 and matches[0]["category"] == "support_gem"
            kind = "support_gem" if is_support else "active_skill" if len(matches) == 1 else "gem"
            enabled = group.get("enabled", "true") == "true" and gem.get("enabled", "true") == "true"
            add(
                kind,
                gem.get("nameSpec") or gem_id,
                matches,
                method,
                group=group_index,
                enabled=enabled,
                level=gem.get("level"),
            )
            if enabled and len(matches) == 1:
                requirements.extend(
                    e | {"socket_group": group_index, "gem_level": gem.get("level")}
                    for e in query.edges(matches[0]["entity_id"], "out", 500)
                    if e["type"] in {"requires", "consumes", "has_resource_cost", "restricts_mechanic", "reserves"}
                )

    tree = _selected(root.find("Tree"), "Spec", "activeSpec")
    socketed_jewel_slots: list[tuple[str, str]] = []
    if tree is None or not tree.get("treeVersion"):
        issues.append("active_tree_or_version_unknown")
    else:
        version = tree.get("treeVersion")
        for node in filter(None, tree.get("nodes", "").split(",")):
            matches = [
                r
                for cat in ("passive_node", "notable", "keystone", "ascendancy_node")
                for r in candidates(
                    (cat,),
                    "entity_id=?",
                    f"{'passive' if cat == 'passive_node' else cat}:{version}:{node}",
                )
            ]
            add("passive_node", node, matches, "tree_version_and_node_id", tree_version=version)
        socks_el = tree.find("Sockets")
        if socks_el is not None:
            for s_el in socks_el.findall("Socket"):
                nid = s_el.get("nodeId")
                iid = s_el.get("itemId")
                if nid and iid and iid != "0":
                    socketed_jewel_slots.append((f"Tree Socket #{nid}", iid))

    items = root.find("Items")
    itemset = _selected(items, "ItemSet", "activeItemSet")
    slot_parent = itemset if itemset is not None else items
    slots = slot_parent.findall("Slot") if slot_parent is not None else []
    if not slots and items is not None:
        slots = items.findall("Slot")
    if not slots:
        issues.append("equipped_slots_unknown")

    # Map populated <RuneSlot> elements directly to rune entities
    if slot_parent is not None:
        for rs_el in slot_parent.findall("RuneSlot"):
            rname = (rs_el.get("runeName") or "").strip()
            if rname and rname != "None":
                add(
                    "rune",
                    rname,
                    candidates(("rune",), "lower(name)=lower(?)", rname),
                    "exact_name",
                    slot=rs_el.get("slotName"),
                )

    by_id = {item.get("id"): item for item in items.findall("Item")} if items is not None else {}
    modifiers_by_template: dict[str, list[dict]] = defaultdict(list)

    def index_modifiers():
        for row in db.conn.execute(
            """
            SELECT entity_id,name,category,source_id,completeness_status,normalized_json
            FROM entities WHERE is_active=1 AND category IN ('item_modifier','rune','unique_item','base_item')
            """
        ):
            data = json.loads(row["normalized_json"] or "{}")
            cat = row["category"]
            lines: list[str] = list(data.get("lines") or [])
            if cat == "rune":
                for rslot in (data.get("slots") or {}).values():
                    lines.extend(rslot.get("lines") or [])
            for field in ("explicits", "implicits", "parsed_implicits"):
                lines.extend(p["line"] for p in (data.get(field) or []) if isinstance(p, dict) and p.get("line"))

            clean_lines = [ln for ln in lines if isinstance(ln, str) and ln.strip()]
            templates_set = {_template(ln) for ln in clean_lines}
            rec = {
                "entity_id": row["entity_id"],
                "name": row["name"],
                "category": cat,
                "source_id": row["source_id"],
                "completeness_status": row["completeness_status"],
                "_lines": clean_lines,
                "_templates": templates_set,
                "_mod_domain": data.get("mod_domain"),
                "_mod_id": str(data.get("mod_id") or ""),
                "_spawn_weights": data.get("spawn_weights"),
            }
            for tmpl_key in templates_set:
                modifiers_by_template[tmpl_key].append(rec)

    all_item_refs: list[tuple[str, str]] = [
        (slot.get("name"), slot.get("itemId") or "0")
        for slot in slots
        if (slot.get("itemId") or "0") != "0"
    ] + socketed_jewel_slots

    if all_item_refs:
        index_modifiers()

    weapon_set = (
        (items.get("weaponSet") or (itemset.get("weaponSet") if itemset is not None else None))
        if items is not None
        else None
    )

    for slot_name, item_id in all_item_refs:
        item = by_id.get(item_id)
        lines = [line.strip() for line in (item.text or "").splitlines() if line.strip()] if item is not None else []
        if len(lines) < 2:
            add("equipment", slot_name, [], "item_reference", item_id=item_id)
            continue

        rarity = lines[0].removeprefix("Rarity: ").strip().upper()
        name = lines[1] if rarity in {"UNIQUE", "RELIC", "NORMAL"} else (lines[2] if len(lines) > 2 else lines[1])
        base_name = lines[2] if (rarity in {"RARE", "UNIQUE", "RELIC"} and len(lines) > 2 and ":" not in lines[2]) else name
        cats = ("unique_item",) if rarity in {"UNIQUE", "RELIC"} else tuple(c for c in ITEM_CATEGORIES if c != "unique_item")

        eq_matches = candidate_with_norm(cats, "lower(name)=lower(?)", name)
        add(
            "equipment",
            name,
            eq_matches,
            "exact_name",
            slot=slot_name,
            weapon_set=weapon_set,
        )

        # Resolve equipped base_item data (implicits + tags) to disambiguate implicits and affix pools
        base_rows = (
            eq_matches
            if (len(eq_matches) == 1 and eq_matches[0]["category"] in {"base_item", "flask", "charm", "jewel"})
            else candidate_with_norm(("base_item", "flask", "charm", "jewel"), "lower(name)=lower(?)", base_name)
        )
        equipped_base_row = dict(base_rows[0]) if len(base_rows) == 1 else None
        equipped_base_norm = json.loads(equipped_base_row["normalized_json"] or "{}") if equipped_base_row else {}
        base_tags: set[str] = set(equipped_base_norm.get("tags") or [])
        if "two_hand_weapon" not in base_tags and "twohand" not in base_tags:
            is_one_hand_weapon = bool(base_tags & {"one_hand_weapon", "onehand", "wand", "sceptre", "dagger", "claw", "flail"})
        else:
            is_one_hand_weapon = False

        equipped_unique_row = dict(eq_matches[0]) if (len(eq_matches) == 1 and eq_matches[0]["category"] == "unique_item") else None
        equipped_unique_norm = json.loads(equipped_unique_row["normalized_json"] or "{}") if equipped_unique_row else {}

        split_at = next((i for i, line in enumerate(lines) if line.startswith("Implicits:")), None)
        if split_at is None:
            issues.append(f"modifier_section_unknown:{slot_name}")
            continue
        try:
            implicit_count = int(lines[split_at].split(":", 1)[1].strip())
        except ValueError:
            implicit_count = 0

        is_corrupted = any(ln == "Corrupted" for ln in lines[split_at + 1 :])
        mod_entries: list[tuple[str, str, list[str], str]] = []
        taken_imp = 0
        for raw_mod in lines[split_at + 1 :]:
            if raw_mod in {"Corrupted", "Mirrored", "Unidentified", "--------"}:
                continue
            if raw_mod.startswith(("Variant:", "Selected Variant:", "League:")):
                continue
            clean_mod, mod_tags = _clean_mod_line(raw_mod)
            if not clean_mod:
                continue
            section = "implicit" if taken_imp < implicit_count else "explicit"
            if section == "implicit":
                taken_imp += 1
            mod_entries.append((raw_mod, clean_mod, mod_tags, section))

        explicit_templates_on_item = {_template(cm) for _, cm, _, sec in mod_entries if sec == "explicit"}

        for _raw_mod, clean_mod, mod_tags, section in mod_entries:
            # 1. Anointment line ("Allocates <Notable>")
            m_anoint = _ANOINT_RE.match(clean_mod)
            if m_anoint:
                notable_name = m_anoint.group(1).strip()
                notable_matches = candidates(("notable",), "lower(name)=lower(?)", notable_name)
                if notable_matches:
                    add(
                        "item_modifier",
                        clean_mod,
                        notable_matches,
                        "anointment_notable",
                        slot=slot_name,
                        section=section,
                        applicability="matched_notable",
                    )
                    continue

            # 2. Inline {rune} line
            if any(t.startswith("rune") for t in mod_tags):
                tmpl_cands = [c for c in modifiers_by_template.get(_template(clean_mod), []) if c["category"] == "rune"]
                exact_runes = [
                    c for c in tmpl_cands if any(_line_matches_numeric_range(clean_mod, pl) for pl in c["_lines"])
                ]
                add(
                    "item_modifier",
                    clean_mod,
                    exact_runes or tmpl_cands,
                    "rune_modifier_line",
                    slot=slot_name,
                    section="rune",
                    applicability="rune_slot",
                )
                continue

            # 3. Implicit section: check equipped base_item's own implicits first!
            if section == "implicit" and equipped_base_row is not None and not any(
                "corrupted" in t or t.startswith("enchant") for t in mod_tags
            ):
                base_imp_lines = [
                    p["line"]
                    for p in (equipped_base_norm.get("parsed_implicits") or equipped_base_norm.get("implicits") or [])
                    if isinstance(p, dict) and p.get("line")
                ]
                if not base_imp_lines and isinstance(equipped_base_norm.get("implicit"), str):
                    base_imp_lines = [ln.strip() for ln in equipped_base_norm["implicit"].splitlines() if ln.strip()]
                if any(_line_matches_numeric_range(clean_mod, bl) or _template(clean_mod) == _template(bl) for bl in base_imp_lines):
                    add(
                        "item_modifier",
                        clean_mod,
                        [equipped_base_row],
                        "equipped_base_item_implicit",
                        slot=slot_name,
                        section="implicit",
                        applicability="verified_base_implicit",
                    )
                    continue

            # 4. Unique item explicit: check equipped unique_item's own explicits first!
            if section == "explicit" and equipped_unique_row is not None:
                u_lines = [
                    p["line"]
                    for p in (equipped_unique_norm.get("explicits") or [])
                    if isinstance(p, dict) and p.get("line")
                ] + list(equipped_unique_norm.get("lines") or [])
                if any(_line_matches_numeric_range(clean_mod, ul) or _template(clean_mod) == _template(ul) for ul in u_lines):
                    add(
                        "item_modifier",
                        clean_mod,
                        [equipped_unique_row],
                        "equipped_unique_item_explicit",
                        slot=slot_name,
                        section="explicit",
                        applicability="verified_unique_explicit",
                    )
                    continue

            # 5. General item_modifier narrowing (domain, base tags, numeric roll range, hybrid overlap check)
            pool = modifiers_by_template.get(_template(clean_mod), [])
            if section == "explicit" and rarity in {"RARE", "MAGIC"}:
                pool = [c for c in pool if c["category"] == "item_modifier"]

            is_desecrated_line = any("desecrated" in t or "veiled" in t for t in mod_tags)
            is_corrupted_line = is_corrupted or any("corrupted" in t for t in mod_tags)

            domain_filtered = []
            for c in pool:
                if c["category"] != "item_modifier":
                    domain_filtered.append(c)
                    continue
                dom = c["_mod_domain"]
                if dom == "Corruption" and not is_corrupted_line:
                    continue
                if dom == "Desecrated" and not is_desecrated_line:
                    continue
                if not _spawn_weights_compatible(c["_spawn_weights"], base_tags):
                    continue
                if is_one_hand_weapon and "TwoHand" in c["_mod_id"]:
                    continue
                domain_filtered.append(c)

            working_pool = domain_filtered if domain_filtered else pool

            # Prefer standard Item domain when line is not corrupted/desecrated and Item domain matches exist
            if not is_corrupted_line and not is_desecrated_line:
                std_item_pool = [
                    c for c in working_pool
                    if c["category"] == "item_modifier" and c["_mod_domain"] in (None, "", "Item")
                ]
                if std_item_pool:
                    working_pool = std_item_pool

            # Separate single-line mods vs multi-line hybrid mods whose ALL lines exist on the item
            single_line_in_range = [
                c
                for c in working_pool
                if len(c["_lines"]) == 1 and _line_matches_numeric_range(clean_mod, c["_lines"][0])
            ]
            possible_hybrids_on_item = [
                c
                for c in working_pool
                if len(c["_lines"]) > 1
                and c["_templates"].issubset(explicit_templates_on_item)
            ]

            if single_line_in_range and not possible_hybrids_on_item:
                method = "exact_tier_range_and_item_domain" if len(single_line_in_range) == 1 else "tier_range_candidates"
                applicability = "verified_single_affix" if len(single_line_in_range) == 1 else "multiple_tiers_in_range"
                add(
                    "item_modifier",
                    clean_mod,
                    single_line_in_range,
                    method,
                    slot=slot_name,
                    section=section,
                    applicability=applicability,
                )
            elif single_line_in_range and possible_hybrids_on_item:
                # Tooltip summing between pure + hybrid affix cannot be disambiguated from flat text alone
                combined = single_line_in_range + [
                    h for h in possible_hybrids_on_item if h["entity_id"] not in {s["entity_id"] for s in single_line_in_range}
                ]
                add(
                    "item_modifier",
                    clean_mod,
                    combined,
                    "hybrid_summing_candidates",
                    slot=slot_name,
                    section=section,
                    applicability="possible_hybrid_affix_combination",
                )
            else:
                # No single-line tier matched roll range (e.g. out-of-range synthetic PoB2 roll or pure multi-line mod)
                multi_in_range = [
                    c
                    for c in possible_hybrids_on_item
                    if any(_line_matches_numeric_range(clean_mod, pl) for pl in c["_lines"])
                ]
                fallback_matches = multi_in_range or [c for c in working_pool if len(c["_lines"]) == 1] or working_pool
                add(
                    "item_modifier",
                    clean_mod,
                    fallback_matches,
                    "modifier_text_template",
                    slot=slot_name,
                    section=section,
                    applicability="value_outside_natural_tier_or_ambiguous",
                )

    return {
        "build": {
            "level": build.get("level"),
            "tree_version": tree.get("treeVersion") if tree is not None else None,
        },
        "counts": dict(Counter(row["status"] for row in rows)),
        "elements": rows,
        "issues": issues,
        "resource_requirements": requirements,
        "active_mechanics": {
            "status": "simulation" if measurement and measurement.status == "ok" else "unknown",
            "observations": observed_mechanics(measurement),
            "candidates": [
                {
                    "id": ("mechanic:spirit" if e["type"] == "reserves" else "mechanic:skill-costs"),
                    "evidence": e,
                }
                for e in requirements
                if e["type"] in {"consumes", "has_resource_cost", "reserves"}
            ],
        },
        "simulation": simulation_summary(measurement) if measurement else {"status": "unknown"},
    }


def simulation_summary(result):
    return {
        "status": "simulation" if result.status == "ok" else "unknown",
        "engine_status": result.status,
        "version": result.pob_version,
        "commit": result.pob_commit,
        "scenario": result.scenario,
        "input_sha256": result.input_xml_hash,
        "rejection_reason": result.rejection_reason,
        "metrics": {m: result.metrics.get(m) if result.status == "ok" else None for m in METRICS},
    }


def observed_mechanics(result):
    if result is None or result.status != "ok":
        return []
    metrics = {
        "skill-costs": "ManaCost",
        "ignite": "IgniteDPS",
        "recovery": "ManaRegenRecovery",
        "energy-shield": "EnergyShield",
    }
    return [
        {
            "id": "mechanic:" + mechanism,
            "metric": metric,
            "value": result.metrics[metric],
            "source": "PoB2 mainOutput",
            "status": "simulation",
            "commit": result.pob_commit,
            "scenario": result.scenario,
        }
        for mechanism, metric in metrics.items()
        if (result.metric_value(metric) or 0) > 0
    ]
