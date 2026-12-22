"""Editable player preference profile for Character Doctor and Recommendation Engine."""
from __future__ import annotations

import copy
from typing import Any

PLAYSTYLES = ("fast_mapping", "balanced", "boss_killer", "hc_tank", "custom")
PRIORITIES = ("low", "medium", "high")

DEFAULT_PREFERENCES: dict[str, Any] = {
    "budget": {
        "amount": 3.0,
        "currency": "divine",
        "confirmed": False,  # Unconfirmed budget is a scenario hint, never a hard rejection filter
    },
    "league": None,
    "game_version": None,
    "character_level_target": None,
    "preferred_playstyle": "fast_mapping",
    "mapping_priority": "high",
    "bossing_priority": "medium",
    "survivability_priority": "high",
    "max_active_buttons": 2,
    "allow_minions": False,
    "allow_traps": False,
    "preserve_main_skill": True,
    "preserve_class": True,
    "preserve_ascendancy": True,
    "prefer_cheap_solutions": True,
    "locked_equipment_slots": [],
    "locked_passive_nodes": [],
    "max_acceptable_defensive_loss_pct": 5.0,
    "main_socket_group_override": None,
    "main_skill_override": None,
}


def normalize_preferences(overrides: dict[str, Any] | None = None, base: dict[str, Any] | None = None) -> dict[str, Any]:
    """Validate and merge partial user preference updates into a complete preference dict."""
    prefs = copy.deepcopy(base if base is not None else DEFAULT_PREFERENCES)
    for k, v in DEFAULT_PREFERENCES.items():
        if k not in prefs:
            prefs[k] = copy.deepcopy(v)

    if not overrides:
        return prefs

    if not isinstance(overrides, dict):
        raise ValueError("Preferences payload must be a JSON object.")

    if "budget" in overrides and overrides["budget"] is not None:
        b = overrides["budget"]
        if not isinstance(b, dict):
            raise ValueError("budget must be an object {amount, currency, confirmed}.")
        amt = b.get("amount", prefs["budget"]["amount"])
        if amt is not None:
            amt = float(amt)
            if amt < 0:
                raise ValueError("budget.amount must be >= 0.")
        cur = str(b.get("currency") or prefs["budget"]["currency"] or "divine").strip()
        conf = bool(b.get("confirmed", prefs["budget"]["confirmed"]))
        prefs["budget"] = {"amount": amt, "currency": cur, "confirmed": conf}

    for opt_str in ("league", "game_version", "main_skill_override"):
        if opt_str in overrides:
            val = overrides[opt_str]
            prefs[opt_str] = str(val).strip() if isinstance(val, str) and val.strip() else None

    if "character_level_target" in overrides:
        lvl = overrides["character_level_target"]
        if lvl is None or lvl == "":
            prefs["character_level_target"] = None
        else:
            lvl_i = int(lvl)
            if not 1 <= lvl_i <= 100:
                raise ValueError("character_level_target must be between 1 and 100.")
            prefs["character_level_target"] = lvl_i

    if "main_socket_group_override" in overrides:
        sg = overrides["main_socket_group_override"]
        if sg is None or sg == "" or sg == 0:
            prefs["main_socket_group_override"] = None
        else:
            sg_i = int(sg)
            if sg_i < 1:
                raise ValueError("main_socket_group_override must be >= 1.")
            prefs["main_socket_group_override"] = sg_i

    if "preferred_playstyle" in overrides and overrides["preferred_playstyle"] is not None:
        ps = str(overrides["preferred_playstyle"]).strip()
        if ps not in PLAYSTYLES:
            raise ValueError(f"preferred_playstyle must be one of {PLAYSTYLES}.")
        prefs["preferred_playstyle"] = ps

    for prio_key in ("mapping_priority", "bossing_priority", "survivability_priority"):
        if prio_key in overrides and overrides[prio_key] is not None:
            pv = str(overrides[prio_key]).strip().lower()
            if pv not in PRIORITIES:
                raise ValueError(f"{prio_key} must be one of {PRIORITIES}.")
            prefs[prio_key] = pv

    if "max_active_buttons" in overrides and overrides["max_active_buttons"] is not None:
        mb = int(overrides["max_active_buttons"])
        if not 1 <= mb <= 12:
            raise ValueError("max_active_buttons must be between 1 and 12.")
        prefs["max_active_buttons"] = mb

    for bool_key in (
        "allow_minions",
        "allow_traps",
        "preserve_main_skill",
        "preserve_class",
        "preserve_ascendancy",
        "prefer_cheap_solutions",
    ):
        if bool_key in overrides and overrides[bool_key] is not None:
            prefs[bool_key] = bool(overrides[bool_key])

    if "locked_equipment_slots" in overrides and overrides["locked_equipment_slots"] is not None:
        slots = overrides["locked_equipment_slots"]
        if isinstance(slots, str):
            slots = [s.strip() for s in slots.split(",") if s.strip()]
        if not isinstance(slots, list):
            raise ValueError("locked_equipment_slots must be a list of slot names.")
        prefs["locked_equipment_slots"] = sorted({str(s).strip() for s in slots if str(s).strip()})

    if "locked_passive_nodes" in overrides and overrides["locked_passive_nodes"] is not None:
        nodes = overrides["locked_passive_nodes"]
        if isinstance(nodes, str):
            nodes = [n.strip() for n in nodes.split(",") if n.strip()]
        if not isinstance(nodes, list):
            raise ValueError("locked_passive_nodes must be a list of node IDs.")
        prefs["locked_passive_nodes"] = sorted({int(n) for n in nodes if str(n).strip()})

    if "max_acceptable_defensive_loss_pct" in overrides and overrides["max_acceptable_defensive_loss_pct"] is not None:
        loss = float(overrides["max_acceptable_defensive_loss_pct"])
        if not 0.0 <= loss <= 100.0:
            raise ValueError("max_acceptable_defensive_loss_pct must be between 0 and 100.")
        prefs["max_acceptable_defensive_loss_pct"] = round(loss, 2)

    return prefs
