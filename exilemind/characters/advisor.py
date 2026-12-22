"""Bounded local comparisons for one immutable character version."""
from pathlib import Path
from tempfile import TemporaryDirectory

from ..adapter import PoB2Adapter
from ..optimizer import run_support_optimization


def matching_paths(paths, skill_types):
    return [p for p in paths if not any(
        f"with {element} Skills" in stat and element not in skill_types
        for stat in p["stats"] for element in ("Cold", "Fire", "Lightning", "Chaos")
    )]


def candidates(info):
    skill = info["skills"]["main_skill"]
    used = {s["name"] for s in skill["active_supports"]}
    available = set((info["knowledge"] or {}).get("support_hypotheses", [])) - used
    flags = {f for a in info["archetypes"] for f in a.get("evidence", {}).get("flags", [])}
    names = []
    flags.update(t.lower() for t in skill["skill_types"])
    if "chill" in flags or "cold" in flags:
        names.append("Cold Attunement")
    if "projectile" in flags:
        names += ["Heavy Projectiles I", "Longshot I"]
    if "attack" in flags:
        names += ["Rapid Attacks I", "Elemental Armament I", "Heightened Accuracy I"]
    if "spell" in flags:
        names += ["Considered Casting", "Rapid Casting I"]
    names += ["Elemental Focus", "Fire Attunement", "Lightning Attunement", "Efficiency I"]
    return sorted(available, key=lambda n: (
        names.index(n) if n in names else len(names), not n.endswith(" I"), n
    ))[:4]


def diagnose(info, stats):
    values = {k: m["value"] for domain in ("offence", "defence", "resources")
              for k, m in stats[domain].items()}
    lines = []
    for key, label, unit in (("CombinedDPS", "Combined DPS", ""), ("Life", "Życie", ""),
                             ("HitChance", "Szansa trafienia", "%")):
        if values.get(key) is not None:
            lines.append(f"{label} {values[key]:.1f}{unit}")
    elements = {"FireResist": "ogień", "ColdResist": "zimno", "LightningResist": "błyskawice"}
    res = sorted((values[k], label) for k, label in elements.items() if values.get(k) is not None)
    if res:
        lines.append("Odporności żywiołowe od najniższej — " +
                     ", ".join(f"{label} {v:g}%" for v, label in res))
    gear = info["equipment_overview"]
    missing = gear.get("missing_standard_slots") or []
    empty = [r["slot_name"] for r in gear.get("rune_slots_empty", []) if not r["populated"]]
    if missing:
        lines.append("Sprawdź puste miejsca na sprzęt — " + ", ".join(missing))
    if empty:
        lines.append("Sprawdź wolne gniazda run — " + ", ".join(empty))
    if res and res[0][0] < 75:
        lines.append(f"Przy zmianie sprzętu sprawdź przede wszystkim odporność na {res[0][1]}.")
    return lines


def optimize(store, cid, version, xml, measurement):
    info = measurement["intelligence"]
    skill = info["skills"]["main_skill"]
    group = info["selected_group"]
    names = candidates(info)
    ranking, failed, rejected = [], [], []
    gaps = list(measurement["stats"]["unsupported_mods"])
    tested = 0
    with TemporaryDirectory(dir=store.db_path.parent) as temp:
        path = Path(temp) / "copy.xml"
        path.write_bytes(xml.encode("utf-8"))
        adapter = PoB2Adapter()
        for support in skill["active_supports"][:5] if names else []:
            slot = support["gem_index"]
            try:
                result = run_support_optimization(
                    adapter, path, "character_copy", socket_group=group, slot_index=slot,
                    candidate_names=names, include_negative_controls=False, write_outputs=False,
                    minimum_legal_swaps=0, allow_partial_baseline=True,
                )
            except (RuntimeError, ValueError) as exc:
                failed.append({"slot": slot, "error": str(exc).split(":")[0][:160]})
                continue
            gaps.extend(result["baseline_gaps"])
            for row in result["outcomes"]:
                if row["is_baseline"]:
                    continue
                if row["status"] != "ok" or row["metrics"]["CombinedDPS"] is None:
                    rejected.append([slot, row["label"], row["rejection_reason"] or row["status"]])
                    continue
                tested += 1
                ranking.append(dict(slot=slot, old=support["name"], candidate=row["label"],
                                    dps=row["metrics"]["CombinedDPS"], gain=row["deltas_pct"]["CombinedDPS"],
                                    mana=row["deltas_pct"]["ManaPerSecondCost"],
                                    ehp=row["deltas_pct"]["TotalEHP"],
                                    verified=row["label"] == result["winner"]["label"]))
    ranking.sort(key=lambda r: -r["dps"])
    best = next((r for r in ranking if r["verified"] and (r["gain"] or 0) > 0), None)
    paths = (info["knowledge"] or {}).get("progression", [])
    report = dict(kind="automatic", group=group, skill=skill["name"],
                  measurement_id=measurement["measurement_id"], diagnosis=diagnose(info, measurement["stats"]),
                  paths=paths, tested=tested, failed=failed, rejected=rejected, ranking=ranking,
                  candidates=names, gaps=list(dict.fromkeys(gaps)), supports=len(skill["active_supports"]))
    store.record_experiment(cid, version, "automatic", "as_is", "partial" if failed or gaps or not tested
                            else "completed", report)
    store.save_recommendations(cid, version, "as_is", bool(best and not gaps), report, [best] if best else [])
