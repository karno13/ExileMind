"""Evidence-preserving queries over the active E04A graph."""
from __future__ import annotations

from collections import Counter, deque
import json
import re

GAPS = ("partial", "unparsed_in_pob2", "legacy_carryover")
PROVIDERS = ("affects_stat", "grants_stat")
ALIASES = {
    "requires_attribute": "requires", "activates_on_condition": "requires",
    "grants_skill": "enables", "has_resource_cost": "consumes",
}
ACTIVATION = {"triggers", "generates", "consumes", "enables", "applies"}
PASSIVES = {"passive_node", "notable", "keystone"}
DAMAGE_TYPES = ("Physical", "Fire", "Cold", "Lightning", "Chaos")
DAMAGE_EFFECT = re.compile(
    r"(" + "|".join(DAMAGE_TYPES) + r")Damage(ConvertTo|GainAs)(" + "|".join(DAMAGE_TYPES) + r")"
)


def gap_reason(row, data):
    if row["completeness_status"] == "legacy_carryover":
        return "legacy_poe1"
    if data.get("on_tree_1_0") is False:
        return "keystone_outside_current_tree"
    if data.get("pob2_unknown_stat"):
        return "passive_unknown_stat"
    if data.get("pob2_partial_extra_stat"):
        return "passive_extra_text"
    return {
        "active_skill_gem": "skill_stat_map_gap", "spirit_gem": "skill_stat_map_gap",
        "support_gem": "skill_stat_map_gap", "granted_skill": "skill_stat_map_gap",
        "base_item": "base_implicit_parser_gap", "charm": "charm_implicit_parser_gap",
        "rune": "socket_modifier_parser_gap", "item_modifier": "affix_parser_gap",
        "unique_item": "unique_modifier_parser_gap", "stat_mapping": "no_flat_stat_target",
        "trigger": "trigger_model_incomplete",
    }.get(row["category"], "unknown")


def quality(db, *, include_records=False):
    totals = Counter()
    groups = Counter()
    records = []
    for row in db.conn.execute("""
        SELECT entity_id,name,category,completeness_status,source_id,normalized_json
        FROM entities WHERE is_active=1
    """):
        status = row["completeness_status"]
        totals[status] += 1
        if status in GAPS:
            reason = gap_reason(row, json.loads(row["normalized_json"]))
            groups[(status, row["category"], reason)] += 1
            if include_records:
                records.append({k: row[k] for k in row.keys() if k != "normalized_json"} |
                               {"reason": reason})
    relations = dict(map(tuple, db.conn.execute("""
        SELECT r.origin_kind,count(*) FROM entity_relations r
        JOIN entities e ON e.entity_id=r.source_entity_id AND e.is_active=1
        GROUP BY r.origin_kind
    """)))
    return {
        "entities": sum(totals.values()), "by_status": dict(totals), "relations": relations,
        "unresolved": sum(groups.values()),
        "groups": [{"status": s, "category": c, "reason": r, "count": n}
                   for (s, c, r), n in sorted(groups.items())],
        **({"records": sorted(records, key=lambda row: row["entity_id"])} if include_records else {}),
    }


def type_matches(expression, types):
    """Evaluate the postfix/implicit OR syntax in CalcTools.lua."""
    stack = []
    for token in expression:
        if token == "NOT":
            if not stack:
                return None
            stack[-1] = not stack[-1]
        elif token in {"AND", "OR"}:
            if len(stack) < 2:
                return None
            other = stack.pop()
            stack[-1] = (stack[-1] and other) if token == "AND" else (stack[-1] or other)
        else:
            stack.append(token in types)
    return any(stack)


