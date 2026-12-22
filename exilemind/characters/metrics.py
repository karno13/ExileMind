"""Character Statistics Engine (E05A.3) organizing verified PoB2 v0.27.0 metrics with strict null/unknown handling."""
from __future__ import annotations

from typing import Any

from exilemind.adapter import (
    METRIC_SPECS_BY_FIELD,
    EvaluationRequest,
    EvaluationResult,
    PoB2Adapter,
)

# Exact PoB2 v0.27.0 fields grouped into the 4 domains required by Section 4.
# Every field was inventoried directly against build.calcsTab.mainOutput / CalcDefence.lua.
OFFENCE_FIELDS: tuple[tuple[str, str], ...] = (
    ("CombinedDPS", "pob2_main_output"),
    ("TotalDPS", "pob2_main_output"),
    ("FullDPS", "pob2_main_output"),
    ("FullDotDPS", "pob2_main_output"),
    ("AverageHit", "pob2_main_output"),
    ("AverageDamage", "pob2_main_output"),
    ("AverageBurstDamage", "pob2_main_output"),
    ("HitChance", "pob2_main_output"),
    ("Accuracy", "pob2_main_output"),
    ("AccuracyHitChance", "pob2_main_output"),
    ("PreEffectiveCritChance", "pob2_main_output"),
    ("CritChance", "pob2_main_output"),
    ("CritMultiplier", "pob2_main_output"),
    ("Speed", "pob2_main_output"),
    ("HitSpeed", "pob2_main_output"),
    ("ProjectileCount", "pob2_main_output"),
    ("ProjectileSpeedMod", "pob2_main_output"),
    ("PhysicalHitAverage", "pob2_main_output"),
    ("FireHitAverage", "pob2_main_output"),
    ("ColdHitAverage", "pob2_main_output"),
    ("LightningHitAverage", "pob2_main_output"),
    ("ChaosHitAverage", "pob2_main_output"),
    ("TotalDot", "pob2_main_output"),
    ("TotalDotDPS", "pob2_main_output"),
    ("IgniteDPS", "pob2_main_output"),
    ("IgniteChance", "pob2_main_output"),
    ("IgniteDuration", "pob2_main_output"),
    ("WithIgniteDPS", "pob2_main_output"),
    ("PoisonDPS", "pob2_main_output"),
    ("PoisonChanceOnHit", "pob2_main_output"),
    ("WithPoisonDPS", "pob2_main_output"),
    ("BleedDPS", "pob2_main_output"),
    ("BleedChanceOnHit", "pob2_main_output"),
    ("WithBleedDPS", "pob2_main_output"),
    ("ShockChanceOnHit", "pob2_main_output"),
    ("FreezeChanceOnHit", "pob2_main_output"),
    ("CullingDPS", "pob2_main_output"),
)

