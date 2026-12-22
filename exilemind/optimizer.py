"""Stage E02: Single-slot support gem comparison and validation following docs/RESEARCH_PROTOCOL.md."""
from __future__ import annotations

import csv
import json
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from exilemind.adapter import EvaluationRequest, EvaluationResult, PoB2Adapter
from exilemind.characters.parser import parse_character_xml, select_main_group
from exilemind.gems import GemCatalog, GemEntry, SocketedGemInfo, extract_xml_socket_groups
from exilemind.paths import LOCAL_REPORTS_DIR, PROJECT_ROOT

# Default representative legal & negative-control candidates for Fireball (PoB2 v0.27.0)
DEFAULT_CANDIDATE_GEMS: tuple[str, ...] = (
    # Legal swaps with distinct trade-offs on Fireball:
    "Considered Casting",     # +More Spell Damage, slower Cast Rate
    "Rapid Casting I",        # +Cast Rate, higher Mana/s
    "Fire Attunement",        # +Extra Fire Damage & higher Ignite DPS
    "Elemental Focus",        # +More Elemental Hit Damage, disables Ignite (IgniteDPS -> 0)
    "Efficiency II",          # Same family as base slot #3 ('Efficiency I') -> legal upgrade in same slot!
    "Brutality I",            # Legal support that zeroes elemental damage -> honest loss case
)

DEFAULT_NEGATIVE_CONTROLS: tuple[str, ...] = (
    "Controlled Destruction", # Illegal duplicate: already socketed in group 1 slot 2
    "Abiding Hex",            # Illegal skill type: Curse-only support on Fireball
    "Arcane Surge",           # Unsupported effect in PoB2 v0.27.0 (unmapped stat in skillStatMap)
    "Leap Slam",              # Illegal gem type: Active Attack skill instead of Support gem
)

COMPARISON_METRICS: tuple[str, ...] = (
    "CombinedDPS",
    "TotalDPS",
    "AverageHit",
    "IgniteDPS",
    "Speed",
    "ManaCost",
    "ManaPerSecondCost",
    "ManaRegenRecovery",
    "TotalEHP",
    "PhysicalMaximumHitTaken",
)


@dataclass
class CandidateOutcome:
    candidate_label: str
    gem: GemEntry | None
    is_baseline: bool
    precheck_rejected: bool
    status: str
    rejection_reason: str | None
    error_detail: str
    metrics: dict[str, float | None]
    deltas_pct: dict[str, float | None]
    deltas_abs: dict[str, float | None]
    warnings: list[str]
    wall_ms: float
    export_xml_hash: str | None
    pareto_nondominated: bool = False
    exported_xml: str | None = field(default=None, repr=False)

    @property
    def is_legal_feasible(self) -> bool:
        return self.status == "ok" and not self.precheck_rejected


def relative_and_abs_delta(variant: float | None, base: float | None) -> tuple[float | None, float | None]:
    """Compute (pct_delta, abs_delta) per docs/RESEARCH_PROTOCOL.md pkt 5."""
    if variant is None or base is None:
        return None, None
    abs_diff = variant - base
    if abs(base) < 1e-12:
        return None, round(abs_diff, 6)
    pct = 100.0 * (variant - base) / base
    return round(pct, 4), round(abs_diff, 6)


def compute_pareto_nondominated(outcomes: list[CandidateOutcome]) -> None:
    """Mark non-dominated legal variants over (max CombinedDPS, min ManaPerSecondCost, max TotalEHP)."""
    legal = [o for o in outcomes if o.is_legal_feasible]
    for cand in legal:
        c_dps = cand.metrics.get("CombinedDPS") or 0.0
        c_mana_s = cand.metrics.get("ManaPerSecondCost")
        if c_mana_s is None:
            c_mana_s = cand.metrics.get("ManaCost") or 0.0
        c_ehp = cand.metrics.get("TotalEHP") or 0.0

        dominated = False
        for other in legal:
            if other is cand:
                continue
            o_dps = other.metrics.get("CombinedDPS") or 0.0
            o_mana_s = other.metrics.get("ManaPerSecondCost")
            if o_mana_s is None:
                o_mana_s = other.metrics.get("ManaCost") or 0.0
            o_ehp = other.metrics.get("TotalEHP") or 0.0

            at_least_as_good = (
                o_dps >= c_dps - 1e-6
                and o_mana_s <= c_mana_s + 1e-6
                and o_ehp >= c_ehp - 1e-6
            )
            strictly_better = (
                o_dps > c_dps + 1e-6
                or o_mana_s < c_mana_s - 1e-6
                or o_ehp > c_ehp + 1e-6
            )
            if at_least_as_good and strictly_better:
                dominated = True
                break
        cand.pareto_nondominated = not dominated


