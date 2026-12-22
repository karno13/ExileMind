-- ExileMind Knowledge Base Extractor for PathOfBuilding-PoE2 (Stage E04A).
-- Executed via exilemind/lua_host.py outside vendor/pob2 (zero modifications to upstream).
-- Boots HeadlessWrapper.lua once and streams structured JSON / JSONL dumps of all PoB2 domains.

local t0_boot = os.clock()

local function log_stderr(...)
	local parts = {}
	local n = select("#", ...)
	for i = 1, n do
		parts[i] = tostring(select(i, ...))
	end
	io.stderr:write(table.concat(parts, "\t") .. "\n")
	io.stderr:flush()
end

_G.print = log_stderr

local runtime_dir = EXILEMIND_RUNTIME_DIR or "../runtime"
package.path = runtime_dir .. "/lua/?.lua;" .. runtime_dir .. "/lua/?/init.lua;./?.lua;" .. package.path
package.cpath = runtime_dir .. "/?.dll;./?.dll;" .. package.cpath
_G.arg = {}

local dkjson = require("dkjson")
local utf8_ok, luautf8 = pcall(require, "lua-utf8")

local function strip_colors(s)
	if type(s) ~= "string" then
		return ""
	end
	return (s:gsub("%^x%x%x%x%x%x%x", ""):gsub("%^%d", ""))
end

local function safe_num(v)
	if type(v) ~= "number" then
		return nil
	end
	if v ~= v or v == math.huge or v == -math.huge then
		return nil
	end
	return v
end

local function read_file(path)
	local f, err = io.open(path, "rb")
	if not f then
		return nil, err
	end
	local content = f:read("*a")
	f:close()
	return content, nil
end

local function write_json_file(path, payload)
	local f, err = io.open(path, "wb")
	if not f then
		error("Cannot open output file " .. tostring(path) .. ": " .. tostring(err))
	end
	f:write(dkjson.encode(payload, { indent = false }))
	f:close()
end

io.read = function(...)
	error("HEADLESS_PROMPT_ABORT_DURING_KNOWLEDGE_DUMP")
end

local boot_ok, boot_err = pcall(function()
	dofile("HeadlessWrapper.lua")
end)
_G.ConPrintf = function(...) end

if not boot_ok then
	write_json_file(EXILEMIND_RESPONSE_PATH, {
		status = "error",
		error_message = "HeadlessWrapper boot failed: " .. strip_colors(tostring(boot_err)),
	})
	return
end

local boot_ms = (os.clock() - t0_boot) * 1000.0
local t0_dump = os.clock()

local req_raw, req_err = read_file(EXILEMIND_REQUEST_PATH)
if not req_raw then
	write_json_file(EXILEMIND_RESPONSE_PATH, {
		status = "error",
		error_message = "Cannot read request JSON: " .. tostring(req_err),
	})
	return
end
local request = dkjson.decode(req_raw, 1, nil) or {}
local out_dir = tostring(request.output_dir or ".")

local function sorted_keys(tbl)
	local keys = {}
	if type(tbl) ~= "table" then
		return keys
	end
	for k, _ in pairs(tbl) do
		if type(k) == "string" or type(k) == "number" then
			table.insert(keys, k)
		end
	end
	table.sort(keys, function(a, b)
		return tostring(a) < tostring(b)
	end)
	return keys
end

local function sanitize_value(v, depth)
	depth = depth or 0
	if depth > 10 then
		return "[max_depth]"
	end
	local tv = type(v)
	if tv == "nil" then
		return nil
	elseif tv == "boolean" then
		return v
	elseif tv == "string" then
		return strip_colors(v)
	elseif tv == "number" then
		return safe_num(v)
	elseif tv == "table" then
		local is_arr = true
		local count = 0
		local max_idx = 0
		for k, _ in pairs(v) do
			count = count + 1
			if type(k) ~= "number" or k < 1 or math.floor(k) ~= k then
				is_arr = false
			elseif k > max_idx then
				max_idx = k
			end
		end
		if count == 0 then
			return {}
		end
		if is_arr and max_idx <= count * 2 and max_idx <= 200 then
			local arr = {}
			for i = 1, max_idx do
				arr[i] = sanitize_value(v[i], depth + 1)
			end
			return arr
		end
		local obj = {}
		for _, k in ipairs(sorted_keys(v)) do
			if tostring(k):sub(1, 1) ~= "_" then
				local sv = sanitize_value(v[k], depth + 1)
				if sv ~= nil then
					obj[tostring(k)] = sv
				end
			end
		end
		return obj
	end
	return nil
end

-- Build deterministic flag decoders
local mod_flag_list = {}
for name, bitval in pairs(ModFlag or {}) do
	if name ~= "SourceMask" and name ~= "WeaponMask" and type(bitval) == "number" then
		table.insert(mod_flag_list, { name = name, bit = bitval })
	end
end
table.sort(mod_flag_list, function(a, b) return a.name < b.name end)

local kw_flag_list = {}
for name, bitval in pairs(KeywordFlag or {}) do
	if name ~= "MatchAll" and type(bitval) == "number" then
		table.insert(kw_flag_list, { name = name, bit = bitval })
	end
end
table.sort(kw_flag_list, function(a, b) return a.name < b.name end)

local function decode_mod_flags(val)
	if type(val) ~= "number" or val == 0 then
		return {}
	end
	local res = {}
	for _, entry in ipairs(mod_flag_list) do
		if AND64(val, entry.bit) ~= 0 then
			table.insert(res, entry.name)
		end
	end
	return res
end

local function decode_kw_flags(val)
	if type(val) ~= "number" or val == 0 then
		return {}
	end
	local res = {}
	for _, entry in ipairs(kw_flag_list) do
		if AND64(val, entry.bit) ~= 0 then
			table.insert(res, entry.name)
		end
	end
	return res
