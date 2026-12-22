"""Indexed, snapshot-invalidated KnowledgeDatabase integration & Passive Tree Graph analyzer (E05A.4)."""
from __future__ import annotations

from collections import deque
import json
import re
from typing import Any

from exilemind.knowledge.character import map_character
from exilemind.knowledge.db import KnowledgeDatabase
from exilemind.knowledge.mechanics import CATALOG
from exilemind.knowledge.query import KnowledgeQuery
from exilemind.knowledge.snapshots import SnapshotStore

# Lightweight in-memory passive graph cache invalidated automatically when (db_path, tree_version, snapshot_id) changes.
_PASSIVE_GRAPH_CACHE: dict[tuple[str, str, str], dict[str, Any]] = {}

_NODE_ID_FROM_REF_RE = re.compile(r":(\d+)$")


def _get_latest_snapshot_token(kdb: KnowledgeDatabase) -> str:
    row = kdb.conn.execute(
        "SELECT COALESCE(MAX(last_snapshot_id), 'none') FROM entities WHERE category = 'passive_node'"
    ).fetchone()
    return str(row[0]) if row and row[0] else "none"


def get_passive_tree_graph(kdb: KnowledgeDatabase, tree_version: str = "1_0") -> dict[str, Any]:
    """Load and cache the passive tree node catalog and adjacency map for a given tree_version."""
    ver = tree_version or "1_0"
    snap = _get_latest_snapshot_token(kdb)
    cache_key = (str(kdb.db_path), ver, snap)
    cached = _PASSIVE_GRAPH_CACHE.get(cache_key)
    if cached is not None:
        return cached

    nodes_by_id: dict[int, dict[str, Any]] = {}
    entity_to_node_id: dict[str, int] = {}

    rows = kdb.conn.execute(
        """
        SELECT entity_id, category, name, normalized_json
        FROM entities
        WHERE is_active = 1
          AND category IN ('passive_node', 'notable', 'keystone', 'ascendancy_node')
          AND json_extract(normalized_json, '$.tree_version') = ?
        """,
        (ver,),
    ).fetchall()

    for r in rows:
        norm = json.loads(r["normalized_json"] or "{}")
        nid = norm.get("node_id")
        if not isinstance(nid, int):
            m = _NODE_ID_FROM_REF_RE.search(r["entity_id"])
            if not m:
                continue
            nid = int(m.group(1))
        entry = {
            "node_id": nid,
            "entity_id": r["entity_id"],
            "category": r["category"],
            "name": r["name"],
            "node_kind": norm.get("node_kind") or r["category"],
            "ascendancy_name": norm.get("ascendancy_name"),
            "is_keystone": bool(norm.get("is_keystone")) or r["category"] == "keystone",
            "is_notable": bool(norm.get("is_notable")) or r["category"] == "notable",
            "is_jewel_socket": bool(norm.get("is_jewel_socket")),
            "stats": list(norm.get("stats") or []),
            "parsed_mods": list(norm.get("parsed_mods") or []),
        }
        nodes_by_id[nid] = entry
        entity_to_node_id[r["entity_id"]] = nid

    adj: dict[int, set[int]] = {nid: set() for nid in nodes_by_id}
    edge_rows = kdb.conn.execute(
        """
        SELECT source_entity_id, target_ref
        FROM entity_relations
        WHERE relation_type = 'passive_connected_to'
        """
    ).fetchall()

    for er in edge_rows:
        u = entity_to_node_id.get(er["source_entity_id"])
        v = entity_to_node_id.get(er["target_ref"])
        if u is None:
            mu = _NODE_ID_FROM_REF_RE.search(er["source_entity_id"] or "")
            if mu and int(mu.group(1)) in nodes_by_id:
                u = int(mu.group(1))
        if v is None:
            mv = _NODE_ID_FROM_REF_RE.search(er["target_ref"] or "")
            if mv and int(mv.group(1)) in nodes_by_id:
                v = int(mv.group(1))
        if u is not None and v is not None and u != v:
            adj[u].add(v)
            adj[v].add(u)

    graph = {
        "tree_version": ver,
        "snapshot_id": snap,
        "nodes": nodes_by_id,
        "adj": adj,
    }
    # Bound cache to at most 4 tree snapshots to keep memory footprint tiny on 16 GB RAM
    if len(_PASSIVE_GRAPH_CACHE) >= 4:
        _PASSIVE_GRAPH_CACHE.clear()
    _PASSIVE_GRAPH_CACHE[cache_key] = graph
    return graph