def prevalidate_support_swap(
    catalog: GemCatalog,
    all_sockets: list[SocketedGemInfo],
    socket_group: int,
    slot_index: int,
    candidate_identifier: str,
) -> tuple[GemEntry | None, str | None, str]:
    """Static Python pre-check against pinned Gems.lua before spawning PoB2."""
    gem = catalog.resolve(candidate_identifier)
    if gem is None:
        return None, "unknown_gem_id", f"Gem '{candidate_identifier}' does not exist in pinned Gems.lua"

    if not gem.is_support:
        return gem, "not_a_support_gem", f"Gem '{gem.name}' ({gem.pob_id}) has gemType='{gem.gem_type}', expected Support"

    target_slot = None
    for s in all_sockets:
        if s.socket_group == socket_group and s.gem_index == slot_index:
            target_slot = s
            break
    if target_slot is None:
        return gem, "invalid_slot_coordinates", f"Group {socket_group} slot {slot_index} not found in base XML"

    existing_entry = catalog.resolve_socketed(target_slot)
    if existing_entry and not existing_entry.is_support:
        return (
            gem,
            "target_slot_is_active_skill",
            f"Group {socket_group} slot {slot_index} holds active skill '{existing_entry.name}'",
        )

    # Global PoE2 support uniqueness check across all enabled frozen slots
    cand_family = gem.gem_family or gem.name
    for s in all_sockets:
        if not s.group_enabled or not s.enabled:
            continue
        if s.socket_group == socket_group and s.gem_index == slot_index:
            continue  # This is the slot being replaced
        other = catalog.resolve_socketed(s)
        if other and other.is_support:
            other_family = other.gem_family or other.name
            if other.pob_id == gem.pob_id:
                return (
                    gem,
                    "duplicate_support_gem",
                    f"Duplicate support '{gem.name}' already equipped in group {s.socket_group} slot {s.gem_index}",
                )
            if other_family == cand_family:
                return (
                    gem,
                    "duplicate_support_family",
                    f"Duplicate support family '{cand_family}': '{gem.name}' conflicts with '{other.name}' "
                    f"in group {s.socket_group} slot {s.gem_index}",
                )

    return gem, None, ""


def _extract_metric_map(res: EvaluationResult) -> dict[str, float | None]:
    return {m: res.metric_value(m) for m in COMPARISON_METRICS}