end

local skill_type_id_to_name = {}
for name, id in pairs(SkillType or {}) do
	if type(id) == "number" then
		if not skill_type_id_to_name[id] or #name < #skill_type_id_to_name[id] then
			skill_type_id_to_name[id] = name
		end
	end
end

local function serialize_mod(m)
	if type(m) ~= "table" or not m.name then
		return nil
	end
	local val_out = nil
	if type(m.value) == "number" then
		val_out = safe_num(m.value)
	elseif type(m.value) == "boolean" or type(m.value) == "string" then
		val_out = m.value
	elseif type(m.value) == "table" then
		if m.value.mod and type(m.value.mod) == "table" then
			val_out = {
				nested_mod_name = tostring(m.value.mod.name or ""),
				nested_mod_type = tostring(m.value.mod.type or ""),
				nested_mod_value = sanitize_value(m.value.mod.value, 2),
			}
		elseif m.value.key then
			val_out = { key = tostring(m.value.key), value = sanitize_value(m.value.value, 2) }
		else
			val_out = sanitize_value(m.value, 2)
		end
	end

	local tags = {}
	for _, tag in ipairs(m) do
		if type(tag) == "table" and tag.type then
			local entry = { type = tostring(tag.type) }
			if tag.var then entry.var = tostring(tag.var) end
			if type(tag.varList) == "table" then entry.var_list = sanitize_value(tag.varList, 2) end
			if tag.stat then entry.stat = tostring(tag.stat) end
			if tag.actor then entry.actor = tostring(tag.actor) end
			if tag.effectType then entry.effect_type = tostring(tag.effectType) end
			if tag.effectName then entry.effect_name = tostring(tag.effectName) end
			if tag.skillType then
				entry.skill_type = skill_type_id_to_name[tag.skillType] or tostring(tag.skillType)
			end
			if tag.neg ~= nil then entry.neg = tag.neg and true or false end
			if tag.div then entry.div = safe_num(tag.div) end
			if tag.limit then entry.limit = safe_num(tag.limit) end
			table.insert(tags, entry)
		end
	end

	return {
		name = tostring(m.name),
		type = tostring(m.type or ""),
		value = val_out,
		flags = decode_mod_flags(m.flags or 0),
		keyword_flags = decode_kw_flags(m.keywordFlags or 0),
		tags = tags,
	}
end

local function parse_line_mods(line)
	if type(line) ~= "string" or #line == 0 or not modLib or not itemLib then
		return {}, "empty_or_no_parser"
	end
	local clean = strip_colors(line)
	local ranged = itemLib.applyRange(clean, 0.5)
	local ok, list, extra = pcall(modLib.parseMod, ranged)
	if not ok or not list then
		return {}, tostring(extra or "unrecognized")
	end
	local out = {}
	for _, m in ipairs(list) do
		local sm = serialize_mod(m)
		if sm then
			table.insert(out, sm)
		end
	end
	local extra_str = (extra ~= nil and tostring(extra) ~= "") and strip_colors(tostring(extra)) or nil
	return out, extra_str
end

local counts = {}

-- 1. Build exact file provenance maps for skills and itemBases
local skill_file_list = { "act_str", "act_dex", "act_int", "other", "minion", "spectre", "sup_str", "sup_dex", "sup_int" }
local skill_source_map = {}
do
	local noop = function(...) return {} end
	for _, st in ipairs(skill_file_list) do
		local tmp = {}
		local ok_load, loader = pcall(LoadModule, "Data/Skills/" .. st)
		if ok_load and type(loader) == "function" then
			pcall(loader, tmp, noop, noop, noop)
			for sid, _ in pairs(tmp) do
				skill_source_map[sid] = "src/Data/Skills/" .. st .. ".lua"
			end
		end
	end
end

local item_type_files = {
	"axe", "bow", "claw", "coin", "crossbow", "dagger", "fishing", "flail", "focus",
	"mace", "spear", "staff", "sceptre", "sword", "talisman", "wand", "body", "gloves",
	"helmet", "boots", "shield", "quiver", "amulet", "ring", "belt", "jewel", "flask",
	"incursionlimb", "traptool",
}
local base_source_map = {}
do
	for _, it in ipairs(item_type_files) do
		local tmp = {}
		local ok_load, loader = pcall(LoadModule, "Data/Bases/" .. it)
		if ok_load and type(loader) == "function" then
			pcall(loader, tmp)
			for bid, _ in pairs(tmp) do
				base_source_map[bid] = "src/Data/Bases/" .. it .. ".lua"
			end
		end
	end
end

