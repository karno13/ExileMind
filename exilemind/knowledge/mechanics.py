"""Versioned catalog of PoB2 mechanisms with locally checked source anchors."""
from __future__ import annotations

from pathlib import Path

from ..paths import PINNED_POB2_COMMIT, PINNED_POB2_TAG, POB2_ROOT

# Each entry identifies evidence in the model. Descriptions deliberately scope the
# claim to the implemented calculation, rather than asserting live game rules.
CATALOG = (
    ("damage-scaling", "Damage scaling", "offence", "CalcOffence", "calcDamage", "Damage", "Damage calculation for the selected skill and damage component."),
    ("increased-more", "Increased and More", "offence", "CalcTools", 'Sum("INC"', "Damage", "The model distinguishes additive INC and multiplicative MORE modifier channels."),
    ("conversion", "Damage conversion", "offence", "CalcOffence", "DamageConvertTo", "", "Conversion is modeled between damage components with source and destination types."),
    ("extra-damage", "Damage gained as extra", "offence", "CalcOffence", "DamageGainAs", "", "The model has a gained-as-extra channel distinct from conversion."),
    ("crit", "Critical strikes", "offence", "CalcOffence", "CritChance", "CritChance CritMultiplier", "Critical chance and multiplier participate in the attack or spell calculation."),
    ("penetration", "Elemental penetration", "offence", "CalcOffence", "Penetration", "FirePenetration ColdPenetration LightningPenetration", "Penetration is evaluated in the damage and resistance calculation."),
    ("exposure", "Exposure", "offence", "CalcPerform", "Exposure", "FireExposure ColdExposure LightningExposure", "The model contains elemental exposure processing."),
    ("ailments", "Ailments", "ailments", "CalcOffence", "Ailment", "", "Ailment calculations have effect-specific inputs and conditions."),
    ("ignite", "Ignite", "ailments", "CalcOffence", "IgniteDPS", "IgniteChance", "Ignite has a separate calculated damage output."),
    ("shock", "Shock", "ailments", "CalcOffence", "Shock", "ShockEffect", "Shock has effect-specific handling in offence calculations."),
    ("freeze", "Freeze", "ailments", "CalcOffence", "Freeze", "FreezeBuildup", "Freeze has effect-specific handling in offence calculations."),
    ("poison", "Poison", "ailments", "CalcOffence", "PoisonDPS", "PoisonChance", "Poison has a separate calculated damage output."),
    ("bleeding", "Bleeding", "ailments", "CalcOffence", "BleedDPS", "BleedChance", "Bleeding has a separate calculated damage output."),
    ("stun", "Stun", "defence", "CalcDefence", "StunThreshold", "StunThreshold", "Stun threshold is represented in defence calculations."),
    ("charges", "Charges", "resources", "CalcPerform", "PowerCharges", "PowerChargesMax FrenzyChargesMax EnduranceChargesMax", "The model represents charge counts and limits."),
    ("armour", "Armour", "defence", "CalcDefence", "Armour", "Armour", "Armour is an input to hit mitigation in the model."),
    ("evasion", "Evasion", "defence", "CalcDefence", "Evasion", "Evasion", "Evasion is represented in the model's avoidance calculation."),
    ("energy-shield", "Energy Shield", "defence", "CalcDefence", "EnergyShield", "EnergyShield", "Energy Shield is a separate defensive pool."),
    ("block", "Block", "defence", "CalcDefence", "BlockChance", "BlockChance", "Block chance is represented in defence calculations."),
    ("recovery", "Life and mana recovery", "resources", "CalcDefence", "RegenRecovery", "LifeRegen ManaRegen", "The model exposes regeneration and recovery calculations by resource."),
    ("leech", "Leech", "resources", "CalcOffence", "LifeLeech", "LifeLeech ManaLeech", "Leech is computed separately from passive regeneration."),
    ("spirit", "Spirit reservation", "resources", "CalcPerform", "Spirit", "Spirit ReservationEfficiency", "The model accounts for Spirit and reservation in skill setup."),
    ("skill-costs", "Skill costs", "resources", "CalcOffence", "Cost", "ManaCost LifeCost", "Skill costs depend on the modeled skill and modifiers."),
    ("cooldowns", "Cooldowns", "skills", "CalcOffence", "Cooldown", "CooldownRecovery", "Cooldown parameters enter skill timing calculations."),
    ("triggers", "Triggers", "skills", "CalcTriggers", "trigger", "EnergyGenerated", "Trigger calculations depend on the source, skill and modeled activation."),
    ("conditions", "Conditional modifiers", "modifiers", "ModParser", "ActorCondition", "", "Parsed modifier tags can constrain the actor, skill and activation."),
    ("weapons", "Weapon restrictions", "skills", "CalcSetup", "weaponTypeInfo", "", "Weapon compatibility depends on skill and equipped weapon."),
    ("attributes", "Attribute requirements", "skills", "CalcTools", "getGemStatRequirement", "Str Dex Int", "Gem attribute requirements depend on the modeled gem data and level."),
    ("uniques", "Unique interactions", "modifiers", "ModParser", "Blackflame Covenant", "", "Some unique effects have explicit parser rules. Interactions must be checked individually."),
    ("stacking", "Stacking restrictions", "modifiers", "CalcTools", "canGrantedEffectSupportActiveSkill", "", "Compatibility and stacking restrictions are effect-specific."),
)
CATEGORY_LINKS = {"ailments": "ailment", "charges": "charge", "triggers": "trigger",
                  "conditions": "condition", "attributes": "attribute_requirement",
                  "skill-costs": "resource_cost_type"}
