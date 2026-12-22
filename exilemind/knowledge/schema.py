"""Schema migrations, category taxonomy, and relation definitions for Stage E04A (local/knowledge.sqlite3)."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass


@dataclass(frozen=True)
class CategorySpec:
    slug: str
    label_en: str
    label_pl: str
    group_name: str
    pob2_availability: str  # "available" | "partial" | "legacy_mixed" | "derived"
    notes: str


CATEGORY_SPECS: tuple[CategorySpec, ...] = (
    CategorySpec(
        "active_skill_gem",
        "Active Skill Gems",
        "Aktywne gemy umiejętności",
        "skills",
        "available",
        "Player-cast/attack/warcry/minion/totem active skill gems from Data/Gems.lua + Data/Skills/*.lua.",
    ),
    CategorySpec(
        "support_gem",
        "Support Gems",
        "Gemy wsparcia (Support)",
        "skills",
        "partial",
        "Standard and Lineage support gems; stats lacking SkillStatMap entries are flagged as partial.",
    ),
    CategorySpec(
        "spirit_gem",
        "Spirit Gems",
        "Gemy Spiritu (Persistent / Meta / Herald)",
        "skills",
        "partial",
        "Persistent buffs, heralds, auras, and meta-gems reserving Spirit or flagged Persistent/Meta.",
    ),
    CategorySpec(
        "granted_skill",
        "Granted & Triggered Skills",
        "Umiejętności nadawane i wyzwalane",
        "skills",
        "available",
        "Internal, item-granted, support-triggered, and minion skill definitions from Data/Skills/*.lua.",
    ),
    CategorySpec(
        "unique_item",
        "Unique Items",
        "Przedmioty unikatowe",
        "items",
        "partial",
        "Unique items from Data/Uniques/*.lua; unreleased weapon/item files in PoB2 v0.27.0 are empty placeholders.",
    ),
    CategorySpec(
        "base_item",
        "Base Items",
        "Przedmioty bazowe",
        "items",
        "available",
        "Equippable weapon, armour, shield, quiver, focus, and jewellery bases from Data/Bases/*.lua.",
    ),
    CategorySpec(
        "item_modifier",
        "Item Modifiers",
        "Modyfikatory przedmiotów",
        "items",
        "available",
        "Affixes and special modifiers from Data/Mod*.lua (Item, Flask, Charm, Jewel, Corrupted, Desecrated, Exclusive, Coin, Bloodmarked).",
    ),
    CategorySpec(
        "flask",
        "Flasks",
        "Flaszki (Life / Mana)",
        "items",
        "available",
        "Life and Mana flask base types from Data/Bases/flask.lua (utility flasks in PoE2 are replaced by Charms).",
    ),
    CategorySpec(
        "charm",
        "Charms",
        "Charmy i wzmocnienia",
        "items",
        "available",
        "Auto-triggered PoE2 Charms from Data/Bases/flask.lua and Wildwood Charm Empowerments.",
    ),
    CategorySpec(
        "jewel",
        "Jewels",
        "Klejnoty (Jewels / Time-Lost / Radius)",
        "items",
        "available",
        "Standard, Time-Lost radius, and Timeless jewel bases plus PoB2 radius tiers.",
    ),
    CategorySpec(
        "rune",
        "Runes, Soul Cores & Essences",
        "Runy, Soul Cores, Idole i Esencje",
        "items",
        "available",
        "Socketable augmentations from Data/ModRunes.lua (Rune, SoulCore, Idol, AbyssalEye) and Data/Essence.lua.",
    ),
    CategorySpec(
        "anointment",
        "Anointments (Distilled Emotions)",
        "Namaszczenia (Distilled Emotions)",
        "items",
        "available",
        "Liquid/Distilled Emotions from Data/LiquidEmotions.lua linked to 960 anointable passive Notables.",
    ),
    CategorySpec(
        "character_class",
        "Character Classes",
        "Klasy postaci",
        "tree",
        "available",
        "Playable classes in TreeData/1_0/tree.json with base attributes, unarmed stats, and start nodes.",
    ),
    CategorySpec(
        "ascendancy",
        "Ascendancies",
        "Podklasy (Ascendancies)",
        "tree",
        "available",
        "Ascendancy specializations from TreeData/1_0/tree.json linked to parent classes and ascendancy passives.",
    ),
    CategorySpec(
        "keystone",
        "Keystones",
        "Węzły kluczowe (Keystones)",
        "tree",
        "partial",
        "Keystone passives from TreeData/1_0/tree.json and Modules/Data.lua with ModParser completeness flags.",
    ),
    CategorySpec(
        "notable",
        "Notables",
        "Węzły znaczące (Notables)",
        "tree",
        "partial",
        "Main-tree and Ascendancy Notable passives including Distilled Emotion anointment recipes.",
    ),
    CategorySpec(
        "passive_node",
        "Passive Skill Tree Nodes",
        "Pozostałe węzły drzewka pasywnego",
        "tree",
        "partial",
        "Small passives, jewel sockets, class starts, and ascendancy starts from TreeData/1_0/tree.json.",
    ),
    CategorySpec(
        "damage_type",
        "Damage Types",
        "Typy obrażeń",
        "mechanics",
        "available",
        "Canonical PoE2 damage types (Physical, Fire, Cold, Lightning, Chaos) and associated scaling/ailments.",
    ),
    CategorySpec(
        "ailment",
        "Ailments",
        "Statusy i dolegliwości (Ailments)",
        "mechanics",
        "available",
        "Damaging, non-damaging, and buildup ailments (Bleed, Poison, Ignite, Chill, Freeze, Shock, Electrocute, HeavyStun, Pin).",
    ),
    CategorySpec(
        "charge",
        "Charges & Stackable Resources",
        "Ładunki i zasoby kumulowane",
        "mechanics",
        "available",
        "Power, Frenzy, and Endurance Charges plus Rage, Energy, Glory, Infusions, and Seals.",
    ),
    CategorySpec(
        "buff",
        "Buffs",
        "Wzmocnienia (Buffs)",
        "mechanics",
        "partial",
        "Beneficial combat buffs and shrine/ground effects extracted from Modules/ConfigOptions.lua and Data/Pantheons.lua.",
    ),
    CategorySpec(
        "debuff",
        "Debuffs & Curses",
        "Osłabienia i klątwy (Debuffs / Hex / Mark)",
        "mechanics",
        "partial",
        "Enemy debuffs, curses, marks, exposure, wither, and armour break definitions.",
    ),
    CategorySpec(
        "condition",
        "Conditions",
        "Warunki aktywacji (Conditions)",
        "mechanics",
        "available",
        "Boolean Condition:* and numeric Multiplier:* calculation states from Modules/ConfigOptions.lua.",
    ),
    CategorySpec(
        "trigger",
        "Triggers & Meta Mechanics",
        "Mechaniki wyzwalania (Triggers / Meta)",
        "mechanics",
        "partial",
        "Trigger taxonomy and PoE2 Meta-gem energy rules from Data/Global.lua and Modules/CalcTriggers.lua.",
    ),
    CategorySpec(
        "attribute_requirement",
        "Attributes & Requirements",
        "Atrybuty i reguły wymagań",
        "mechanics",
        "available",
        "Strength, Dexterity, Intelligence, and Character Level inherent bonuses and requirement rules.",
    ),
    CategorySpec(
        "resource_cost_type",
        "Skill Resource Cost Types",
        "Typy kosztów zasobów",
        "mechanics",
        "available",
        "Skill cost and reservation resources from Data/Costs.lua plus Spirit reservation.",
    ),
    CategorySpec(
        "enemy_modifier",
        "Enemy Modifiers, Bosses & Map Mods",
        "Modyfikatory wrogów, bossowie i mapy",
        "enemies",
        "legacy_mixed",
        "Enemy config stats, map affixes (Data/ModMap.lua), and boss presets (Data/Bosses.lua carries legacy PoE1 entries in v0.27.0).",
    ),
    CategorySpec(
        "minion",
        "Minions & Spectres",
        "Miniony i widma (Spectres)",
        "entities",
        "available",
        "Summoned minion and spectre definitions from Data/Minions.lua and Data/Spectres.lua.",
    ),
    CategorySpec(
        "stat_mapping",
        "PoB2 Stat Mappings",
        "Mapowania statystyk silnika PoB2",
        "engine",
        "available",
        "Game stat -> PoB2 internal modifier mappings from Data/SkillStatMap.lua and powerStatList.",
    ),
)

CATEGORY_BY_SLUG: dict[str, CategorySpec] = {c.slug: c for c in CATEGORY_SPECS}

RELATION_TYPES: tuple[str, ...] = (
    "has_tag",
    "deals_damage_type",
    "requires_attribute",
    "supports_mechanic",
    "restricts_mechanic",
    "has_modifier",
    "affects_stat",
    "grants_stat",
    "passive_connected_to",
    "ascendancy_has_node",
    "class_has_ascendancy",
    "activates_on_condition",
    "uses_base_item",
    "has_resource_cost",
    "grants_skill",
    "anointed_with",
)


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    sql: str

    @property
    def checksum(self) -> str:
        return hashlib.sha256(f"{self.version}:{self.name}:{self.sql}".encode("utf-8")).hexdigest()


MIGRATION_001_CORE = """
CREATE TABLE IF NOT EXISTS knowledge_snapshots (
    snapshot_id TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    pob_version TEXT NOT NULL,
    pob_commit TEXT NOT NULL,
    tree_version TEXT NOT NULL,
    game_version TEXT NOT NULL,
    game_version_confirmed INTEGER NOT NULL DEFAULT 0,
    importer_version TEXT NOT NULL,
    source_manifest_hash TEXT NOT NULL,
    categories_planned_json TEXT NOT NULL,
    categories_completed_json TEXT NOT NULL,
    summary_json TEXT NOT NULL DEFAULT '{}',
    error_count INTEGER NOT NULL DEFAULT 0,
    started_utc TEXT NOT NULL,
    finished_utc TEXT,
    duration_ms REAL
);