-- 2. meta.json
do
	local costs_out = {}
	for i, c in ipairs(data.costs or {}) do
		table.insert(costs_out, {
			index = i,
			resource = c.Resource,
			stat = c.Stat,
			resource_string = c.ResourceString,
			divisor = c.Divisor,
		})
	end

	local monster_levels = { 1, 15, 30, 50, 65, 75, 80, 85 }
	local monster_sample = {}
	for _, lv in ipairs(monster_levels) do
		monster_sample[tostring(lv)] = {
			life = data.monsterLifeTable and data.monsterLifeTable[lv] or nil,
			damage = data.monsterDamageTable and safe_num(data.monsterDamageTable[lv]) or nil,
			armour = data.monsterArmourTable and data.monsterArmourTable[lv] or nil,
			evasion = data.monsterEvasionTable and data.monsterEvasionTable[lv] or nil,
			accuracy = data.monsterAccuracyTable and data.monsterAccuracyTable[lv] or nil,
			ailment_threshold = data.monsterAilmentThresholdTable and data.monsterAilmentThresholdTable[lv] or nil,
			poise_threshold = data.monsterPoiseThresholdTable and data.monsterPoiseThresholdTable[lv] or nil,
		}
	end

	local pantheons = LoadModule("Data/Pantheons") or {}
	local cluster = LoadModule("Data/ClusterJewels") or {}
	local power_stats = {}
	for _, ps in ipairs(data.powerStatList or {}) do
		if ps.stat then
			table.insert(power_stats, {
				stat = tostring(ps.stat),
				label = strip_colors(tostring(ps.label or ps.stat)),
				requires_ehp = ps.requiresEHP and true or false,
			})
		end
	end

	write_json_file(out_dir .. "/meta.json", {
		engine = {
			luajit_version = (jit and jit.version) or _VERSION,
			luajit_arch = (jit and jit.arch) or "unknown",
			lua_utf8_loaded = utf8_ok and (type(luautf8) == "table"),
			pob_version = (launch and launch.versionNumber) or "unknown",
			live_target_version = tostring(liveTargetVersion or "unknown"),
			latest_tree_version = tostring(latestTreeVersion or "unknown"),
		},
		keystones = sanitize_value(data.keystones or {}),
		ailment_types = sanitize_value(data.ailmentTypeList or {}),
		non_damaging_ailments = sanitize_value(data.nonDamagingAilment or {}),
		buildup_types = sanitize_value(data.buildupTypes or {}),
		default_ailment_damage_types = sanitize_value(data.defaultAilmentDamageTypes or {}),
		curse_priority = sanitize_value(data.cursePriority or {}),
		costs = costs_out,
		jewel_radii = sanitize_value(data.jewelRadii and data.jewelRadii["0_1"] or {}),
		weapon_types = sanitize_value(data.weaponTypeInfo or {}),
		unarmed_weapon_data = sanitize_value(data.unarmedWeaponData or {}),
		misc = sanitize_value(data.misc or {}),
		game_constants = sanitize_value(data.gameConstants or {}),
		character_constants = sanitize_value(data.characterConstants or {}),
		monster_constants = sanitize_value(data.monsterConstants or {}),
		monster_scaling = monster_sample,
		pantheons = sanitize_value(pantheons),
		cluster_jewels = sanitize_value(cluster.jewels or {}),
		power_stats = power_stats,
		rune_influences = sanitize_value(data.runeInfluences or {}),
	})
end

