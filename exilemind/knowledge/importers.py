"""Modular, idempotent, resumable offline knowledge importers for pinned PathOfBuilding-PoE2 (Stage E04A)."""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from exilemind.knowledge.db import EntityRecord, KnowledgeDatabase, RelationRecord, compute_data_hash
from exilemind.knowledge.inventory import (
    compute_manifest_hash,
    detect_pob2_versions,
    scan_knowledge_source_files,
)
from exilemind.paths import KNOWLEDGE_DB_PATH, LUA_KNOWLEDGE_DUMP_PATH, POB2_ROOT
from exilemind.win_runtime import OfflineNetworkGuard

IMPORTER_VERSION = "e04a-1.0.0"
LUA_HOST_SCRIPT = Path(__file__).resolve().parent.parent / "lua_host.py"

DAMAGE_TYPE_SLUGS: tuple[str, ...] = ("physical", "fire", "cold", "lightning", "chaos")
BOOLEAN_SKILL_TYPE_OPS: set[str] = {"OR", "AND", "NOT"}

INFERRED_CONDITION_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\brecently\b", re.IGNORECASE), "cond_text:recently"),
    (re.compile(r"\bon low life\b", re.IGNORECASE), "condition:LowLife"),
    (re.compile(r"\bon full life\b", re.IGNORECASE), "condition:FullLife"),
    (re.compile(r"\bon low mana\b", re.IGNORECASE), "condition:LowMana"),
    (re.compile(r"\bon full energy shield\b", re.IGNORECASE), "condition:FullEnergyShield"),
    (re.compile(r"\bwhile stationary\b", re.IGNORECASE), "condition:Stationary"),
    (re.compile(r"\bwhile moving\b", re.IGNORECASE), "condition:Moving"),
    (re.compile(r"\bwhile sprinting\b", re.IGNORECASE), "cond_text:sprinting"),
    (re.compile(r"\bwhile shapeshifted\b", re.IGNORECASE), "cond_text:shapeshifted"),
    (re.compile(r"\bon kill\b|\bwhen you kill\b", re.IGNORECASE), "cond_text:on_kill"),
    (re.compile(r"\bon hit\b|\bwhen hit\b|\bhitting\b", re.IGNORECASE), "cond_text:on_hit"),
    (re.compile(r"\bcritical hit\b|\bcritical strike\b", re.IGNORECASE), "cond_text:on_crit"),
)

INFERRED_STAT_DOMAIN_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bmaximum life\b|\blife regeneration\b|\brecouped as life\b", re.IGNORECASE), "stat_domain:Life"),
    (re.compile(r"\bmaximum mana\b|\bmana regeneration\b|\bmana cost\b", re.IGNORECASE), "stat_domain:Mana"),
    (re.compile(r"\benergy shield\b", re.IGNORECASE), "stat_domain:EnergyShield"),
    (re.compile(r"\bspirit\b", re.IGNORECASE), "stat_domain:Spirit"),
    (re.compile(r"\barmour\b", re.IGNORECASE), "stat_domain:Armour"),
    (re.compile(r"\bevasion\b", re.IGNORECASE), "stat_domain:Evasion"),
    (re.compile(r"\bblock\b", re.IGNORECASE), "stat_domain:BlockChance"),
    (re.compile(r"\bcritical\b", re.IGNORECASE), "stat_domain:CriticalStrike"),
    (re.compile(r"\bmovement speed\b", re.IGNORECASE), "stat_domain:MovementSpeed"),
    (re.compile(r"\battack speed\b|\bcast speed\b|\bskill speed\b", re.IGNORECASE), "stat_domain:Speed"),
    (re.compile(r"\bresistance\b", re.IGNORECASE), "stat_domain:Resistance"),
    (re.compile(r"\bminion\b", re.IGNORECASE), "stat_domain:Minion"),
)

GRANTS_SKILL_RE = re.compile(r"Grants Skill:\s*(?:Level\s*\(?[\d\-]+\)?\s+)?(.+)$", re.IGNORECASE)


def _slugify(value: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "_", value.strip().lower()).strip("_")
    return cleaned or hashlib.sha1(value.encode("utf-8")).hexdigest()[:10]