class KnowledgeQuery:
    def __init__(self, db):
        self.db = db
        self.conn = db.conn

    def entity(self, identifier, *, active_skill=False):
        exact = self.conn.execute(
            "SELECT * FROM entities WHERE entity_id=? AND is_active=1", (identifier,)
        ).fetchone()
        if exact and (not active_skill or exact["category"] in {"active_skill_gem", "spirit_gem", "granted_skill"}):
            return dict(exact)
        rows = self.conn.execute("""
            SELECT * FROM entities WHERE is_active=1
            AND (source_key=? OR lower(name)=lower(?))
            AND (?=0 OR category IN ('active_skill_gem','spirit_gem'))
            ORDER BY entity_id LIMIT 2
        """, (identifier, identifier, int(active_skill))).fetchall()
        if len(rows) != 1:
            raise ValueError(f"{'Ambiguous' if rows else 'Unknown'} entity: {identifier}")
        return dict(rows[0])

    def edges(self, ref, direction="both", limit=80):
        if direction not in {"both", "out", "in"}:
            raise ValueError("Invalid edge direction")
        limit = max(1, min(int(limit), 500))
        predicates = {"out": "r.source_entity_id=?", "in": "(r.target_ref=? OR r.target_entity_id=?)"}
        filters = [predicates[k] for k in ("out", "in") if direction in (k, "both")]
        rows = self.conn.execute(f"""
            SELECT r.*,e.category,e.name,e.pob_commit FROM entity_relations r
            JOIN entities e ON e.entity_id=r.source_entity_id AND e.is_active=1
            LEFT JOIN entities t ON t.entity_id=r.target_entity_id
            WHERE ({" OR ".join(filters)}) AND (t.entity_id IS NULL OR t.is_active=1)
            ORDER BY r.origin_kind,r.relation_id LIMIT ?
        """, (*([ref] * sum(f.count("?") for f in filters)), limit)).fetchall()
        return [self._edge(row) for row in rows]

    @staticmethod
    def _edge(row):
        details = json.loads(row["details_json"])
        kind = ALIASES.get(row["relation_type"], row["relation_type"])
        if kind == "consumes" and row["target_ref"].lower() == "cost_type:spirit":
            kind = "reserves" if "spiritReservationFlat" in row["evidence_source"] and row["origin_kind"] == "direct" else "has_resource_cost"
        stat = row["target_ref"].removeprefix("stat:")
        if row["relation_type"] in PROVIDERS and row["target_ref"].startswith("stat:"):
            if stat in {"CannotIgnite", "CannotShock", "CannotFreeze", "CannotPoison", "CannotBleed", "CannotStun"}:
                kind = "prevents"
            elif stat in {"EnergyGenerated", "EnergyGeneratedFromSkill"}:
                kind = "generates"
            elif stat == "TriggeredSkillMod":
                kind = "triggers"
            elif stat in {"Armour", "PhysicalDamageReduction", "FireResist", "ColdResist", "LightningResist", "ChaosResist"}:
                kind = "mitigates"
            elif stat in {"FireExposure", "ColdExposure", "LightningExposure"}:
                kind = "applies"
        match = DAMAGE_EFFECT.fullmatch(row["target_ref"].removeprefix("stat:"))
        if match and row["relation_type"] in PROVIDERS:
            src, operation, dst = match.groups()
            kind = "converts_to" if operation == "ConvertTo" else "gains_as_extra"
            details |= {"from_damage_type": src, "to_damage_type": dst}
        return {
            "from": row["source_entity_id"], "to": row["target_entity_id"] or row["target_ref"],
            "type": kind, "structural_type": row["relation_type"], "details": details,
            "source": row["evidence_source"], "version": row["pob_commit"],
            "status": "data" if row["origin_kind"] == "direct" else "hypothesis",
            "confidence": row["confidence"], "name": row["name"], "category": row["category"],
        }

    def paths(self, start, target=None, *, depth=3, budget=250, activation_only=False):
        if not 1 <= depth <= 5 or not 1 <= budget <= 1000:
            raise ValueError("depth must be 1..5 and budget 1..1000")
        queue = deque([(start, (start,), [])])
        results = []
        scanned = 0
        truncated = False
        while queue and scanned < budget and len(results) < 30:
            node, visited, path = queue.popleft()
            if len(path) == depth:
                continue
            edges = self.edges(node, "out" if activation_only else "both", 81)
            truncated |= len(edges) == 81
            for edge in edges[:80]:
                if scanned >= budget:
                    truncated = True
                    break
                scanned += 1
                if activation_only and edge["type"] not in ACTIVATION:
                    continue
                forward = edge["from"] == node
                other = edge["to"] if forward else edge["from"]
                step = path + [edge | {"direction": "forward" if forward else "reverse"}]
                if activation_only and other == start and len(step) >= 2:
                    results.append(step)
                elif other not in visited:
                    if not activation_only and (target is None or other == target):
                        results.append(step)
                    if other != target:
                        queue.append((other, (*visited, other), step))
                if len(results) == 30:
                    truncated = True
                    break
        return {"paths": results, "status": "hypothesis" if results else "unknown",
                "truncated": truncated or bool(queue), "edges_examined": scanned}

    def sources(self, stat, *, limit=100):
        ref = stat if stat.startswith("stat:") else "stat:" + stat
        limit = max(1, min(int(limit), 500))
        rows = self.conn.execute("""
            SELECT r.*,e.name,e.category,e.pob_commit FROM entity_relations r
            JOIN entities e ON e.entity_id=r.source_entity_id AND e.is_active=1
            WHERE target_ref=? AND relation_type IN ('affects_stat','grants_stat')
            ORDER BY origin_kind,source_entity_id LIMIT ?
        """, (ref, limit + 1)).fetchall()
        return {"stat": ref, "results": [self._edge(row) for row in rows[:limit]],
                "truncated": len(rows) > limit}

    def support_candidates(self, skill):
        data = json.loads(skill["normalized_json"])
        types = set(data.get("skill_types") or [])
        candidates = []
        for row in self.conn.execute("""
            SELECT entity_id,name,source_id,pob_commit,normalized_json,completeness_status
            FROM entities WHERE category='support_gem' AND is_active=1 ORDER BY name,entity_id
        """):
            support = json.loads(row["normalized_json"])
            required = support.get("require_skill_types") or []
            excluded = support.get("exclude_skill_types") or []
            req_result = type_matches(required, types) if required else True
            exc_result = type_matches(excluded, types)
            if not types or req_result is None or exc_result is None:
                status = "unknown"
            elif exc_result or not req_result:
                status = "type_filter_rejected"
            else:
                status = "hypothesis"
            candidates.append({k: row[k] for k in row.keys() if k != "normalized_json"} |
                              {"status": status, "require": required, "exclude": excluded,
                               "family": support.get("gem_family"),
                               "source": row["source_id"] + " + src/Modules/CalcTools.lua",
                               "reason": "Static skill type filter. Actor, minion, skill instance, "
                                         "weapon, gem family and requirements need a build check."})
        return candidates

    def skill(self, identifier, *, stat_limit=24):
        skill = self.entity(identifier, active_skill=True)
        edges = self.edges(skill["entity_id"], "out", 500)
        types = {e["to"].split(":")[-1] for e in edges
                 if e["structural_type"] == "deals_damage_type"}
        stats = {"Damage"}
        stats.update(t.title() + "Damage" for t in types)
        skill_types = {e["to"].removeprefix("skill_type:") for e in edges if e["to"].startswith("skill_type:")}
        if skill_types & {"Spell", "Attack"}:
            stats.update(("Speed", "CritChance", "CritMultiplier"))
        if types & {"fire", "cold", "lightning"}:
            stats.add("ElementalDamage")
        stats.update(e["to"].removeprefix("stat:") for e in edges
                     if e["to"].startswith("stat:") and any(
                         variant["details"].get("mod_type") in {"BASE", "INC", "MORE"}
                         for variant in e["details"].get("alternatives", [{"details": e["details"]}])
                     ))
        stats.discard("SkillData")
        references = [self.sources(stat, limit=500) for stat in sorted(stats)[:stat_limit]]
        options = [e | {"status": "hypothesis", "candidate_relation": "benefits_from", "reason": "Shared stat or damage type. Applicability unknown."}
                   for item in references for e in item["results"] if e["from"] != skill["entity_id"]]
        supports = self.support_candidates(skill)
        return {
            "entity_id": skill["entity_id"], "sources_of_scaling": [r | {"candidate_relation": "scales_with", "status": "hypothesis", "reason": "Skill type, damage component or mapped stat. Check tags and actor context."} for r in references],
            "supports": [s for s in supports if s["status"] != "type_filter_rejected"],
            "conflicts": [s for s in supports if s["status"] == "type_filter_rejected"],
            "uniques": [e for e in options if e["category"] == "unique_item"],
            "passives": [e for e in options if e["category"] in PASSIVES],
            "conditions": [e for e in edges if e["type"] in {"requires", "restricts_mechanic", "consumes", "has_resource_cost", "reserves"}],
            "status": "hypothesis", "truncated": len(stats) > stat_limit or any(r["truncated"] for r in references),
        }

    def explain(self, first, second):
        a, b = self.entity(first), self.entity(second)
        edges_a, edges_b = (self.edges(row["entity_id"], "out", 500) for row in (a, b))
        by_stat = {e["to"]: e for e in edges_a if e["to"].startswith("stat:") and e["structural_type"] in PROVIDERS}
        shared = [[by_stat[e["to"]], e] for e in edges_b
                  if e["to"] in by_stat and e["structural_type"] in PROVIDERS]
        family_a = {e["to"]: e for e in edges_a if e["to"].startswith("unique_gem_family:")}
        conflicts = [{"type": "conflicts_with", "status": "data",
                      "reason": "Same family subject to the one-per-character restriction.",
                      "evidence": [family_a[e["to"]], e]} for e in edges_b if e["to"] in family_a]
        return self.paths(a["entity_id"], b["entity_id"]) | {
            "shared_scaling_candidates": shared, "conflicts": conflicts,
        }