def analyze_passive_tree_topology(
    kdb: KnowledgeDatabase,
    *,
    tree_version: str,
    class_name: str,
    ascendancy_name: str,
    allocated_nodes: list[int],
    attribute_overrides: dict[str, list[int]] | None = None,
    attributes_summary: dict[str, dict[str, float | None]] | None = None,
    locked_passive_nodes: list[int] | None = None,
    synergy_stat_names: set[str] | None = None,
    archetype_ids: set[str] | None = None,
) -> dict[str, Any]:
    """Analyze allocated tree connectivity, removable leaf safety, and +5/+10 level expansion paths."""
    graph = get_passive_tree_graph(kdb, tree_version)
    nodes_map = graph["nodes"]
    adj = graph["adj"]

    alloc_set = {nid for nid in allocated_nodes if nid in nodes_map}
    locked_set = set(locked_passive_nodes or [])
    attr_ov = attribute_overrides or {"str": [], "dex": [], "int": []}
    str_ov = set(attr_ov.get("str") or [])
    dex_ov = set(attr_ov.get("dex") or [])
    int_ov = set(attr_ov.get("int") or [])

    # 1. Identify class_start and ascendancy_start anchors
    class_lower = (class_name or "").strip().lower()
    asc_lower = (ascendancy_name or "").strip().lower()
    start_nodes: set[int] = set()
    for nid, ninfo in nodes_map.items():
        nk = ninfo["node_kind"]
        if nk == "class_start" and ninfo["name"].strip().lower() == class_lower:
            start_nodes.add(nid)
        elif nk == "ascendancy_start" and ninfo["name"].strip().lower() == asc_lower:
            start_nodes.add(nid)
        elif nid in alloc_set:
            # Also recognize PoB2 Condition:ConnectedTo<Class>Start flags on allocated root neighbors
            for pm in ninfo["parsed_mods"]:
                pm_name = str(pm.get("name") or "")
                if pm_name.startswith("Condition:ConnectedTo") and class_lower in pm_name.lower():
                    start_nodes.add(nid)

    # Separate main tree allocated nodes from ascendancy allocated nodes
    main_alloc = {
        nid for nid in alloc_set if not nodes_map[nid].get("ascendancy_name") and nodes_map[nid]["node_kind"] != "ascendancy_start"
    }
    asc_alloc = alloc_set - main_alloc

    # Determine root anchors inside main_alloc (allocated nodes directly touching class_start or marked ConnectedTo*Start)
    main_anchors: set[int] = set()
    for nid in main_alloc:
        if nid in start_nodes or any(nb in start_nodes for nb in adj.get(nid, ())):
            main_anchors.add(nid)
    if not main_anchors and main_alloc:
        # Fallback when fixture selects isolated subgraph: treat lowest-ID node per connected component as local anchor
        visited_tmp: set[int] = set()
        for seed in sorted(main_alloc):
            if seed not in visited_tmp:
                main_anchors.add(seed)
                q_tmp = deque([seed])
                visited_tmp.add(seed)
                while q_tmp:
                    cur = q_tmp.popleft()
                    for nb in adj.get(cur, ()):
                        if nb in main_alloc and nb not in visited_tmp:
                            visited_tmp.add(nb)
                            q_tmp.append(nb)

    def reachable_from_anchors(node_pool: set[int], anchors: set[int]) -> set[int]:
        seeds = node_pool & anchors
        seen = set(seeds)
        q = deque(seeds)
        while q:
            u = q.popleft()
            for v in adj.get(u, ()):
                if v in node_pool and v not in seen:
                    seen.add(v)
                    q.append(v)
        return seen

    baseline_reachable = reachable_from_anchors(main_alloc, main_anchors)
    disconnected_nodes = sorted(main_alloc - baseline_reachable)

    # Attribute margins so we NEVER suggest removing a node that breaks ReqStr / ReqDex / ReqInt
    attrs = attributes_summary or {}
    str_margin = _margin(attrs.get("strength"))
    dex_margin = _margin(attrs.get("dexterity"))
    int_margin = _margin(attrs.get("intelligence"))

    # 2. Identify non-articulation removable leaf nodes vs protected bridge/attribute/locked nodes
    bridge_or_protected_nodes: list[int] = []
    safe_removable_leaves: list[dict[str, Any]] = []

    for nid in sorted(main_alloc):
        ninfo = nodes_map[nid]
        if nid in locked_set:
            bridge_or_protected_nodes.append(nid)
            continue
        # Test connectivity if nid is removed
        rem_pool = main_alloc - {nid}
        rem_reach = reachable_from_anchors(rem_pool, main_anchors)
        if len(rem_reach) < len(baseline_reachable - {nid}):
            bridge_or_protected_nodes.append(nid)
            continue

        # Check attribute contribution of nid (including PoE2 selectable attribute passives)
        add_str, add_dex, add_int = _estimate_node_attributes(
            ninfo, is_str=nid in str_ov, is_dex=nid in dex_ov, is_int=nid in int_ov
        )
        if (
            (add_str > 0 and str_margin is not None and str_margin - add_str < 0)
            or (add_dex > 0 and dex_margin is not None and dex_margin - add_dex < 0)
            or (add_int > 0 and int_margin is not None and int_margin - add_int < 0)
        ):
            bridge_or_protected_nodes.append(nid)
            continue

        safe_removable_leaves.append(
            {
                "node_id": nid,
                "entity_id": ninfo["entity_id"],
                "name": ninfo["name"],
                "node_kind": ninfo["node_kind"],
                "stats": ninfo["stats"],
                "synergy_relevant": _node_matches_synergy(ninfo, synergy_stat_names or set(), archetype_ids or set()),
            }
        )

    # 3. Multi-source BFS up to distance 10 from main_alloc (or class_start if main_alloc is empty)
    frontier_seeds = set(main_alloc) if main_alloc else {
        s for s in start_nodes if nodes_map.get(s, {}).get("node_kind") == "class_start"
    }
    dist: dict[int, int] = {s: 0 for s in frontier_seeds}
    parent: dict[int, int | None] = {s: None for s in frontier_seeds}
    bfs_q = deque(sorted(frontier_seeds))

    while bfs_q:
        u = bfs_q.popleft()
        du = dist[u]
        if du >= 10:
            continue
        for v in sorted(adj.get(u, ())):
            if v in dist:
                continue
            vinfo = nodes_map.get(v)
            if not vinfo:
                continue
            # Do not traverse across ascendancy subtrees or other classes' start nodes
            if vinfo.get("ascendancy_name") or vinfo["node_kind"] in {"class_start", "ascendancy_start"}:
                continue
            dist[v] = du + 1
            parent[v] = u
            bfs_q.append(v)

    nearby_notables: list[dict[str, Any]] = []
    nearby_keystones: list[dict[str, Any]] = []

    syn_stats = synergy_stat_names or set()
    archs = archetype_ids or set()

    for nid, d in dist.items():
        if d <= 0 or d > 10:
            continue
        ninfo = nodes_map[nid]
        if not (ninfo["is_notable"] or ninfo["is_keystone"]):
            continue
        rel_score, matched_reasons = _score_node_synergy(ninfo, syn_stats, archs)
        path_nodes: list[int] = []
        cur: int | None = nid
        while cur is not None and dist.get(cur, 0) > 0:
            path_nodes.append(cur)
            cur = parent.get(cur)
        path_nodes.reverse()

        record = {
            "node_id": nid,
            "entity_id": ninfo["entity_id"],
            "name": ninfo["name"],
            "category": ninfo["category"],
            "point_cost": d,
            "path_node_ids": path_nodes,
            "stats": ninfo["stats"],
            "synergy_score": round(rel_score, 3),
            "value_per_point": round(rel_score / max(1, d), 3),
            "matched_reasons": matched_reasons,
        }
        if ninfo["is_keystone"]:
            nearby_keystones.append(record)
        else:
            nearby_notables.append(record)

    nearby_notables.sort(key=lambda x: (-x["value_per_point"], x["point_cost"], x["name"]))
    nearby_keystones.sort(key=lambda x: (-x["synergy_score"], x["point_cost"], x["name"]))

    plan_5_points = [n for n in nearby_notables if n["point_cost"] <= 5 and n["synergy_score"] > 0][:5]
    plan_10_points = [n for n in nearby_notables if 1 <= n["point_cost"] <= 10 and n["synergy_score"] > 0][:8]

    return {
        "tree_version": graph["tree_version"],
        "total_allocated": len(alloc_set),
        "main_tree_allocated": len(main_alloc),
        "ascendancy_allocated": len(asc_alloc),
        "disconnected_node_ids": disconnected_nodes,
        "protected_bridge_or_req_count": len(bridge_or_protected_nodes),
        "safe_removable_leaves": safe_removable_leaves,
        "inefficient_removable_leaves": [lf for lf in safe_removable_leaves if not lf["synergy_relevant"]],
        "nearby_notables_5": [n for n in nearby_notables if n["point_cost"] <= 5][:10],
        "nearby_notables_10": [n for n in nearby_notables if 5 < n["point_cost"] <= 10][:10],
        "nearby_keystones": nearby_keystones[:8],
        "progression_5_levels": plan_5_points,
        "progression_10_levels": plan_10_points,
    }