def _iter_jsonl(path: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    if not path.is_file():
        return records
    with path.open("r", encoding="utf-8", errors="replace") as fh:
        for line_no, line in enumerate(fh, start=1):
            s = line.strip()
            if not s:
                continue
            records.append(json.loads(s))
    return records


def _extract_mod_relations(
    source_eid: str,
    parsed_mods: list[dict[str, Any]],
    evidence_prefix: str,
    stat_rel_type: str,
    condition_var_to_eid: dict[str, str],
) -> list[RelationRecord]:
    rels: list[RelationRecord] = []
    for pm in parsed_mods:
        mname = pm.get("name")
        if mname:
            rels.append(
                RelationRecord(
                    source_entity_id=source_eid,
                    relation_type=stat_rel_type,
                    target_ref=f"stat:{mname}",
                    origin_kind="direct",
                    confidence=1.0,
                    evidence_source=f"{evidence_prefix}#ModParser",
                    details={
                        "mod_type": pm.get("type"),
                        "tags": pm.get("tags") or [],
                        "value": pm.get("value"),
                        "flags": pm.get("flags") or [],
                        "keyword_flags": pm.get("keyword_flags") or [],
                    },
                )
            )
        for tag in pm.get("tags") or []:
            ttype = tag.get("type")
            if ttype in ("Condition", "ActorCondition", "Multiplier"):
                vars_list = []
                if tag.get("var"):
                    vars_list.append(str(tag["var"]))
                if isinstance(tag.get("var_list"), list):
                    vars_list.extend(str(v) for v in tag["var_list"])
                for vname in vars_list:
                    cond_eid = condition_var_to_eid.get(vname)
                    tref = cond_eid if cond_eid else f"cond_var:{vname}"
                    rels.append(
                        RelationRecord(
                            source_entity_id=source_eid,
                            relation_type="activates_on_condition",
                            target_ref=tref,
                            target_entity_id=cond_eid,
                            origin_kind="direct",
                            confidence=1.0,
                            evidence_source=f"{evidence_prefix}#ModTag:{ttype}",
                            details={"tag_type": ttype, "var": vname, "negated": bool(tag.get("neg")), "tag": tag},
                        )
                    )
            elif ttype in ("PerStat", "PercentStat") and tag.get("stat"):
                rels.append(
                    RelationRecord(
                        source_entity_id=source_eid,
                        relation_type="activates_on_condition",
                        target_ref=f"per_stat:{tag['stat']}",
                        origin_kind="direct",
                        confidence=1.0,
                        evidence_source=f"{evidence_prefix}#ModTag:{ttype}",
                        details={"tag_type": ttype, "stat": tag["stat"], "div": tag.get("div"), "tag": tag},
                    )
                )
    return rels


def _extract_inferred_text_conditions(
    source_eid: str,
    lines: list[str],
    evidence_source: str,
    condition_var_to_eid: dict[str, str],
    already_direct_refs: set[str],
) -> list[RelationRecord]:
    rels: list[RelationRecord] = []
    joined = "\n".join(lines)
    if not joined:
        return rels
    for regex, target_token in INFERRED_CONDITION_PATTERNS:
        if regex.search(joined):
            tref = target_token
            teid = None
            if target_token.startswith("condition:"):
                vname = target_token.split(":", 1)[1]
                mapped = condition_var_to_eid.get(vname)
                if mapped:
                    tref = mapped
                    teid = mapped
                else:
                    tref = f"cond_var:{vname}"
            if tref in already_direct_refs:
                continue
            rels.append(
                RelationRecord(
                    source_entity_id=source_eid,
                    relation_type="activates_on_condition",
                    target_ref=tref,
                    target_entity_id=teid,
                    origin_kind="inferred",
                    confidence=0.8,
                    evidence_source=evidence_source,
                    details={"inferred_from": "text_pattern"},
                )
            )
    return rels


def _extract_inferred_stat_domains(
    source_eid: str,
    lines: list[str],
    rel_type: str,
    evidence_source: str,
) -> list[RelationRecord]:
    rels: list[RelationRecord] = []
    joined = "\n".join(lines)
    if not joined:
        return rels
    for regex, target_token in INFERRED_STAT_DOMAIN_PATTERNS:
        if regex.search(joined):
            rels.append(
                RelationRecord(
                    source_entity_id=source_eid,
                    relation_type=rel_type,
                    target_ref=target_token,
                    origin_kind="inferred",
                    confidence=0.75,
                    evidence_source=evidence_source,
                    details={"inferred_from": "unparsed_line_keywords"},
                )
            )
    return rels


def run_luajit_knowledge_dump(
    pob_root: Path,
    output_dir: Path,
    dump_script: Path = LUA_KNOWLEDGE_DUMP_PATH,
    python_executable: str | None = None,
    timeout_seconds: float = 120.0,
) -> dict[str, Any]:
    """Execute pob2_knowledge_dump.lua via lua_host.py into output_dir."""
    pob_root = Path(pob_root).resolve()
    output_dir = Path(output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    req_path = output_dir / "_dump_request.json"
    resp_path = output_dir / "_dump_response.json"
    req_path.write_text(json.dumps({"output_dir": output_dir.as_posix()}), encoding="utf-8")

    src_cwd = pob_root / "src"
    if not src_cwd.is_dir():
        raise FileNotFoundError(f"Missing PoB2 src directory: {src_cwd}")

    proc = subprocess.run(
        [
            python_executable or sys.executable,
            str(LUA_HOST_SCRIPT.resolve()),
            str(pob_root),
            str(dump_script.resolve()),
            str(req_path),
            str(resp_path),
        ],
        cwd=str(src_cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout_seconds,
        shell=False,
        check=False,
    )
    if not resp_path.is_file():
        raise RuntimeError(
            f"LuaJIT knowledge dump failed (rc={proc.returncode}): {proc.stderr.strip()[-600:]}"
        )
    payload = json.loads(resp_path.read_text(encoding="utf-8"))
    if payload.get("status") != "ok":
        raise RuntimeError(f"LuaJIT knowledge dump error: {payload.get('error_message')}")
    return payload


class KnowledgeImporter:
    """Modular, transactional, idempotent, and resumable knowledge base importer for Stage E04A."""

    STAGES: tuple[str, ...] = (
        "stage_1_mechanics_and_enemies",
        "stage_2_skills_and_gems",
        "stage_3_items_and_bases",
        "stage_4_item_modifiers",
        "stage_5_passive_tree",
    )

    def __init__(
        self,
        db_path: Path = KNOWLEDGE_DB_PATH,
        pob_root: Path = POB2_ROOT,
        dump_runner: Callable[[Path, Path], dict[str, Any]] | None = None,
    ) -> None:
        self.db_path = Path(db_path).resolve()
        self.pob_root = Path(pob_root).resolve()
        self._dump_runner = dump_runner or (lambda pr, od: run_luajit_knowledge_dump(pr, od))

    def run_import(
        self,
        resume_snapshot_id: str | None = None,
        only_stages: list[str] | None = None,
        existing_dump_dir: Path | None = None,
    ) -> dict[str, Any]:
        t0 = time.perf_counter()
        with OfflineNetworkGuard(enabled=True):
            versions = detect_pob2_versions(self.pob_root)
            sources = scan_knowledge_source_files(self.pob_root)
            if not sources:
                raise FileNotFoundError(f"No PoB2 knowledge sources found under {self.pob_root}")
            manifest_hash = compute_manifest_hash(sources)

            # Register virtual synthesis source for cross-file core taxonomy rules
            all_sources = list(sources) + [
                {
                    "source_id": "pob2:src/Data/Global.lua",
                    "source_kind": "pob2_lua",
                    "relative_path": "src/Data/Global.lua",
                    "sha256": next(
                        (s["sha256"] for s in sources if s["relative_path"] == "src/Data/Global.lua"),
                        manifest_hash,
                    ),
                    "byte_size": next(
                        (s["byte_size"] for s in sources if s["relative_path"] == "src/Data/Global.lua"),
                        0,
                    ),
                    "completeness_status": "populated",
                    "notes": "Global flags, SkillType enum, ModFlag, and KeywordFlag taxonomy.",
                }
            ]
            # Deduplicate by source_id
            dedup_sources = {s["source_id"]: s for s in all_sources}
            source_hash_by_rel = {s["relative_path"]: s["sha256"] for s in dedup_sources.values()}

            planned_stages = [s for s in self.STAGES if (not only_stages or s in only_stages)]
            snap_id = resume_snapshot_id or (
                f"KB-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')}-"
                f"{versions['pob_commit'][:10]}"
            )

            with KnowledgeDatabase(self.db_path) as db:
                db.upsert_sources(
                    list(dedup_sources.values()),
                    pob_version=versions["pob_version"],
                    pob_commit=versions["pob_commit"],
                    game_version=versions["game_version"],
                )
                db.create_or_resume_snapshot(
                    snapshot_id=snap_id,
                    pob_version=versions["pob_version"],
                    pob_commit=versions["pob_commit"],
                    tree_version=versions["latest_tree_version"],
                    game_version=versions["game_version"],
                    game_version_confirmed=bool(versions["game_version_confirmed"]),
                    importer_version=IMPORTER_VERSION,
                    source_manifest_hash=manifest_hash,
                    planned_stages=planned_stages,
                )
                already_done = db.get_completed_stages(snap_id) if resume_snapshot_id else set()

                with tempfile.TemporaryDirectory(prefix="exilemind_kbdump_") as tmp_str:
                    dump_dir = Path(existing_dump_dir).resolve() if existing_dump_dir else Path(tmp_str)
                    dump_info: dict[str, Any] = {}
                    if existing_dump_dir is None:
                        dump_info = self._dump_runner(self.pob_root, dump_dir)
                    else:
                        dump_info = {"status": "reused_dump_dir", "timing": {}}

                    meta = json.loads((dump_dir / "meta.json").read_text(encoding="utf-8"))
                    cfg_and_enemies = _iter_jsonl(dump_dir / "config_and_enemies.jsonl")

                    known_condition_vars: dict[str, str] = {}
                    for rec in cfg_and_enemies:
                        if rec.get("kind") == "config_option":
                            var = str(rec["var"])
                            sec = str(rec.get("section") or "General")
                            var_lower = var.lower()
                            e_mods = rec.get("emitted_enemy_mods") or []
                            if sec == "Enemy Stats":
                                target_eid = f"enemy_mod:cfg_{var}"
                            elif (
                                var.startswith("buff")
                                or "onslaught" in var_lower
                                or "tailwind" in var_lower
                                or "unholymight" in var_lower
                                or "arcanesurge" in var_lower
                                or "consecratedground" in var_lower
                            ):
                                target_eid = f"buff:{var}"
                            elif (
                                e_mods
                                or rec.get("if_enemy_cond")
                                or rec.get("if_enemy_stats")
                                or any(
                                    kw in var_lower
                                    for kw in (
                                        "wither",
                                        "intimidat",
                                        "unnerv",
                                        "exposure",
                                        "maim",
                                        "blind",
                                        "daze",
                                        "coveredin",
                                        "armourbreak",
                                        "enemy",
                                    )
                                )
                            ) and sec == "For Effective DPS":
                                target_eid = f"debuff:{var}"
                            else:
                                target_eid = f"condition:{var}"

                            known_condition_vars.setdefault(var, target_eid)
                            if isinstance(rec.get("if_cond"), str):
                                known_condition_vars.setdefault(rec["if_cond"], target_eid)
                            elif isinstance(rec.get("if_cond"), list):
                                for x in rec["if_cond"]:
                                    known_condition_vars.setdefault(str(x), target_eid)
                            if isinstance(rec.get("if_mult"), str):
                                known_condition_vars.setdefault(rec["if_mult"], target_eid)
                            for pm in rec.get("emitted_player_mods") or []:
                                mname = str(pm.get("name") or "")
                                if mname.startswith(("Condition:", "Multiplier:")):
                                    known_condition_vars.setdefault(mname.split(":", 1)[1], target_eid)

                    stage_builders: dict[
                        str,
                        tuple[
                            list[str],
                            Callable[[], tuple[list[EntityRecord], list[RelationRecord], list[dict[str, Any]]]],
                        ],
                    ] = {
                        "stage_1_mechanics_and_enemies": (
                            [
                                "damage_type",
                                "ailment",
                                "charge",
                                "attribute_requirement",
                                "resource_cost_type",
                                "trigger",
                                "condition",
                                "buff",
                                "debuff",
                                "enemy_modifier",
                                "minion",
                                "stat_mapping",
                            ],
                            lambda: self._build_stage_1_mechanics(meta, cfg_and_enemies, known_condition_vars),
                        ),
                        "stage_2_skills_and_gems": (
                            ["active_skill_gem", "spirit_gem", "support_gem", "granted_skill"],
                            lambda: self._build_stage_2_skills_and_gems(dump_dir, known_condition_vars),
                        ),
                        "stage_3_items_and_bases": (
                            ["base_item", "flask", "charm", "jewel", "unique_item", "rune", "anointment"],
                            lambda: self._build_stage_3_items_and_bases(dump_dir, meta, known_condition_vars),
                        ),
                        "stage_4_item_modifiers": (
                            ["item_modifier"],
                            lambda: self._build_stage_4_item_modifiers(dump_dir, known_condition_vars),
                        ),
                        "stage_5_passive_tree": (
                            ["character_class", "ascendancy", "keystone", "notable", "passive_node"],
                            lambda: self._build_stage_5_passive_tree(dump_dir, meta, known_condition_vars),
                        ),
                    }

                    stage_results: dict[str, Any] = {}
                    failed_stages: list[str] = []

                    for stage_name in planned_stages:
                        if stage_name in already_done:
                            stage_results[stage_name] = {"status": "skipped_already_completed_on_resume"}
                            continue
                        owned_cats, builder_fn = stage_builders[stage_name]
                        st_t0 = time.perf_counter()
                        try:
                            ents, rels, st_errs = builder_fn()
                            st_hash = compute_data_hash(
                                {"stage": stage_name, "manifest": manifest_hash, "src_count": len(source_hash_by_rel)}
                            )
                            stats = db.persist_stage_batch(
                                snapshot_id=snap_id,
                                stage_name=stage_name,
                                source_hash=st_hash,
                                entities=ents,
                                relations=rels,
                                owned_categories=owned_cats,
                                pob_version=versions["pob_version"],
                                pob_commit=versions["pob_commit"],
                                game_version=versions["game_version"],
                                stage_errors=st_errs,
                                duration_ms=(time.perf_counter() - st_t0) * 1000.0,
                                detect_removals=True,
                            )
                            stats["status"] = "done"
                            stats["duration_ms"] = round((time.perf_counter() - st_t0) * 1000.0, 2)
                            stage_results[stage_name] = stats
                        except Exception as exc:
                            failed_stages.append(stage_name)
                            db.record_import_error(
                                snapshot_id=snap_id,
                                stage_name=stage_name,
                                error_message=f"Stage exception: {exc}",
                                severity="error",
                            )
                            stage_results[stage_name] = {"status": "failed", "error": str(exc)}

                    linked_cross_refs = db.resolve_cross_stage_relation_targets()
                    fts_total = db.rebuild_fts_if_needed()

                total_ms = (time.perf_counter() - t0) * 1000.0
                final_status = (
                    "failed"
                    if len(failed_stages) == len(planned_stages)
                    else ("completed_with_errors" if failed_stages else "completed")
                )
                status_after = db.get_status_summary()
                run_summary = {
                    "stages": stage_results,
                    "cross_stage_relations_linked": linked_cross_refs,
                    "fts5_indexed_entities": fts_total,
                    "lua_dump_timing": dump_info.get("timing") or {},
                    "totals": status_after["totals"],
                }
                db.finalize_snapshot(
                    snapshot_id=snap_id,
                    status=final_status,
                    summary=run_summary,
                    duration_ms=total_ms,
                )

                return {
                    "snapshot_id": snap_id,
                    "status": final_status,
                    "db_path": str(self.db_path),
                    "pob_version": versions["pob_version"],
                    "pob_commit": versions["pob_commit"],
                    "game_version": versions["game_version"],
                    "manifest_sha256": manifest_hash,
                    "duration_ms": round(total_ms, 2),
                    "lua_dump_timing": dump_info.get("timing") or {},
                    "stages": stage_results,
                    "cross_stage_relations_linked": linked_cross_refs,
                    "totals": status_after["totals"],
                }

    # ------------------------------------------------------------------
    # Stage 1: Mechanics, Damage Types, Ailments, Charges, Buffs/Debuffs,
    #          Conditions, Triggers, Attributes, Costs, Enemies, Minions, StatMap
    # ------------------------------------------------------------------

    def _build_stage_1_mechanics(
        self,
        meta: dict[str, Any],
        cfg_and_enemies: list[dict[str, Any]],
        known_condition_vars: set[str],
    ) -> tuple[list[EntityRecord], list[RelationRecord], list[dict[str, Any]]]:
        entities: list[EntityRecord] = []
        relations: list[RelationRecord] = []
        errors: list[dict[str, Any]] = []

        gconsts = meta.get("game_constants") or {}
        cconsts = meta.get("character_constants") or {}
        misc = meta.get("misc") or {}

        # 1.1 Damage types
        dmg_defs = [
            ("Physical", "physical", "Armour / Physical Damage Reduction", ["Bleed", "HeavyStun"]),
            ("Fire", "fire", "FireResist", ["Ignite", "HeavyStun"]),
            ("Cold", "cold", "ColdResist", ["Chill", "Freeze", "HeavyStun"]),
            ("Lightning", "lightning", "LightningResist", ["Shock", "Electrocute", "HeavyStun"]),
            ("Chaos", "chaos", "ChaosResist", ["Poison", "HeavyStun"]),
        ]
        for label, slug, mitigation, ailments in dmg_defs:
            eid = f"damage_type:{slug}"
            entities.append(
                EntityRecord(
                    entity_id=eid,
                    category="damage_type",
                    sub_category="elemental" if slug in ("fire", "cold", "lightning") else slug,
                    name=f"{label} Damage",
                    source_key=label,
                    source_id="pob2:src/Data/Global.lua",
                    summary=f"PoE2 damage type ({label}); primary mitigation: {mitigation}; default ailments: {', '.join(ailments)}.",
                    search_tags=[slug, "damage", mitigation.lower(), *[a.lower() for a in ailments]],
                    normalized={
                        "damage_type": label,
                        "is_elemental": slug in ("fire", "cold", "lightning"),
                        "primary_mitigation": mitigation,
                        "associated_ailments": ailments,
                        "resist_floor": misc.get("ResistFloor"),
                        "max_resist_cap": misc.get("MaxResistCap"),
                    },
                    raw={"KeywordFlag": label, "SkillType": label},
                    completeness_status="complete",
                )
            )

        # 1.2 Ailments (damaging, non-damaging, buildup)
        default_ail_dmg = meta.get("default_ailment_damage_types") or {}
        nondmg_ail = meta.get("non_damaging_ailments") or {}
        buildups = meta.get("buildup_types") or {}
        all_ailment_names = sorted(
            set(meta.get("ailment_types") or []) | set(nondmg_ail.keys()) | set(buildups.keys())
        )
        for aname in all_ailment_names:
            slug = _slugify(aname)
            eid = f"ailment:{slug}"
            is_damaging = aname in ("Bleed", "Poison", "Ignite")
            is_buildup = aname in buildups
            scales_map = (
                (default_ail_dmg.get(aname) or {}).get("ScalesFrom")
                or (buildups.get(aname) or {}).get("ScalesFrom")
                or {}
            )
            scales_from = sorted(k for k, v in scales_map.items() if v)
            nd_info = nondmg_ail.get(aname) or {}
            if not scales_from and nd_info.get("associatedType"):
                scales_from = [str(nd_info["associatedType"])]
            deals_type = (default_ail_dmg.get(aname) or {}).get("DamageType")

            dur_map = {
                "Bleed": gconsts.get("BaseBleedingDuration"),
                "Poison": gconsts.get("BasePoisonDuration"),
                "Ignite": gconsts.get("BaseIgniteDuration"),
                "Chill": gconsts.get("BaseChillDuration"),
                "Freeze": gconsts.get("FreezeDuration"),
                "Shock": gconsts.get("BaseShockDuration"),
                "Electrocute": (gconsts.get("ElectrocuteDuration") or 0) / 1000.0
                if gconsts.get("ElectrocuteDuration")
                else None,
                "Pin": gconsts.get("PinDuration"),
            }
            base_dur = dur_map.get(aname) or nd_info.get("duration")
            kind_sub = "damaging" if is_damaging else ("buildup" if is_buildup else "non_damaging")

            attrs = []
            if isinstance(base_dur, (int, float)):
                attrs.append(("base_duration_s", float(base_dur), None, "s"))

            entities.append(
                EntityRecord(
                    entity_id=eid,
                    category="ailment",
                    sub_category=kind_sub,
                    name=aname,
                    source_key=aname,
                    source_id="pob2:src/Modules/Data.lua",
                    summary=f"{aname} ({kind_sub} ailment), scales from {', '.join(scales_from) or 'skill-specific'}, base duration={base_dur}s.",
                    search_tags=["ailment", kind_sub, slug, *[s.lower() for s in scales_from]],
                    normalized={
                        "name": aname,
                        "ailment_kind": kind_sub,
                        "is_damaging": is_damaging,
                        "is_buildup": is_buildup,
                        "scales_from_damage_types": scales_from,
                        "deals_damage_type": deals_type,
                        "base_duration_seconds": base_dur,
                        "non_damaging_params": nd_info or None,
                    },
                    raw={
                        "defaultAilmentDamageTypes": default_ail_dmg.get(aname),
                        "nonDamagingAilment": nd_info,
                        "buildupTypes": buildups.get(aname),
                    },
                    completeness_status="complete",
                    attributes=attrs,
                )
            )
            for sc_dt in scales_from:
                dt_eid = f"damage_type:{sc_dt.lower()}"
                relations.append(
                    RelationRecord(
                        source_entity_id=eid,
                        relation_type="deals_damage_type",
                        target_ref=dt_eid,
                        target_entity_id=dt_eid,
                        origin_kind="direct",
                        confidence=1.0,
                        evidence_source="Modules/Data.lua#defaultAilmentDamageTypes",
                        details={"role": "scales_from"},
                    )
                )
            if deals_type:
                dt_eid = f"damage_type:{str(deals_type).lower()}"
                relations.append(
                    RelationRecord(
                        source_entity_id=eid,
                        relation_type="deals_damage_type",
                        target_ref=dt_eid,
                        target_entity_id=dt_eid,
                        origin_kind="direct",
                        confidence=1.0,
                        evidence_source="Modules/Data.lua#DamageType",
                        details={"role": "inflicts_dot_type"},
                    )
                )

        # 1.3 Charges & stackable combat resources
        charge_defs = [
            (
                "power_charge",
                "Power Charge",
                "charge",
                "Stackable charge consumed by skills/supports in PoE2 (does not grant inherent PoE1 spell crit unless specified by skill/passive).",
                {"default_max": cconsts.get("max_power_charges", 3), "config_var": "usePowerCharges"},
            ),
            (
                "frenzy_charge",
                "Frenzy Charge",
                "charge",
                "Stackable charge consumed by attacks/projectiles/supports in PoE2 to empower skills.",
                {"default_max": cconsts.get("max_frenzy_charges", 3), "config_var": "useFrenzyCharges"},
            ),
            (
                "endurance_charge",
                "Endurance Charge",
                "charge",
                "Stackable charge consumed by slams, warcries, and defensive skills in PoE2.",
                {"default_max": cconsts.get("max_endurance_charges", 3), "config_var": "useEnduranceCharges"},
            ),
            (
                "rage",
                "Rage",
                "stackable_resource",
                f"Combat resource (base max {gconsts.get('BaseMaximumRage', 30)}) granting attack damage and decaying after {gconsts.get('BaseRageLossDelayMs', 4000)} ms.",
                {
                    "base_max": gconsts.get("BaseMaximumRage", 30),
                    "loss_per_min": gconsts.get("BaseRageLossPerMinute"),
                    "loss_delay_ms": gconsts.get("BaseRageLossDelayMs"),
                },
            ),
            (
                "energy",
                "Meta Energy",
                "meta_resource",
                "Accumulated by PoE2 Meta-gems and Invocations from combat events; triggers socketed skills at maximum Energy.",
                {"mechanic": "CalcTriggers.lua#calcMaxEnergy"},
            ),
            (
                "infusion",
                "Elemental Infusion",
                "remnant_resource",
                f"Elemental remnant/infusion resource (base duration {gconsts.get('InfusionRemnantBaseDuration', 12000)} ms) consumed by PoE2 elemental spells.",
                {"base_duration_ms": gconsts.get("InfusionRemnantBaseDuration")},
            ),
            (
                "glory",
                "Glory",
                "stackable_resource",
                "PoE2 resource accumulated in combat required to activate high-impact Banner/Ultimate skills.",
                {"skill_type": "CanGainGlory"},
            ),
        ]
        for slug, cname, sub, summ, norm in charge_defs:
            entities.append(
                EntityRecord(
                    entity_id=f"charge:{slug}",
                    category="charge",
                    sub_category=sub,
                    name=cname,
                    source_key=cname,
                    source_id="pob2:src/Data/Misc.lua",
                    summary=summ,
                    search_tags=["charge", sub, slug],
                    normalized=norm,
                    raw=norm,
                    completeness_status="complete",
                )
            )

        # 1.4 Attributes & Requirement rules
        attr_defs = [
            (
                "strength",
                "Strength",
                "ReqStr",
                "Grants +2 to Maximum Life per 1 Strength in PoE2; required by Armour gear and Strength gems.",
                {"life_per_point": 2, "stat_key": "Str", "req_stat_key": "ReqStr"},
            ),
            (
                "dexterity",
                "Dexterity",
                "ReqDex",
                f"Grants +{misc.get('AccuracyPerDexBase', 6)} to Accuracy Rating per 1 Dexterity in PoE2; required by Evasion gear and Dexterity gems.",
                {"accuracy_per_point": misc.get("AccuracyPerDexBase", 6), "stat_key": "Dex", "req_stat_key": "ReqDex"},
            ),
            (
                "intelligence",
                "Intelligence",
                "ReqInt",
                "Grants +2 to Maximum Mana per 1 Intelligence in PoE2; required by Energy Shield gear and Intelligence gems.",
                {"mana_per_point": 2, "stat_key": "Int", "req_stat_key": "ReqInt"},
            ),
            (
                "level",
                "Character Level Requirement",
                "level",
                f"Character level gating equipment, runes, and gem tiers (endgame starts at level {gconsts.get('EndgameStartLevel', 65)}, max enemy level {misc.get('MaxEnemyLevel', 85)}).",
                {"endgame_start_level": gconsts.get("EndgameStartLevel", 65)},
            ),
        ]
        for slug, aname, s_key, summ, norm in attr_defs:
            entities.append(
                EntityRecord(
                    entity_id=f"attribute:{slug}",
                    category="attribute_requirement",
                    sub_category="primary_attribute" if slug != "level" else "character_level",
                    name=aname,
                    source_key=s_key,
                    source_id="pob2:src/Modules/Data.lua",
                    summary=summ,
                    search_tags=["attribute", "requirement", slug, s_key.lower()],
                    normalized=norm,
                    raw=norm,
                    completeness_status="complete",
                )
            )

        # 1.5 Resource Cost Types (Data/Costs.lua + Spirit)
        for cost in meta.get("costs") or []:
            res_name = str(cost["resource"])
            entities.append(
                EntityRecord(
                    entity_id=f"cost_type:{res_name}",
                    category="resource_cost_type",
                    sub_category="cost",
                    name=f"{res_name} Cost",
                    source_key=res_name,
                    source_id="pob2:src/Data/Costs.lua",
                    summary=f"Skill cost resource '{res_name}' (stat='{cost.get('stat')}', format='{cost.get('resource_string')}', divisor={cost.get('divisor')}).",
                    search_tags=["cost", "resource", res_name.lower(), str(cost.get("stat") or "")],
                    normalized=cost,
                    raw=cost,
                    completeness_status="complete",
                )
            )
        entities.append(
            EntityRecord(
                entity_id="cost_type:Spirit",
                category="resource_cost_type",
                sub_category="reservation",
                name="Spirit Reservation",
                source_key="Spirit",
                source_id="pob2:src/Modules/Data.lua",
                summary="PoE2 Spirit reservation pool used by Persistent Buffs, Heralds, Meta-gems, Auras, and permanent Minions.",
                search_tags=["spirit", "reservation", "persistent", "meta", "resource"],
                normalized={
                    "resource": "Spirit",
                    "stat": "spiritReservationFlat",
                    "weapon_set_scoped": True,
                },
                raw={"resource": "Spirit", "stat": "spiritReservationFlat"},
                completeness_status="complete",
            )
        )

        # 1.6 Triggers & Meta mechanics
        trigger_defs = [
            (
                "meta_energy",
                "PoE2 Meta-Gem Energy Trigger",
                "meta",
                "pob2:src/Modules/CalcTriggers.lua",
                "Meta-gems accumulate Energy from a combat condition and trigger all socketed active skills when Max Energy (derived from socketed castTime / energyPerCastTimeMs) is reached.",
                "partial",
            ),
            (
                "invocation",
                "Invocation Stored-Energy Trigger",
                "invocation",
                "pob2:src/Modules/CalcTriggers.lua",
                "Invocations store Energy up to a cap and manually spend socketed skills' total Energy cost per activation.",
                "partial",
            ),
            (
                "inbuilt_item_trigger",
                "Item-Granted Inbuilt Trigger",
                "item_trigger",
                "pob2:src/Data/Global.lua",
                "Skills granted by Unique or Base items with SkillType.InbuiltTrigger that trigger automatically on item conditions.",
                "complete",
            ),
            (
                "support_granted_trigger",
                "Support-Granted Skill Trigger",
                "support_trigger",
                "pob2:src/Data/Global.lua",
                "Secondary effects triggered by support gems (SkillType.SkillGrantedBySupport, e.g. Barbs, Malignant Growth, Mana Flare).",
                "partial",
            ),
            (
                "charm_reactive_trigger",
                "Charm Reactive Guard Trigger",
                "charm_trigger",
                "pob2:src/Data/Bases/flask.lua",
                "PoE2 Charms automatically consume charges and trigger defensive buffs upon receiving a specific hit damage type, ailment, stun, slow, or curse.",
                "complete",
            ),
        ]
        for slug, tname, sub, src_id, summ, comp in trigger_defs:
            entities.append(
                EntityRecord(
                    entity_id=f"trigger:{slug}",
                    category="trigger",
                    sub_category=sub,
                    name=tname,
                    source_key=slug,
                    source_id=src_id,
                    summary=summ,
                    search_tags=["trigger", sub, slug, "meta"],
                    normalized={"trigger_id": slug, "mechanism_type": sub, "description": summ},
                    raw={"trigger_id": slug},
                    completeness_status=comp,
                )
            )

        # 1.7 Curses from Modules/Data.lua cursePriority -> debuff
        curse_prio = meta.get("curse_priority") or {}
        non_curse_slots = {
            "SocketPriorityBase",
            "Weapon 1",
            "Weapon 2",
            "Amulet",
            "Helmet",
            "Body Armour",
            "Gloves",
            "Boots",
            "Ring 1",
            "Ring 2",
            "Ring 3",
            "CurseFromEquipment",
            "CurseFromAura",
        }
        for cname, prio in sorted(curse_prio.items()):
            if cname in non_curse_slots:
                continue
            slug = _slugify(cname)
            is_mark = "Mark" in cname
            entities.append(
                EntityRecord(
                    entity_id=f"debuff:curse_{slug}",
                    category="debuff",
                    sub_category="mark" if is_mark else "hex_curse",
                    name=cname,
                    source_key=cname,
                    source_id="pob2:src/Modules/Data.lua",
                    summary=f"{'Mark' if is_mark else 'Hex Curse'} debuff (PoB2 curse override priority={prio}).",
                    search_tags=["debuff", "curse", "mark" if is_mark else "hex", slug],
                    normalized={"name": cname, "kind": "mark" if is_mark else "hex", "curse_priority": prio},
                    raw={"cursePriority": prio},
                    completeness_status="complete",
                    attributes=[("curse_priority", float(prio), None, "rank")],
                )
            )

        # 1.8 ConfigOptions -> buff / debuff / condition / enemy_modifier + Minions + Bosses + StatMap
        for rec in cfg_and_enemies:
            kind = rec.get("kind")
            if kind == "config_option":
                var = str(rec["var"])
                sec = str(rec.get("section") or "General")
                label = str(rec.get("label") or var).rstrip(":")
                p_mods = rec.get("emitted_player_mods") or []
                e_mods = rec.get("emitted_enemy_mods") or []

                var_lower = var.lower()
                if sec == "Enemy Stats":
                    cat = "enemy_modifier"
                    sub = "enemy_config"
                    eid = f"enemy_mod:cfg_{var}"
                elif var.startswith("buff") or "onslaught" in var_lower or "tailwind" in var_lower or "unholymight" in var_lower or "arcanesurge" in var_lower or "consecratedground" in var_lower:
                    cat = "buff"
                    sub = "combat_buff"
                    eid = f"buff:{var}"
                elif (
                    e_mods
                    or rec.get("if_enemy_cond")
                    or rec.get("if_enemy_stats")
                    or any(
                        kw in var_lower
                        for kw in ("wither", "intimidat", "unnerv", "exposure", "maim", "blind", "daze", "coveredin", "armourbreak", "enemy")
                    )
                ) and sec == "For Effective DPS":
                    cat = "debuff"
                    sub = "enemy_debuff"
                    eid = f"debuff:{var}"
                else:
                    cat = "condition"
                    sub = sec.lower().replace(" ", "_")
                    eid = f"condition:{var}"

                cond_key = rec.get("if_cond") if isinstance(rec.get("if_cond"), str) else var

                entities.append(
                    EntityRecord(
                        entity_id=eid,
                        category=cat,
                        sub_category=sub,
                        name=label if label else var,
                        source_key=var,
                        source_id="pob2:src/Modules/ConfigOptions.lua",
                        summary=f"[{sec}] {label} (var={var}, type={rec.get('opt_type')}).",
                        search_tags=[cat, sub, var.lower(), str(cond_key).lower()],
                        normalized={
                            "var": var,
                            "condition_key": cond_key,
                            "section": sec,
                            "option_type": rec.get("opt_type"),
                            "label": label,
                            "tooltip": rec.get("tooltip"),
                            "if_skill": rec.get("if_skill"),
                            "if_skill_type": rec.get("if_skill_type"),
                            "imply_conditions": rec.get("imply_cond"),
                            "list_values": rec.get("list_values"),
                            "emitted_player_mods": p_mods,
                            "emitted_enemy_mods": e_mods,
                        },
                        raw=rec,
                        completeness_status="complete",
                    )
                )
                stat_rel = "grants_stat" if cat in ("buff", "condition") else "affects_stat"
                relations.extend(
                    _extract_mod_relations(
                        eid,
                        p_mods + e_mods,
                        "Modules/ConfigOptions.lua",
                        stat_rel,
                        known_condition_vars,
                    )
                )

            elif kind == "boss":
                bid = str(rec["boss_id"])
                eid = f"enemy_mod:boss_{_slugify(bid)}"
                entities.append(
                    EntityRecord(
                        entity_id=eid,
                        category="enemy_modifier",
                        sub_category="boss_preset_legacy",
                        name=f"Boss Preset: {bid}",
                        source_key=bid,
                        source_id="pob2:src/Data/Bosses.lua",
                        summary=f"PoB2 boss preset '{bid}' (armourMult={rec.get('armour_mult')}, evasionMult={rec.get('evasion_mult')}, uber={rec.get('is_uber')}) [legacy PoE1 carryover in PoB2 v0.27.0].",
                        search_tags=["boss", "enemy", _slugify(bid), "uber" if rec.get("is_uber") else "standard"],
                        normalized=rec,
                        raw=rec,
                        completeness_status="legacy_carryover",
                    )
                )

            elif kind == "boss_skill":
                bs_name = str(rec["skill_name"])
                eid = f"enemy_mod:boss_skill_{_slugify(bs_name)}"
                entities.append(
                    EntityRecord(
                        entity_id=eid,
                        category="enemy_modifier",
                        sub_category="boss_skill_legacy",
                        name=f"Boss Skill: {bs_name}",
                        source_key=bs_name,
                        source_id="pob2:src/Data/BossSkills.lua",
                        summary=f"Boss skill preset '{bs_name}' for EHP/MaxHit simulation [legacy PoE1 carryover in PoB2 v0.27.0].",
                        search_tags=["boss_skill", "enemy", _slugify(bs_name)],
                        normalized=rec.get("payload") or {},
                        raw=rec,
                        completeness_status="legacy_carryover",
                    )
                )

            elif kind == "map_mod":
                aname = str(rec["affix_name"])
                eid = f"enemy_mod:map_{_slugify(aname)}"
                tlines = rec.get("tooltip_lines") or []
                entities.append(
                    EntityRecord(
                        entity_id=eid,
                        category="enemy_modifier",
                        sub_category="map_affix",
                        name=f"Map Modifier: {aname}",
                        source_key=aname,
                        source_id="pob2:src/Data/ModMap.lua",
                        summary="; ".join(str(x) for x in tlines) or f"Map affix {aname}",
                        search_tags=["map_mod", "waystone", "enemy", _slugify(aname)],
                        normalized=rec,
                        raw=rec,
                        completeness_status="complete",
                    )
                )

            elif kind == "minion":
                mid = str(rec["minion_id"])
                is_sp = bool(rec.get("is_spectre"))
                eid = f"minion:{mid}"
                sub = "spectre" if is_sp else "player_minion"
                attrs = []
                if rec.get("life_mult") is not None:
                    attrs.append(("life_multiplier", float(rec["life_mult"]), None, "multiplier"))
                if rec.get("damage_mult") is not None:
                    attrs.append(("damage_multiplier", float(rec["damage_mult"]), None, "multiplier"))
                if rec.get("spectre_reservation") is not None:
                    attrs.append(("spectre_spirit_reservation", float(rec["spectre_reservation"]), None, "spirit"))
                entities.append(
                    EntityRecord(
                        entity_id=eid,
                        category="minion",
                        sub_category=sub,
                        name=str(rec["name"]),
                        source_key=mid,
                        source_id=f"pob2:{rec['source_rel_path']}",
                        summary=(
                            f"{'Spectre' if is_sp else 'Minion'} '{rec['name']}' "
                            f"(category={rec.get('monster_category')}, life={rec.get('life_mult')}x, "
                            f"dmg={rec.get('damage_mult')}x, spirit={rec.get('spectre_reservation')})."
                        ),
                        search_tags=["minion", sub, _slugify(str(rec["name"])), *(rec.get("monster_tags") or [])[:8]],
                        normalized=rec,
                        raw=rec,
                        completeness_status="complete",
                        attributes=attrs,
                    )
                )
                for sk_id in rec.get("skill_list") or []:
                    relations.append(
                        RelationRecord(
                            source_entity_id=eid,
                            relation_type="grants_skill",
                            target_ref=f"skill:{sk_id}",
                            origin_kind="direct",
                            confidence=1.0,
                            evidence_source=f"{rec['source_rel_path']}#skillList",
                        )
                    )

            elif kind == "stat_map":
                gstat = str(rec["game_stat"])
                eid = f"stat_map:{gstat}"
                mmods = rec.get("mapped_mods") or []
                target_names = sorted({str(m["name"]) for m in mmods if m.get("name")})
                entities.append(
                    EntityRecord(
                        entity_id=eid,
                        category="stat_mapping",
                        sub_category="skill_stat_map",
                        name=gstat,
                        source_key=gstat,
                        source_id="pob2:src/Data/SkillStatMap.lua",
                        summary=(
                            f"Maps game stat '{gstat}' -> PoB2 internal stats: "
                            + (", ".join(target_names) if target_names else "display/no-op")
                        ),
                        search_tags=["stat_map", gstat, *[t.lower() for t in target_names]],
                        normalized={
                            "game_stat": gstat,
                            "div": rec.get("div"),
                            "mult": rec.get("mult"),
                            "target_pob_stats": target_names,
                            "mapped_mods": mmods,
                        },
                        raw=rec,
                        completeness_status="complete" if target_names else "partial",
                    )
                )
                relations.extend(
                    _extract_mod_relations(
                        eid,
                        mmods,
                        "Data/SkillStatMap.lua",
                        "affects_stat",
                        known_condition_vars,
                    )
                )

        #Pantheons (legacy carryover in Data/Pantheons.lua, flagged honestly)
        for pkey, pval in sorted((meta.get("pantheons") or {}).items()):
            if isinstance(pval, dict):
                entities.append(
                    EntityRecord(
                        entity_id=f"buff:pantheon_{_slugify(pkey)}",
                        category="buff",
                        sub_category="pantheon_legacy",
                        name=f"Pantheon: {pval.get('name', pkey)}",
                        source_key=pkey,
                        source_id="pob2:src/Data/Pantheons.lua",
                        summary=f"Pantheon soul buff '{pval.get('name', pkey)}' [legacy PoE1 carryover in PoB2 v0.27.0].",
                        search_tags=["buff", "pantheon", _slugify(pkey)],
                        normalized=pval,
                        raw=pval,
                        completeness_status="legacy_carryover",
                    )
                )

        return entities, relations, errors

    # ------------------------------------------------------------------
    # Stage 2: Active Skill Gems, Spirit Gems, Support Gems & Granted Skills
    # ------------------------------------------------------------------

    def _build_stage_2_skills_and_gems(
        self,
        dump_dir: Path,
        known_condition_vars: set[str],
    ) -> tuple[list[EntityRecord], list[RelationRecord], list[dict[str, Any]]]:
        entities: list[EntityRecord] = []
        relations: list[RelationRecord] = []
        errors: list[dict[str, Any]] = []

        skills_list = _iter_jsonl(dump_dir / "skills.jsonl")
        gems_list = _iter_jsonl(dump_dir / "gems.jsonl")
        skills_by_id: dict[str, dict[str, Any]] = {str(s["skill_id"]): s for s in skills_list}

        primary_gem_for_skill: dict[str, str] = {}

        for gem in gems_list:
            try:
                gid = str(gem["gem_id"])
                ge_id = gem.get("granted_effect_id")
                sk = skills_by_id.get(str(ge_id)) if ge_id else None

                if gem.get("is_support"):
                    cat = "support_gem"
                    eid = f"support:{gid}"
                    sub = "lineage_support" if gem.get("is_lineage") else "support"
                elif gem.get("is_spirit"):
                    cat = "spirit_gem"
                    eid = f"spirit:{gid}"
                    sub = str(gem.get("gem_type") or "Buff").lower()
                else:
                    cat = "active_skill_gem"
                    eid = f"gem:{gid}"
                    sub = str(gem.get("gem_type") or "Active").lower()

                if ge_id and str(ge_id) not in primary_gem_for_skill:
                    primary_gem_for_skill[str(ge_id)] = eid

                unmapped = (sk.get("unmapped_stats") if sk else None) or []
                comp = "partial" if unmapped else "complete"

                lv1 = (sk.get("level_1") if sk else None) or {}
                lv_ref = (sk.get("level_ref") if sk else None) or {}
                desc = (sk.get("description") if sk else None) or ""
                tags = list(gem.get("tags") or [])
                skill_types = list((sk.get("skill_types") if sk else None) or [])

                attrs: list[tuple[str, float | None, str | None, str | None]] = [
                    ("req_str", float(gem.get("req_str") or 0), None, "attribute"),
                    ("req_dex", float(gem.get("req_dex") or 0), None, "attribute"),
                    ("req_int", float(gem.get("req_int") or 0), None, "attribute"),
                    ("tier", float(gem.get("tier") or 0), None, "tier"),
                    ("natural_max_level", float(gem.get("natural_max_level") or 20), None, "level"),
                ]
                if sk and sk.get("cast_time") is not None:
                    attrs.append(("cast_time", float(sk["cast_time"]), None, "seconds"))
                if lv1.get("critChance") is not None:
                    attrs.append(("base_crit_chance", float(lv1["critChance"]), None, "percent"))
                if lv1.get("manaMultiplier") is not None:
                    attrs.append(("mana_multiplier_pct", float(lv1["manaMultiplier"]), None, "percent_more"))
                if gem.get("spirit_reservation_lvl1") is not None:
                    attrs.append(("spirit_reservation_lvl1", float(gem["spirit_reservation_lvl1"]), None, "spirit"))
                if gem.get("gem_family"):
                    attrs.append(("gem_family", None, str(gem["gem_family"]), None))

                norm = {
                    "gem_id": gid,
                    "name": gem["name"],
                    "game_id": gem.get("game_id"),
                    "variant_id": gem.get("variant_id"),
                    "granted_effect_id": ge_id,
                    "additional_granted_effect_ids": gem.get("additional_granted_effect_ids") or [],
                    "gem_type": gem.get("gem_type"),
                    "gem_family": gem.get("gem_family"),
                    "is_support": bool(gem.get("is_support")),
                    "is_spirit": bool(gem.get("is_spirit")),
                    "is_lineage": bool(gem.get("is_lineage")),
                    "tag_string": gem.get("tag_string"),
                    "tags": tags,
                    "requirements": {
                        "str": gem.get("req_str", 0),
                        "dex": gem.get("req_dex", 0),
                        "int": gem.get("req_int", 0),
                        "level_1": lv1.get("levelRequirement", 0),
                        "weapon_requirements": gem.get("weapon_requirements"),
                    },
                    "tier": gem.get("tier"),
                    "natural_max_level": gem.get("natural_max_level"),
                    "description": desc,
                    "cast_time": sk.get("cast_time") if sk else None,
                    "skill_types": skill_types,
                    "require_skill_types": sk.get("require_skill_types") if sk else [],
                    "add_skill_types": sk.get("add_skill_types") if sk else [],
                    "exclude_skill_types": sk.get("exclude_skill_types") if sk else [],
                    "level_1": lv1,
                    "level_ref_index": sk.get("level_ref_index") if sk else None,
                    "level_ref": lv_ref,
                    "quality_stats": sk.get("quality_stats") if sk else [],
                    "stat_sets": sk.get("stat_sets") if sk else [],
                    "mapped_mods": sk.get("mapped_mods") if sk else [],
                    "unmapped_stats_in_pob2": unmapped,
                }

                summary_parts = [f"{gem['name']} ({gem.get('gem_type') or cat})"]
                if gem.get("tag_string"):
                    summary_parts.append(f"Tags: {gem['tag_string']}")
                if gem.get("spirit_reservation_lvl1"):
                    summary_parts.append(f"Spirit: {gem['spirit_reservation_lvl1']}")
                if desc:
                    summary_parts.append(desc)

                entities.append(
                    EntityRecord(
                        entity_id=eid,
                        category=cat,
                        sub_category=sub,
                        name=str(gem["name"]),
                        source_key=gid,
                        source_id="pob2:src/Data/Gems.lua",
                        summary=" | ".join(summary_parts),
                        search_tags=[
                            *tags,
                            *[st.lower() for st in skill_types[:15]],
                            str(gem.get("gem_family") or "").lower(),
                            str(ge_id or "").lower(),
                        ],
                        body_text=f"{gem['name']} {gem.get('tag_string', '')} {desc}",
                        normalized=norm,
                        raw={"gem": gem, "skill": sk},
                        completeness_status=comp,
                        attributes=attrs,
                    )
                )

                # Relations for gem / support / spirit
                self._emit_gem_and_skill_relations(eid, gem, sk, known_condition_vars, relations)
            except Exception as exc:
                errors.append(
                    {
                        "source_id": "pob2:src/Data/Gems.lua",
                        "entity_key": str(gem.get("gem_id")),
                        "severity": "error",
                        "error_message": f"Failed to import gem: {exc}",
                    }
                )

        # Import standalone / item-granted / support-triggered / minion skills into granted_skill
        for sk in skills_list:
            sid = str(sk["skill_id"])
            if sid in primary_gem_for_skill:
                continue
            try:
                eid = f"skill:{sid}"
                unmapped = sk.get("unmapped_stats") or []
                comp = "partial" if unmapped else "complete"
                sub = (
                    "support_effect"
                    if sk.get("support")
                    else ("item_granted" if sk.get("from_item") else "internal_or_triggered")
                )
                desc = sk.get("description") or ""
                st_list = list(sk.get("skill_types") or [])
                entities.append(
                    EntityRecord(
                        entity_id=eid,
                        category="granted_skill",
                        sub_category=sub,
                        name=str(sk["name"]),
                        source_key=sid,
                        source_id=f"pob2:{sk['source_rel_path']}",
                        summary=f"Granted/Internal Skill '{sk['name']}' ({sid})" + (f" | {desc}" if desc else ""),
                        search_tags=[sid.lower(), sub, *[s.lower() for s in st_list[:15]]],
                        body_text=f"{sk['name']} {sid} {desc}",
                        normalized=sk,
                        raw=sk,
                        completeness_status=comp,
                    )
                )
                self._emit_gem_and_skill_relations(eid, None, sk, known_condition_vars, relations)
            except Exception as exc:
                errors.append(
                    {
                        "source_id": f"pob2:{sk.get('source_rel_path', 'src/Modules/Data.lua')}",
                        "entity_key": sid,
                        "severity": "warning",
                        "error_message": f"Failed to import granted skill: {exc}",
                    }
                )

        return entities, relations, errors

    def _emit_gem_and_skill_relations(
        self,
        eid: str,
        gem: dict[str, Any] | None,
        sk: dict[str, Any] | None,
        known_condition_vars: set[str],
        relations: list[RelationRecord],
    ) -> None:
        direct_dmg_types: set[str] = set()

        # 1. Skill -> tags (direct from gem.tags and skill.skill_types; inferred from statSet.baseFlags)
        gem_tags = set((gem.get("tags") if gem else None) or [])
        for tg in sorted(gem_tags):
            relations.append(
                RelationRecord(
                    source_entity_id=eid,
                    relation_type="has_tag",
                    target_ref=f"tag:{tg}",
                    origin_kind="direct",
                    confidence=1.0,
                    evidence_source="Data/Gems.lua#tags",
                )
            )
            if tg in DAMAGE_TYPE_SLUGS:
                direct_dmg_types.add(tg)

        skill_types = list((sk.get("skill_types") if sk else None) or [])
        for st in skill_types:
            relations.append(
                RelationRecord(
                    source_entity_id=eid,
                    relation_type="has_tag",
                    target_ref=f"skill_type:{st}",
                    origin_kind="direct",
                    confidence=1.0,
                    evidence_source=f"{sk['source_rel_path']}#skillTypes" if sk else "Data/Skills",
                )
            )
            if st.lower() in DAMAGE_TYPE_SLUGS:
                direct_dmg_types.add(st.lower())

        if sk:
            for ss in sk.get("stat_sets") or []:
                for bf in ss.get("base_flags") or []:
                    if bf.lower() not in gem_tags:
                        relations.append(
                            RelationRecord(
                                source_entity_id=eid,
                                relation_type="has_tag",
                                target_ref=f"base_flag:{bf}",
                                origin_kind="inferred",
                                confidence=0.9,
                                evidence_source=f"{sk['source_rel_path']}#baseFlags",
                            )
                        )
                for st_name in ss.get("stats") or []:
                    sl = st_name.lower()
                    for dt in DAMAGE_TYPE_SLUGS:
                        if f"base_{dt}_damage" in sl or f"added_{dt}_damage" in sl:
                            direct_dmg_types.add(dt)

        # 2. Skill -> damage types (direct vs inferred from description)
        for dt in sorted(direct_dmg_types):
            dt_eid = f"damage_type:{dt}"
            relations.append(
                RelationRecord(
                    source_entity_id=eid,
                    relation_type="deals_damage_type",
                    target_ref=dt_eid,
                    target_entity_id=dt_eid,
                    origin_kind="direct",
                    confidence=1.0,
                    evidence_source="Data/Gems.lua#tags+SkillStatSets",
                )
            )
        if not direct_dmg_types and sk and sk.get("description"):
            desc_l = str(sk["description"]).lower()
            for dt in DAMAGE_TYPE_SLUGS:
                if re.search(rf"\b{dt}\s+damage\b", desc_l):
                    dt_eid = f"damage_type:{dt}"
                    relations.append(
                        RelationRecord(
                            source_entity_id=eid,
                            relation_type="deals_damage_type",
                            target_ref=dt_eid,
                            target_entity_id=dt_eid,
                            origin_kind="inferred",
                            confidence=0.8,
                            evidence_source=f"{sk['source_rel_path']}#description",
                        )
                    )

        # 3. Skill -> attribute & weapon requirements (direct)
        if gem:
            for attr_field, attr_slug in (("req_str", "strength"), ("req_dex", "dexterity"), ("req_int", "intelligence")):
                val = int(gem.get(attr_field) or 0)
                if val > 0:
                    attr_eid = f"attribute:{attr_slug}"
                    relations.append(
                        RelationRecord(
                            source_entity_id=eid,
                            relation_type="requires_attribute",
                            target_ref=attr_eid,
                            target_entity_id=attr_eid,
                            origin_kind="direct",
                            confidence=1.0,
                            evidence_source="Data/Gems.lua#req",
                            details={"weight_percent": val},
                        )
                    )
            if gem.get("weapon_requirements"):
                for wreq in [w.strip() for w in str(gem["weapon_requirements"]).split(",") if w.strip()]:
                    relations.append(
                        RelationRecord(
                            source_entity_id=eid,
                            relation_type="restricts_mechanic",
                            target_ref=f"weapon_req:{wreq}",
                            origin_kind="direct",
                            confidence=1.0,
                            evidence_source="Data/Gems.lua#weaponRequirements",
                        )
                    )
            for add_ge in gem.get("additional_granted_effect_ids") or []:
                relations.append(
                    RelationRecord(
                        source_entity_id=eid,
                        relation_type="grants_skill",
                        target_ref=f"skill:{add_ge}",
                        origin_kind="direct",
                        confidence=1.0,
                        evidence_source="Data/Gems.lua#additionalGrantedEffectId",
                    )
                )

        if sk:
            lv1 = sk.get("level_1") or {}
            lv_ref = sk.get("level_ref") or {}
            lvl_req = lv1.get("levelRequirement")
            if isinstance(lvl_req, (int, float)) and lvl_req > 0:
                relations.append(
                    RelationRecord(
                        source_entity_id=eid,
                        relation_type="requires_attribute",
                        target_ref="attribute:level",
                        target_entity_id="attribute:level",
                        origin_kind="direct",
                        confidence=1.0,
                        evidence_source=f"{sk['source_rel_path']}#levels[1].levelRequirement",
                        details={"level_1_req": lvl_req, "level_ref_req": lv_ref.get("levelRequirement")},
                    )
                )

            # 4. Support -> supported mechanics & restrictions (direct + inferred)
            if sk.get("support"):
                req_expr = list(sk.get("require_skill_types") or [])
                for st in req_expr:
                    if st not in BOOLEAN_SKILL_TYPE_OPS:
                        relations.append(
                            RelationRecord(
                                source_entity_id=eid,
                                relation_type="supports_mechanic",
                                target_ref=f"skill_type:{st}",
                                origin_kind="direct",
                                confidence=1.0,
                                evidence_source=f"{sk['source_rel_path']}#requireSkillTypes",
                                details={"expression": req_expr, "role": "required"},
                            )
                        )
                for st in sk.get("add_skill_types") or []:
                    if st not in BOOLEAN_SKILL_TYPE_OPS:
                        relations.append(
                            RelationRecord(
                                source_entity_id=eid,
                                relation_type="supports_mechanic",
                                target_ref=f"adds_skill_type:{st}",
                                origin_kind="direct",
                                confidence=1.0,
                                evidence_source=f"{sk['source_rel_path']}#addSkillTypes",
                                details={"role": "grants_skill_type"},
                            )
                        )
                excl_expr = list(sk.get("exclude_skill_types") or [])
                for st in excl_expr:
                    if st not in BOOLEAN_SKILL_TYPE_OPS:
                        relations.append(
                            RelationRecord(
                                source_entity_id=eid,
                                relation_type="restricts_mechanic",
                                target_ref=f"exclude_skill_type:{st}",
                                origin_kind="direct",
                                confidence=1.0,
                                evidence_source=f"{sk['source_rel_path']}#excludeSkillTypes",
                                details={"expression": excl_expr},
                            )
                        )
                fam = (gem.get("gem_family") if gem else None) or (
                    (sk.get("gem_family") or [None])[0] if isinstance(sk.get("gem_family"), list) else None
                )
                if fam:
                    relations.append(
                        RelationRecord(
                            source_entity_id=eid,
                            relation_type="restricts_mechanic",
                            target_ref=f"unique_gem_family:{fam}",
                            origin_kind="direct",
                            confidence=1.0,
                            evidence_source="Data/Gems.lua#gemFamily",
                            details={"global_character_limit": 1},
                        )
                    )
                if not req_expr:
                    # Infer supported mechanics from mapped_mods flags when requireSkillTypes is empty (generic supports)
                    inferred_flags: set[str] = set()
                    for pm in sk.get("mapped_mods") or []:
                        inferred_flags.update(pm.get("flags") or [])
                        inferred_flags.update(pm.get("keyword_flags") or [])
                    for fl in sorted(inferred_flags):
                        relations.append(
                            RelationRecord(
                                source_entity_id=eid,
                                relation_type="supports_mechanic",
                                target_ref=f"mod_flag:{fl}",
                                origin_kind="inferred",
                                confidence=0.85,
                                evidence_source=f"{sk['source_rel_path']}#statMapFlags",
                            )
                        )

            # 5. Skill -> resource costs (direct)
            costs_1 = lv1.get("cost") if isinstance(lv1.get("cost"), dict) else {}
            costs_ref = lv_ref.get("cost") if isinstance(lv_ref.get("cost"), dict) else {}
            for res_key in sorted(set(costs_1.keys()) | set(costs_ref.keys())):
                c_eid = f"cost_type:{res_key}"
                relations.append(
                    RelationRecord(
                        source_entity_id=eid,
                        relation_type="has_resource_cost",
                        target_ref=c_eid,
                        target_entity_id=c_eid,
                        origin_kind="direct",
                        confidence=1.0,
                        evidence_source=f"{sk['source_rel_path']}#levels.cost",
                        details={"level_1": costs_1.get(res_key), "level_ref": costs_ref.get(res_key)},
                    )
                )
            spirit_1 = lv1.get("spiritReservationFlat")
            spirit_ref = lv_ref.get("spiritReservationFlat")
            if spirit_1 is not None or spirit_ref is not None or (gem and gem.get("is_spirit")):
                relations.append(
                    RelationRecord(
                        source_entity_id=eid,
                        relation_type="has_resource_cost",
                        target_ref="cost_type:Spirit",
                        target_entity_id="cost_type:Spirit",
                        origin_kind="direct" if (spirit_1 is not None or spirit_ref is not None) else "inferred",
                        confidence=1.0 if (spirit_1 is not None or spirit_ref is not None) else 0.85,
                        evidence_source=f"{sk['source_rel_path']}#spiritReservationFlat",
                        details={"level_1_spirit": spirit_1, "level_ref_spirit": spirit_ref},
                    )
                )
            if lv1.get("manaMultiplier") is not None:
                relations.append(
                    RelationRecord(
                        source_entity_id=eid,
                        relation_type="has_resource_cost",
                        target_ref="cost_type:Mana",
                        target_entity_id="cost_type:Mana",
                        origin_kind="direct",
                        confidence=1.0,
                        evidence_source=f"{sk['source_rel_path']}#manaMultiplier",
                        details={"support_cost_multiplier_more_pct": lv1.get("manaMultiplier")},
                    )
                )

            # 6. Skill/Support -> affected stats & activation conditions
            mod_rels = _extract_mod_relations(
                eid,
                sk.get("mapped_mods") or [],
                sk["source_rel_path"],
                "affects_stat",
                known_condition_vars,
            )
            relations.extend(mod_rels)
            direct_cond_refs = {r.target_ref for r in mod_rels if r.relation_type == "activates_on_condition"}
            if sk.get("description"):
                relations.extend(
                    _extract_inferred_text_conditions(
                        eid,
                        [str(sk["description"])],
                        f"{sk['source_rel_path']}#description",
                        known_condition_vars,
                        direct_cond_refs,
                    )
                )

    # ------------------------------------------------------------------
    # Stage 3: Base Items, Flasks, Charms, Jewels, Uniques, Runes, Anointments
    # ------------------------------------------------------------------

    def _build_stage_3_items_and_bases(
        self,
        dump_dir: Path,
        meta: dict[str, Any],
        known_condition_vars: set[str],
    ) -> tuple[list[EntityRecord], list[RelationRecord], list[dict[str, Any]]]:
        entities: list[EntityRecord] = []
        relations: list[RelationRecord] = []
        errors: list[dict[str, Any]] = []

        bases_list = _iter_jsonl(dump_dir / "bases.jsonl")
        uniques_list = _iter_jsonl(dump_dir / "uniques.jsonl")
        runes_crafting = _iter_jsonl(dump_dir / "runes_and_crafting.jsonl")
        skills_list = _iter_jsonl(dump_dir / "skills.jsonl")
        gems_list = _iter_jsonl(dump_dir / "gems.jsonl")

        # Lookup skill name -> entity_id for "Grants Skill: Level X <Name>"
        primary_gem_by_skill_id: dict[str, str] = {}
        skill_name_to_eid: dict[str, str] = {}
        for g in gems_list:
            geid = (
                f"support:{g['gem_id']}"
                if g.get("is_support")
                else (f"spirit:{g['gem_id']}" if g.get("is_spirit") else f"gem:{g['gem_id']}")
            )
            if g.get("granted_effect_id"):
                primary_gem_by_skill_id.setdefault(str(g["granted_effect_id"]), geid)
            skill_name_to_eid[str(g["name"]).lower()] = geid
        for s in skills_list:
            sid = str(s["skill_id"])
            resolved_eid = primary_gem_by_skill_id.get(sid, f"skill:{sid}")
            skill_name_to_eid.setdefault(str(s["name"]).lower(), resolved_eid)

        empowerments_by_name: dict[str, dict[str, Any]] = {
            str(r["target_name_lower"]): r
            for r in runes_crafting
            if r.get("kind") == "charm_empowerment"
        }

        base_id_to_entity_id: dict[str, str] = {}

        # 3.1 Base Items, Flasks, Charms, Jewels
        for b in bases_list:
            bid = str(b["base_id"])
            btype = str(b.get("type") or "Unknown")
            if b.get("flask") is not None or btype == "Flask":
                cat = "flask"
                eid = f"flask:{bid}"
                sub = str(b.get("sub_type") or "Utility").lower()
            elif b.get("charm") is not None or btype == "Charm":
                cat = "charm"
                eid = f"charm:{bid}"
                sub = "reactive_charm"
            elif btype == "Jewel":
                cat = "jewel"
                eid = f"jewel:{bid}"
                sub = str(b.get("sub_type") or "Standard").lower()
            else:
                cat = "base_item"
                eid = f"base:{bid}"
                sub = f"{btype}:{b['sub_type']}" if b.get("sub_type") else btype

            base_id_to_entity_id[bid] = eid
            emp = empowerments_by_name.get(str(b["name"]).lower())
            req = b.get("req") or {}
            attrs: list[tuple[str, float | None, str | None, str | None]] = []
            for rk, attr_name in (("level", "req_level"), ("str", "req_str"), ("dex", "req_dex"), ("int", "req_int")):
                if isinstance(req.get(rk), (int, float)) and req[rk] > 0:
                    attrs.append((attr_name, float(req[rk]), None, "requirement"))
            if isinstance(b.get("spirit"), (int, float)):
                attrs.append(("base_spirit", float(b["spirit"]), None, "spirit"))

            unsup_imp = any(pi.get("extra") for pi in (b.get("parsed_implicits") or []))
            norm = dict(b)
            if emp:
                norm["wildwood_empowerment"] = emp.get("lines")

            summ = f"{b['name']} ({sub})"
            if b.get("implicit"):
                summ += f" | Implicit: {b['implicit']}"

            entities.append(
                EntityRecord(
                    entity_id=eid,
                    category=cat,
                    sub_category=sub,
                    name=str(b["name"]),
                    source_key=bid,
                    source_id=f"pob2:{b['source_rel_path']}",
                    summary=summ,
                    search_tags=[cat, btype.lower(), *(b.get("tags") or [])],
                    normalized=norm,
                    raw=b,
                    completeness_status="partial" if unsup_imp else "complete",
                    attributes=attrs,
                )
            )

            for tg in b.get("tags") or []:
                relations.append(
                    RelationRecord(
                        source_entity_id=eid,
                        relation_type="has_tag",
                        target_ref=f"item_tag:{tg}",
                        origin_kind="direct",
                        confidence=1.0,
                        evidence_source=f"{b['source_rel_path']}#tags",
                    )
                )
            for rk, attr_slug in (("level", "level"), ("str", "strength"), ("dex", "dexterity"), ("int", "intelligence")):
                if isinstance(req.get(rk), (int, float)) and req[rk] > 0:
                    aeid = f"attribute:{attr_slug}"
                    relations.append(
                        RelationRecord(
                            source_entity_id=eid,
                            relation_type="requires_attribute",
                            target_ref=aeid,
                            target_entity_id=aeid,
                            origin_kind="direct",
                            confidence=1.0,
                            evidence_source=f"{b['source_rel_path']}#req",
                            details={"required": req[rk]},
                        )
                    )
            for pi in b.get("parsed_implicits") or []:
                ln = str(pi.get("line") or "")
                m_gs = GRANTS_SKILL_RE.search(ln)
                if m_gs:
                    sk_name = m_gs.group(1).strip()
                    sk_eid = skill_name_to_eid.get(sk_name.lower())
                    relations.append(
                        RelationRecord(
                            source_entity_id=eid,
                            relation_type="grants_skill",
                            target_ref=sk_eid or f"skill_name:{sk_name}",
                            target_entity_id=sk_eid,
                            origin_kind="direct",
                            confidence=1.0,
                            evidence_source=f"{b['source_rel_path']}#implicit",
                        )
                    )
                if cat == "charm" and ln.lower().startswith("used when"):
                    relations.append(
                        RelationRecord(
                            source_entity_id=eid,
                            relation_type="activates_on_condition",
                            target_ref="trigger:charm_reactive_trigger",
                            target_entity_id="trigger:charm_reactive_trigger",
                            origin_kind="direct",
                            confidence=1.0,
                            evidence_source=f"{b['source_rel_path']}#implicit",
                            details={"trigger_clause": ln},
                        )
                    )
                relations.extend(
                    _extract_mod_relations(
                        eid,
                        pi.get("parsed_mods") or [],
                        b["source_rel_path"],
                        "affects_stat",
                        known_condition_vars,
                    )
                )
            for fb in b.get("flask_or_charm_buffs") or []:
                relations.extend(
                    _extract_mod_relations(
                        eid,
                        fb.get("parsed_mods") or [],
                        b["source_rel_path"],
                        "grants_stat",
                        known_condition_vars,
                    )
                )

        # Add Jewel Radius Tiers into jewel category for complete radius reference
        for r_idx, rad in enumerate(meta.get("jewel_radii") or [], start=1):
            if isinstance(rad, dict):
                lbl = str(rad.get("label") or f"Radius {r_idx}")
                eid = f"jewel:radius_tier_{r_idx}"
                entities.append(
                    EntityRecord(
                        entity_id=eid,
                        category="jewel",
                        sub_category="radius_tier",
                        name=f"Jewel Radius Tier #{r_idx}: {lbl} ({rad.get('inner')}..{rad.get('outer')})",
                        source_key=f"jewelRadii:0_1:{r_idx}",
                        source_id="pob2:src/Modules/Data.lua",
                        summary=f"PoB2 passive tree jewel radius tier #{r_idx} ({lbl}: inner={rad.get('inner')}, outer={rad.get('outer')}).",
                        search_tags=["jewel", "radius", "time_lost", lbl.lower()],
                        normalized=rad,
                        raw=rad,
                        completeness_status="complete",
                    )
                )

        # 3.2 Unique Items (all 507)
        slug_Collision: dict[str, int] = {}
        for u in uniques_list:
            try:
                cat_key = str(u["unique_slot_category"])
                base_slug = _slugify(f"{u['title']}_{u['base_name']}")
                cnt = slug_Collision.get(base_slug, 0) + 1
                slug_Collision[base_slug] = cnt
                uid_slug = base_slug if cnt == 1 else f"{base_slug}_{cnt}"
                eid = f"unique:{cat_key}:{uid_slug}"

                all_lines = list(u.get("implicits") or []) + list(u.get("explicits") or [])
                unsup_lines = [ml["line"] for ml in all_lines if ml.get("extra")]
                comp = "partial" if unsup_lines else "complete"

                req = u.get("req") or {}
                attrs = []
                for rk, aname in (("level", "req_level"), ("str", "req_str"), ("dex", "req_dex"), ("int", "req_int")):
                    val = req.get(rk)
                    if isinstance(val, (int, float)) and val > 0:
                        attrs.append((aname, float(val), None, "requirement"))

                explicit_texts = [str(ml.get("line") or "") for ml in (u.get("explicits") or [])]
                mod_tags_set = sorted({t for ml in all_lines for t in (ml.get("mod_tags") or [])})

                norm = {
                    "title": u["title"],
                    "full_name": u["full_name"],
                    "base_name": u["base_name"],
                    "base_id": u.get("base_id"),
                    "item_type": u.get("item_type"),
                    "slot_category": cat_key,
                    "league": u.get("league"),
                    "variants": u.get("variants") or [],
                    "requirements": req,
                    "mod_tags": mod_tags_set,
                    "implicits": u.get("implicits") or [],
                    "explicits": u.get("explicits") or [],
                    "partially_supported_lines_in_pob2": unsup_lines,
                }

                entities.append(
                    EntityRecord(
                        entity_id=eid,
                        category="unique_item",
                        sub_category=cat_key,
                        name=str(u["title"]),
                        source_key=f"{cat_key}:{u['index_in_category']}:{u['title']}",
                        source_id=f"pob2:{u['source_rel_path']}",
                        summary=f"{u['title']} ({u['base_name']}, {u.get('item_type')}) | " + "; ".join(explicit_texts[:4]),
                        search_tags=["unique", cat_key, _slugify(u["base_name"]), *mod_tags_set],
                        body_text=f"{u['title']} {u['base_name']} " + " ".join(explicit_texts),
                        normalized=norm,
                        raw={"raw_text": u.get("raw_text"), "variants": u.get("variants")},
                        completeness_status=comp,
                        attributes=attrs,
                    )
                )

                # Item -> Base Item (direct)
                if u.get("base_id") and str(u["base_id"]) in base_id_to_entity_id:
                    target_base_eid = base_id_to_entity_id[str(u["base_id"])]
                    relations.append(
                        RelationRecord(
                            source_entity_id=eid,
                            relation_type="uses_base_item",
                            target_ref=target_base_eid,
                            target_entity_id=target_base_eid,
                            origin_kind="direct",
                            confidence=1.0,
                            evidence_source=f"{u['source_rel_path']}#baseType",
                            details={"base_name": u["base_name"]},
                        )
                    )

                # Unique -> Requirements
                for rk, aslug in (("level", "level"), ("str", "strength"), ("dex", "dexterity"), ("int", "intelligence")):
                    val = req.get(rk)
                    if isinstance(val, (int, float)) and val > 0:
                        aeid = f"attribute:{aslug}"
                        relations.append(
                            RelationRecord(
                                source_entity_id=eid,
                                relation_type="requires_attribute",
                                target_ref=aeid,
                                target_entity_id=aeid,
                                origin_kind="direct",
                                confidence=1.0,
                                evidence_source=f"{u['source_rel_path']}#requirements",
                                details={"required": val},
                            )
                        )

                # Unique -> Modifiers, Affected Stats, Grants Skill, and Activation Conditions
                direct_conds: set[str] = set()
                for ml_idx, ml in enumerate(all_lines, start=1):
                    ln = str(ml.get("line") or "")
                    if ln:
                        relations.append(
                            RelationRecord(
                                source_entity_id=eid,
                                relation_type="has_modifier",
                                target_ref=f"unique_line:{ml_idx}:{ln[:80]}",
                                origin_kind="direct",
                                confidence=1.0,
                                evidence_source=f"{u['source_rel_path']}#modLine",
                                details={"line": ln, "tags": ml.get("mod_tags") or [], "extra": ml.get("extra")},
                            )
                        )
                        m_gs = GRANTS_SKILL_RE.search(ln)
                        if m_gs:
                            sk_name = m_gs.group(1).strip()
                            sk_eid = skill_name_to_eid.get(sk_name.lower())
                            relations.append(
                                RelationRecord(
                                    source_entity_id=eid,
                                    relation_type="grants_skill",
                                    target_ref=sk_eid or f"skill_name:{sk_name}",
                                    target_entity_id=sk_eid,
                                    origin_kind="direct",
                                    confidence=1.0,
                                    evidence_source=f"{u['source_rel_path']}#grantsSkill",
                                )
                            )
                    mrels = _extract_mod_relations(
                        eid,
                        ml.get("parsed_mods") or [],
                        u["source_rel_path"],
                        "affects_stat",
                        known_condition_vars,
                    )
                    for mr in mrels:
                        if mr.relation_type == "activates_on_condition":
                            direct_conds.add(mr.target_ref)
                    relations.extend(mrels)
                    if ml.get("extra"):
                        relations.extend(
                            _extract_inferred_stat_domains(
                                eid,
                                [ln],
                                "affects_stat",
                                f"{u['source_rel_path']}#unparsedLine",
                            )
                        )

                relations.extend(
                    _extract_inferred_text_conditions(
                        eid,
                        explicit_texts,
                        f"{u['source_rel_path']}#modText",
                        known_condition_vars,
                        direct_conds,
                    )
                )
            except Exception as exc:
                errors.append(
                    {
                        "source_id": f"pob2:{u.get('source_rel_path', 'src/Data/Uniques')}",
                        "entity_key": str(u.get("title")),
                        "severity": "error",
                        "error_message": f"Failed to import unique item: {exc}",
                    }
                )

        # 3.3 Runes, Soul Cores, Idols, Essences & Anointments (Distilled Emotions)
        for rc in runes_crafting:
            kind = rc.get("kind")
            if kind == "rune":
                rname = str(rc["name"])
                rtype = str(rc.get("rune_type") or "Rune")
                eid = f"rune:{_slugify(rname)}"
                slots = rc.get("slots") or {}
                slot_summaries = []
                all_pmods = []
                for sname, sdata in sorted(slots.items()):
                    lines = sdata.get("lines") or []
                    slot_summaries.append(f"{sname}: {', '.join(lines)}")
                    all_pmods.extend(sdata.get("parsed_mods") or [])

                lvl_req = int(rc.get("level_req") or 0)
                attrs = [("req_level", float(lvl_req), None, "requirement")] if lvl_req > 0 else []
                entities.append(
                    EntityRecord(
                        entity_id=eid,
                        category="rune",
                        sub_category=rtype.lower(),
                        name=rname,
                        source_key=rname,
                        source_id="pob2:src/Data/ModRunes.lua",
                        summary=f"{rname} ({rtype}, req lvl {lvl_req}) | " + " ; ".join(slot_summaries),
                        search_tags=["rune", rtype.lower(), *[s.lower() for s in slots.keys()]],
                        body_text=f"{rname} " + " ".join(slot_summaries),
                        normalized=rc,
                        raw=rc,
                        completeness_status="partial" if rc.get("unsupported_lines_count", 0) > 0 else "complete",
                        attributes=attrs,
                    )
                )
                if lvl_req > 0:
                    relations.append(
                        RelationRecord(
                            source_entity_id=eid,
                            relation_type="requires_attribute",
                            target_ref="attribute:level",
                            target_entity_id="attribute:level",
                            origin_kind="direct",
                            confidence=1.0,
                            evidence_source="Data/ModRunes.lua#levelReq",
                            details={"level_req": lvl_req},
                        )
                    )
                relations.extend(
                    _extract_mod_relations(eid, all_pmods, "Data/ModRunes.lua", "affects_stat", known_condition_vars)
                )

            elif kind == "essence":
                es_id = str(rc["essence_id"])
                eid = f"rune:essence_{_slugify(rc['name'])}"
                slot_mods = rc.get("slot_mods") or {}
                entities.append(
                    EntityRecord(
                        entity_id=eid,
                        category="rune",
                        sub_category="crafting_essence",
                        name=str(rc["name"]),
                        source_key=es_id,
                        source_id="pob2:src/Data/Essence.lua",
                        summary=f"Crafting Essence '{rc['name']}' (type={rc.get('essence_type')}, tierLevel={rc.get('tier_level')}, slots={len(slot_mods)}).",
                        search_tags=["essence", "crafting", str(rc.get("essence_type") or "").lower()],
                        normalized=rc,
                        raw=rc,
                        completeness_status="complete",
                        attributes=[("tier_level", float(rc.get("tier_level") or 0), None, "level")],
                    )
                )
                for slot_name, mod_id in sorted(slot_mods.items()):
                    relations.append(
                        RelationRecord(
                            source_entity_id=eid,
                            relation_type="has_modifier",
                            target_ref=f"mod:Item:{mod_id}",
                            origin_kind="direct",
                            confidence=1.0,
                            evidence_source="Data/Essence.lua#mods",
                            details={"item_slot": slot_name},
                        )
                    )

            elif kind == "emotion":
                em_id = str(rc["emotion_id"])
                em_name = str(rc["name"])
                # Short recipe token (last word, e.g. "Diluted Liquid Ire" -> "Ire")
                short_token = em_name.split()[-1] if em_name else em_id
                eid = f"anointment:{_slugify(em_name)}"
                entities.append(
                    EntityRecord(
                        entity_id=eid,
                        category="anointment",
                        sub_category="time_lost_emotion" if rc.get("radius_jewel") else "distilled_emotion",
                        name=em_name,
                        source_key=em_id,
                        source_id="pob2:src/Data/LiquidEmotions.lua",
                        summary=(
                            f"Distilled/Liquid Emotion '{em_name}' (recipe token='{short_token}', "
                            f"tierLevel={rc.get('tier_level')}, radiusJewel={rc.get('radius_jewel')})."
                        ),
                        search_tags=["anointment", "emotion", "distilled", short_token.lower()],
                        normalized={**rc, "recipe_token": short_token},
                        raw=rc,
                        completeness_status="complete",
                        attributes=[
                            ("tier_level", float(rc.get("tier_level") or 0), None, "level"),
                            ("recipe_token", None, short_token, None),
                        ],
                    )
                )

        return entities, relations, errors

    # ------------------------------------------------------------------
    # Stage 4: Item Modifiers (10,588 modifiers across 9 PoB2 domains)
    # ------------------------------------------------------------------

    def _build_stage_4_item_modifiers(
        self,
        dump_dir: Path,
        known_condition_vars: set[str],
    ) -> tuple[list[EntityRecord], list[RelationRecord], list[dict[str, Any]]]:
        entities: list[EntityRecord] = []
        relations: list[RelationRecord] = []
        errors: list[dict[str, Any]] = []

        mods_list = _iter_jsonl(dump_dir / "item_mods.jsonl")
        for m in mods_list:
            try:
                dom = str(m["mod_domain"])
                mid = str(m["mod_id"])
                dom_slug = dom.replace(" ", "_").replace("'", "")
                eid = f"mod:{dom_slug}:{mid}"
                lines = list(m.get("lines") or [])
                unsup = m.get("unsupported_lines") or []
                pmods = m.get("parsed_mods") or []
                comp = "complete" if (pmods and not unsup) else ("partial" if pmods else "unparsed_in_pob2")

                affix_label = f"{m.get('affix_type') or dom}: {mid}"
                if m.get("affix_name"):
                    affix_label = f"{mid} ({m['affix_name']})"

                lvl = int(m.get("level") or 0)
                attrs = [("req_item_level", float(lvl), None, "ilvl")] if lvl > 0 else []
                mtags = list(m.get("mod_tags") or [])

                entities.append(
                    EntityRecord(
                        entity_id=eid,
                        category="item_modifier",
                        sub_category=f"{dom.lower()}_{(m.get('affix_type') or 'special').lower()}",
                        name=affix_label,
                        source_key=f"{dom}:{mid}",
                        source_id=f"pob2:{m['source_rel_path']}",
                        summary=" ; ".join(lines) or affix_label,
                        search_tags=[dom.lower(), str(m.get("group") or "").lower(), *mtags],
                        body_text=f"{affix_label} {m.get('group', '')} " + " ".join(lines),
                        normalized=m,
                        raw=m,
                        completeness_status=comp,
                        attributes=attrs,
                    )
                )

                for tg in mtags:
                    relations.append(
                        RelationRecord(
                            source_entity_id=eid,
                            relation_type="has_tag",
                            target_ref=f"mod_tag:{tg}",
                            origin_kind="direct",
                            confidence=1.0,
                            evidence_source=f"{m['source_rel_path']}#modTags",
                        )
                    )

                relations.extend(
                    _extract_mod_relations(eid, pmods, m["source_rel_path"], "affects_stat", known_condition_vars)
                )
                if unsup:
                    relations.extend(
                        _extract_inferred_stat_domains(
                            eid,
                            [str(u.get("line") or "") for u in unsup],
                            "affects_stat",
                            f"{m['source_rel_path']}#unparsedLine",
                        )
                    )
            except Exception as exc:
                errors.append(
                    {
                        "source_id": f"pob2:{m.get('source_rel_path', 'src/Data/ModItem.lua')}",
                        "entity_key": f"{m.get('mod_domain')}:{m.get('mod_id')}",
                        "severity": "warning",
                        "error_message": f"Failed to import item modifier: {exc}",
                    }
                )

        return entities, relations, errors

    # ------------------------------------------------------------------
    # Stage 5: Passive Skill Tree, Classes, Ascendancies, Keystones,
    #          Notables, Connections & Anointment Recipes
    # ------------------------------------------------------------------

    def _build_stage_5_passive_tree(
        self,
        dump_dir: Path,
        meta: dict[str, Any],
        known_condition_vars: set[str],
    ) -> tuple[list[EntityRecord], list[RelationRecord], list[dict[str, Any]]]:
        entities: list[EntityRecord] = []
        relations: list[RelationRecord] = []
        errors: list[dict[str, Any]] = []

        tree_json_path = self.pob_root / "src" / "TreeData" / "1_0" / "tree.json"
        raw_tree = json.loads(tree_json_path.read_text(encoding="utf-8"))
        parsed_nodes = {str(r["node_id"]): r for r in _iter_jsonl(dump_dir / "tree_parsed.jsonl")}

        # Map recipe token (e.g. "Ire", "Paranoia", "Isolation") -> primary anointment entity_id
        emotion_token_to_eid: dict[str, str] = {}
        for rc in _iter_jsonl(dump_dir / "runes_and_crafting.jsonl"):
            if rc.get("kind") == "emotion" and not rc.get("radius_jewel"):
                ename = str(rc["name"])
                tok = ename.split()[-1]
                emotion_token_to_eid[tok.lower()] = f"anointment:{_slugify(ename)}"

        unarmed_map = meta.get("unarmed_weapon_data") or {}

        # 5.1 Character Classes & Ascendancies
        asc_to_eid: dict[str, str] = {}
        for idx, cls in enumerate(raw_tree.get("classes") or []):
            cname = str(cls.get("name") or f"Class_{idx}")
            int_id = cls.get("integerId", idx)
            ceid = f"class:{_slugify(cname)}"
            unarmed = unarmed_map.get(str(int_id))
            b_str = int(cls.get("base_str") or 0)
            b_dex = int(cls.get("base_dex") or 0)
            b_int = int(cls.get("base_int") or 0)
            asc_list = cls.get("ascendancies") or []

            entities.append(
                EntityRecord(
                    entity_id=ceid,
                    category="character_class",
                    sub_category="playable_class",
                    name=cname,
                    source_key=str(int_id),
                    source_id="pob2:src/TreeData/1_0/tree.json",
                    summary=(
                        f"Playable class {cname} (Str={b_str}, Dex={b_dex}, Int={b_int}; "
                        f"Ascendancies: {', '.join(str(a.get('name')) for a in asc_list)})."
                    ),
                    search_tags=["class", cname.lower(), *[str(a.get("name") or "").lower() for a in asc_list]],
                    normalized={
                        "name": cname,
                        "integer_id": int_id,
                        "base_str": b_str,
                        "base_dex": b_dex,
                        "base_int": b_int,
                        "ascendancies": [a.get("name") for a in asc_list],
                        "unarmed_stats": unarmed,
                    },
                    raw=cls,
                    completeness_status="complete",
                    attributes=[
                        ("base_str", float(b_str), None, "attribute"),
                        ("base_dex", float(b_dex), None, "attribute"),
                        ("base_int", float(b_int), None, "attribute"),
                    ],
                )
            )

            for asc in asc_list:
                aname = str(asc.get("name") or asc.get("id"))
                aeid = f"ascendancy:{_slugify(aname)}"
                asc_to_eid[aname] = aeid
                entities.append(
                    EntityRecord(
                        entity_id=aeid,
                        category="ascendancy",
                        sub_category=_slugify(cname),
                        name=aname,
                        source_key=str(asc.get("id") or aname),
                        source_id="pob2:src/TreeData/1_0/tree.json",
                        summary=f"Ascendancy '{aname}' of base class {cname}.",
                        search_tags=["ascendancy", _slugify(aname), cname.lower()],
                        normalized={
                            "name": aname,
                            "ascendancy_id": asc.get("id") or aname,
                            "internal_id": asc.get("internalId"),
                            "parent_class": cname,
                            "parent_class_entity_id": ceid,
                            "flavour_text": asc.get("flavourText"),
                        },
                        raw=asc,
                        completeness_status="complete",
                    )
                )
                relations.append(
                    RelationRecord(
                        source_entity_id=ceid,
                        relation_type="class_has_ascendancy",
                        target_ref=aeid,
                        target_entity_id=aeid,
                        origin_kind="direct",
                        confidence=1.0,
                        evidence_source="TreeData/1_0/tree.json#classes.ascendancies",
                    )
                )

        # 5.2 First pass over tree nodes to determine stable entity_id per skill node_id
        raw_nodes: dict[str, Any] = raw_tree.get("nodes") or {}
        node_id_to_eid: dict[str, str] = {}
        tree_keystone_names_lower: set[str] = set()

        for nkey, rnd in raw_nodes.items():
            if nkey == "root" or not isinstance(rnd, dict) or rnd.get("isOnlyImage"):
                continue
            nid_str = str(rnd.get("skill", nkey))
            if rnd.get("isKeystone"):
                node_id_to_eid[nid_str] = f"keystone:1_0:{nid_str}"
                if rnd.get("name"):
                    tree_keystone_names_lower.add(str(rnd["name"]).lower())
            elif rnd.get("isNotable"):
                node_id_to_eid[nid_str] = f"notable:1_0:{nid_str}"
            else:
                node_id_to_eid[nid_str] = f"passive:1_0:{nid_str}"

        # 5.3 Second pass: create entities & structural graph relations
        for nkey in sorted(raw_nodes.keys(), key=lambda x: (0, int(x)) if str(x).isdigit() else (1, str(x))):
            rnd = raw_nodes[nkey]
            if nkey == "root" or not isinstance(rnd, dict) or rnd.get("isOnlyImage"):
                continue
            nid_str = str(rnd.get("skill", nkey))
            eid = node_id_to_eid[nid_str]
            pnd = parsed_nodes.get(nid_str) or {}

            nname = str(rnd.get("name") or pnd.get("name") or f"Node {nid_str}")
            asc_name = rnd.get("ascendancyName") or pnd.get("ascendancy_name")
            stats_lines = [str(s) for s in (rnd.get("stats") or pnd.get("stats") or [])]
            pmods = list(pnd.get("parsed_mods") or [])
            is_unknown = bool(pnd.get("unknown"))
            is_extra = bool(pnd.get("extra"))

            if rnd.get("isKeystone"):
                cat = "keystone"
                sub = "ascendancy_keystone" if asc_name else "tree_keystone"
            elif rnd.get("isNotable"):
                cat = "notable"
                sub = "ascendancy_notable" if asc_name else "tree_notable"
            else:
                cat = "passive_node"
                if rnd.get("isJewelSocket"):
                    sub = "jewel_socket"
                elif rnd.get("classesStart"):
                    sub = "class_start"
                elif rnd.get("isAscendancyStart"):
                    sub = "ascendancy_start"
                elif asc_name:
                    sub = "ascendancy_small"
                else:
                    sub = "small_passive"

            comp = "unparsed_in_pob2" if is_unknown else ("partial" if is_extra else "complete")
            attrs = []
            if isinstance(pnd.get("x"), (int, float)):
                attrs.append(("x", float(pnd["x"]), None, "coord"))
            if isinstance(pnd.get("y"), (int, float)):
                attrs.append(("y", float(pnd["y"]), None, "coord"))

            recipe = list(rnd.get("recipe") or [])
            norm = {
                "node_id": int(nid_str) if nid_str.isdigit() else nid_str,
                "string_id": rnd.get("stringId") or pnd.get("string_id"),
                "name": nname,
                "node_kind": sub,
                "tree_version": "1_0",
                "ascendancy_name": asc_name,
                "group_id": rnd.get("group"),
                "orbit": rnd.get("orbit"),
                "orbit_index": rnd.get("orbitIndex"),
                "x": pnd.get("x"),
                "y": pnd.get("y"),
                "is_keystone": bool(rnd.get("isKeystone")),
                "is_notable": bool(rnd.get("isNotable")),
                "is_jewel_socket": bool(rnd.get("isJewelSocket")),
                "anointment_recipe": recipe,
                "stats": stats_lines,
                "parsed_mods": pmods,
                "pob2_unknown_stat": is_unknown,
                "pob2_partial_extra_stat": is_extra,
            }

            entities.append(
                EntityRecord(
                    entity_id=eid,
                    category=cat,
                    sub_category=sub,
                    name=nname,
                    source_key=nid_str,
                    source_id="pob2:src/TreeData/1_0/tree.json",
                    summary=f"{nname} ({sub}" + (f", {asc_name}" if asc_name else "") + ") | " + "; ".join(stats_lines),
                    search_tags=[
                        cat,
                        sub,
                        str(asc_name or "").lower(),
                        *[r.lower() for r in recipe],
                    ],
                    body_text=f"{nname} {' '.join(stats_lines)}",
                    normalized=norm,
                    raw=rnd,
                    completeness_status=comp,
                    attributes=attrs,
                )
            )

            # Ascendancy -> passive nodes (direct)
            if asc_name and str(asc_name) in asc_to_eid:
                relations.append(
                    RelationRecord(
                        source_entity_id=asc_to_eid[str(asc_name)],
                        relation_type="ascendancy_has_node",
                        target_ref=eid,
                        target_entity_id=eid,
                        origin_kind="direct",
                        confidence=1.0,
                        evidence_source="TreeData/1_0/tree.json#ascendancyName",
                        details={"node_category": cat, "node_kind": sub},
                    )
                )

            # Passive -> connected passives (direct bidirectional from linked_ids + raw connections)
            connected_ids: set[str] = set()
            for conn in rnd.get("connections") or []:
                if isinstance(conn, dict) and conn.get("id") is not None:
                    connected_ids.add(str(conn["id"]))
            for lid in pnd.get("linked_ids") or []:
                connected_ids.add(str(lid))

            for target_nid in sorted(connected_ids):
                if target_nid == nid_str:
                    continue
                target_eid = node_id_to_eid.get(target_nid)
                if target_eid:
                    relations.append(
                        RelationRecord(
                            source_entity_id=eid,
                            relation_type="passive_connected_to",
                            target_ref=target_eid,
                            target_entity_id=target_eid,
                            origin_kind="direct",
                            confidence=1.0,
                            evidence_source="TreeData/1_0/tree.json#connections",
                        )
                    )

            # Notable -> Anointment Distilled Emotions (direct)
            for slot_idx, tok in enumerate(recipe, start=1):
                em_eid = emotion_token_to_eid.get(str(tok).lower())
                relations.append(
                    RelationRecord(
                        source_entity_id=eid,
                        relation_type="anointed_with",
                        target_ref=em_eid or f"emotion_token:{tok}",
                        target_entity_id=em_eid,
                        origin_kind="direct",
                        confidence=1.0,
                        evidence_source="TreeData/1_0/tree.json#recipe",
                        details={"recipe_slot": slot_idx, "full_recipe": recipe},
                    )
                )

            # Passive -> granted stats & activation conditions (direct + inferred fallback)
            mrels = _extract_mod_relations(
                eid,
                pmods,
                "TreeData/1_0/tree.json",
                "grants_stat",
                known_condition_vars,
            )
            direct_conds = {r.target_ref for r in mrels if r.relation_type == "activates_on_condition"}
            relations.extend(mrels)

            if is_unknown or is_extra:
                relations.extend(
                    _extract_inferred_stat_domains(
                        eid,
                        stats_lines,
                        "grants_stat",
                        "TreeData/1_0/tree.json#unparsedStatsText",
                    )
                )
                relations.extend(
                    _extract_inferred_text_conditions(
                        eid,
                        stats_lines,
                        "TreeData/1_0/tree.json#unparsedStatsText",
                        known_condition_vars,
                        direct_conds,
                    )
                )

        # Also record any keystones listed in Modules/Data.lua data.keystones not present on tree_1_0 (item-only keystones)
        for ks_name in meta.get("keystones") or []:
            if str(ks_name).lower() not in tree_keystone_names_lower:
                keid = f"keystone:item_or_special:{_slugify(str(ks_name))}"
                entities.append(
                    EntityRecord(
                        entity_id=keid,
                        category="keystone",
                        sub_category="non_tree_keystone",
                        name=str(ks_name),
                        source_key=str(ks_name),
                        source_id="pob2:src/Modules/Data.lua",
                        summary=f"Keystone '{ks_name}' listed in Modules/Data.lua (granted via item/special source outside main tree 1_0).",
                        search_tags=["keystone", "item_keystone", _slugify(str(ks_name))],
                        normalized={"name": ks_name, "on_tree_1_0": False},
                        raw={"keystone": ks_name},
                        completeness_status="partial",
                    )
                )

        return entities, relations, errors