CREATE TABLE IF NOT EXISTS knowledge_sources (
    source_id TEXT PRIMARY KEY,
    source_kind TEXT NOT NULL,
    relative_path TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    byte_size INTEGER NOT NULL,
    pob_version TEXT NOT NULL,
    pob_commit TEXT NOT NULL,
    game_version TEXT NOT NULL,
    completeness_status TEXT NOT NULL,
    notes TEXT,
    imported_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS import_stage_runs (
    snapshot_id TEXT NOT NULL REFERENCES knowledge_snapshots(snapshot_id) ON DELETE CASCADE,
    stage_name TEXT NOT NULL,
    source_hash TEXT NOT NULL,
    status TEXT NOT NULL,
    entities_processed INTEGER NOT NULL DEFAULT 0,
    relations_processed INTEGER NOT NULL DEFAULT 0,
    errors_json TEXT NOT NULL DEFAULT '[]',
    duration_ms REAL NOT NULL DEFAULT 0.0,
    updated_utc TEXT NOT NULL,
    PRIMARY KEY (snapshot_id, stage_name)
);

CREATE TABLE IF NOT EXISTS entities (
    entity_id TEXT PRIMARY KEY,
    category TEXT NOT NULL,
    sub_category TEXT,
    name TEXT NOT NULL,
    source_key TEXT NOT NULL,
    source_id TEXT NOT NULL REFERENCES knowledge_sources(source_id),
    summary TEXT,
    search_tags TEXT NOT NULL DEFAULT '',
    normalized_json TEXT NOT NULL,
    raw_json TEXT NOT NULL,
    data_hash TEXT NOT NULL,
    completeness_status TEXT NOT NULL,
    pob_version TEXT NOT NULL,
    pob_commit TEXT NOT NULL,
    game_version TEXT NOT NULL,
    version_num INTEGER NOT NULL DEFAULT 1,
    first_snapshot_id TEXT NOT NULL,
    last_snapshot_id TEXT NOT NULL,
    first_imported_utc TEXT NOT NULL,
    updated_utc TEXT NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS entity_attributes (
    entity_id TEXT NOT NULL REFERENCES entities(entity_id) ON DELETE CASCADE,
    attr_key TEXT NOT NULL,
    num_value REAL,
    text_value TEXT,
    unit TEXT,
    PRIMARY KEY (entity_id, attr_key)
);

CREATE TABLE IF NOT EXISTS entity_relations (
    relation_id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_entity_id TEXT NOT NULL REFERENCES entities(entity_id) ON DELETE CASCADE,
    relation_type TEXT NOT NULL,
    target_ref TEXT NOT NULL,
    target_entity_id TEXT REFERENCES entities(entity_id) ON DELETE SET NULL,
    origin_kind TEXT NOT NULL CHECK (origin_kind IN ('direct', 'inferred')),
    confidence REAL NOT NULL DEFAULT 1.0,
    evidence_source TEXT NOT NULL,
    details_json TEXT NOT NULL DEFAULT '{}',
    data_hash TEXT NOT NULL,
    snapshot_id TEXT NOT NULL,
    UNIQUE(source_entity_id, relation_type, target_ref, origin_kind)
);

CREATE TABLE IF NOT EXISTS entity_history (
    history_id INTEGER PRIMARY KEY AUTOINCREMENT,
    snapshot_id TEXT NOT NULL REFERENCES knowledge_snapshots(snapshot_id) ON DELETE CASCADE,
    entity_id TEXT NOT NULL,
    category TEXT NOT NULL,
    change_type TEXT NOT NULL CHECK (change_type IN ('added', 'modified', 'removed')),
    prev_hash TEXT,
    new_hash TEXT,
    prev_version_num INTEGER,
    new_version_num INTEGER,
    diff_json TEXT NOT NULL,
    recorded_utc TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS import_errors (
    error_id INTEGER PRIMARY KEY AUTOINCREMENT,
    snapshot_id TEXT NOT NULL REFERENCES knowledge_snapshots(snapshot_id) ON DELETE CASCADE,
    stage_name TEXT NOT NULL,
    source_id TEXT,
    entity_key TEXT,
    severity TEXT NOT NULL,
    error_message TEXT NOT NULL,
    details_json TEXT NOT NULL DEFAULT '{}',
    created_utc TEXT NOT NULL
);
"""

MIGRATION_002_INDEXES = """
CREATE INDEX IF NOT EXISTS idx_entities_category ON entities(category, is_active, name);
CREATE INDEX IF NOT EXISTS idx_entities_name_lower ON entities(LOWER(name));
CREATE INDEX IF NOT EXISTS idx_entities_source_key ON entities(source_key);
CREATE INDEX IF NOT EXISTS idx_entities_source_id ON entities(source_id);
CREATE INDEX IF NOT EXISTS idx_entities_completeness ON entities(completeness_status);

CREATE INDEX IF NOT EXISTS idx_attr_key_num ON entity_attributes(attr_key, num_value);
CREATE INDEX IF NOT EXISTS idx_attr_key_text ON entity_attributes(attr_key, text_value);

CREATE INDEX IF NOT EXISTS idx_rel_source ON entity_relations(source_entity_id, relation_type, origin_kind);
CREATE INDEX IF NOT EXISTS idx_rel_target_entity ON entity_relations(target_entity_id, relation_type);
CREATE INDEX IF NOT EXISTS idx_rel_target_ref ON entity_relations(target_ref, relation_type);
CREATE INDEX IF NOT EXISTS idx_rel_type_origin ON entity_relations(relation_type, origin_kind);

CREATE INDEX IF NOT EXISTS idx_history_snapshot ON entity_history(snapshot_id, change_type, category);
CREATE INDEX IF NOT EXISTS idx_history_entity ON entity_history(entity_id, history_id DESC);
CREATE INDEX IF NOT EXISTS idx_errors_snapshot ON import_errors(snapshot_id, severity);
"""

MIGRATIONS: tuple[Migration, ...] = (
    Migration(1, "001_core_knowledge_tables", MIGRATION_001_CORE),
    Migration(2, "002_analytical_and_graph_indexes", MIGRATION_002_INDEXES),
)

FTS5_MIGRATION = Migration(
    3,
    "003_fts5_fulltext_index",
    """
    CREATE VIRTUAL TABLE IF NOT EXISTS entities_fts USING fts5(
        entity_id UNINDEXED,
        category,
        name,
        search_tags,
        summary,
        body_text,
        tokenize='unicode61 remove_diacritics 2'
    );
    """,
)

EXTERNAL_MIGRATION = Migration(4, "004_external_knowledge_snapshots", """
CREATE TABLE external_snapshots (
    id TEXT PRIMARY KEY, kind TEXT NOT NULL, source TEXT NOT NULL, version TEXT NOT NULL,
    game_version TEXT NOT NULL, observed_utc TEXT NOT NULL, license TEXT NOT NULL,
    raw_sha256 TEXT NOT NULL, imported_utc TEXT NOT NULL, rolled_back_utc TEXT,
    UNIQUE(kind,source,version,game_version)
);
CREATE TABLE external_records (
    snapshot_id TEXT NOT NULL REFERENCES external_snapshots(id),
    record_key TEXT NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(snapshot_id,record_key)
);
CREATE INDEX idx_external_kind_patch ON external_snapshots(kind,game_version,source,observed_utc);
CREATE INDEX idx_external_record_key ON external_records(record_key,snapshot_id);
""")