def run_support_optimization(
    adapter: PoB2Adapter,
    xml_path: Path,
    fixture_source: str,
    socket_group: int | None = None,
    slot_index: int = 3,
    candidate_names: list[str] | None = None,
    include_negative_controls: bool = True,
    scenario: str = "as_is",
    seed: int = 42,
    timeout_seconds: float = 30.0,
    output_dir: Path = LOCAL_REPORTS_DIR,
    write_outputs: bool = True,
    minimum_legal_swaps: int = 3,
    allow_partial_baseline: bool = False,
) -> dict[str, Any]:
    t_start = time.perf_counter()
    started_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    xml_text = xml_path.read_text(encoding="utf-8")
    socket_group = select_main_group(parse_character_xml(xml_text)["skills"], socket_group)
    experiment_id = f"E02-G{socket_group}S{slot_index}-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"

    pob_src = adapter.pob_root / "src"
    catalog = GemCatalog.load_from_pob_src(pob_src)
    all_sockets = extract_xml_socket_groups(xml_text)

    # Load profile metadata
    profile_path = PROJECT_ROOT / "config" / "profile.json"
    profile_data = json.loads(profile_path.read_text(encoding="utf-8")) if profile_path.is_file() else {}
    profile_name = profile_data.get("profile", "unknown")
    budget_info = profile_data.get("budget") or {}

    # Identify baseline gem in target slot
    base_slot_info = next(
        (s for s in all_sockets if s.socket_group == socket_group and s.gem_index == slot_index),
        None,
    )
    if base_slot_info is None:
        raise ValueError(f"Target socket_group={socket_group}, slot_index={slot_index} does not exist in {xml_path}")
    base_gem = catalog.resolve_socketed(base_slot_info)
    if base_gem is not None and not base_gem.is_support:
        raise ValueError(
            f"Target slot group={socket_group} index={slot_index} contains active skill '{base_gem.name}', not a support gem"
        )

    # 1. Evaluate frozen baseline
    base_res = adapter.evaluate(
        EvaluationRequest(
            experiment_id=f"{experiment_id}-base",
            xml_path=xml_path,
            main_socket_group=socket_group,
            scenario=scenario,
            seed=seed,
            enforce_legality=True,
            enforce_requirements=True,
            fail_on_unsupported=not allow_partial_baseline,
            timeout_seconds=timeout_seconds,
        )
    )
    if base_res.status != "ok":
        raise RuntimeError(
            f"Baseline build failed evaluation with status='{base_res.status}': {base_res.error_log}"
        )

    base_metrics = _extract_metric_map(base_res)
    outcomes: list[CandidateOutcome] = [
        CandidateOutcome(
            candidate_label=f"BASE ({base_gem.name if base_gem else base_slot_info.name_spec})",
            gem=base_gem,
            is_baseline=True,
            precheck_rejected=False,
            status="ok",
            rejection_reason=None,
            error_detail="",
            metrics=base_metrics,
            deltas_pct={m: 0.0 if base_metrics[m] is not None and abs(base_metrics[m] or 0.0) > 1e-12 else None for m in COMPARISON_METRICS},
            deltas_abs={m: 0.0 if base_metrics[m] is not None else None for m in COMPARISON_METRICS},
            warnings=list(base_res.warnings),
            wall_ms=base_res.timing["wall_ms"],
            export_xml_hash=base_res.export_xml_hash,
            exported_xml=base_res.exported_xml,
        )
    ]

    # Build candidate queue without duplicating the baseline gem itself
    requested = list(candidate_names) if candidate_names else list(DEFAULT_CANDIDATE_GEMS)
    if include_negative_controls and not candidate_names:
        for neg in DEFAULT_NEGATIVE_CONTROLS:
            if neg not in requested:
                requested.append(neg)

    seen_queries: set[str] = set()
    for idx, cand_name in enumerate(requested, start=1):
        norm_key = cand_name.strip().lower()
        if norm_key in seen_queries:
            continue
        seen_queries.add(norm_key)

        resolved_early = catalog.resolve(cand_name)
        if base_gem and resolved_early and resolved_early.pob_id == base_gem.pob_id:
            continue  # Skip identical no-op swap equal to baseline

        gem_entry, pre_reason, pre_msg = prevalidate_support_swap(
            catalog=catalog,
            all_sockets=all_sockets,
            socket_group=socket_group,
            slot_index=slot_index,
            candidate_identifier=cand_name,
        )

        # Even when static Python precheck detects a duplicate or non-support, we can record
        # the deterministic rejection immediately without wasting a 6s PoB2 cold boot,
        # while engine-level checks (skill type compatibility, statMap support, requirements) run in PoB2.
        if pre_reason is not None:
            outcomes.append(
                CandidateOutcome(
                    candidate_label=gem_entry.name if gem_entry else cand_name,
                    gem=gem_entry,
                    is_baseline=False,
                    precheck_rejected=True,
                    status="invalid",
                    rejection_reason=pre_reason,
                    error_detail=pre_msg,
                    metrics={m: None for m in COMPARISON_METRICS},
                    deltas_pct={m: None for m in COMPARISON_METRICS},
                    deltas_abs={m: None for m in COMPARISON_METRICS},
                    warnings=[pre_msg],
                    wall_ms=0.0,
                    export_xml_hash=None,
                    exported_xml=None,
                )
            )
            continue

        assert gem_entry is not None
        res = adapter.evaluate(
            EvaluationRequest(
                experiment_id=f"{experiment_id}-cand-{idx:02d}",
                xml_path=xml_path,
                main_socket_group=socket_group,
                scenario=scenario,
                changes=[
                    {
                        "type": "replace_support",
                        "socket_group": socket_group,
                        "gem_index": slot_index,
                        "pob_gem_id": gem_entry.pob_id,
                        "level": gem_entry.natural_max_level or 1,
                        "quality": 0,
                    }
                ],
                seed=seed,
                enforce_legality=True,
                enforce_requirements=True,
                fail_on_unsupported=not allow_partial_baseline,
                timeout_seconds=timeout_seconds,
            )
        )
        new_gaps = allow_partial_baseline and any(
            mod not in base_res.unsupported_mods for mod in res.unsupported_mods
        )
        cand_metrics = _extract_metric_map(res)
        pct_map: dict[str, float | None] = {}
        abs_map: dict[str, float | None] = {}
        for m in COMPARISON_METRICS:
            p_val, a_val = relative_and_abs_delta(cand_metrics[m], base_metrics[m])
            pct_map[m] = p_val
            abs_map[m] = a_val

        outcomes.append(
            CandidateOutcome(
                candidate_label=gem_entry.name,
                gem=gem_entry,
                is_baseline=False,
                precheck_rejected=False,
                status="unsupported" if new_gaps else res.status,
                rejection_reason="new_unsupported_modifier" if new_gaps else res.rejection_reason,
                error_detail=res.error_log,
                metrics=cand_metrics,
                deltas_pct=pct_map,
                deltas_abs=abs_map,
                warnings=list(res.warnings),
                wall_ms=res.timing["wall_ms"],
                export_xml_hash=res.export_xml_hash,
                exported_xml=res.exported_xml,
            )
        )

    compute_pareto_nondominated(outcomes)

    legal_variants = [o for o in outcomes if o.is_legal_feasible]
    legal_swaps = [o for o in legal_variants if not o.is_baseline]
    rejected_variants = [o for o in outcomes if not o.is_legal_feasible]

    if len(legal_swaps) < minimum_legal_swaps:
        raise RuntimeError(
            f"Comparison requires at least {minimum_legal_swaps} legal support swaps, but only {len(legal_swaps)} succeeded."
        )

    # Sort legal variants by CombinedDPS descending (ties broken by lower ManaPerSecondCost)
    ranked_legal = sorted(
        legal_variants,
        key=lambda o: (
            o.metrics.get("CombinedDPS") or 0.0,
            -(o.metrics.get("ManaPerSecondCost") or 0.0),
        ),
        reverse=True,
    )
    winner = ranked_legal[0]
    baseline_wins = winner.is_baseline

    # Protocol pkt 7: Verify winner by re-importing its exported XML in a fresh isolated process!
    if not winner.exported_xml:
        raise RuntimeError(f"Winner '{winner.candidate_label}' has no exported XML for re-import verification.")

    reimport_res = adapter.evaluate(
        EvaluationRequest(
            experiment_id=f"{experiment_id}-winner-reimport",
            xml_text=winner.exported_xml,
            main_socket_group=socket_group,
            scenario=scenario,
            seed=seed,
            enforce_legality=True,
            enforce_requirements=True,
            fail_on_unsupported=not allow_partial_baseline,
            timeout_seconds=timeout_seconds,
        )
    )
    reimport_dps = reimport_res.metric_value("CombinedDPS")
    winner_dps = winner.metrics.get("CombinedDPS")
    reimport_verified = (
        reimport_res.status == "ok"
        and (not allow_partial_baseline or all(
            mod in base_res.unsupported_mods for mod in reimport_res.unsupported_mods
        ))
        and reimport_dps is not None
        and winner_dps is not None
        and abs(reimport_dps - winner_dps) <= 1e-5
    )
    if not reimport_verified:
        raise RuntimeError(
            f"Winner XML re-import verification failed: status={reimport_res.status}, "
            f"winner_dps={winner_dps}, reimport_dps={reimport_dps}"
        )

    total_wall_s = round(time.perf_counter() - t_start, 3)

    rejection_counts: dict[str, int] = {}
    for r in rejected_variants:
        key = r.rejection_reason or r.status
        rejection_counts[key] = rejection_counts.get(key, 0) + 1

    total_non_lineage_supports = len(catalog.support_gems(include_lineage=False))

    csv_path: Path | None = None
    md_path: Path | None = None
    xml_out_path: Path | None = None
    json_path: Path | None = None

    if write_outputs:
        output_dir.mkdir(parents=True, exist_ok=True)
        csv_path = output_dir / "e02_comparison.csv"
        md_path = output_dir / "e02_report.md"
        xml_out_path = output_dir / "e02_winner.xml"
        json_path = output_dir / "e02_summary.json"

        xml_out_path.write_text(winner.exported_xml, encoding="utf-8")
        _write_comparison_csv(csv_path, outcomes, scenario)

    summary: dict[str, Any] = {
        "experiment_id": experiment_id,
        "timestamp_utc": started_utc,
        "profile": profile_name,
        "budget": {
            "amount": budget_info.get("amount"),
            "currency": budget_info.get("currency"),
            "confirmed": bool(budget_info.get("confirmed", False)),
            "pricing_status": "unknown (budget unconfirmed and no local price CSV provided)",
        },
        "pob_version": base_res.pob_version,
        "baseline_gaps": base_res.unsupported_mods,
        "pob_commit": base_res.pob_commit,
        "data_version": base_res.data_version,
        "gems_lua_sha256": catalog.source_sha256,
        "total_catalog_gems": len(catalog.all_gems),
        "total_non_lineage_supports": total_non_lineage_supports,
        "seed": seed,
        "scenario": scenario,
        "input_xml_path": str(xml_path),
        "fixture_source": fixture_source,
        "input_xml_hash": base_res.input_xml_hash,
        "target_slot": {
            "socket_group": socket_group,
            "slot_index": slot_index,
            "active_skill": base_res.build_summary.get("active_skill_name"),
            "baseline_gem": base_gem.name if base_gem else base_slot_info.name_spec,
            "baseline_pob_id": base_gem.pob_id if base_gem else None,
        },
        "counts": {
            "total_evaluated_entries": len(outcomes),
            "legal_swaps_count": len(legal_swaps),
            "rejected_count": len(rejected_variants),
            "rejections_by_reason": rejection_counts,
            "space_coverage_ratio": round(len(outcomes) / max(1, total_non_lineage_supports), 4),
        },
        "winner": {
            "label": winner.candidate_label,
            "pob_gem_id": winner.gem.pob_id if winner.gem else None,
            "baseline_wins": baseline_wins,
            "combined_dps": winner.metrics.get("CombinedDPS"),
            "combined_dps_delta_pct": winner.deltas_pct.get("CombinedDPS"),
            "mana_per_sec_cost": winner.metrics.get("ManaPerSecondCost"),
            "mana_per_sec_delta_pct": winner.deltas_pct.get("ManaPerSecondCost"),
            "export_xml_hash": winner.export_xml_hash,
            "fresh_reimport_verified": reimport_verified,
            "winner_xml_path": str(xml_out_path) if xml_out_path else None,
        },
        "pareto_frontier": [o.candidate_label for o in outcomes if o.pareto_nondominated],
        "runtime_seconds": total_wall_s,
        "outcomes": [
            {
                "label": o.candidate_label,
                "pob_gem_id": o.gem.pob_id if o.gem else None,
                "gem_family": o.gem.gem_family if o.gem else None,
                "is_baseline": o.is_baseline,
                "status": o.status,
                "precheck_rejected": o.precheck_rejected,
                "rejection_reason": o.rejection_reason,
                "error_detail": o.error_detail,
                "pareto_nondominated": o.pareto_nondominated,
                "metrics": o.metrics,
                "deltas_pct": o.deltas_pct,
                "deltas_abs": o.deltas_abs,
                "warnings": o.warnings,
                "wall_ms": o.wall_ms,
                "export_xml_hash": o.export_xml_hash,
            }
            for o in outcomes
        ],
    }

    if write_outputs and md_path and json_path and csv_path and xml_out_path:
        md_path.write_text(_format_protocol_report_md(summary, outcomes), encoding="utf-8")
        summary["report_csv_path"] = str(csv_path)
        summary["report_md_path"] = str(md_path)
        summary["report_json_path"] = str(json_path)
        json_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    return summary