DEFENCE_FIELDS: tuple[tuple[str, str], ...] = (
    ("Life", "pob2_main_output"),
    ("LifeUnreserved", "pob2_main_output"),
    ("LifeRecoverable", "pob2_main_output"),
    ("EnergyShield", "pob2_main_output"),
    ("Ward", "pob2_main_output"),
    ("Armour", "pob2_main_output"),
    ("PhysicalDamageReduction", "pob2_main_output"),
    ("Evasion", "pob2_main_output"),
    ("EvadeChance", "pob2_main_output"),
    ("MeleeEvadeChance", "pob2_main_output"),
    ("ProjectileEvadeChance", "pob2_main_output"),
    ("DeflectionRating", "pob2_main_output"),
    ("DeflectChance", "pob2_main_output"),
    ("BlockChance", "pob2_main_output"),
    ("EffectiveBlockChance", "pob2_main_output"),
    ("BlockChanceMax", "pob2_main_output"),
    ("EffectiveSpellBlockChance", "pob2_main_output"),
    ("TotalEHP", "pob2_main_output"),
    ("PhysicalMaximumHitTaken", "pob2_main_output"),
    ("FireMaximumHitTaken", "pob2_main_output"),
    ("ColdMaximumHitTaken", "pob2_main_output"),
    ("LightningMaximumHitTaken", "pob2_main_output"),
    ("ChaosMaximumHitTaken", "pob2_main_output"),
    ("FireResist", "pob2_main_output"),
    ("ColdResist", "pob2_main_output"),
    ("LightningResist", "pob2_main_output"),
    ("ChaosResist", "pob2_main_output"),
    ("FireResistMax", "pob2_calc_defence_moddb"),
    ("ColdResistMax", "pob2_calc_defence_moddb"),
    ("LightningResistMax", "pob2_calc_defence_moddb"),
    ("ChaosResistMax", "pob2_calc_defence_moddb"),
    ("FireResistOverCap", "pob2_main_output"),
    ("ColdResistOverCap", "pob2_main_output"),
    ("LightningResistOverCap", "pob2_main_output"),
    ("ChaosResistOverCap", "pob2_main_output"),
    ("MissingFireResist", "pob2_main_output"),
    ("MissingColdResist", "pob2_main_output"),
    ("MissingLightningResist", "pob2_main_output"),
    ("MissingChaosResist", "pob2_main_output"),
    ("LifeRegenRecovery", "pob2_main_output"),
    ("NetLifeRegen", "pob2_main_output"),
    ("LifeLeechGainRate", "pob2_main_output"),
    ("LifeOnHitRate", "pob2_main_output"),
    ("LifeRecoup", "pob2_main_output"),
    ("EnergyShieldRegenRecovery", "pob2_main_output"),
    ("NetEnergyShieldRegen", "pob2_main_output"),
    ("EnergyShieldRecharge", "pob2_main_output"),
    ("EnergyShieldRechargeDelay", "pob2_main_output"),
    ("EnergyShieldLeechGainRate", "pob2_main_output"),
    ("StunThreshold", "pob2_main_output"),
    ("StunAvoidChance", "pob2_main_output"),
    ("IgniteAvoidChance", "pob2_main_output"),
    ("ShockAvoidChance", "pob2_main_output"),
    ("FreezeAvoidChance", "pob2_main_output"),
    ("BleedAvoidChance", "pob2_main_output"),
    ("PoisonAvoidChance", "pob2_main_output"),
)

RESOURCE_FIELDS: tuple[tuple[str, str], ...] = (
    ("Mana", "pob2_main_output"),
    ("ManaReserved", "pob2_main_output"),
    ("ManaUnreserved", "pob2_main_output"),
    ("ManaUnreservedPercent", "pob2_main_output"),
    ("ManaRegenRecovery", "pob2_main_output"),
    ("NetManaRegen", "pob2_main_output"),
    ("ManaCost", "pob2_main_output"),
    ("ManaPerSecondCost", "pob2_main_output"),
    ("ManaLeechGainRate", "pob2_main_output"),
    ("ManaOnHitRate", "pob2_main_output"),
    ("ManaOnKill", "pob2_main_output"),
    ("ManaRecoup", "pob2_main_output"),
    ("Spirit", "pob2_main_output"),
    ("SpiritReserved", "pob2_main_output"),
    ("SpiritUnreserved", "pob2_main_output"),
    ("SpiritUnreservedPercent", "pob2_main_output"),
    ("LifeCost", "pob2_main_output"),
    ("LifePerSecondCost", "pob2_main_output"),
    ("ESCost", "pob2_main_output"),
    ("ESPerSecondCost", "pob2_main_output"),
    ("RageCost", "pob2_main_output"),
)

UTILITY_FIELDS: tuple[tuple[str, str], ...] = (
    ("EffectiveMovementSpeedMod", "pob2_main_output"),
    ("MovementSpeedWhileUsingSkill", "pob2_main_output"),
    ("Str", "pob2_main_output"),
    ("ReqStr", "pob2_main_output"),
    ("Dex", "pob2_main_output"),
    ("ReqDex", "pob2_main_output"),
    ("Int", "pob2_main_output"),
    ("ReqInt", "pob2_main_output"),
    ("Cooldown", "pob2_main_output"),
    ("Duration", "pob2_main_output"),
    ("DurationMod", "pob2_main_output"),
    ("AreaOfEffectRadiusMetres", "pob2_main_output"),
    ("PresenceRadiusMetres", "pob2_main_output"),
    ("WeaponSwapSpeed", "pob2_main_output"),
)

ALL_CHARACTER_STAT_FIELDS: tuple[tuple[str, str, str], ...] = (
    *((f, s, "offence") for f, s in OFFENCE_FIELDS),
    *((f, s, "defence") for f, s in DEFENCE_FIELDS),
    *((f, s, "resources") for f, s in RESOURCE_FIELDS),
    *((f, s, "utility") for f, s in UTILITY_FIELDS),
)


