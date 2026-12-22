"""Python -> LuaJIT -> PathOfBuilding-PoE2 adapter implementing the docs/ARCHITECTURE.md contract."""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from exilemind.paths import (
    LUA_BRIDGE_PATH,
    PINNED_POB2_COMMIT,
    PINNED_POB2_TAG,
    POB2_ROOT,
    POB2_SRC_DIR,
)

LUA_HOST_SCRIPT = Path(__file__).resolve().parent / "lua_host.py"

VALID_STATUSES = ("ok", "unsupported", "invalid", "timeout", "error")
VALID_SCENARIOS = ("as_is", "mapping", "boss_sustained", "burst")


@dataclass(frozen=True)
class MetricSpec:
    pob_field: str
    gui_label: str
    unit: str
    category: str  # "dps" | "hit_damage" | "rate" | "resource" | "attribute" | "defence" | "mobility"


# Strictly separates DPS metrics from single-hit damage metrics (docs/ARCHITECTURE.md).
CANONICAL_METRICS: tuple[MetricSpec, ...] = (
    # DPS metrics (per second)
    MetricSpec("TotalDPS", "Hit DPS", "dps", "dps"),
    MetricSpec("CombinedDPS", "Combined DPS", "dps", "dps"),
    MetricSpec("TotalDot", "DoT DPS", "dps", "dps"),
    MetricSpec("TotalDotDPS", "Total DoT DPS", "dps", "dps"),
    MetricSpec("FullDPS", "Full DPS", "dps", "dps"),
    MetricSpec("BleedDPS", "Bleed DPS", "dps", "dps"),
    MetricSpec("IgniteDPS", "Ignite DPS", "dps", "dps"),
    MetricSpec("PoisonDPS", "Poison DPS", "dps", "dps"),
    # Single-hit damage metrics (never mixed with DPS)
    MetricSpec("AverageHit", "Average Hit", "damage_per_hit", "hit_damage"),
    MetricSpec("AverageDamage", "Average Damage", "damage_per_hit", "hit_damage"),
    # Rates, crit, AoE
    MetricSpec("Speed", "Attack/Cast Rate", "actions_per_sec", "rate"),
    MetricSpec("HitSpeed", "Hit Rate", "hits_per_sec", "rate"),
    MetricSpec("PreEffectiveCritChance", "Crit Chance", "percent", "rate"),
    MetricSpec("CritChance", "Effective Crit Chance", "percent", "rate"),
    MetricSpec("CritMultiplier", "Crit Multiplier", "multiplier", "rate"),
    MetricSpec("HitChance", "Hit Chance", "percent", "rate"),
    MetricSpec("AreaOfEffectRadiusMetres", "AoE Radius", "metres", "rate"),
    # Resources & sustain
    MetricSpec("ManaCost", "Mana Cost", "mana", "resource"),
    MetricSpec("ManaPerSecondCost", "Mana Cost per second", "mana_per_sec", "resource"),
    MetricSpec("Mana", "Total Mana", "mana", "resource"),
    MetricSpec("ManaUnreserved", "Unreserved Mana", "mana", "resource"),
    MetricSpec("ManaRegenRecovery", "Mana Regen", "mana_per_sec", "resource"),
    MetricSpec("NetManaRegen", "Net Mana Recovery", "mana_per_sec", "resource"),
    MetricSpec("Spirit", "Total Spirit", "spirit", "resource"),
    MetricSpec("SpiritUnreserved", "Unreserved Spirit", "spirit", "resource"),
    # Attributes
    MetricSpec("Str", "Strength", "attribute", "attribute"),
    MetricSpec("ReqStr", "Strength Required", "attribute", "attribute"),
    MetricSpec("Dex", "Dexterity", "attribute", "attribute"),
    MetricSpec("ReqDex", "Dexterity Required", "attribute", "attribute"),
    MetricSpec("Int", "Intelligence", "attribute", "attribute"),
    MetricSpec("ReqInt", "Intelligence Required", "attribute", "attribute"),
    # Defence & survivability
    MetricSpec("Life", "Total Life", "life", "defence"),
    MetricSpec("LifeUnreserved", "Unreserved Life", "life", "defence"),
    MetricSpec("LifeRegenRecovery", "Life Regen", "life_per_sec", "defence"),
    MetricSpec("EnergyShield", "Energy Shield", "energy_shield", "defence"),
    MetricSpec("Armour", "Armour", "armour", "defence"),
    MetricSpec("Evasion", "Evasion rating", "evasion", "defence"),
    MetricSpec("DeflectChance", "Deflect Chance", "percent", "defence"),
    MetricSpec("EffectiveBlockChance", "Block Chance", "percent", "defence"),
    MetricSpec("TotalEHP", "Effective Hit Pool", "ehp", "defence"),
    MetricSpec("PhysicalMaximumHitTaken", "Phys Max Hit", "damage_taken", "defence"),
    MetricSpec("FireMaximumHitTaken", "Fire Max Hit", "damage_taken", "defence"),
    MetricSpec("ColdMaximumHitTaken", "Cold Max Hit", "damage_taken", "defence"),
    MetricSpec("LightningMaximumHitTaken", "Lightning Max Hit", "damage_taken", "defence"),
    MetricSpec("ChaosMaximumHitTaken", "Chaos Max Hit", "damage_taken", "defence"),
    MetricSpec("FireResist", "Fire Resistance", "percent", "defence"),
    MetricSpec("ColdResist", "Cold Resistance", "percent", "defence"),
    MetricSpec("LightningResist", "Lightning Resistance", "percent", "defence"),
    MetricSpec("ChaosResist", "Chaos Resistance", "percent", "defence"),
    # Mobility
    MetricSpec("EffectiveMovementSpeedMod", "Movement Speed Modifier", "multiplier", "mobility"),
    MetricSpec("MovementSpeedWhileUsingSkill", "Skill Movement Speed", "multiplier", "mobility"),
    # E05A Extended Offence (PoB2 v0.27.0 inventoried fields)
    MetricSpec("FullDotDPS", "Full DoT DPS", "dps", "dps"),
    MetricSpec("WithIgniteDPS", "Hit + Ignite DPS", "dps", "dps"),
    MetricSpec("WithPoisonDPS", "Hit + Poison DPS", "dps", "dps"),
    MetricSpec("WithBleedDPS", "Hit + Bleed DPS", "dps", "dps"),
    MetricSpec("CullingDPS", "Culling DPS", "dps", "dps"),
    MetricSpec("AverageBurstDamage", "Average Burst Hit", "damage_per_hit", "hit_damage"),
    MetricSpec("PhysicalHitAverage", "Physical Avg Hit", "damage_per_hit", "hit_damage"),
    MetricSpec("FireHitAverage", "Fire Avg Hit", "damage_per_hit", "hit_damage"),
    MetricSpec("ColdHitAverage", "Cold Avg Hit", "damage_per_hit", "hit_damage"),
    MetricSpec("LightningHitAverage", "Lightning Avg Hit", "damage_per_hit", "hit_damage"),
    MetricSpec("ChaosHitAverage", "Chaos Avg Hit", "damage_per_hit", "hit_damage"),
    MetricSpec("Accuracy", "Accuracy Rating", "rating", "rate"),
    MetricSpec("AccuracyHitChance", "Accuracy Hit Chance", "percent", "rate"),
    MetricSpec("ProjectileCount", "Projectile Count", "count", "rate"),
    MetricSpec("ProjectileSpeedMod", "Projectile Speed Mod", "multiplier", "rate"),
    MetricSpec("IgniteChance", "Ignite Chance", "percent", "rate"),
    MetricSpec("IgniteDuration", "Ignite Duration", "seconds", "rate"),
    MetricSpec("PoisonChanceOnHit", "Poison Chance on Hit", "percent", "rate"),
    MetricSpec("BleedChanceOnHit", "Bleed Chance on Hit", "percent", "rate"),
    MetricSpec("ShockChanceOnHit", "Shock Chance on Hit", "percent", "rate"),
    MetricSpec("FreezeChanceOnHit", "Freeze Chance on Hit", "percent", "rate"),
    # E05A Extended Defence
    MetricSpec("LifeRecoverable", "Recoverable Life", "life", "defence"),
    MetricSpec("NetLifeRegen", "Net Life Recovery", "life_per_sec", "defence"),
    MetricSpec("LifeLeechGainRate", "Life Leech + On Hit Rate", "life_per_sec", "defence"),
    MetricSpec("LifeOnHitRate", "Life on Hit Rate", "life_per_sec", "defence"),
    MetricSpec("LifeRecoup", "Life Recoup", "percent", "defence"),
    MetricSpec("EnergyShieldRegenRecovery", "ES Regen", "es_per_sec", "defence"),
    MetricSpec("NetEnergyShieldRegen", "Net ES Recovery", "es_per_sec", "defence"),
    MetricSpec("EnergyShieldRecharge", "ES Recharge Rate", "es_per_sec", "defence"),
    MetricSpec("EnergyShieldRechargeDelay", "ES Recharge Delay", "seconds", "defence"),
    MetricSpec("EnergyShieldLeechGainRate", "ES Leech + On Hit Rate", "es_per_sec", "defence"),
    MetricSpec("Ward", "Ward", "ward", "defence"),
    MetricSpec("PhysicalDamageReduction", "Estimated Phys Reduction", "percent", "defence"),
    MetricSpec("EvadeChance", "Evade Chance", "percent", "defence"),
    MetricSpec("MeleeEvadeChance", "Melee Evade Chance", "percent", "defence"),
    MetricSpec("ProjectileEvadeChance", "Projectile Evade Chance", "percent", "defence"),
    MetricSpec("DeflectionRating", "Deflection Rating", "rating", "defence"),
    MetricSpec("BlockChance", "Raw Block Chance", "percent", "defence"),
    MetricSpec("BlockChanceMax", "Max Block Chance", "percent", "defence"),
    MetricSpec("EffectiveSpellBlockChance", "Spell Block Chance", "percent", "defence"),
    MetricSpec("FireResistMax", "Max Fire Resistance", "percent", "defence"),
    MetricSpec("ColdResistMax", "Max Cold Resistance", "percent", "defence"),
    MetricSpec("LightningResistMax", "Max Lightning Resistance", "percent", "defence"),
    MetricSpec("ChaosResistMax", "Max Chaos Resistance", "percent", "defence"),
    MetricSpec("FireResistOverCap", "Fire Resist Overcap", "percent", "defence"),
    MetricSpec("ColdResistOverCap", "Cold Resist Overcap", "percent", "defence"),
    MetricSpec("LightningResistOverCap", "Lightning Resist Overcap", "percent", "defence"),
    MetricSpec("ChaosResistOverCap", "Chaos Resist Overcap", "percent", "defence"),
    MetricSpec("MissingFireResist", "Missing Fire Resist", "percent", "defence"),
    MetricSpec("MissingColdResist", "Missing Cold Resist", "percent", "defence"),
    MetricSpec("MissingLightningResist", "Missing Lightning Resist", "percent", "defence"),
    MetricSpec("MissingChaosResist", "Missing Chaos Resist", "percent", "defence"),
    MetricSpec("StunThreshold", "Stun Threshold", "threshold", "defence"),
    MetricSpec("StunAvoidChance", "Stun Avoid Chance", "percent", "defence"),
    MetricSpec("IgniteAvoidChance", "Ignite Avoid Chance", "percent", "defence"),
    MetricSpec("ShockAvoidChance", "Shock Avoid Chance", "percent", "defence"),
    MetricSpec("FreezeAvoidChance", "Freeze Avoid Chance", "percent", "defence"),
    MetricSpec("BleedAvoidChance", "Bleed Avoid Chance", "percent", "defence"),
    MetricSpec("PoisonAvoidChance", "Poison Avoid Chance", "percent", "defence"),
    # E05A Extended Resources
    MetricSpec("ManaReserved", "Reserved Mana", "mana", "resource"),
    MetricSpec("ManaUnreservedPercent", "Unreserved Mana %", "percent", "resource"),
    MetricSpec("ManaLeechGainRate", "Mana Leech + On Hit Rate", "mana_per_sec", "resource"),
    MetricSpec("ManaOnHitRate", "Mana on Hit Rate", "mana_per_sec", "resource"),
    MetricSpec("ManaOnKill", "Mana on Kill", "mana", "resource"),
    MetricSpec("ManaRecoup", "Mana Recoup", "percent", "resource"),
    MetricSpec("SpiritReserved", "Reserved Spirit", "spirit", "resource"),
    MetricSpec("SpiritUnreservedPercent", "Unreserved Spirit %", "percent", "resource"),
    MetricSpec("LifeCost", "Life Cost", "life", "resource"),
    MetricSpec("LifePerSecondCost", "Life Cost per second", "life_per_sec", "resource"),
    MetricSpec("ESCost", "ES Cost", "energy_shield", "resource"),
    MetricSpec("ESPerSecondCost", "ES Cost per second", "es_per_sec", "resource"),
    MetricSpec("RageCost", "Rage Cost", "rage", "resource"),
    # E05A Extended Utility
    MetricSpec("Cooldown", "Skill Cooldown", "seconds", "rate"),
    MetricSpec("Duration", "Skill Duration", "seconds", "rate"),
    MetricSpec("DurationMod", "Skill Duration Mod", "multiplier", "rate"),
    MetricSpec("PresenceRadiusMetres", "Presence Radius", "metres", "mobility"),
    MetricSpec("WeaponSwapSpeed", "Weapon Swap Time", "seconds", "mobility"),
)