-- 3. skills.jsonl
do
	local f = assert(io.open(out_dir .. "/skills.jsonl", "wb"))
	local n = 0
	for _, sid in ipairs(sorted_keys(data.skills)) do
		local ge = data.skills[sid]
		local st_names = {}
		for st_id, enabled in pairs(ge.skillTypes or {}) do
			if enabled then
				table.insert(st_names, skill_type_id_to_name[st_id] or tostring(st_id))
			end
		end
		table.sort(st_names)

		local function map_st_array(arr)
			local res = {}
			for _, st_id in ipairs(arr or {}) do
				table.insert(res, skill_type_id_to_name[st_id] or tostring(st_id))
			end
			return res
		end

		local lvl_keys = {}
		for k, _ in pairs(ge.levels or {}) do
			if type(k) == "number" then
				table.insert(lvl_keys, k)
			end
		end
		table.sort(lvl_keys)
		local first_lv = lvl_keys[1] and ge.levels[lvl_keys[1]] or nil
		local ref_lv_idx = (ge.levels and ge.levels[20] and 20) or lvl_keys[#lvl_keys]
		local ref_lv = ref_lv_idx and ge.levels[ref_lv_idx] or nil

		local q_stats = {}
		for _, qs in ipairs(ge.qualityStats or {}) do
			if type(qs) == "table" and qs[1] then
				table.insert(q_stats, { stat = tostring(qs[1]), per_quality = safe_num(qs[2]) })
			end
		end

		local stat_sets_out = {}
		local unmapped_stats = {}
		local mapped_mods = {}
		local seen_unmapped = {}

		for ss_idx, ss in ipairs(ge.statSets or {}) do
			local bflags = {}
			for fk, fv in pairs(ss.baseFlags or {}) do
				if fv then table.insert(bflags, tostring(fk)) end
			end
			table.sort(bflags)

			local cstats = {}
			local all_stat_names = {}
			local seen_stat_name = {}
			for _, cs in ipairs(ss.constantStats or {}) do
				if type(cs) == "table" and cs[1] then
					local sname = tostring(cs[1])
					table.insert(cstats, { stat = sname, value = safe_num(cs[2]) })
					if not seen_stat_name[sname] then
						seen_stat_name[sname] = true
						table.insert(all_stat_names, sname)
					end
				end
			end
			local vstats = {}
			for _, vs in ipairs(ss.stats or {}) do
				local sname = tostring(vs)
				table.insert(vstats, sname)
				if not seen_stat_name[sname] then
					seen_stat_name[sname] = true
					table.insert(all_stat_names, sname)
				end
			end

			for _, sname in ipairs(all_stat_names) do
				local map_entry = (rawget(ss.statMap or {}, sname)) or (data.skillStatMap and data.skillStatMap[sname])
				if type(map_entry) == "table" then
					for _, mod_or_grp in ipairs(map_entry) do
						if mod_or_grp.name then
							local sm = serialize_mod(mod_or_grp)
							if sm then
								sm.from_stat = sname
								table.insert(mapped_mods, sm)
							end
						elseif type(mod_or_grp) == "table" then
							for _, inner_m in ipairs(mod_or_grp) do
								local sm = serialize_mod(inner_m)
								if sm then
									sm.from_stat = sname
									table.insert(mapped_mods, sm)
								end
							end
						end
					end
				end
			end

			if data.describeStats and calcLib and calcLib.buildSkillInstanceStats then
				local ok_desc, descs, line_map = pcall(function()
					local inst = { level = ref_lv_idx or 1, quality = 0 }
					local built = calcLib.buildSkillInstanceStats(inst, ge, ss, false)
					return data.describeStats(built, ss.statDescriptionScope)
				end)
				if ok_desc and type(descs) == "table" and type(line_map) == "table" then
					for _, dline in ipairs(descs) do
						local st_key = line_map[dline]
						if st_key and not ((rawget(ss.statMap or {}, st_key)) or (data.skillStatMap and data.skillStatMap[st_key])) then
							local sk_str = tostring(st_key)
							if not seen_unmapped[sk_str] then
								seen_unmapped[sk_str] = true
								table.insert(unmapped_stats, {
									stat = sk_str,
									line = strip_colors(tostring(dline)):gsub("[\r\n]+", " "),
								})
							end
						end
					end
				end
			end

			table.insert(stat_sets_out, {
				index = ss_idx,
				label = strip_colors(tostring(ss.label or ge.name or sid)),
				base_effectiveness = safe_num(ss.baseEffectiveness),
				incremental_effectiveness = safe_num(ss.incrementalEffectiveness),
				stat_description_scope = ss.statDescriptionScope and tostring(ss.statDescriptionScope) or nil,
				base_flags = bflags,
				constant_stats = cstats,
				stats = vstats,
			})
		end

		local rec = {
			skill_id = tostring(sid),
			source_rel_path = skill_source_map[sid] or "src/Modules/Data.lua",
			name = strip_colors(tostring(ge.name or sid)),
			base_type_name = ge.baseTypeName and strip_colors(tostring(ge.baseTypeName)) or nil,
			description = ge.description and strip_colors(tostring(ge.description)) or nil,
			support = ge.support and true or false,
			hidden = ge.hidden and true or false,
			from_item = ge.fromItem and true or false,
			color = safe_num(ge.color),
			cast_time = safe_num(ge.castTime),
			support_context = ge.supportContext and tostring(ge.supportContext) or nil,
			weapon_types = ge.weaponTypes and sanitize_value(ge.weaponTypes) or nil,
			gem_family = ge.gemFamily and sanitize_value(ge.gemFamily) or nil,
			skill_types = st_names,
			require_skill_types = map_st_array(ge.requireSkillTypes),
			add_skill_types = map_st_array(ge.addSkillTypes),
			exclude_skill_types = map_st_array(ge.excludeSkillTypes),
			ignore_minion_types = ge.ignoreMinionTypes and true or false,
			level_count = #lvl_keys,
			level_1 = first_lv and sanitize_value(first_lv) or nil,
			level_ref_index = ref_lv_idx,
			level_ref = ref_lv and sanitize_value(ref_lv) or nil,
			quality_stats = q_stats,
			stat_sets = stat_sets_out,
			mapped_mods = mapped_mods,
			unmapped_stats = unmapped_stats,
		}
		f:write(dkjson.encode(rec, { indent = false }) .. "\n")
		n = n + 1
		if n % 200 == 0 then
			collectgarbage("step", 200)
		end
	end
	f:close()
	counts.skills = n
end

-- 4. gems.jsonl
do
	local f = assert(io.open(out_dir .. "/gems.jsonl", "wb"))
	local n = 0
	for _, gid in ipairs(sorted_keys(data.gems)) do
		local g = data.gems[gid]
		local ge = g.grantedEffect
		local tags = {}
		for tk, tv in pairs(g.tags or {}) do
			if tv then table.insert(tags, tostring(tk)) end
		end
		table.sort(tags)

		local add_fx = {}
		local idx = 1
		while g["additionalGrantedEffectId" .. idx] do
			table.insert(add_fx, tostring(g["additionalGrantedEffectId" .. idx]))
			idx = idx + 1
		end

		local is_sup = (ge and ge.support) or g.gemType == "Support" or false
		local has_spirit = false
		local spirit_flat_lvl1 = nil
		if ge and ge.levels then
			if ge.levels[1] and ge.levels[1].spiritReservationFlat then
				spirit_flat_lvl1 = safe_num(ge.levels[1].spiritReservationFlat)
			end
			for _, lv in pairs(ge.levels) do
				if type(lv) == "table" and (lv.spiritReservationFlat or (lv.cost and lv.cost.Spirit)) then
					has_spirit = true
					break
				end
			end
		end
		local st = (ge and ge.skillTypes) or {}
		local is_spirit = (not is_sup) and (
			has_spirit
			or st[SkillType.Persistent] == true
			or st[SkillType.HasReservation] == true
			or st[SkillType.Meta] == true
			or (g.tags and (g.tags.persistent == true or g.tags.herald == true or g.tags.meta == true))
			or false
		)

		local rec = {
			gem_id = tostring(gid),
			source_rel_path = "src/Data/Gems.lua",
			name = strip_colors(tostring(g.name or gid)),
			base_type_name = g.baseTypeName and strip_colors(tostring(g.baseTypeName)) or nil,
			game_id = g.gameId and tostring(g.gameId) or tostring(gid),
			variant_id = g.variantId and tostring(g.variantId) or nil,
			granted_effect_id = g.grantedEffectId and tostring(g.grantedEffectId) or nil,
			secondary_granted_effect_id = g.secondaryGrantedEffectId and tostring(g.secondaryGrantedEffectId) or nil,
			additional_granted_effect_ids = add_fx,
			gem_type = g.gemType and tostring(g.gemType) or nil,
			gem_family = (type(g.gemFamily) == "string" and g.gemFamily)
				or (ge and type(ge.gemFamily) == "table" and ge.gemFamily[1])
				or nil,
			tag_string = g.tagString and tostring(g.tagString) or "",
			tags = tags,
			req_str = safe_num(g.reqStr) or 0,
			req_dex = safe_num(g.reqDex) or 0,
			req_int = safe_num(g.reqInt) or 0,
			tier = safe_num(g.Tier) or 0,
			natural_max_level = safe_num(g.naturalMaxLevel) or 20,
			weapon_requirements = g.weaponRequirements and tostring(g.weaponRequirements) or nil,
			vaal_gem = g.vaalGem and true or false,
			is_support = is_sup,
			is_spirit = is_spirit,
			is_lineage = (g.tags and g.tags.lineage == true) or false,
			spirit_reservation_lvl1 = spirit_flat_lvl1,
		}
		f:write(dkjson.encode(rec, { indent = false }) .. "\n")
		n = n + 1
	end
	f:close()
	counts.gems = n
end

-- 5. bases.jsonl
do
	local f = assert(io.open(out_dir .. "/bases.jsonl", "wb"))
	local n = 0
	for _, bid in ipairs(sorted_keys(data.itemBases)) do
		local b = data.itemBases[bid]
		local tags = {}
		for tk, tv in pairs(b.tags or {}) do
			if tv then table.insert(tags, tostring(tk)) end
		end
		table.sort(tags)

		local parsed_implicits = {}
		for _, iline in ipairs(b.implicitLines or {}) do
			local pmods, extra = parse_line_mods(iline)
			table.insert(parsed_implicits, {
				line = strip_colors(iline),
				parsed_mods = pmods,
				extra = extra,
			})
		end

		local fc_buffs = {}
		local fc = b.flask or b.charm
		if fc and type(fc.buff) == "table" then
			for _, bline in ipairs(fc.buff) do
				local pmods, extra = parse_line_mods(bline)
				table.insert(fc_buffs, {
					line = strip_colors(bline),
					parsed_mods = pmods,
					extra = extra,
				})
			end
		end

		local rec = {
			base_id = tostring(bid),
			source_rel_path = base_source_map[bid] or "src/Modules/Data.lua",
			name = strip_colors(tostring(b.name or bid)),
			type = tostring(b.type or "Unknown"),
			sub_type = b.subType and tostring(b.subType) or nil,
			hidden = b.hidden and true or false,
			quality = safe_num(b.quality),
			spirit = safe_num(b.spirit),
			socket_limit = safe_num(b.socketLimit),
			tags = tags,
			req = sanitize_value(b.req or {}),
			implicit = b.implicit and strip_colors(tostring(b.implicit)) or nil,
			parsed_implicits = parsed_implicits,
			weapon = b.weapon and sanitize_value(b.weapon) or nil,
			armour = b.armour and sanitize_value(b.armour) or nil,
			shield = b.shield and sanitize_value(b.shield) or nil,
			flask = b.flask and sanitize_value(b.flask) or nil,
			charm = b.charm and sanitize_value(b.charm) or nil,
			flask_or_charm_buffs = fc_buffs,
		}
		f:write(dkjson.encode(rec, { indent = false }) .. "\n")
		n = n + 1
	end
	f:close()
	counts.bases = n
end

-- 6. uniques.jsonl
do
	local f = assert(io.open(out_dir .. "/uniques.jsonl", "wb"))
	local n = 0
	for _, cat in ipairs(sorted_keys(data.uniques)) do
		local list = data.uniques[cat]
		local rel_src = (cat == "generated" and "src/Data/Uniques/Special/Generated.lua")
			or (cat == "race" and "src/Data/Uniques/Special/race.lua")
			or (cat == "new" and "src/Data/Uniques/Special/New.lua")
			or ("src/Data/Uniques/" .. tostring(cat) .. ".lua")
		if type(list) == "table" then
			for idx, raw in ipairs(list) do
				local ok, item = pcall(function()
					return new("Item"):Item(raw, "UNIQUE", true)
				end)
				if ok and item and item.name then
					local function dump_mod_lines(ml_list)
						local out = {}
						for _, ml in ipairs(ml_list or {}) do
							local pmods = {}
							for _, m in ipairs(ml.modList or {}) do
								local sm = serialize_mod(m)
								if sm then table.insert(pmods, sm) end
							end
							if #pmods == 0 and type(ml.line) == "string" then
								local fallback_mods, fallback_extra = parse_line_mods(ml.line)
								pmods = fallback_mods
								if not ml.extra and fallback_extra then
									ml.extra = fallback_extra
								end
							end
							local vlist = nil
							if type(ml.variantList) == "table" then
								vlist = {}
								for vi, venv in pairs(ml.variantList) do
									if venv then table.insert(vlist, tonumber(vi) or tostring(vi)) end
								end
								table.sort(vlist, function(a, b) return tostring(a) < tostring(b) end)
							end
							table.insert(out, {
								line = strip_colors(tostring(ml.line or "")),
								mod_tags = sanitize_value(ml.modTags or {}),
								variants = vlist,
								extra = (ml.extra ~= nil and tostring(ml.extra) ~= "") and strip_colors(tostring(ml.extra)) or nil,
								parsed_mods = pmods,
							})
						end
						return out
					end

					local rec = {
						unique_slot_category = tostring(cat),
						index_in_category = idx,
						source_rel_path = rel_src,
						title = strip_colors(tostring(item.title or item.name)),
						full_name = strip_colors(tostring(item.name)),
						base_name = strip_colors(tostring(item.baseName or "")),
						base_id = (item.base and item.base.id) and tostring(item.base.id) or nil,
						item_type = tostring(item.type or cat),
						league = item.league and strip_colors(tostring(item.league)) or nil,
						source_drop = item.source and strip_colors(tostring(item.source)) or nil,
						variants = sanitize_value(item.variantList or {}),
						req = sanitize_value(item.requirements or {}),
						implicits = dump_mod_lines(item.implicitModLines),
						explicits = dump_mod_lines(item.explicitModLines),
						raw_text = tostring(raw),
					}
					f:write(dkjson.encode(rec, { indent = false }) .. "\n")
					n = n + 1
				end
			end
			collectgarbage("step", 200)
		end
	end
	f:close()
	counts.uniques = n
end

-- 7. item_mods.jsonl
do
	local mod_domain_files = {
		Item = "src/Data/ModItem.lua",
		Flask = "src/Data/ModFlask.lua",
		Charm = "src/Data/ModCharm.lua",
		["Prospero's Coin"] = "src/Data/ModAssassinCoin.lua",
		IncursionLimb = "src/Data/ModIncursionLimb.lua",
		Jewel = "src/Data/ModJewel.lua",
		Corruption = "src/Data/ModCorrupted.lua",
		Exclusive = "src/Data/ModItemExclusive.lua",
		Desecrated = "src/Data/ModVeiled.lua",
		Bloodmarked = "src/Data/ModBloodmarked.lua",
	}
	local f = assert(io.open(out_dir .. "/item_mods.jsonl", "wb"))
	local n = 0
	for _, dom in ipairs(sorted_keys(mod_domain_files)) do
		local tbl = data.itemMods and data.itemMods[dom]
		local rel_src = mod_domain_files[dom]
		if type(tbl) == "table" then
			for _, mid in ipairs(sorted_keys(tbl)) do
				local entry = tbl[mid]
				if type(entry) == "table" then
					local lines = {}
					local parsed_all = {}
					local unsup = {}
					for i = 1, #entry do
						if type(entry[i]) == "string" then
							local ln = strip_colors(entry[i])
							table.insert(lines, ln)
							local pmods, extra = parse_line_mods(ln)
							for _, pm in ipairs(pmods) do
								table.insert(parsed_all, pm)
							end
							if extra or #pmods == 0 then
								table.insert(unsup, { line = ln, reason = extra or "unparsed" })
							end
						end
					end

					local weights = {}
					if type(entry.weightKey) == "table" and type(entry.weightVal) == "table" then
						for wi, wk in ipairs(entry.weightKey) do
							local wv = entry.weightVal[wi]
							if wv and wv ~= 0 then
								weights[tostring(wk)] = safe_num(wv) or wv
							end
						end
					end

					local rec = {
						mod_domain = dom,
						mod_id = tostring(mid),
						source_rel_path = rel_src,
						affix_type = entry.type and tostring(entry.type) or nil,
						affix_name = entry.affix and strip_colors(tostring(entry.affix)) or nil,
						group = entry.group and tostring(entry.group) or nil,
						level = safe_num(entry.level) or 0,
						node_type = safe_num(entry.nodeType),
						mod_tags = sanitize_value(entry.modTags or {}),
						stat_order = sanitize_value(entry.statOrder or {}),
						spawn_weights = weights,
						lines = lines,
						parsed_mods = parsed_all,
						unsupported_lines = unsup,
					}
					f:write(dkjson.encode(rec, { indent = false }) .. "\n")
					n = n + 1
					if n % 500 == 0 then
						collectgarbage("step", 200)
					end
				end
			end
		end
	end
	f:close()
	counts.item_mods = n
end

-- 8. runes_and_crafting.jsonl
do
	local f = assert(io.open(out_dir .. "/runes_and_crafting.jsonl", "wb"))
	local n = 0
	local runes_tbl = data.itemMods and data.itemMods.Runes or {}
	for _, rname in ipairs(sorted_keys(runes_tbl)) do
		local slots = runes_tbl[rname]
		if type(slots) == "table" then
			local slot_out = {}
			local rtype = nil
			local max_lvl_req = 0
			local unsup_count = 0
			for _, sname in ipairs(sorted_keys(slots)) do
				local se = slots[sname]
				if type(se) == "table" then
					rtype = rtype or (se.type and tostring(se.type))
					local lreq = safe_num(se.levelReq) or 0
					if lreq > max_lvl_req then max_lvl_req = lreq end
					local lines = {}
					local pmods = {}
					for i = 1, #se do
						if type(se[i]) == "string" then
							local ln = strip_colors(se[i])
							table.insert(lines, ln)
							local pm, extra = parse_line_mods(ln)
							for _, m in ipairs(pm) do table.insert(pmods, m) end
							if extra or #pm == 0 then unsup_count = unsup_count + 1 end
						end
					end
					slot_out[tostring(sname)] = {
						type = se.type and tostring(se.type) or nil,
						limit = safe_num(se.limit),
						level_req = lreq,
						local_mod = se.localMod and true or false,
						can_socket_in_uniques = se.canSocketInUniqueItems and true or false,
						can_socket_in_jewellery = se.canSocketInJewellery and true or false,
						lines = lines,
						parsed_mods = pmods,
					}
				end
			end
			f:write(dkjson.encode({
				kind = "rune",
				source_rel_path = "src/Data/ModRunes.lua",
				name = strip_colors(tostring(rname)),
				rune_type = rtype or "Rune",
				level_req = max_lvl_req,
				unsupported_lines_count = unsup_count,
				slots = slot_out,
			}, { indent = false }) .. "\n")
			n = n + 1
		end
	end

	for _, eid in ipairs(sorted_keys(data.essences or {})) do
		local e = data.essences[eid]
		f:write(dkjson.encode({
			kind = "essence",
			source_rel_path = "src/Data/Essence.lua",
			essence_id = tostring(eid),
			name = strip_colors(tostring(e.name or eid)),
			essence_type = tostring(e.type or ""),
			tier_level = safe_num(e.tierLevel) or 0,
			slot_mods = sanitize_value(e.mods or {}),
		}, { indent = false }) .. "\n")
		n = n + 1
	end

	for _, em_id in ipairs(sorted_keys(data.emotions or {})) do
		local em = data.emotions[em_id]
		f:write(dkjson.encode({
			kind = "emotion",
			source_rel_path = "src/Data/LiquidEmotions.lua",
			emotion_id = tostring(em_id),
			name = strip_colors(tostring(em.name or em_id)),
			radius_jewel = em.radiusJewel and true or false,
			tier_level = safe_num(em.tierLevel) or 0,
			jewel_mods = sanitize_value(em.mods or {}),
		}, { indent = false }) .. "\n")
		n = n + 1
	end

	for _, cname in ipairs(sorted_keys(data.charmEmpowerments or {})) do
		local lines_raw = data.charmEmpowerments[cname]
		local lines = {}
		local pmods = {}
		for _, ln in ipairs(lines_raw or {}) do
			local cl = strip_colors(tostring(ln))
			table.insert(lines, cl)
			local pm, _ = parse_line_mods(cl)
			for _, m in ipairs(pm) do table.insert(pmods, m) end
		end
		f:write(dkjson.encode({
			kind = "charm_empowerment",
			source_rel_path = "src/Data/CharmEmpowerments.lua",
			target_name_lower = tostring(cname),
			lines = lines,
			parsed_mods = pmods,
		}, { indent = false }) .. "\n")
		n = n + 1
	end

	f:close()
	counts.runes_and_crafting = n
end

-- 9. tree_parsed.jsonl
do
	local tree = __mainObject__ and __mainObject__.main and __mainObject__.main.tree and __mainObject__.main.tree[latestTreeVersion]
	local f = assert(io.open(out_dir .. "/tree_parsed.jsonl", "wb"))
	local n = 0
	if tree and tree.nodes then
		for _, nid in ipairs(sorted_keys(tree.nodes)) do
			local nd = tree.nodes[nid]
			if type(nd) == "table" and nd.id then
				local pmods = {}
				for _, m in ipairs(nd.modList or {}) do
					local sm = serialize_mod(m)
					if sm then table.insert(pmods, sm) end
				end
				local linked = {}
				for _, lid in ipairs(nd.linkedId or {}) do
					if type(lid) == "number" or type(lid) == "string" then
						table.insert(linked, lid)
					end
				end
				f:write(dkjson.encode({
					node_id = nd.id,
					string_id = nd.iname and tostring(nd.iname) or tostring(nd.id),
					name = strip_colors(tostring(nd.dn or "")),
					node_type = tostring(nd.type or "Normal"),
					ascendancy_name = nd.ascendancyName and tostring(nd.ascendancyName) or nil,
					x = safe_num(nd.x),
					y = safe_num(nd.y),
					unknown = nd.unknown and true or false,
					extra = nd.extra and true or false,
					linked_ids = linked,
					stats = sanitize_value(nd.sd or {}),
					parsed_mods = pmods,
				}, { indent = false }) .. "\n")
				n = n + 1
			end
		end
	end
	f:close()
	counts.tree_nodes = n
end

-- 10. config_and_enemies.jsonl
do
	local f = assert(io.open(out_dir .. "/config_and_enemies.jsonl", "wb"))
	local n = 0

	local cfg = LoadModule("Modules/ConfigOptions") or {}
	local cur_section = "General"
	for idx, opt in ipairs(cfg) do
		if opt.section then
			cur_section = tostring(opt.section)
		elseif opt.var then
			local player_mods = {}
			local enemy_mods = {}
			if type(opt.apply) == "function" then
				local sample_val = true
				if opt.type == "count" or opt.type == "integer" or opt.type == "countAllowZero" or opt.type == "float" then
					sample_val = tonumber(opt.defaultState) or tonumber(opt.defaultPlaceholderState) or 1
				elseif opt.type == "list" and type(opt.list) == "table" and opt.list[1] then
					local pick = opt.list[opt.defaultIndex or #opt.list] or opt.list[1]
					sample_val = pick.val
				end
				local ml = new("ModList"):ModList()
				local eml = new("ModList"):ModList()
				local ok_apply = pcall(opt.apply, sample_val, ml, eml)
				if ok_apply then
					for _, m in ipairs(ml) do
						local sm = serialize_mod(m)
						if sm then table.insert(player_mods, sm) end
					end
					for _, m in ipairs(eml) do
						local sm = serialize_mod(m)
						if sm then table.insert(enemy_mods, sm) end
					end
				end
			end

			local list_vals = nil
			if type(opt.list) == "table" then
				list_vals = {}
				for _, li in ipairs(opt.list) do
					if type(li) == "table" then
						table.insert(list_vals, {
							val = sanitize_value(li.val),
							label = strip_colors(tostring(li.label or li.val or "")),
						})
					end
				end
			end

			local if_st = nil
			if type(opt.ifSkillType) == "number" then
				if_st = skill_type_id_to_name[opt.ifSkillType] or tostring(opt.ifSkillType)
			elseif type(opt.ifSkillType) == "table" then
				if_st = {}
				for _, st_id in ipairs(opt.ifSkillType) do
					table.insert(if_st, skill_type_id_to_name[st_id] or tostring(st_id))
				end
			end

			f:write(dkjson.encode({
				kind = "config_option",
				source_rel_path = "src/Modules/ConfigOptions.lua",
				order_index = idx,
				section = cur_section,
				var = tostring(opt.var),
				opt_type = tostring(opt.type or "check"),
				label = strip_colors(tostring(opt.label or opt.var)),
				tooltip = type(opt.tooltip) == "string" and strip_colors(opt.tooltip) or nil,
				if_cond = sanitize_value(opt.ifCond),
				if_enemy_cond = sanitize_value(opt.ifEnemyCond),
				if_minion_cond = sanitize_value(opt.ifMinionCond),
				if_mult = sanitize_value(opt.ifMult),
				if_flag = sanitize_value(opt.ifFlag),
				if_skill = sanitize_value(opt.ifSkill),
				if_skill_type = if_st,
				if_skill_data = sanitize_value(opt.ifSkillData),
				if_stat = sanitize_value(opt.ifStat),
				if_enemy_stats = sanitize_value(opt.ifEnemyStats),
				imply_cond = sanitize_value(opt.implyCond or opt.implyCondList),
				list_values = list_vals,
				emitted_player_mods = player_mods,
				emitted_enemy_mods = enemy_mods,
			}, { indent = false }) .. "\n")
			n = n + 1
		end
	end

	for _, bname in ipairs(sorted_keys(data.bosses or {})) do
		local b = data.bosses[bname]
		f:write(dkjson.encode({
			kind = "boss",
			source_rel_path = "src/Data/Bosses.lua",
			boss_id = tostring(bname),
			armour_mult = safe_num(b.armourMult),
			evasion_mult = safe_num(b.evasionMult),
			is_uber = b.isUber and true or false,
		}, { indent = false }) .. "\n")
		n = n + 1
	end

	for _, bs_name in ipairs(sorted_keys(data.bossSkills or {})) do
		local bs = data.bossSkills[bs_name]
		f:write(dkjson.encode({
			kind = "boss_skill",
			source_rel_path = "src/Data/BossSkills.lua",
			skill_name = tostring(bs_name),
			payload = sanitize_value(bs),
		}, { indent = false }) .. "\n")
		n = n + 1
	end

	local map_affixes = (data.mapMods and data.mapMods.AffixData) or {}
	for _, mname in ipairs(sorted_keys(map_affixes)) do
		local ma = map_affixes[mname]
		f:write(dkjson.encode({
			kind = "map_mod",
			source_rel_path = "src/Data/ModMap.lua",
			affix_name = tostring(mname),
			mod_type = tostring(ma.type or ""),
			label = ma.label and strip_colors(tostring(ma.label)) or nil,
			tooltip_lines = sanitize_value(ma.tooltipLines or {}),
			values = sanitize_value(ma.values or {}),
		}, { indent = false }) .. "\n")
		n = n + 1
	end

	local raw_spectres = {}
	do
		local noop = function(...) return {} end
		local ok_sp, sp_loader = pcall(LoadModule, "Data/Spectres")
		if ok_sp and type(sp_loader) == "function" then
			local sp_tbl = sp_loader(noop, noop)
			for k, _ in pairs(sp_tbl or {}) do
				raw_spectres[k] = true
			end
		end
	end

	for _, mid in ipairs(sorted_keys(data.minions or {})) do
		local mn = data.minions[mid]
		local is_sp = raw_spectres[mid] == true
		local mmods = {}
		for _, m in ipairs(mn.modList or {}) do
			local sm = serialize_mod(m)
			if sm then table.insert(mmods, sm) end
		end
		f:write(dkjson.encode({
			kind = "minion",
			source_rel_path = is_sp and "src/Data/Spectres.lua" or "src/Data/Minions.lua",
			minion_id = tostring(mid),
			is_spectre = is_sp,
			name = strip_colors(tostring(mn.name or mid)),
			monster_category = mn.monsterCategory and tostring(mn.monsterCategory) or nil,
			monster_tags = sanitize_value(mn.monsterTags or {}),
			life_mult = safe_num(mn.life),
			damage_mult = safe_num(mn.damage),
			attack_time = safe_num(mn.attackTime),
			attack_range = safe_num(mn.attackRange),
			crit_chance = safe_num(mn.critChance),
			movement_speed = safe_num(mn.baseMovementSpeed),
			spectre_reservation = safe_num(mn.spectreReservation),
			companion_reservation = safe_num(mn.companionReservation),
			resists = {
				fire = safe_num(mn.fireResist),
				cold = safe_num(mn.coldResist),
				lightning = safe_num(mn.lightningResist),
				chaos = safe_num(mn.chaosResist),
			},
			limit_stat = mn.limit and tostring(mn.limit) or nil,
			weapon_type_1 = mn.weaponType1 and tostring(mn.weaponType1) or nil,
			skill_list = sanitize_value(mn.skillList or {}),
			mods = mmods,
		}, { indent = false }) .. "\n")
		n = n + 1
		if n % 200 == 0 then
			collectgarbage("step", 200)
		end
	end

	for _, st_key in ipairs(sorted_keys(data.skillStatMap or {})) do
		local entry = data.skillStatMap[st_key]
		if type(entry) == "table" then
			local mlist = {}
			for _, m in ipairs(entry) do
				if m.name then
					local sm = serialize_mod(m)
					if sm then table.insert(mlist, sm) end
				elseif type(m) == "table" then
					for _, im in ipairs(m) do
						local sm = serialize_mod(im)
						if sm then table.insert(mlist, sm) end
					end
				end
			end
			f:write(dkjson.encode({
				kind = "stat_map",
				source_rel_path = "src/Data/SkillStatMap.lua",
				game_stat = tostring(st_key),
				div = safe_num(entry.div),
				mult = safe_num(entry.mult),
				value = sanitize_value(entry.value),
				mapped_mods = mlist,
			}, { indent = false }) .. "\n")
			n = n + 1
		end
	end

	f:close()
	counts.config_and_enemies = n
end

local dump_ms = (os.clock() - t0_dump) * 1000.0

write_json_file(EXILEMIND_RESPONSE_PATH, {
	status = "ok",
	output_dir = out_dir,
	counts = counts,
	timing = {
		lua_boot_ms = boot_ms,
		lua_dump_ms = dump_ms,
	},
})