def _metric_record(
    res: EvaluationResult,
    pob_field: str,
    source: str,
    domain: str,
) -> dict[str, Any]:
    raw_entry = res.metrics.get(pob_field)
    spec = METRIC_SPECS_BY_FIELD.get(pob_field)
    val = raw_entry.get("value") if isinstance(raw_entry, dict) else None
    if not isinstance(val, (int, float)):
        val = None
    return {
        "name": pob_field,
        "pob_field": pob_field,
        "label": (raw_entry or {}).get("gui_label") or (spec.gui_label if spec else pob_field),
        "value": float(val) if val is not None else None,
        "unit": (raw_entry or {}).get("unit") or (spec.unit if spec else "unknown"),
        "domain": domain,
        "source": source,
        "scenario": res.scenario,
        "availability": "available" if val is not None else "unavailable",
    }


def extract_character_statistics(res: EvaluationResult) -> dict[str, Any]:
    """Transform a PoB2 EvaluationResult into a structured 4-domain statistics dictionary.

    Missing metrics remain strictly None ('unavailable') and are never replaced with 0.
    """
    domains: dict[str, dict[str, dict[str, Any]]] = {
        "offence": {},
        "defence": {},
        "resources": {},
        "utility": {},
    }
    flat: dict[str, dict[str, Any]] = {}

    for pob_field, source, domain in ALL_CHARACTER_STAT_FIELDS:
        rec = _metric_record(res, pob_field, source, domain)
        domains[domain][pob_field] = rec
        flat[pob_field] = rec

    flags = set((res.build_summary or {}).get("skill_flags") or [])
    speed_val = flat["Speed"]["value"]
    is_attack = "attack" in flags
    is_spell = "spell" in flags and not is_attack

    # Disambiguate Attack Speed vs Cast Speed from PoB2's unified Speed output using mainSkill flags
    attack_speed_val = speed_val if is_attack else None
    cast_speed_val = speed_val if is_spell else None
    for alias_name, alias_label, alias_val in (
        ("AttackSpeed", "Attack Speed", attack_speed_val),
        ("CastSpeed", "Cast Speed", cast_speed_val),
    ):
        rec = {
            "name": alias_name,
            "pob_field": "Speed",
            "label": alias_label,
            "value": alias_val,
            "unit": "actions_per_sec",
            "domain": "offence",
            "source": "derived_from_pob2_speed_and_skill_flags",
            "scenario": res.scenario,
            "availability": "available" if alias_val is not None else "unavailable",
        }
        domains["offence"][alias_name] = rec
        flat[alias_name] = rec

    # Hit damage type breakdown (only over available hit components; never invents 0 when all are null)
    hit_type_fields = {
        "physical": "PhysicalHitAverage",
        "fire": "FireHitAverage",
        "cold": "ColdHitAverage",
        "lightning": "LightningHitAverage",
        "chaos": "ChaosHitAverage",
    }
    hit_values = {k: flat[f]["value"] for k, f in hit_type_fields.items()}
    known_hits = {k: v for k, v in hit_values.items() if v is not None}
    total_type_hit = sum(known_hits.values()) if known_hits else None
    damage_breakdown: dict[str, dict[str, Any]] = {}
    for dtype, val in hit_values.items():
        share = (
            round(100.0 * val / total_type_hit, 2)
            if (val is not None and total_type_hit is not None and total_type_hit > 1e-9)
            else (0.0 if (val == 0.0 and total_type_hit is not None) else None)
        )
        damage_breakdown[dtype] = {
            "average_hit": val,
            "share_pct": share,
            "availability": "available" if val is not None else "unavailable",
        }

    # Resource sustainability analysis (accounts for passive regen + leech + mana on hit + recoup)
    mana_cost_s = flat["ManaPerSecondCost"]["value"]
    mana_cost_use = flat["ManaCost"]["value"]
    mana_unres = flat["ManaUnreserved"]["value"]
    mana_regen = flat["ManaRegenRecovery"]["value"]
    mana_leech = flat["ManaLeechGainRate"]["value"]
    # CalcOffence.lua includes ManaOnHitRate in ManaLeechGainRate.
    mana_on_kill = flat["ManaOnKill"]["value"]
    mana_recoup = flat["ManaRecoup"]["value"]

    active_mana_recovery = mana_regen + mana_leech if None not in (mana_regen, mana_leech) else None
    mana_balance: float | None = None
    time_to_oom: float | None = None
    sustain_status = "unknown"

    if mana_cost_use is not None and mana_cost_use <= 0 and (mana_cost_s is None or mana_cost_s <= 0):
        sustain_status = "no_mana_cost"
        mana_balance = mana_regen
    elif mana_cost_use is not None and mana_unres is not None and mana_cost_use > mana_unres:
        sustain_status = "unusable_pool_too_small"
        if active_mana_recovery is not None and mana_cost_s is not None:
            mana_balance = round(active_mana_recovery - mana_cost_s, 3)
    elif mana_cost_s is not None and mana_regen is not None and mana_regen >= mana_cost_s:
        sustain_status = 'sustainable_passive'
        if active_mana_recovery is not None:
            mana_balance = round(active_mana_recovery - mana_cost_s, 3)
    elif mana_cost_s is not None and active_mana_recovery is not None:
        mana_balance = round(active_mana_recovery - mana_cost_s, 3)
        if active_mana_recovery >= mana_cost_s:
            sustain_status = "sustainable_with_combat_recovery"
        else:
            sustain_status = "deficit"
            deficit = mana_cost_s - active_mana_recovery
            if mana_unres is not None and deficit > 1e-6:
                time_to_oom = round(mana_unres / deficit, 2)

    # Weakest MaximumHitTaken analysis across damage types
    max_hit_map = {
        "physical": flat["PhysicalMaximumHitTaken"]["value"],
        "fire": flat["FireMaximumHitTaken"]["value"],
        "cold": flat["ColdMaximumHitTaken"]["value"],
        "lightning": flat["LightningMaximumHitTaken"]["value"],
        "chaos": flat["ChaosMaximumHitTaken"]["value"],
    }
    available_max_hits = {k: v for k, v in max_hit_map.items() if v is not None}
    weakest_hit_type = min(available_max_hits, key=available_max_hits.get) if available_max_hits else None
    strongest_hit_type = max(available_max_hits, key=available_max_hits.get) if available_max_hits else None

    available_count = sum(1 for item in flat.values() if item["availability"] == "available")
    unavailable_count = sum(1 for item in flat.values() if item["availability"] == "unavailable")

    return {
        "engine_status": res.status,
        "pob_version": res.pob_version,
        "pob_commit": res.pob_commit,
        "data_version": res.data_version,
        "scenario": res.scenario,
        "coverage": {
            "total_metrics": len(flat),
            "available_count": available_count,
            "unavailable_count": unavailable_count,
            "availability_pct": round(100.0 * available_count / max(1, len(flat)), 2),
        },
        "offence": domains["offence"],
        "defence": domains["defence"],
        "resources": domains["resources"],
        "utility": domains["utility"],
        "flat": flat,
        "derived": {
            "damage_breakdown": damage_breakdown,
            "resource_sustainability": {
                "status": sustain_status,
                "passive_mana_regen_per_sec": mana_regen,
                "active_mana_recovery_per_sec": round(active_mana_recovery, 3) if active_mana_recovery is not None else None,
                "mana_cost_per_sec": mana_cost_s,
                "mana_balance_while_casting": mana_balance,
                "continuous_cast_seconds_until_empty": time_to_oom,
                "has_conditional_recovery": bool((mana_on_kill and mana_on_kill > 0) or (mana_recoup and mana_recoup > 0)),
            },
            "mitigation_profile": {
                "weakest_max_hit_type": weakest_hit_type,
                "weakest_max_hit_value": available_max_hits.get(weakest_hit_type) if weakest_hit_type else None,
                "strongest_max_hit_type": strongest_hit_type,
                "strongest_max_hit_value": available_max_hits.get(strongest_hit_type) if strongest_hit_type else None,
            },
        },
        "warnings": list(res.warnings),
        "unsupported_mods": list(res.unsupported_mods),
    }


class CharacterStatisticsEngine:
    """Evaluates a character XML copy in PoB2 and extracts complete 4-domain statistics."""

    def __init__(self, evaluator: PoB2Adapter | Any | None = None) -> None:
        self.evaluator = evaluator or PoB2Adapter()

    def evaluate_character(
        self,
        xml_text: str,
        *,
        main_socket_group: int | None = None,
        main_skill: str | None = None,
        scenario: str = "as_is",
        experiment_id: str = "char-stats-eval",
    ) -> tuple[EvaluationResult, dict[str, Any]]:
        req = EvaluationRequest(
            experiment_id=experiment_id,
            xml_text=xml_text,
            main_socket_group=main_socket_group,
            main_skill=main_skill,
            scenario=scenario,
            fail_on_unsupported=False,
            enforce_legality=False,
            enforce_requirements=False,
        )
        res = self.evaluator.evaluate(req)
        return res, extract_character_statistics(res)