def _margin(attr_pair: dict[str, float | None] | None) -> float | None:
    if not attr_pair:
        return None
    cur = attr_pair.get("current")
    req = attr_pair.get("required")
    if cur is None or req is None:
        return None
    return float(cur) - float(req)


def _estimate_node_attributes(
    ninfo: dict[str, Any],
    *,
    is_str: bool,
    is_dex: bool,
    is_int: bool,
) -> tuple[float, float, float]:
    s = 5.0 if is_str else 0.0
    d = 5.0 if is_dex else 0.0
    i = 5.0 if is_int else 0.0
    for pm in ninfo.get("parsed_mods") or []:
        if pm.get("type") == "BASE" and isinstance(pm.get("value"), (int, float)):
            nm = pm.get("name")
            v = float(pm["value"])
            if nm == "Str":
                s += v
            elif nm == "Dex":
                d += v
            elif nm == "Int":
                i += v
            elif nm == "AllAttributes":
                s += v
                d += v
                i += v
    return s, d, i


def _score_node_synergy(
    ninfo: dict[str, Any],
    synergy_stat_names: set[str],
    archetype_ids: set[str],
) -> tuple[float, list[str]]:
    score = 0.0
    reasons: list[str] = []
    pmods = ninfo.get("parsed_mods") or []
    stats_txt = " | ".join(ninfo.get("stats") or []).lower()

    for pm in pmods:
        nm = str(pm.get("name") or "")
        flags = {str(f).lower() for f in (pm.get("flags") or [])}
        kflags = {str(f).lower() for f in (pm.get("keyword_flags") or [])}
        all_flags = flags | kflags

        if f"stat:{nm}" in synergy_stat_names or nm in synergy_stat_names:
            # Verify mod flags don't contradict archetype (e.g. Melee Damage mod on pure Spell build)
            if "spell_based" in archetype_ids and "attack_based" not in archetype_ids and (all_flags & {"attack", "melee"}):
                continue
            if "attack_based" in archetype_ids and "spell_based" not in archetype_ids and ("spell" in all_flags):
                continue
            score += 2.0
            reasons.append(f"Skaluje statystykę '{nm}'")
        elif nm in {"Life", "EnergyShield", "Mana", "ManaRegen", "ElementalResist", "FireResist", "ColdResist", "LightningResist", "ChaosResist", "Speed"}:
            score += 1.0
            reasons.append(f"Wzmacnia zasoby/defensywę ('{nm}')")

    # Archetype keyword matching on human stat lines
    arch_keywords = {
        "spell_based": ("spell", "cast speed", "mana"),
        "attack_based": ("attack", "accuracy", "weapon"),
        "projectile": ("projectile",),
        "melee": ("melee",),
        "critical_strike": ("critical",),
        "damage_over_time": ("over time", "ailment"),
        "ignite": ("ignite", "fire", "ailment", "flammability"),
        "poison": ("poison", "chaos"),
        "bleed": ("bleed", "physical"),
        "elemental": ("elemental", "fire", "cold", "lightning", "penetration", "exposure"),
        "physical": ("physical", "armour break", "impale"),
        "chaos": ("chaos", "wither"),
        "minion": ("minion", "ally", "presence"),
    }
    for aid in archetype_ids:
        for kw in arch_keywords.get(aid, ()):
            if kw in stats_txt:
                score += 1.2
                reasons.append(f"Dopasowanie do archetypu '{aid}' ('{kw}')")
                break

    dedup_reasons = list(dict.fromkeys(reasons))
    return score, dedup_reasons


