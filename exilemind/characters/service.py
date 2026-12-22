"""Panel operations scoped to a local character and a specific version."""
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory

from ..adapter import PoB2Adapter
from ..optimizer import run_support_optimization

from ..knowledge.db import KnowledgeDatabase
from .intelligence import build_character_intelligence
from .knowledge_link import build_knowledge_context
from .metrics import CharacterStatisticsEngine
from .parser import parse_character_xml, select_main_group


def analyze(store, cid, version, group, knowledge_path, engine=None):
    cid, version, xml = store.get_version_xml(cid, version)
    parsed = parse_character_xml(xml)
    skills = parsed["skills"]
    group = select_main_group(skills, group)
    result, stats = (engine or CharacterStatisticsEngine()).evaluate_character(
        xml, main_socket_group=group
    )
    if result.status != "ok":
        raise ValueError(result.rejection_reason or "Nie udało się wykonać pomiaru PoB2.")
    if result.build_summary.get("main_socket_group") != group:
        raise ValueError("PoB2 wybrał inną grupę.")
    context = KnowledgeDatabase(knowledge_path, readonly=True) if knowledge_path.is_file() else nullcontext()
    with context as db:
        info = build_character_intelligence(parsed, stats, result, db)
        info["selected_group"] = group
        info["knowledge"] = None
        if db:
            knowledge = build_knowledge_context(
                db, xml_text=xml, parsed=parsed, intelligence=info, eval_result=result,
                game_version=store.get_character(cid, include_details=False)['game_version'],
            )
            info["knowledge"] = {
                "counts": knowledge["mapping"]["counts"],
                "progression": knowledge["passive_topology"]["progression_10_levels"],
                "issues": knowledge["mapping"]["issues"],
                "support_hypotheses": sorted({s["name"] for s in knowledge["support_candidates"]}),
                "synergy_stat_names": knowledge["synergy_stat_names"],
                "prices": knowledge["prices"]["status"],
            }
    store.save_measurement(cid, version, result.scenario, result.pob_version,
                           result.pob_commit, result.status, stats, info)


def dispatch(store, data, knowledge_path):
    action = data.get("action", "list")
    cid = data.get("id")
    version = data.get("version")
    if action not in ("list", "import") and not cid:
        raise ValueError("Wybierz postać.")
    if action == "import":
        cid = store.import_character(data["source"], data.get("name"))["character_id"]
        version = None
    elif action == "version":
        store.add_version(cid, data["source"])
        version = None
    elif action == "duplicate":
        cid = store.duplicate_character(cid, version_num=version)["character_id"]
        version = None
    elif action == "archive":
        store.archive_character(cid, data["archived"] is True)
    elif action == "activate":
        store.set_active_character(cid)
    elif action == "delete":
        store.delete_character(cid, confirmed=data.get("confirmed") is True)
        cid = version = None
    elif action == "rename":
        store.rename_character(cid, data["name"])
    elif action == "preferences":
        store.update_character_preferences(cid, data["preferences"])
    elif action == "export":
        return store.export_character(cid, version)
    elif action == "compare":
        return store.compare_characters_or_versions(cid, cid, version, data["other"], "as_is")
    elif action == "experiment":
        compare_support(store, cid, version, data["slot"], data["candidate"])
    elif action == "optimize":
        from .advisor import optimize
        cid, version, xml = store.get_version_xml(cid, version)
        analyze(store, cid, version, data.get("group"), knowledge_path)
        optimize(store, cid, version, xml, store.get_latest_measurement(cid, version, "as_is"))
    elif action == "analyze":
        analyze(store, cid, version, data.get("group"), knowledge_path)
    elif action != "list":
        raise ValueError("Nieznana operacja.")
    rows = store.list_characters(include_archived=True)
    cid = cid or store.get_active_character_id() or (rows[0]["character_id"] if rows else None)
    response = {"rows": rows}
    if cid:
        character = store.get_character(cid)
        _, version, xml = store.get_version_xml(cid, version)
        skills = parse_character_xml(xml)["skills"]
        character.pop("latest_measurement", None)
        character["history"] = store.history(cid, version)
        character["latest_recommendations"] = store.get_latest_recommendations(cid, version)
        response.update(character=character, version=version,
                        choice=skills["main_skill_ambiguity"],
                        resolved=skills["resolved_main_socket_group"],
                        measurement=store.get_latest_measurement(cid, version, "as_is"))
        rec = character["latest_recommendations"]
        if rec and rec["rankings"].get("kind") == "automatic" and response["measurement"]:
            from .advisor import matching_paths
            main = response["measurement"]["intelligence"]["skills"]["main_skill"]
            rec["rankings"]["paths"] = matching_paths(rec["rankings"]["paths"], main["skill_types"])
    return response


def compare_support(store, cid, version, slot, candidate):
    cid, version, xml = store.get_version_xml(cid, version)
    measurement = store.get_latest_measurement(cid, version, "as_is")
    if not measurement or not isinstance(candidate, str) or not candidate.strip():
        raise ValueError("Wykonaj analizę i wybierz support.")
    info = measurement["intelligence"]
    if slot not in {s["gem_index"] for s in info["skills"]["main_skill"]["active_supports"]}:
        raise ValueError("Wybierz aktywny support.")
    params = {"group": info["selected_group"], "slot": slot, "candidate": candidate}
    try:
        with TemporaryDirectory(dir=store.db_path.parent) as temp:
            path = Path(temp) / "copy.xml"
            path.write_bytes(xml.encode("utf-8"))
            comparison = run_support_optimization(
                PoB2Adapter(), path, "character_copy", socket_group=params["group"],
                slot_index=slot, candidate_names=[candidate], include_negative_controls=False,
                write_outputs=False, minimum_legal_swaps=1,
            )
    except (RuntimeError, ValueError) as error:
        store.record_experiment(cid, version, "support_swap", "as_is", "failed", params)
        raise ValueError("Nie udało się potwierdzić legalnej zamiany w PoB2.") from error
    summary = {k: comparison[k] for k in ("pob_commit", "target_slot", "winner", "outcomes")}
    winner = comparison["winner"]
    gain = winner["combined_dps_delta_pct"]
    suggestions = []
    if not winner["baseline_wins"] and gain is not None and gain > 0:
        suggestions.append({**params, "criterion": "CombinedDPS", "gain_pct": gain,
                            "mana_cost_change_pct": winner["mana_per_sec_delta_pct"],
                            "price": None})
    store.record_experiment(cid, version, "support_swap", "as_is", "completed", summary)
    store.save_recommendations(cid, version, "as_is", True, summary, suggestions)
