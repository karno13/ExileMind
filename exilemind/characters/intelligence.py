"""Character Intelligence module (E05A.3) for deep build understanding and multi-label archetype classification."""
from __future__ import annotations

import json
from typing import Any

from exilemind.adapter import EvaluationResult
from exilemind.knowledge.db import KnowledgeDatabase

MELEE_WEAPON_KEYWORDS = (
    "mace",
    "quarterstaff",
    "sword",
    "axe",
    "flail",
    "spear",
    "claw",
    "dagger",
)
RANGED_ATTACK_WEAPON_KEYWORDS = ("bow", "crossbow")
CASTER_WEAPON_KEYWORDS = ("wand", "staff", "sceptre", "focus")
UTILITY_SKILL_TYPE_TAGS = {
    "Movement",
    "Guard",
    "Curse",
    "Hex",
    "Mark",
    "Warcry",
    "Offering",
    "Blink",
}
RESERVATION_SKILL_TYPE_TAGS = {
    "Aura",
    "Persistent",
    "Herald",
    "ReservationBecomesCost",
    "Meta",
}


def _stat_val(stats: dict[str, Any], field: str) -> float | None:
    entry = (stats.get("flat") or {}).get(field)
    if not isinstance(entry, dict):
        return None
    v = entry.get("value")
    return float(v) if isinstance(v, (int, float)) else None


def _lookup_allocated_tree_entities(
    kdb: KnowledgeDatabase | None,
    tree_version: str,
    allocated_nodes: list[int],
) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {
        "keystones": [],
        "notables": [],
        "ascendancy_nodes": [],
        "small_passives": [],
    }
    if kdb is None or not allocated_nodes:
        return out

    candidate_ids: list[str] = []
    ver = tree_version or "1_0"
    for nid in allocated_nodes:
        candidate_ids.extend(
            (
                f"keystone:{ver}:{nid}",
                f"notable:{ver}:{nid}",
                f"ascendancy_node:{ver}:{nid}",
                f"passive:{ver}:{nid}",
            )
        )

    rows_found: list[Any] = []
    # Query in chunks of 400 to respect SQLite SQLITE_MAX_VARIABLE_NUMBER
    for i in range(0, len(candidate_ids), 400):
        chunk = candidate_ids[i : i + 400]
        marks = ",".join("?" for _ in chunk)
        rows_found.extend(
            kdb.conn.execute(
                f"""
                SELECT entity_id, category, name, normalized_json
                FROM entities
                WHERE is_active = 1 AND entity_id IN ({marks})
                """,
                chunk,
            ).fetchall()
        )

    for r in rows_found:
        norm = json.loads(r["normalized_json"] or "{}")
        item = {
            "entity_id": r["entity_id"],
            "node_id": norm.get("node_id") or norm.get("pob_node_id"),
            "name": r["name"],
            "category": r["category"],
            "stats": list(norm.get("stats") or norm.get("lines") or []),
            "ascendancy_name": norm.get("ascendancy_name"),
        }
        cat = r["category"]
        if cat == "keystone":
            out["keystones"].append(item)
        elif cat == "notable":
            if item["ascendancy_name"]:
                out["ascendancy_nodes"].append(item)
            else:
                out["notables"].append(item)
        elif cat == "ascendancy_node":
            out["ascendancy_nodes"].append(item)
        else:
            out["small_passives"].append(item)

    for key in out:
        out[key].sort(key=lambda x: (str(x.get("name") or ""), str(x.get("entity_id") or "")))
    return out