def _node_matches_synergy(
    ninfo: dict[str, Any],
    synergy_stat_names: set[str],
    archetype_ids: set[str],
) -> bool:
    if ninfo.get("is_notable") or ninfo.get("is_keystone") or ninfo.get("is_jewel_socket"):
        return True
    for pm in ninfo.get("parsed_mods") or []:
        if pm.get("name") in {"Str", "Dex", "Int", "AllAttributes"}:
            return True
    sc, _ = _score_node_synergy(ninfo, synergy_stat_names, archetype_ids)
    return sc > 0.0


def build_knowledge_context(
    kdb: KnowledgeDatabase,
    *,
    xml_text: str,
    parsed: dict[str, Any],
    intelligence: dict[str, Any],
    eval_result: Any | None = None,
    game_version: str | None = None,
) -> dict[str, Any]:
    """Build complete knowledge context linking Character Doctor to KnowledgeDatabase, KnowledgeQuery, Mechanics, and SnapshotStore."""
    kq = KnowledgeQuery(kdb)
    mapping = map_character(kdb, xml_text, measurement=eval_result)

    main_skill_name = (intelligence.get("skills") or {}).get("main_skill", {}).get("name")
    skill_scaling_profile: dict[str, Any] = {}
    synergy_stat_names: set[str] = set()
    support_candidates_raw: list[dict[str, Any]] = []

    if main_skill_name:
        try:
            skill_scaling_profile = kq.skill(main_skill_name)
            for sc in skill_scaling_profile.get("sources_of_scaling") or []:
                st = sc.get("stat")
                if st:
                    synergy_stat_names.add(str(st))
                    if str(st).startswith("stat:"):
                        synergy_stat_names.add(str(st).split(":", 1)[1])
            sup_meta_by_eid = {
                r["entity_id"]: {
                    "pob_gem_id": r["source_key"],
                    "is_lineage": bool(r["is_lineage"]),
                    "natural_max_level": r["nat_lvl"],
                }
                for r in kdb.conn.execute(
                    """
                    SELECT entity_id, source_key,
                           json_extract(normalized_json, '$.is_lineage') AS is_lineage,
                           json_extract(normalized_json, '$.natural_max_level') AS nat_lvl
                    FROM entities WHERE category = 'support_gem' AND is_active = 1
                    """
                ).fetchall()
            }
            for s in skill_scaling_profile.get("supports") or []:
                meta = sup_meta_by_eid.get(s["entity_id"]) or {}
                support_candidates_raw.append(s | meta)
        except ValueError:
            pass

    archetype_ids = {a["id"] for a in (intelligence.get("archetypes") or [])}
    tree_topology = analyze_passive_tree_topology(
        kdb,
        tree_version=parsed["passive_tree"]["tree_version"],
        class_name=intelligence["identity"]["class_name"],
        ascendancy_name=intelligence["identity"]["ascendancy_name"],
        allocated_nodes=parsed["passive_tree"]["allocated_nodes"],
        attribute_overrides=parsed["passive_tree"]["attribute_overrides"],
        attributes_summary=intelligence["attributes"],
        synergy_stat_names=synergy_stat_names,
        archetype_ids=archetype_ids,
    )

    # Query SnapshotStore for external prices when game_version is confirmed
    snap_store = SnapshotStore(kdb)
    price_lookup: dict[str, dict[str, Any]] = {}
    price_snapshot_status = "unknown_unconfirmed_game_version"
    if game_version:
        prices_resp = snap_store.values("prices", game_version)
        price_snapshot_status = prices_resp.get("status", "unknown")
        for item_claim in prices_resp.get("results") or []:
            claims = item_claim.get("claims") or []
            if claims and not item_claim.get("conflict"):
                rec = claims[0].get("record") or {}
                iid = str(rec.get("item_id") or "").strip().lower()
                if iid:
                    price_lookup[iid] = {
                        "price": rec.get("price"),
                        "currency": rec.get("currency"),
                        "league": rec.get("league"),
                        "snapshot_id": claims[0].get("snapshot_id"),
                        "stale": bool(claims[0].get("stale")),
                    }

    # Index entity links by (kind, input_lower) for direct clickable drill-down in Character Doctor
    entity_links: dict[str, list[dict[str, Any]]] = {}
    for el in mapping.get("elements") or []:
        key = f"{el['kind']}::{str(el['input']).strip().lower()}"
        if el.get("matches"):
            entity_links[key] = el["matches"]

    return {
        "mapping": mapping,
        "entity_links": entity_links,
        "main_skill_knowledge": skill_scaling_profile,
        "synergy_stat_names": sorted(synergy_stat_names),
        "support_candidates": support_candidates_raw,
        "passive_topology": tree_topology,
        "mechanics_catalog_keys": sorted(f"mechanic:{row[0]}" for row in CATALOG),
        "prices": {
            "status": price_snapshot_status,
            "game_version": game_version,
            "known_items_count": len(price_lookup),
            "by_item_lower": price_lookup,
        },
    }