AILMENT_LINKS = {"ignite": "Ignite", "shock": "Shock", "freeze": "Freeze",
                 "poison": "Poison", "bleeding": "Bleed", "stun": "HeavyStun"}


def mechanics(db, pob_root: Path = POB2_ROOT):
    from .query import KnowledgeQuery

    snapshot = db.conn.execute("""
        SELECT pob_commit FROM knowledge_snapshots WHERE status='completed'
        ORDER BY started_utc DESC LIMIT 1
    """).fetchone()
    # Sources in the committed catalog are independently checked against the
    # official checkout. A different knowledge snapshot cannot inherit that claim.
    pinned = snapshot is not None and snapshot[0] == PINNED_POB2_COMMIT
    query = KnowledgeQuery(db)
    for slug, name, category, module, anchor, stats, description in CATALOG:
        path = f"src/Modules/{module}.lua"
        file = pob_root / path
        verified = pinned and file.is_file() and anchor in file.read_text(encoding="utf-8-sig")
        linked = {}
        for stat in stats.split():
            for edge in query.sources(stat, limit=4)["results"]:
                linked[edge["from"]] = edge
        linked_category = CATEGORY_LINKS.get(slug)
        if linked_category or slug in AILMENT_LINKS:
            rows = db.conn.execute("""
                SELECT entity_id,name,source_id FROM entities WHERE is_active=1
                AND category=? AND (? IS NULL OR lower(name)=lower(?)) ORDER BY entity_id LIMIT 20
            """, (linked_category or "ailment", AILMENT_LINKS.get(slug), AILMENT_LINKS.get(slug)))
            linked.update({r["entity_id"]: {"from": r["entity_id"], "name": r["name"],
                                           "source": r["source_id"]} for r in rows})
        yield {
            "id": "mechanic:" + slug, "name": name, "category": category,
            "description": description,
            "conditions": ["See linked modifier tags and skill requirements"],
            "requirements": ["Applicable skill, actor and scenario"],
            "limitations": ["Scope: pinned PoB2 model. Live game behaviour unknown."],
            "stats": stats.split(), "entities": list(linked.values()),
            "source": path + "#" + anchor, "version": PINNED_POB2_TAG,
            "commit": PINNED_POB2_COMMIT, "status": "data" if verified else "unknown",
            "confidence": 1.0 if verified else None,
            "reason": "Source anchor present at the pinned model version" if verified else "Missing pinned source evidence",
        }