METRIC_SPECS_BY_FIELD: dict[str, MetricSpec] = {m.pob_field: m for m in CANONICAL_METRICS}


def sha256_bytes(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def sha256_text(content: str) -> str:
    return sha256_bytes(content.encode("utf-8"))


@dataclass
class EvaluationRequest:
    experiment_id: str
    xml_path: Path | None = None
    xml_text: str | None = None
    main_skill: str | None = None
    main_socket_group: int | None = None
    scenario: str = "as_is"
    changes: list[dict[str, Any]] = field(default_factory=list)
    seed: int = 42
    pob_version: str = PINNED_POB2_TAG
    data_version: str = "tree_1_0"
    extra_metrics: list[str] = field(default_factory=list)
    fail_on_unsupported: bool = True
    enforce_legality: bool = True
    enforce_requirements: bool = False
    timeout_seconds: float = 30.0
    simulate_delay_ms: int = 0


@dataclass
class EvaluationResult:
    experiment_id: str
    status: str
    pob_version: str
    pob_commit: str
    data_version: str
    scenario: str
    seed: int
    input_xml_hash: str | None
    export_xml_hash: str | None
    build_summary: dict[str, Any]
    metrics: dict[str, dict[str, Any]]
    unsupported_mods: list[str]
    warnings: list[str]
    timing: dict[str, float]
    error_log: str
    rejection_reason: str | None = None
    exported_xml: str | None = field(default=None, repr=False)

    def to_dict(self, include_exported_xml: bool = False) -> dict[str, Any]:
        payload = asdict(self)
        if not include_exported_xml:
            payload.pop("exported_xml", None)
        return payload

    def metric_value(self, pob_field: str) -> float | None:
        entry = self.metrics.get(pob_field)
        if not entry:
            return None
        val = entry.get("value")
        return float(val) if isinstance(val, (int, float)) else None


class PoB2Adapter:
    """Isolated 1-process-per-evaluation PoB2 adapter (E01 baseline architecture)."""

    def __init__(
        self,
        pob_root: Path = POB2_ROOT,
        bridge_path: Path = LUA_BRIDGE_PATH,
        python_executable: str | None = None,
    ) -> None:
        self.pob_root = Path(pob_root).resolve()
        self.bridge_path = Path(bridge_path).resolve()
        self.python_executable = python_executable or sys.executable

    def detect_git_commit(self) -> str:
        git_dir = self.pob_root / ".git"
        if not git_dir.exists():
            return "unknown"
        try:
            proc = subprocess.run(
                ["git", "-C", str(self.pob_root), "rev-parse", "HEAD"],
                capture_output=True,
                text=True,
                timeout=5.0,
                shell=False,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                return proc.stdout.strip()
        except OSError:
            pass
        return PINNED_POB2_COMMIT

    def ping(self, timeout_seconds: float = 20.0) -> dict[str, Any]:
        t0 = time.perf_counter()
        with tempfile.TemporaryDirectory(prefix="exilemind_ping_") as tmp:
            tmp_dir = Path(tmp)
            req_path = tmp_dir / "request.json"
            resp_path = tmp_dir / "response.json"
            req_path.write_text(json.dumps({"action": "ping"}), encoding="utf-8")
            try:
                proc = subprocess.run(
                    [
                        self.python_executable,
                        str(LUA_HOST_SCRIPT),
                        str(self.pob_root),
                        str(self.bridge_path),
                        str(req_path),
                        str(resp_path),
                    ],
                    cwd=str(POB2_SRC_DIR if POB2_SRC_DIR.is_dir() else self.pob_root),
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=timeout_seconds,
                    shell=False,
                    check=False,
                )
            except subprocess.TimeoutExpired:
                return {
                    "status": "timeout",
                    "wall_ms": (time.perf_counter() - t0) * 1000.0,
                    "error": f"Ping timed out after {timeout_seconds}s",
                }

            wall_ms = (time.perf_counter() - t0) * 1000.0
            if not resp_path.is_file():
                return {
                    "status": "error",
                    "wall_ms": wall_ms,
                    "returncode": proc.returncode,
                    "error": proc.stderr.strip() or "No response JSON produced",
                }
            data = json.loads(resp_path.read_text(encoding="utf-8"))
            data["wall_ms"] = wall_ms
            data["returncode"] = proc.returncode
            return data

    def evaluate(self, req: EvaluationRequest) -> EvaluationResult:
        t0 = time.perf_counter()
        pob_commit = self.detect_git_commit()

        if req.scenario not in VALID_SCENARIOS:
            return self._failure_result(
                req=req,
                status="invalid",
                pob_commit=pob_commit,
                input_hash=None,
                wall_ms=(time.perf_counter() - t0) * 1000.0,
                error_log=f"Unsupported scenario '{req.scenario}'. Valid: {VALID_SCENARIOS}",
                rejection_reason="invalid_scenario",
            )

        raw_xml_bytes: bytes | None = None
        if req.xml_text is not None:
            raw_xml_bytes = req.xml_text.encode("utf-8")
        elif req.xml_path is not None:
            xml_file = Path(req.xml_path)
            if not xml_file.is_file():
                return self._failure_result(
                    req=req,
                    status="invalid",
                    pob_commit=pob_commit,
                    input_hash=None,
                    wall_ms=(time.perf_counter() - t0) * 1000.0,
                    error_log=f"XML file does not exist: {xml_file}",
                )
            raw_xml_bytes = xml_file.read_bytes()
        else:
            return self._failure_result(
                req=req,
                status="invalid",
                pob_commit=pob_commit,
                input_hash=None,
                wall_ms=(time.perf_counter() - t0) * 1000.0,
                error_log="Neither xml_path nor xml_text provided.",
            )

        input_hash = sha256_bytes(raw_xml_bytes)

        ordered_fields: list[str] = [m.pob_field for m in CANONICAL_METRICS]
        for extra in req.extra_metrics:
            if extra not in METRIC_SPECS_BY_FIELD and extra not in ordered_fields:
                ordered_fields.append(extra)

        with tempfile.TemporaryDirectory(prefix="exilemind_eval_") as tmp:
            tmp_dir = Path(tmp)
            xml_in_path = tmp_dir / "input.xml"
            req_path = tmp_dir / "request.json"
            resp_path = tmp_dir / "response.json"

            xml_in_path.write_bytes(raw_xml_bytes)
            bridge_request = {
                "action": "evaluate",
                "experiment_id": req.experiment_id,
                "xml_path": str(xml_in_path),
                "main_skill": req.main_skill,
                "main_socket_group": req.main_socket_group,
                "scenario": req.scenario,
                "changes": req.changes,
                "seed": req.seed,
                "fields": ordered_fields,
                "fail_on_unsupported": req.fail_on_unsupported,
                "enforce_legality": req.enforce_legality,
                "enforce_requirements": req.enforce_requirements,
                "simulate_delay_ms": req.simulate_delay_ms,
            }
            req_path.write_text(json.dumps(bridge_request), encoding="utf-8")

            src_cwd = self.pob_root / "src"
            if not src_cwd.is_dir():
                return self._failure_result(
                    req=req,
                    status="error",
                    pob_commit=pob_commit,
                    input_hash=input_hash,
                    wall_ms=(time.perf_counter() - t0) * 1000.0,
                    error_log=f"Missing PoB2 src directory: {src_cwd}",
                )

            try:
                proc = subprocess.run(
                    [
                        self.python_executable,
                        str(LUA_HOST_SCRIPT),
                        str(self.pob_root),
                        str(self.bridge_path),
                        str(req_path),
                        str(resp_path),
                    ],
                    cwd=str(src_cwd),
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=req.timeout_seconds,
                    shell=False,
                    check=False,
                )
            except subprocess.TimeoutExpired as exc:
                wall_ms = (time.perf_counter() - t0) * 1000.0
                stderr_tail = ""
                if exc.stderr:
                    stderr_tail = (
                        exc.stderr.decode("utf-8", errors="replace")
                        if isinstance(exc.stderr, bytes)
                        else str(exc.stderr)
                    )
                return self._failure_result(
                    req=req,
                    status="timeout",
                    pob_commit=pob_commit,
                    input_hash=input_hash,
                    wall_ms=wall_ms,
                    error_log=f"Evaluation timed out after {req.timeout_seconds:.2f}s. {stderr_tail}".strip(),
                    ordered_fields=ordered_fields,
                )

            wall_ms = (time.perf_counter() - t0) * 1000.0
            if not resp_path.is_file():
                return self._failure_result(
                    req=req,
                    status="error",
                    pob_commit=pob_commit,
                    input_hash=input_hash,
                    wall_ms=wall_ms,
                    error_log=(
                        f"Bridge exited with code {proc.returncode} without writing protocol JSON.\n"
                        f"{proc.stderr.strip()}"
                    ).strip(),
                    ordered_fields=ordered_fields,
                )

            try:
                payload = json.loads(resp_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                return self._failure_result(
                    req=req,
                    status="error",
                    pob_commit=pob_commit,
                    input_hash=input_hash,
                    wall_ms=wall_ms,
                    error_log=f"Corrupted protocol JSON from Lua bridge: {exc}",
                    ordered_fields=ordered_fields,
                )

        status = payload.get("status", "error")
        if status not in VALID_STATUSES:
            status = "error"

        engine = payload.get("engine") or {}
        pob_ver = str(engine.get("pob_version") or req.pob_version)
        tree_ver = str(engine.get("latest_tree_version") or req.data_version)
        target_ver = str(engine.get("live_target_version") or "unknown")
        data_ver = f"target_{target_ver}_tree_{tree_ver}"

        raw_metrics = payload.get("raw_metrics") or {}
        structured_metrics: dict[str, dict[str, Any]] = {}
        for field_name in ordered_fields:
            spec = METRIC_SPECS_BY_FIELD.get(
                field_name,
                MetricSpec(field_name, field_name, "unknown", "custom"),
            )
            raw_val = raw_metrics.get(field_name, None)
            num_val = float(raw_val) if isinstance(raw_val, (int, float)) else None
            structured_metrics[field_name] = {
                "value": num_val,
                "unit": spec.unit,
                "pob_field": spec.pob_field,
                "gui_label": spec.gui_label,
                "category": spec.category,
            }

        exported_xml = payload.get("exported_xml")
        if not isinstance(exported_xml, str) or not exported_xml:
            exported_xml = None
        export_hash = sha256_text(exported_xml) if exported_xml else None

        lua_timing = payload.get("timing") or {}
        timing = {
            "wall_ms": round(wall_ms, 3),
            "lua_boot_ms": round(float(lua_timing.get("lua_boot_ms") or 0.0), 3),
            "lua_eval_ms": round(float(lua_timing.get("lua_eval_ms") or 0.0), 3),
        }

        err_msg = payload.get("error_message") or ""
        error_log = err_msg if isinstance(err_msg, str) and err_msg else ""
        rej_reason = payload.get("rejection_reason")
        if not isinstance(rej_reason, str) or not rej_reason:
            rej_reason = None

        return EvaluationResult(
            experiment_id=req.experiment_id,
            status=status,
            pob_version=pob_ver,
            pob_commit=pob_commit,
            data_version=data_ver,
            scenario=req.scenario,
            seed=req.seed,
            input_xml_hash=input_hash,
            export_xml_hash=export_hash,
            build_summary=payload.get("build_summary") or {},
            metrics=structured_metrics,
            unsupported_mods=list(payload.get("unsupported_mods") or []),
            warnings=list(payload.get("warnings") or []),
            timing=timing,
            error_log=error_log,
            rejection_reason=rej_reason,
            exported_xml=exported_xml,
        )

    def _failure_result(
        self,
        req: EvaluationRequest,
        status: str,
        pob_commit: str,
        input_hash: str | None,
        wall_ms: float,
        error_log: str,
        ordered_fields: list[str] | None = None,
        rejection_reason: str | None = None,
    ) -> EvaluationResult:
        fields = ordered_fields or [m.pob_field for m in CANONICAL_METRICS]
        null_metrics: dict[str, dict[str, Any]] = {}
        for field_name in fields:
            spec = METRIC_SPECS_BY_FIELD.get(
                field_name,
                MetricSpec(field_name, field_name, "unknown", "custom"),
            )
            null_metrics[field_name] = {
                "value": None,
                "unit": spec.unit,
                "pob_field": spec.pob_field,
                "gui_label": spec.gui_label,
                "category": spec.category,
            }
        return EvaluationResult(
            experiment_id=req.experiment_id,
            status=status,
            pob_version=req.pob_version,
            pob_commit=pob_commit,
            data_version=req.data_version,
            scenario=req.scenario,
            seed=req.seed,
            input_xml_hash=input_hash,
            export_xml_hash=None,
            build_summary={},
            metrics=null_metrics,
            unsupported_mods=[],
            warnings=[],
            timing={"wall_ms": round(wall_ms, 3), "lua_boot_ms": 0.0, "lua_eval_ms": 0.0},
            error_log=error_log,
            rejection_reason=rejection_reason,
            exported_xml=None,
        )