def build_character_intelligence(
    parsed: dict[str, Any],
    stats: dict[str, Any],
    eval_result: EvaluationResult | None = None,
    kdb: KnowledgeDatabase | None = None,
) -> dict[str, Any]:
    """Synthesize complete build understanding and multi-label archetypes with explicit evidence."""
    bsum = (eval_result.build_summary if eval_result is not None else {}) or {}
    ident = parsed["identity"]
    resolved_group_idx = int(
        bsum.get("main_socket_group") or parsed["skills"]["resolved_main_socket_group"] or 1
    )
    ambiguity = parsed["skills"]["main_skill_ambiguity"]

    # 1. Skills classification (main damage, secondary damage, utility, reservations, supports)
    runtime_groups = bsum.get("socket_groups_detail") or []
    xml_groups = parsed["skills"]["socket_groups"]

    main_skill_info: dict[str, Any] = {
        "socket_group": resolved_group_idx,
        "name": bsum.get("active_skill_name"),
        "skill_id": bsum.get("active_skill_id"),
        "part_name": bsum.get("skill_part_name"),
        "skill_flags": list(bsum.get("skill_flags") or []),
        "skill_types": list(bsum.get("skill_types") or []),
        "active_supports": [],
        "inactive_or_unlinked_supports": [],
        "empty_support_slots": 0,
        "selection_ambiguity": ambiguity,
    }
    secondary_damage_skills: list[dict[str, Any]] = []
    utility_skills: list[dict[str, Any]] = []
    reservation_skills: list[dict[str, Any]] = []
    all_support_gems: list[dict[str, Any]] = []

    if runtime_groups:
        for rg in runtime_groups:
            g_idx = int(rg["group_index"])
            g_enabled = bool(rg.get("enabled", True))
            gems = rg.get("gems") or []
            act_skills = rg.get("active_skills") or []
            sup_count = sum(1 for gm in gems if gm.get("is_support"))

            for gm in gems:
                if gm.get("is_support"):
                    sup_entry = {
                        "socket_group": g_idx,
                        "gem_index": gm["gem_index"],
                        "name": gm["name"],
                        "gem_id": gm.get("gem_id"),
                        "gem_family": gm.get("gem_family"),
                        "level": gm.get("level"),
                        "quality": gm.get("quality"),
                        "group_enabled": g_enabled,
                        "gem_enabled": bool(gm.get("enabled", True)),
                        "is_active_supporting": bool(gm.get("is_active_supporting", False)) and g_enabled,
                    }
                    all_support_gems.append(sup_entry)
                    if g_idx == resolved_group_idx:
                        if sup_entry["is_active_supporting"]:
                            main_skill_info["active_supports"].append(sup_entry)
                        else:
                            main_skill_info["inactive_or_unlinked_supports"].append(sup_entry)

            if g_idx == resolved_group_idx:
                if not main_skill_info["name"] and act_skills:
                    main_skill_info["name"] = act_skills[0].get("name")
                    main_skill_info["skill_id"] = act_skills[0].get("skill_id")
                main_skill_info["empty_support_slots"] = max(0, 5 - sup_count)
                continue

            if not g_enabled:
                continue

            for act in act_skills:
                stypes = set(act.get("skill_types") or [])
                entry = {
                    "socket_group": g_idx,
                    "name": act.get("name"),
                    "skill_id": act.get("skill_id"),
                    "skill_types": sorted(stypes),
                    "supported_by": list(act.get("supported_by") or []),
                    "include_in_full_dps": bool(rg.get("include_in_full_dps", False)),
                }
                if stypes & RESERVATION_SKILL_TYPE_TAGS:
                    reservation_skills.append(entry)
                elif (stypes & UTILITY_SKILL_TYPE_TAGS) and "Damage" not in stypes and "Attack" not in stypes:
                    utility_skills.append(entry)
                elif {"Attack", "Spell", "Damage", "DamageOverTime", "Minion"} & stypes:
                    secondary_damage_skills.append(entry)
                else:
                    utility_skills.append(entry)
    else:
        # XML-only fallback when PoB2 simulation did not execute
        for xg in xml_groups:
            g_idx = xg["group_index"]
            active_gems = [gm for gm in xg["gems"] if gm["enabled"]]
            if g_idx == resolved_group_idx and active_gems:
                if not main_skill_info["name"]:
                    main_skill_info["name"] = active_gems[0]["name_spec"]
                main_skill_info["empty_support_slots"] = max(0, 5 - max(0, len(xg["gems"]) - 1))

    # 2. Equipment, Uniques, Weapons, Charms, Flasks, Jewels, Runes, Anointments
    eq = parsed["equipment"]
    equipped_slots = eq["equipped_slots"]
    runtime_weapons = bsum.get("weapon_types") or {}

    unique_items: list[dict[str, Any]] = []
    charms: list[dict[str, Any]] = []
    flasks: list[dict[str, Any]] = []
    weapons_summary: list[dict[str, Any]] = []

    for slot_name, slot_entry in sorted(equipped_slots.items()):
        it = slot_entry.get("item")
        if not it:
            continue
        if it.get("rarity") in {"UNIQUE", "RELIC"}:
            unique_items.append(
                {
                    "slot": slot_name,
                    "name": it["name"],
                    "base_type": it.get("base_type"),
                    "corrupted": it.get("corrupted", False),
                }
            )
        sl_low = slot_name.lower()
        if "charm" in sl_low or (it.get("base_type") and "charm" in it["base_type"].lower()):
            charms.append({"slot": slot_name, "name": it["name"], "base_type": it.get("base_type")})
        elif "flask" in sl_low or (it.get("base_type") and "flask" in it["base_type"].lower()):
            flasks.append({"slot": slot_name, "name": it["name"], "base_type": it.get("base_type")})
        elif slot_name in {"Weapon 1", "Weapon 2", "Weapon 1 Swap", "Weapon 2 Swap", "Weapon 1 Set 3", "Weapon 2 Set 3"}:
            weapon_set = 3 if slot_name.endswith(" Set 3") else 2 if slot_name.endswith(" Swap") else 1
            rt_w = runtime_weapons.get(slot_name) or {}
            weapons_summary.append(
                {
                    "slot": slot_name,
                    "name": it["name"],
                    "base_type": it.get("base_type"),
                    "weapon_type": rt_w.get("item_type") or it.get("base_type") or "Unknown",
                    "rarity": it.get("rarity"),
                    "weapon_set": weapon_set,
                    "is_swap": weapon_set != parsed["loadouts"]["active_weapon_set"],
                }
            )

    socketed_jewels = [
        {
            "node_id": j["node_id"],
            "name": j["item"]["name"],
            "base_type": j["item"].get("base_type"),
            "rarity": j["item"].get("rarity"),
        }
        for j in parsed["passive_tree"]["jewel_sockets_populated"]
    ]
    for j in socketed_jewels:
        if j["rarity"] in {"UNIQUE", "RELIC"}:
            unique_items.append(
                {
                    "slot": f"Tree Socket #{j['node_id']}",
                    "name": j["name"],
                    "base_type": j["base_type"],
                    "corrupted": False,
                }
            )

    # Collect runes from <RuneSlot> AND {rune} implicit lines on equipped items
    populated_runes = [r for r in eq["rune_slots"] if r["populated"]]
    empty_rune_slots = [r for r in eq["rune_slots"] if not r["populated"]]
    inline_rune_mods: list[dict[str, Any]] = []
    for slot_name, slot_entry in sorted(equipped_slots.items()):
        it = slot_entry.get("item") or {}
        for imp in it.get("implicits") or []:
            if imp.get("is_rune"):
                inline_rune_mods.append({"slot": slot_name, "text": imp["text"]})

    # 3. Passive Tree Keystones & Notables via KnowledgeDatabase
    tree_entities = _lookup_allocated_tree_entities(
        kdb=kdb,
        tree_version=parsed["passive_tree"]["tree_version"],
        allocated_nodes=parsed["passive_tree"]["allocated_nodes"],
    )

    # 4. Attributes, Reservations, Damage Sources, Defensive Layers
    attributes_summary = {
        "strength": {"current": _stat_val(stats, "Str"), "required": _stat_val(stats, "ReqStr")},
        "dexterity": {"current": _stat_val(stats, "Dex"), "required": _stat_val(stats, "ReqDex")},
        "intelligence": {"current": _stat_val(stats, "Int"), "required": _stat_val(stats, "ReqInt")},
    }
    reservations_summary = {
        "spirit_total": _stat_val(stats, "Spirit"),
        "spirit_reserved": _stat_val(stats, "SpiritReserved"),
        "spirit_unreserved": _stat_val(stats, "SpiritUnreserved"),
        "mana_total": _stat_val(stats, "Mana"),
        "mana_reserved": _stat_val(stats, "ManaReserved"),
        "mana_unreserved": _stat_val(stats, "ManaUnreserved"),
        "reservation_skills": reservation_skills,
    }

    defensive_layers = _identify_defensive_layers(stats, tree_entities["keystones"])
    damage_sources = _summarize_damage_sources(stats)

    # 5. Multi-label Archetype Classification (evidence-driven, non-exclusive)
    archetypes = classify_archetypes(
        main_skill_info=main_skill_info,
        secondary_damage_skills=secondary_damage_skills,
        reservation_skills=reservation_skills,
        weapons_summary=weapons_summary,
        stats=stats,
        bsum=bsum,
        keystones=tree_entities["keystones"],
    )

    active_button_skills = 1 + len(secondary_damage_skills) + sum(
        1 for u in utility_skills if "Trigger" not in set(u.get("skill_types") or [])
    )

    return {
        "identity": {
            "class_name": bsum.get("class_name") or ident["class_name"],
            "ascendancy_name": bsum.get("ascendancy_name") or ident["ascendancy_name"],
            "level": bsum.get("character_level") or ident["level"],
            "target_version": bsum.get("target_version") or ident["target_version"],
            "tree_version": bsum.get("tree_version") or ident["tree_version"],
        },
        "archetypes": archetypes,
        "skills": {
            "main_skill": main_skill_info,
            "secondary_damage_skills": secondary_damage_skills,
            "utility_skills": utility_skills,
            "reservation_skills": reservation_skills,
            "support_gems": all_support_gems,
            "estimated_active_buttons": active_button_skills,
        },
        "weapons": {
            "active_weapon_set": parsed["loadouts"]["active_weapon_set"],
            "equipped_weapons": weapons_summary,
            "has_weapon_swap": bool(eq["swap_weapons_populated"]),
            "weapon_set_1_passives_count": len(parsed["passive_tree"]["weapon_set_1_nodes"]),
            "weapon_set_3_passives_count": len(parsed["passive_tree"]["weapon_set_3_nodes"]),
            "weapon_set_2_passives_count": len(parsed["passive_tree"]["weapon_set_2_nodes"]),
        },
        "passive_tree": {
            "allocated_count": parsed["passive_tree"]["allocated_count"],
            "keystones": tree_entities["keystones"],
            "notables": tree_entities["notables"],
            "ascendancy_nodes": tree_entities["ascendancy_nodes"],
            "small_passives_count": len(tree_entities["small_passives"]),
        },
        "equipment_overview": {
            "equipped_count": len(equipped_slots),
            "missing_standard_slots": eq["missing_standard_slots"],
            "unique_items": unique_items,
            "jewels": socketed_jewels,
            "charms": charms,
            "flasks": flasks,
            "runes_populated": populated_runes,
            "rune_slots_empty": empty_rune_slots,
            "inline_rune_modifiers": inline_rune_mods,
            "anointments": eq["anointments"],
        },
        "combat_state": {
            "active_buffs": list(bsum.get("active_buffs") or []),
            "active_debuffs": list(bsum.get("active_debuffs") or []),
            "has_active_minions": bool(bsum.get("has_active_minions", False)),
            "config_inputs": parsed["config"]["inputs"],
            "custom_modifiers": parsed["config"]["custom_modifiers"],
        },
        "attributes": attributes_summary,
        "reservations": reservations_summary,
        "damage_sources": damage_sources,
        "defensive_layers": defensive_layers,
    }