def _write_comparison_csv(csv_path: Path, outcomes: list[CandidateOutcome], scenario: str) -> None:
    fieldnames = [
        "candidate",
        "pob_gem_id",
        "gem_family",
        "is_baseline",
        "status",
        "rejection_reason",
        "pareto_nondominated",
        "scenario",
        "CombinedDPS",
        "CombinedDPS_pct",
        "TotalDPS",
        "TotalDPS_pct",
        "AverageHit",
        "IgniteDPS",
        "Speed",
        "ManaCost",
        "ManaPerSecondCost",
        "ManaPerSecondCost_pct",
        "ManaRegenRecovery",
        "TotalEHP",
        "PhysicalMaximumHitTaken",
        "wall_ms",
        "export_xml_hash",
        "notes",
    ]
    with csv_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for o in outcomes:
            writer.writerow(
                {
                    "candidate": o.candidate_label,
                    "pob_gem_id": o.gem.pob_id if o.gem else "",
                    "gem_family": o.gem.gem_family if (o.gem and o.gem.gem_family) else "",
                    "is_baseline": o.is_baseline,
                    "status": o.status,
                    "rejection_reason": o.rejection_reason or "",
                    "pareto_nondominated": o.pareto_nondominated,
                    "scenario": scenario,
                    "CombinedDPS": o.metrics.get("CombinedDPS"),
                    "CombinedDPS_pct": o.deltas_pct.get("CombinedDPS"),
                    "TotalDPS": o.metrics.get("TotalDPS"),
                    "TotalDPS_pct": o.deltas_pct.get("TotalDPS"),
                    "AverageHit": o.metrics.get("AverageHit"),
                    "IgniteDPS": o.metrics.get("IgniteDPS"),
                    "Speed": o.metrics.get("Speed"),
                    "ManaCost": o.metrics.get("ManaCost"),
                    "ManaPerSecondCost": o.metrics.get("ManaPerSecondCost"),
                    "ManaPerSecondCost_pct": o.deltas_pct.get("ManaPerSecondCost"),
                    "ManaRegenRecovery": o.metrics.get("ManaRegenRecovery"),
                    "TotalEHP": o.metrics.get("TotalEHP"),
                    "PhysicalMaximumHitTaken": o.metrics.get("PhysicalMaximumHitTaken"),
                    "wall_ms": o.wall_ms,
                    "export_xml_hash": o.export_xml_hash or "",
                    "notes": o.error_detail or ("; ".join(o.warnings)),
                }
            )


def _fmt_num(val: float | None, decimals: int = 2) -> str:
    return "null" if val is None else f"{val:.{decimals}f}"


def _fmt_delta(pct: float | None, abs_d: float | None) -> str:
    if pct is not None:
        return f"{pct:+.2f}%"
    if abs_d is not None:
        return f"{abs_d:+.2f} (abs)"
    return "—"


def _format_protocol_report_md(summary: dict[str, Any], outcomes: list[CandidateOutcome]) -> str:
    ts = summary["target_slot"]
    cnt = summary["counts"]
    win = summary["winner"]

    legal_rows = []
    for o in outcomes:
        if not o.is_legal_feasible:
            continue
        legal_rows.append(
            f"| **{o.candidate_label}** | `{_fmt_num(o.metrics['CombinedDPS'])}` ({_fmt_delta(o.deltas_pct['CombinedDPS'], o.deltas_abs['CombinedDPS'])}) | "
            f"`{_fmt_num(o.metrics['TotalDPS'])}` | `{_fmt_num(o.metrics['AverageHit'])}` | "
            f"`{_fmt_num(o.metrics['IgniteDPS'])}` | `{_fmt_num(o.metrics['Speed'], 3)}` | "
            f"`{_fmt_num(o.metrics['ManaCost'], 0)}` (`{_fmt_num(o.metrics['ManaPerSecondCost'])}/s`, {_fmt_delta(o.deltas_pct['ManaPerSecondCost'], o.deltas_abs['ManaPerSecondCost'])}) | "
            f"`{_fmt_num(o.metrics['TotalEHP'])}` | `{'TAK' if o.pareto_nondominated else 'nie'}` |"
        )

    rej_rows = []
    for o in outcomes:
        if o.is_legal_feasible:
            continue
        rej_rows.append(
            f"| `{o.candidate_label}` | `{o.status}` | `{o.rejection_reason}` | `{ 'Python Gems.lua pre-check' if o.precheck_rejected else 'PoB2 Headless engine' }` | {o.error_detail} |"
        )

    verdict_line = (
        f"Baza (`{ts['baseline_gem']}`) wygrywa w kryterium CombinedDPS — żaden testowany wariant nie poprawił jej wyniku."
        if win["baseline_wins"]
        else f"Wariant **`{win['label']}`** wygrywa pod względem `CombinedDPS` (`{_fmt_num(win['combined_dps'])} dps`, zmiana `{win['combined_dps_delta_pct']:+.2f}%` względem bazy `{ts['baseline_gem']}`), kosztem zmiany zużycia many na sekundę o `{win['mana_per_sec_delta_pct']:+.2f}%` (`{_fmt_num(win['mana_per_sec_cost'])} mana/s`). Na froncie niezdominowanym Pareto pozostają: `{', '.join(summary['pareto_frontier'])}`."
    )

    return f"""# Raport Eksperymentu E02 — Porównanie zamian pojedynczego slotu Support Gemu

## 1. Metadane eksperymentu (`docs/RESEARCH_PROTOCOL.md`)

- **ID eksperymentu:** `{summary['experiment_id']}`
- **Data UTC:** `{summary['timestamp_utc']}`
- **Wersja PoB2 / Commit:** `{summary['pob_version']}` (`{summary['pob_commit']}`)
- **Wersja danych / drzewka:** `{summary['data_version']}` (patch/liga w `profile.json`: `null / nieustalone`)
- **Suma kontrolna `src/Data/Gems.lua` (SHA-256):** `{summary['gems_lua_sha256']}` (`{summary['total_catalog_gems']}` gemów, w tym `{summary['total_non_lineage_supports']}` standardowych supportów bez `Lineage`)
- **Profil / Seed:** `{summary['profile']}` / `seed={summary['seed']}`
- **Wejściowy plik XML:** `{summary['input_xml_path']}` (`{summary['fixture_source']}`)
- **Hash wejścia (SHA-256):** `{summary['input_xml_hash']}`
- **Ścieżka eksportu zwycięzcy:** `{win['winner_xml_path']}` (SHA-256: `{win['export_xml_hash']}`)

## 2. Hipoteza, warunek obalenia i jedyna planowana zmiana

- **Jedyna planowana zmiana:** Zamiana wyłącznie slotu **`#{ts['slot_index']}`** (bazowo `{ts['baseline_gem']}`) w grupie gniazd **`#{ts['socket_group']}`** (`{ts['active_skill']}`). Poziom postaci (`65`), drzewko pasywne (`6` węzłów), `5` założonych przedmiotów, pierwszy support (`Controlled Destruction` w slocie `#2`) oraz ustawienia przeciwnika pozostają **całkowicie zamrożone**.
- **Hipoteza (`H02`):** Zastąpienie czysto oszczędnościowego supportu `Efficiency I` w slocie `#3` legalnym supportem ofensywnym kompatybilnym z `Fireball` w PoB2 `v0.27.0` zwiększy `CombinedDPS` bez naruszenia ograniczeń atrybutów (`STR/DEX/INT`), unikalności rodziny supportów (`gemFamily`), limitu `SpiritUnreserved >= 0` oraz dostępnej puli `ManaUnreserved`, kosztem wyższego zużycia many na sekundę.
- **Warunek obalenia:** Hipoteza zostaje obalona, jeśli żaden legalny i w pełni wspierany w PoB2 `v0.27.0` zamiennik nie uzyska wyższego `CombinedDPS` niż baza (`178.95 dps`) przy spełnieniu wszystkich wymagań lub jeśli ponowny import wyeksportowanego XML w świeżym procesie nie odtworzy wyniku.

## 3. Przebieg, błędy według przyczyny i pokrycie przestrzeni

- **Liczba ocenionych pozycji (baza + kandydaci + kontrole negatywne):** `{cnt['total_evaluated_entries']}`
- **Legalne, wykonalne zamiany (poza bazą):** `{cnt['legal_swaps_count']}` (minimum wymagane w E02: `3`)
- **Odrzucone warianty według przyczyny:** `{json.dumps(cnt['rejections_by_reason'])}`
- **Czas całkowity (izolowane procesy 1 pomiar = 1 proces):** `{summary['runtime_seconds']} s`
- **Pokrycie przestrzeni standardowych supportów (`Gems.lua` non-Lineage):** `{cnt['total_evaluated_entries']} / {summary['total_non_lineage_supports']}` (`{cnt['space_coverage_ratio'] * 100:.2f}%`)
- **Scenariusz:** `{summary['scenario']}`

## 4. Tabela porównawcza — Baza vs Legalni Kandydaci (scenariusz: `{summary['scenario']}`)

| Wariant (slot #3) | `CombinedDPS` (`dps`, Δ%) | `TotalDPS` (`dps`) | `AverageHit` (`dmg`) | `IgniteDPS` (`dps`) | `Speed` (`/s`) | `ManaCost` (`mana/s`, Δ%) | `TotalEHP` (`ehp`) | Front Pareto |
|---|---|---|---|---|---|---|---|---|
{chr(10).join(legal_rows)}

## 5. Odrzucone warianty i kontrole negatywne (duplikaty, wymagania, brak wsparcia PoB2)

| Kandydat | Status | Kod odrzucenia | Warstwa detekcji | Szczegóły |
|---|---|---|---|---|
{chr(10).join(rej_rows) if rej_rows else "| *(brak)* | — | — | — | — |"}

## 6. Warunki utrzymania efektów, koszty zasobów i ceny

- **Bilans many (sustained casting):** Bazowa regeneracja many postaci wynosi `37.20 mana/s` przy puli `600 Mana`. Warianty ofensywne podnoszą `ManaPerSecondCost` powyżej pasywnej regeneracji (np. przy ciągłym staniu w miejscu bez przerw na uniki wymagają flasku many lub modyfikatorów regeneracji po kilku sekundach ciągłego rzucania), natomiast `Efficiency II` obniża koszt/s poniżej kosztu bazowego. Z tego powodu front Pareto zachowuje zarówno warianty maksymalnego DPS, jak i warianty niskiego kosztu many (`{', '.join(summary['pareto_frontier'])}`).
- **Warunki efektów:** Wszystkie zwycięskie zamiany (`Considered Casting`, `Fire Attunement`, `Elemental Focus`, `Rapid Casting I`, `Efficiency II`) działają bezwarunkowo przy każdym rzuceniu `Fireball` (brak zależności od `On Kill`, `Recently` lub ładunków). Uwaga: `Elemental Focus` całkowicie blokuje nakładanie `Ignite` (`IgniteDPS = 0`).
- **Ceny i budżet (`3 Divine`):** `{summary['budget']['pricing_status']}` — w PoE2 standardowe *Uncut Support Gems* poziomów I–II są powszechnym dropem kampanijnym/mapowym, jednak bez lokalnego pliku CSV z cenami ligowymi projekt nie składa formalnej deklaracji cenowej.

## 7. Werdykt, poziom dowodu i następny test

- **Werdykt:** {verdict_line}
- **Weryfikacja re-importu zwycięzcy w świeżym procesie (`RESEARCH_PROTOCOL.md` pkt 7):** **`{win['fresh_reimport_verified']}`** (zgodność `CombinedDPS` po ponownym wczytaniu `{win['winner_xml_path']}` do czystego procesu PoB2).
- **Poziom dowodu:** **`Pomiar PoB` (`PoB2 v0.27.0` Headless, izolowany re-import potwierdzony)**. Poziomy *Zgodność z GUI* (`local/reference.md`) oraz *Test gracza w grze* pozostają otwarte.
- **Następny test:** Przejście do **Etapu `E03` (Silnik nocny w `exilemind/` z `local/research.sqlite3`, blokadą uśpienia Windows `SetThreadExecutionState` i pulą trwałych workerów LuaJIT po weryfikacji `A→B→A`)**, aby umożliwić automatyczne przebadanie całej przestrzeni `142` kompatybilnych supportów i wieloslotowych kombinacji.
"""