def _identify_defensive_layers(
    stats: dict[str, Any],
    keystones: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    layers: list[dict[str, Any]] = []
    life = _stat_val(stats, "Life")
    es = _stat_val(stats, "EnergyShield")
    armour = _stat_val(stats, "Armour")
    evasion = _stat_val(stats, "Evasion")
    evade_pct = _stat_val(stats, "EvadeChance")
    block_pct = _stat_val(stats, "EffectiveBlockChance")
    deflect_pct = _stat_val(stats, "DeflectChance")
    ward = _stat_val(stats, "Ward")

    ks_names = {k["name"] for k in keystones}
    if life is not None and life > 1:
        layers.append({"layer": "Life", "value": life, "unit": "life", "role": "primary" if (not es or life >= es) else "secondary"})
    if es is not None and es > 20:
        role = "primary" if ("Chaos Inoculation" in ks_names or (life is not None and es > life)) else "hybrid_buffer"
        layers.append({"layer": "Energy Shield", "value": es, "unit": "energy_shield", "role": role})
    if armour is not None and armour >= 100:
        layers.append({"layer": "Armour", "value": armour, "unit": "armour", "role": "mitigation"})
    if evasion is not None and evasion >= 100:
        layers.append({"layer": "Evasion", "value": evasion, "extra_pct": evade_pct, "unit": "evasion", "role": "avoidance"})
    if block_pct is not None and block_pct >= 10.0:
        layers.append({"layer": "Block", "value": block_pct, "unit": "percent", "role": "avoidance"})
    if deflect_pct is not None and deflect_pct >= 5.0:
        layers.append({"layer": "Deflection", "value": deflect_pct, "unit": "percent", "role": "mitigation"})
    if ward is not None and ward > 0:
        layers.append({"layer": "Ward", "value": ward, "unit": "ward", "role": "buffer"})
    for ks in ("Chaos Inoculation", "Mind Over Matter", "Eldritch Battery", "Acrobatics", "Iron Reflexes"):
        if ks in ks_names:
            layers.append({"layer": f"Keystone: {ks}", "value": None, "unit": "keystone", "role": "mechanic"})
    return layers


def _summarize_damage_sources(stats: dict[str, Any]) -> dict[str, Any]:
    combined = _stat_val(stats, "CombinedDPS")
    hit_dps = _stat_val(stats, "TotalDPS")
    dot_dps = _stat_val(stats, "TotalDotDPS") or _stat_val(stats, "TotalDot")
    ignite_dps = _stat_val(stats, "IgniteDPS")
    poison_dps = _stat_val(stats, "PoisonDPS")
    bleed_dps = _stat_val(stats, "BleedDPS")
    breakdown = ((stats.get("derived") or {}).get("damage_breakdown")) or {}

    dominant_element = None
    best_share = 0.0
    for dtype, info in breakdown.items():
        sh = info.get("share_pct")
        if isinstance(sh, (int, float)) and sh > best_share:
            best_share = float(sh)
            dominant_element = dtype

    return {
        "combined_dps": combined,
        "hit_dps": hit_dps,
        "dot_dps": dot_dps,
        "ignite_dps": ignite_dps,
        "poison_dps": poison_dps,
        "bleed_dps": bleed_dps,
        "dominant_hit_damage_type": dominant_element,
        "dominant_hit_share_pct": best_share if dominant_element else None,
        "hit_breakdown": breakdown,
    }


def classify_archetypes(
    *,
    main_skill_info: dict[str, Any],
    secondary_damage_skills: list[dict[str, Any]],
    reservation_skills: list[dict[str, Any]],
    weapons_summary: list[dict[str, Any]],
    stats: dict[str, Any],
    bsum: dict[str, Any],
    keystones: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Evidence-based multi-label archetype classifier (Section 3)."""
    archetypes: list[dict[str, Any]] = []
    flags = set(main_skill_info.get("skill_flags") or [])
    stypes = set(main_skill_info.get("skill_types") or [])
    main_name = main_skill_info.get("name") or "Unknown"

    def add_arch(arch_id: str, label: str, reasons: list[str], evidence: dict[str, Any]) -> None:
        archetypes.append(
            {
                "id": arch_id,
                "label": label,
                "reasons": reasons,
                "evidence": evidence,
            }
        )

    active_weapons = [w for w in weapons_summary if not w.get("is_swap")]
    w_types_lower = [str(w.get("weapon_type") or "").lower() for w in active_weapons]

    is_attack = ("attack" in flags) or ("Attack" in stypes)
    is_spell = ("spell" in flags) or ("Spell" in stypes)
    sec_has_attack = any("Attack" in set(s.get("skill_types") or []) for s in secondary_damage_skills)
    sec_has_spell = any("Spell" in set(s.get("skill_types") or []) for s in secondary_damage_skills)

    if is_attack:
        reasons = [f"Główna umiejętność '{main_name}' posiada flagę Attack w PoB2."]
        if active_weapons:
            reasons.append(f"Aktywne uzbrojenie: {', '.join(w['weapon_type'] for w in active_weapons)}.")
        add_arch("attack_based", "Attack Based", reasons, {"skill": main_name, "flags": sorted(flags), "weapons": w_types_lower})

    if is_spell:
        reasons = [f"Główna umiejętność '{main_name}' posiada flagę Spell w PoB2."]
        if any(any(k in wt for k in CASTER_WEAPON_KEYWORDS) for wt in w_types_lower):
            reasons.append(f"Wyposażenie castera: {', '.join(w['weapon_type'] for w in active_weapons)}.")
        add_arch("spell_based", "Spell Based", reasons, {"skill": main_name, "flags": sorted(flags)})

    # Projectile
    proj_cnt = _stat_val(stats, "ProjectileCount")
    if ("projectile" in flags) or ("Projectile" in stypes) or (proj_cnt is not None and proj_cnt >= 1 and ("Bow" in stypes or is_spell or is_attack) and "Projectile" in stypes):
        ev: dict[str, Any] = {"skill": main_name, "projectile_count": proj_cnt}
        reasons = [f"Umiejętność '{main_name}' ma tag Projectile."]
        if proj_cnt is not None:
            reasons.append(f"Liczba pocisków (ProjectileCount): {proj_cnt:g}.")
        add_arch("projectile", "Projectile", reasons, ev)

    # Melee
    if ("melee" in flags) or ("Melee" in stypes):
        reasons = [f"Umiejętność '{main_name}' ma flagę Melee."]
        if any(any(k in wt for k in MELEE_WEAPON_KEYWORDS) for wt in w_types_lower):
            reasons.append(f"Broń biała: {', '.join(w['weapon_type'] for w in active_weapons)}.")
        add_arch("melee", "Melee", reasons, {"skill": main_name, "weapons": w_types_lower})

    # Critical strike
    crit_chance = _stat_val(stats, "CritChance")
    crit_mult = _stat_val(stats, "CritMultiplier")
    if crit_chance is not None and crit_chance >= 25.0:
        reasons = [f"Efektywna szansa na trafienie krytyczne wynosi {crit_chance:.2f}% (>= 25%)."]
        if crit_mult is not None:
            reasons.append(f"Mnożnik obrażeń krytycznych (CritMultiplier): {crit_mult:.2f}x.")
        add_arch("critical_strike", "Critical Strike", reasons, {"CritChance": crit_chance, "CritMultiplier": crit_mult})

    # Damage over Time & Ailments (Ignite, Poison, Bleed)
    combined_dps = _stat_val(stats, "CombinedDPS") or 0.0
    total_dot = _stat_val(stats, "TotalDotDPS") or _stat_val(stats, "TotalDot") or 0.0
    ignite_dps = _stat_val(stats, "IgniteDPS") or 0.0
    ignite_chance = _stat_val(stats, "IgniteChance")
    poison_dps = _stat_val(stats, "PoisonDPS") or 0.0
    bleed_dps = _stat_val(stats, "BleedDPS") or 0.0

    if ("dot" in flags) or ("DamageOverTime" in stypes) or (combined_dps > 0 and (total_dot / combined_dps >= 0.20)):
        add_arch(
            "damage_over_time",
            "Damage over Time",
            [f"Składnik DoT ({total_dot:.2f} DPS) lub tag DamageOverTime aktywny na '{main_name}'."],
            {"TotalDotDPS": total_dot, "CombinedDPS": combined_dps},
        )

    if (ignite_dps > 0 and combined_dps > 0 and ignite_dps / combined_dps >= 0.05) or ("Ignite" in stypes and ignite_dps > 0):
        reasons = [f"Ignite DPS = {ignite_dps:.2f}"]
        if combined_dps > 0:
            reasons.append(f"{100.0 * ignite_dps / combined_dps:.1f}% CombinedDPS")
        if ignite_chance is not None:
            reasons.append(f"Szansa na podpalenie (IgniteChance): {ignite_chance:.1f}%.")
        add_arch("ignite", "Ignite", reasons, {"IgniteDPS": ignite_dps, "IgniteChance": ignite_chance})

    if poison_dps > 0 and combined_dps > 0 and poison_dps / combined_dps >= 0.05:
        add_arch(
            "poison",
            "Poison",
            [f"Poison DPS = {poison_dps:.2f} ({(100.0 * poison_dps / combined_dps):.1f}% CombinedDPS)."],
            {"PoisonDPS": poison_dps, "PoisonChanceOnHit": _stat_val(stats, "PoisonChanceOnHit")},
        )

    if bleed_dps > 0 and combined_dps > 0 and bleed_dps / combined_dps >= 0.05:
        add_arch(
            "bleed",
            "Bleed",
            [f"Bleed DPS = {bleed_dps:.2f} ({(100.0 * bleed_dps / combined_dps):.1f}% CombinedDPS)."],
            {"BleedDPS": bleed_dps, "BleedChanceOnHit": _stat_val(stats, "BleedChanceOnHit")},
        )

    # Damage Element / Type classifications (Elemental, Physical, Chaos)
    breakdown = ((stats.get("derived") or {}).get("damage_breakdown")) or {}
    phys_sh = (breakdown.get("physical") or {}).get("share_pct") or 0.0
    fire_sh = (breakdown.get("fire") or {}).get("share_pct") or 0.0
    cold_sh = (breakdown.get("cold") or {}).get("share_pct") or 0.0
    light_sh = (breakdown.get("lightning") or {}).get("share_pct") or 0.0
    chaos_sh = (breakdown.get("chaos") or {}).get("share_pct") or 0.0
    elem_sh = fire_sh + cold_sh + light_sh

    if elem_sh >= 30.0 or ({"Fire", "Cold", "Lightning"} & stypes and phys_sh == 0.0 and chaos_sh == 0.0):
        add_arch(
            "elemental",
            "Elemental",
            [
                f"Obrażenia żywiołów stanowią {elem_sh:.1f}% uderzenia "
                f"(Fire {fire_sh:.1f}%, Cold {cold_sh:.1f}%, Lightning {light_sh:.1f}%)."
            ],
            {"elemental_share_pct": round(elem_sh, 2), "fire_pct": fire_sh, "cold_pct": cold_sh, "lightning_pct": light_sh},
        )

    if phys_sh >= 30.0 or (bleed_dps > 0 and phys_sh > 0) or ("Physical" in stypes and elem_sh == 0.0 and chaos_sh == 0.0):
        add_arch(
            "physical",
            "Physical",
            [f"Obrażenia fizyczne stanowią {phys_sh:.1f}% uderzenia."],
            {"physical_share_pct": phys_sh},
        )

    if chaos_sh >= 25.0 or poison_dps > 0 or ("Chaos" in stypes and elem_sh == 0.0):
        add_arch(
            "chaos",
            "Chaos",
            [f"Udział obrażeń Chaosu: {chaos_sh:.1f}% (PoisonDPS={poison_dps:.2f})."],
            {"chaos_share_pct": chaos_sh, "PoisonDPS": poison_dps},
        )

    # Minion
    has_minion_skills = ("minion" in flags) or ("Minion" in stypes) or bool(bsum.get("has_active_minions")) or any(
        "Minion" in set(s.get("skill_types") or []) for s in (secondary_damage_skills + reservation_skills)
    )
    if has_minion_skills:
        add_arch(
            "minion",
            "Minion",
            ["Wykryto aktywne umiejętności lub środowisko Minion w PoB2."],
            {"has_active_minions": bool(bsum.get("has_active_minions"))},
        )

    # Trigger
    has_trigger = ("Trigger" in stypes) or ("Triggered" in stypes) or any(
        {"Trigger", "Triggered", "Meta"} & set(s.get("skill_types") or [])
        for s in (secondary_damage_skills + reservation_skills)
    )
    if has_trigger:
        add_arch(
            "trigger",
            "Trigger / Meta",
            ["Wykryto umiejętność wyzwalaną (Trigger / Meta gem)."],
            {"main_skill_types": sorted(stypes)},
        )

    # Hybrid (Attack+Spell, Life+ES significant buffer, or mixed Hit+DoT / mixed Damage types)
    life = _stat_val(stats, "Life") or 0.0
    es = _stat_val(stats, "EnergyShield") or 0.0
    ks_names = {k["name"] for k in keystones}
    hybrid_reasons: list[str] = []
    if (is_attack and sec_has_spell) or (is_spell and sec_has_attack):
        hybrid_reasons.append("Build łączy aktywne umiejętności Attack oraz Spell.")
    if life > 200 and es >= 0.35 * life and "Chaos Inoculation" not in ks_names and "Eldritch Battery" not in ks_names:
        hybrid_reasons.append(f"Hybrydowa pula defensywna Life ({life:.0f}) + Energy Shield ({es:.0f}).")
    if phys_sh >= 25.0 and (elem_sh >= 25.0 or chaos_sh >= 25.0):
        hybrid_reasons.append(f"Mieszany profil obrażeń (Physical {phys_sh:.1f}%, Elemental {elem_sh:.1f}%, Chaos {chaos_sh:.1f}%).")
    if hybrid_reasons:
        add_arch("hybrid", "Hybrid", hybrid_reasons, {"Life": life, "EnergyShield": es})

    return archetypes
