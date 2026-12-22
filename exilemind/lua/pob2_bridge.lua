-- ExileMind external bridge for PathOfBuilding-PoE2 (HeadlessWrapper.lua).
-- Lives outside vendor/pob2 so the pinned upstream repository stays 100% unmodified.
-- Supports:
--   1. Single-shot file protocol (EXILEMIND_REQUEST_PATH -> EXILEMIND_RESPONSE_PATH)
--   2. Persistent JSONL daemon mode (EXILEMIND_DAEMON_MODE == true: stdin lines -> EXILEMIND_JSONL:<json> on stdout)
-- All PoB2 engine logs (print / ConPrintf) are redirected exclusively to stderr.

local clock_boot_start = os.clock()
local real_io_read = io.read
local protocol_stdout = io.stdout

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

local function strip_pob_colors(text)
	if type(text) ~= "string" then
		return ""
	end
	local cleaned = text:gsub("%^x%x%x%x%x%x%x", ""):gsub("%^%d", "")
	return cleaned
end

local function read_file(path)
	local f, err = io.open(path, "rb")
	if not f then
		return nil, err
	end
	local data = f:read("*a")
	f:close()
	return data, nil
end

-- Never allow HeadlessWrapper.lua to block on stdin when launch.promptMsg is set.
io.read = function(...)
	local msg = __mainObject__ and __mainObject__.promptMsg or "unexpected io.read() in headless mode"
	error("HEADLESS_PROMPT_ABORT: " .. strip_pob_colors(tostring(msg)))
end

-- Pre-boot delay hook used only by single-shot timeout unit test before booting PoB2
if not EXILEMIND_DAEMON_MODE and EXILEMIND_REQUEST_PATH then
	local pre_raw = read_file(EXILEMIND_REQUEST_PATH)
	if pre_raw then
		local pre_req = dkjson.decode(pre_raw, 1, nil)
		if pre_req and pre_req.simulate_delay_ms and tonumber(pre_req.simulate_delay_ms) and tonumber(pre_req.simulate_delay_ms) > 0 then
			local target_s = os.clock() + (tonumber(pre_req.simulate_delay_ms) / 1000.0)
			while os.clock() < target_s do
			end
		end
	end
end

local boot_t0 = os.clock()
local boot_ok, boot_err = pcall(function()
	dofile("HeadlessWrapper.lua")
end)
_G.ConPrintf = function(fmt, ...)
	local ok_fmt, formatted = pcall(string.format, fmt, ...)
	if ok_fmt then
		log_stderr(formatted)
	else
		log_stderr(tostring(fmt))
	end
end
local initial_lua_boot_ms = (os.clock() - boot_t0) * 1000.0

local engine_info = {
	luajit_version = (jit and jit.version) or _VERSION,
	luajit_arch = (jit and jit.arch) or "unknown",
	lua_utf8_loaded = utf8_ok and (type(luautf8) == "table"),
	pob_version = (launch and launch.versionNumber) or "unknown",
	live_target_version = tostring(liveTargetVersion or "unknown"),
	latest_tree_version = tostring(latestTreeVersion or "unknown"),
}

local function handle_request(request, boot_ms_for_call)
	if not boot_ok then
		return {
			status = "error",
			error_message = "PoB2 HeadlessWrapper boot failed: " .. strip_pob_colors(tostring(boot_err)),
			timing = { lua_boot_ms = boot_ms_for_call, lua_eval_ms = 0.0 },
		}
	end

	if EXILEMIND_DAEMON_MODE and request.simulate_delay_ms and tonumber(request.simulate_delay_ms) and tonumber(request.simulate_delay_ms) > 0 then
		local target_s = os.clock() + (tonumber(request.simulate_delay_ms) / 1000.0)
		while os.clock() < target_s do
		end
	end

	local eval_t0 = os.clock()

	if request.action == "ping" then
		return {
			status = "ok",
			engine = engine_info,
			timing = {
				lua_boot_ms = boot_ms_for_call,
				lua_eval_ms = (os.clock() - eval_t0) * 1000.0,
			},
		}
	end

	if request.action ~= "evaluate" then
		return {
			status = "error",
			engine = engine_info,
			error_message = "Unknown bridge action: " .. tostring(request.action),
			timing = { lua_boot_ms = boot_ms_for_call, lua_eval_ms = 0.0 },
		}
	end

	local xml_text = request.xml_text
	if not xml_text and request.xml_path then
		local read_err
		xml_text, read_err = read_file(request.xml_path)
		if not xml_text then
			return {
				status = "invalid",
				engine = engine_info,
				error_message = "Cannot read XML file: " .. tostring(read_err),
				timing = { lua_boot_ms = boot_ms_for_call, lua_eval_ms = (os.clock() - eval_t0) * 1000.0 },
			}
		end
	end

	if type(xml_text) ~= "string" or #xml_text == 0 then
		return {
			status = "invalid",
			engine = engine_info,
			error_message = "Empty XML input",
			timing = { lua_boot_ms = boot_ms_for_call, lua_eval_ms = (os.clock() - eval_t0) * 1000.0 },
		}
	end

	-- Reset all mutable global caches and popup state before loading XML so persistent workers never leak state.
	if GlobalCache and GlobalCache.cachedData and wipeGlobalCache then
		wipeGlobalCache()
	end
	__mainObject__.promptMsg = nil
	if __mainObject__.main and __mainObject__.main.popups then
		while __mainObject__.main.popups[1] do
			__mainObject__.main:ClosePopup()
		end
	end

	local load_ok, load_err = pcall(function()
		loadBuildFromXML(xml_text, request.build_name or "ExileMindEval")
	end)

	if not load_ok then
		return {
			status = "invalid",
			engine = engine_info,
			error_message = "Exception while loading XML: " .. strip_pob_colors(tostring(load_err)),
			timing = { lua_boot_ms = boot_ms_for_call, lua_eval_ms = (os.clock() - eval_t0) * 1000.0 },
		}
	end

	if __mainObject__.promptMsg or (__mainObject__.main and __mainObject__.main.mode ~= "BUILD") then
		local reason = strip_pob_colors(__mainObject__.promptMsg or "Build failed to stay in BUILD mode (possibly legacy version or invalid root element)")
		__mainObject__.promptMsg = nil
		return {
			status = "invalid",
			engine = engine_info,
			error_message = reason,
			timing = { lua_boot_ms = boot_ms_for_call, lua_eval_ms = (os.clock() - eval_t0) * 1000.0 },
		}
	end

	build = __mainObject__.main.modes["BUILD"]

	local socket_groups = (build.skillsTab and build.skillsTab.socketGroupList) or {}
	if request.main_socket_group ~= nil then
		local idx = tonumber(request.main_socket_group)
		if not idx or idx < 1 or idx > #socket_groups then
			return {
				status = "invalid",
				engine = engine_info,
				error_message = string.format("Requested main_socket_group=%s out of range (1..%d)", tostring(request.main_socket_group), #socket_groups),
				timing = { lua_boot_ms = boot_ms_for_call, lua_eval_ms = (os.clock() - eval_t0) * 1000.0 },
			}
		end
		build.mainSocketGroup = idx
	elseif type(request.main_skill) == "string" and #request.main_skill > 0 then
		local target_lower = request.main_skill:lower()
		local matched_group = nil
		for g_idx, group in ipairs(socket_groups) do
			for _, gem in ipairs(group.gemList or {}) do
				local gname = (gem.nameSpec or (gem.gemData and gem.gemData.name) or ""):lower()
				if gname == target_lower then
					matched_group = g_idx
					break
				end
			end
			if matched_group then
				break
			end
		end
		if not matched_group then
			return {
				status = "invalid",
				engine = engine_info,
				error_message = "Requested main_skill not found in socket groups: " .. tostring(request.main_skill),
				timing = { lua_boot_ms = boot_ms_for_call, lua_eval_ms = (os.clock() - eval_t0) * 1000.0 },
			}
		end
		build.mainSocketGroup = matched_group
	end

	-- Apply explicit build mutations (E02/E03: replace_support; E05A: add_support, set_gem_stats)
	local requested_changes = request.changes or {}
	if type(requested_changes) == "table" and #requested_changes > 0 then
		for c_idx, ch in ipairs(requested_changes) do
			local ctype = type(ch) == "table" and ch.type or nil
			if ctype ~= "replace_support" and ctype ~= "add_support" and ctype ~= "set_gem_stats" then
				return {
					status = "unsupported",
					rejection_reason = "unsupported_change_type",
					engine = engine_info,
					error_message = "Unsupported change type at index " .. tostring(c_idx) .. ": " .. tostring(ctype),
					timing = { lua_boot_ms = boot_ms_for_call, lua_eval_ms = (os.clock() - eval_t0) * 1000.0 },
				}
			end

			local sg_idx = tonumber(ch.socket_group)
			local target_group = sg_idx and socket_groups[sg_idx] or nil
			if not target_group or not target_group.gemList then
				return {
					status = "invalid",
					rejection_reason = "invalid_slot_coordinates",
					engine = engine_info,
					error_message = string.format("Invalid socket_group=%s", tostring(ch.socket_group)),
					timing = { lua_boot_ms = boot_ms_for_call, lua_eval_ms = (os.clock() - eval_t0) * 1000.0 },
				}
			end

			if ctype == "replace_support" then
				local gem_idx = tonumber(ch.gem_index)
				if not gem_idx or gem_idx < 1 or gem_idx > #target_group.gemList then
					return {
						status = "invalid",
						rejection_reason = "invalid_slot_coordinates",
						engine = engine_info,
						error_message = string.format("Invalid socket_group=%s gem_index=%s", tostring(ch.socket_group), tostring(ch.gem_index)),
						timing = { lua_boot_ms = boot_ms_for_call, lua_eval_ms = (os.clock() - eval_t0) * 1000.0 },
					}
				end
				local existing_slot = target_group.gemList[gem_idx]
				if existing_slot and existing_slot.gemData and existing_slot.gemData.grantedEffect and not existing_slot.gemData.grantedEffect.support then
					return {
						status = "invalid",
						rejection_reason = "target_slot_is_active_skill",
						engine = engine_info,
						error_message = string.format("Refusing to overwrite active skill '%s' at group %d slot %d", tostring(existing_slot.nameSpec), sg_idx, gem_idx),
						timing = { lua_boot_ms = boot_ms_for_call, lua_eval_ms = (os.clock() - eval_t0) * 1000.0 },
					}
				end

				local target_gem = build.data and build.data.gems and build.data.gems[ch.pob_gem_id]
				if not target_gem then
					return {
						status = "invalid",
						rejection_reason = "unknown_gem_id",
						engine = engine_info,
						error_message = "Gem ID not found in PoB2 data.gems: " .. tostring(ch.pob_gem_id),
						timing = { lua_boot_ms = boot_ms_for_call, lua_eval_ms = (os.clock() - eval_t0) * 1000.0 },
					}
				end
				if not target_gem.grantedEffect or not target_gem.grantedEffect.support then
					return {
						status = "invalid",
						rejection_reason = "not_a_support_gem",
						engine = engine_info,
						error_message = string.format("Gem '%s' (%s) is not a support gem", tostring(target_gem.name), tostring(ch.pob_gem_id)),
						timing = { lua_boot_ms = boot_ms_for_call, lua_eval_ms = (os.clock() - eval_t0) * 1000.0 },
					}
				end

				target_group.gemList[gem_idx] = {
					gemId = target_gem.id,
					skillId = target_gem.grantedEffectId,
					variantId = target_gem.variantId,
					nameSpec = target_gem.name,
					level = tonumber(ch.level) or target_gem.naturalMaxLevel or 1,
					quality = tonumber(ch.quality) or 0,
					enabled = true,
					enableGlobal1 = true,
					enableGlobal2 = true,
					count = 1,
					corrupted = false,
					corruptLevel = 0,
				}
				build.skillsTab:ProcessSocketGroup(target_group)
			elseif ctype == "add_support" then
				local support_count = 0
				for _, gslot in ipairs(target_group.gemList) do
					if gslot.gemData and gslot.gemData.grantedEffect and gslot.gemData.grantedEffect.support then
						support_count = support_count + 1
					end
				end
				if support_count >= 5 or #target_group.gemList >= 6 then
					return {
						status = "invalid",
						rejection_reason = "socket_group_full",
						engine = engine_info,
						error_message = string.format("Socket group %d already has %d supports (max 5)", sg_idx, support_count),
						timing = { lua_boot_ms = boot_ms_for_call, lua_eval_ms = (os.clock() - eval_t0) * 1000.0 },
					}
				end
				local target_gem = build.data and build.data.gems and build.data.gems[ch.pob_gem_id]
				if not target_gem then
					return {
						status = "invalid",
						rejection_reason = "unknown_gem_id",
						engine = engine_info,
						error_message = "Gem ID not found in PoB2 data.gems: " .. tostring(ch.pob_gem_id),
						timing = { lua_boot_ms = boot_ms_for_call, lua_eval_ms = (os.clock() - eval_t0) * 1000.0 },
					}
				end
				if not target_gem.grantedEffect or not target_gem.grantedEffect.support then
					return {
						status = "invalid",
						rejection_reason = "not_a_support_gem",
						engine = engine_info,
						error_message = string.format("Gem '%s' (%s) is not a support gem", tostring(target_gem.name), tostring(ch.pob_gem_id)),
						timing = { lua_boot_ms = boot_ms_for_call, lua_eval_ms = (os.clock() - eval_t0) * 1000.0 },
					}
				end
				table.insert(target_group.gemList, {
					gemId = target_gem.id,
					skillId = target_gem.grantedEffectId,
					variantId = target_gem.variantId,
					nameSpec = target_gem.name,
					level = tonumber(ch.level) or target_gem.naturalMaxLevel or 1,
					quality = tonumber(ch.quality) or 0,
					enabled = true,
					enableGlobal1 = true,
					enableGlobal2 = true,
					count = 1,
					corrupted = false,
					corruptLevel = 0,
				})
				build.skillsTab:ProcessSocketGroup(target_group)
			elseif ctype == "set_gem_stats" then
				local gem_idx = tonumber(ch.gem_index)
				local slot = gem_idx and target_group.gemList[gem_idx] or nil
				if not slot then
					return {
						status = "invalid",
						rejection_reason = "invalid_slot_coordinates",
						engine = engine_info,
						error_message = string.format("Invalid socket_group=%s gem_index=%s", tostring(ch.socket_group), tostring(ch.gem_index)),
						timing = { lua_boot_ms = boot_ms_for_call, lua_eval_ms = (os.clock() - eval_t0) * 1000.0 },
					}
				end
				if ch.level ~= nil then
					slot.level = tonumber(ch.level) or slot.level
				end
				if ch.quality ~= nil then
					slot.quality = tonumber(ch.quality) or slot.quality
				end
				if ch.enabled ~= nil then
					slot.enabled = (ch.enabled == true)
				end
				build.skillsTab:ProcessSocketGroup(target_group)
			end
		end
	end

	local scenario = request.scenario or "as_is"
	if build.configTab and build.configTab.input then
		local inp = build.configTab.input
		if scenario == "boss_sustained" then
			inp.enemyIsBoss = "Pinnacle"
			inp.conditionKilledRecently = false
			inp.useFlasks = false
			build.configTab:BuildModList()
		elseif scenario == "mapping" then
			inp.enemyIsBoss = "None"
			build.configTab:BuildModList()
		elseif scenario == "burst" then
			inp.enemyIsBoss = "Pinnacle"
			inp.conditionKilledRecently = false
			build.configTab:BuildModList()
		end
	end

	build.modFlag = true
	build.buildFlag = true
	local calc_ok, calc_err = pcall(function()
		runCallback("OnFrame")
		build.calcsTab:BuildOutput()
	end)

	if not calc_ok then
		return {
			status = "error",
			engine = engine_info,
			error_message = "Calculation error in PoB2: " .. strip_pob_colors(tostring(calc_err)),
			timing = { lua_boot_ms = boot_ms_for_call, lua_eval_ms = (os.clock() - eval_t0) * 1000.0 },
		}
	end

	local out = (build.calcsTab and build.calcsTab.mainOutput) or {}
	local warnings = {}
	local unsupported_mods = {}

	local equipped_items_count = 0
	if build.itemsTab and build.itemsTab.activeItemSet and build.itemsTab.items then
		local seen_item_ids = {}
		for slot_name, slot_data in pairs(build.itemsTab.activeItemSet) do
			if type(slot_data) == "table" and type(slot_data.selItemId) == "number" and slot_data.selItemId > 0 then
				local item = build.itemsTab.items[slot_data.selItemId]
				if item and not seen_item_ids[item.id] then
					seen_item_ids[item.id] = true
					equipped_items_count = equipped_items_count + 1
					local list_names = {
						"enchantModLines",
						"runeModLines",
						"implicitModLines",
						"explicitModLines",
						"buffModLines",
						"classRequirementModLines",
					}
					for _, list_name in ipairs(list_names) do
						local mod_lines = item[list_name]
						if type(mod_lines) == "table" then
							for _, ml in ipairs(mod_lines) do
								local is_unsup = (ml.extra ~= nil and tostring(ml.extra) ~= "") or (type(ml.modList) == "table" and #ml.modList == 0)
								if not is_unsup and type(ml.line) == "string" and not ml.line:find("\n", 1, true) and modLib and itemLib then
									local single_ranged = itemLib.applyRange(ml.line, 1)
									local parsed_mods, parsed_extra = modLib.parseMod(single_ranged)
									if not parsed_mods or (parsed_extra ~= nil and tostring(parsed_extra) ~= "") then
										is_unsup = true
									end
								end
								if is_unsup then
									local entry = string.format("Item '%s' (%s): %s", tostring(item.name or "?"), tostring(slot_name), tostring(ml.line or ml.extra))
									table.insert(unsupported_mods, entry)
								end
							end
						end
					end
				end
			end
		end
	end

	if build.configTab and build.configTab.configSets and build.configTab.activeConfigSetId then
		local cset = build.configTab.configSets[build.configTab.activeConfigSetId]
		if cset and type(cset.customModsList) == "table" then
			for _, block in ipairs(cset.customModsList) do
				if block.enabled ~= false and type(block.text) == "string" and #block.text > 0 then
					for line in block.text:gmatch("([^\r\n]+)") do
						local trimmed = line:match("^%s*(.-)%s*$")
						if #trimmed > 0 and not trimmed:match("^#") then
							local mods, extra = modLib.parseMod(trimmed)
							if not mods or extra then
								table.insert(unsupported_mods, "Config customMod: " .. trimmed)
							end
						end
					end
				end
			end
		end
	end
	table.sort(unsupported_mods)
	for _, u in ipairs(unsupported_mods) do
		table.insert(warnings, "Unsupported modifier in PoB2: " .. u)
	end

	local support_seen_id = {}
	local support_seen_family = {}
	local missing_gems = {}
	local duplicate_reasons = {}
	local incompatible_reasons = {}
	local any_full_dps = false

	for g_idx, group in ipairs(socket_groups) do
		if group.includeInFullDPS then
			any_full_dps = true
		end
		if group.enabled ~= false then
			local group_active_skills = group.displaySkillList or {}
			for slot_idx, gem in ipairs(group.gemList or {}) do
				if gem.enabled ~= false then
					if not gem.gemData then
						local gspec = tostring(gem.nameSpec or "unknown")
						table.insert(missing_gems, string.format("Group %d slot %d: unrecognized gem '%s'", g_idx, slot_idx, gspec))
					elseif gem.gemData.grantedEffect and gem.gemData.grantedEffect.support then
						local sname = gem.gemData.name or gem.nameSpec or "?"
						local sid = gem.gemData.id or sname
						local sfam = gem.gemData.gemFamily or (gem.gemData.grantedEffect.gemFamily and gem.gemData.grantedEffect.gemFamily[1]) or sname
						if support_seen_id[sid] then
							local msg = string.format("Duplicate support gem '%s' across %s and group %d slot %d", sname, support_seen_id[sid], g_idx, slot_idx)
							table.insert(warnings, msg)
							table.insert(duplicate_reasons, msg)
						else
							support_seen_id[sid] = string.format("group %d slot %d", g_idx, slot_idx)
						end
						if support_seen_family[sfam] and support_seen_family[sfam].gem_id ~= sid then
							local msg = string.format("Duplicate support gem family '%s' ('%s' vs '%s')", sfam, support_seen_family[sfam].gem_name, sname)
							table.insert(warnings, msg)
							table.insert(duplicate_reasons, msg)
						elseif not support_seen_family[sfam] then
							support_seen_family[sfam] = { gem_id = sid, gem_name = sname }
						end

						if #group_active_skills > 0 and calcLib and calcLib.canGrantedEffectSupportActiveSkill then
							local can_any = false
							for _, act in ipairs(group_active_skills) do
								if calcLib.canGrantedEffectSupportActiveSkill(gem.gemData.grantedEffect, act) then
									can_any = true
									break
								end
							end
							if not can_any then
								local msg = string.format("Support gem '%s' cannot support active skill(s) in group %d", sname, g_idx)
								table.insert(warnings, msg)
								table.insert(incompatible_reasons, msg)
							end
						end

						if build.data and build.data.describeStats and calcLib and calcLib.buildSkillInstanceStats then
							local ge = gem.gemData.grantedEffect
							for _, ss in ipairs(ge.statSets or {}) do
								local inst = { level = gem.level or gem.gemData.naturalMaxLevel or 1, quality = gem.quality or 0 }
								local stats = calcLib.buildSkillInstanceStats(inst, ge, ss, false)
								local descs, line_map = build.data.describeStats(stats, ss.statDescriptionScope)
								for _, dline in ipairs(descs or {}) do
									local st_key = line_map and line_map[dline]
									if st_key and not ((ss.statMap and ss.statMap[st_key]) or (build.data.skillStatMap and build.data.skillStatMap[st_key])) then
										local uentry = string.format("Support '%s': %s [%s]", sname, dline:gsub("[\r\n]+", " "), tostring(st_key))
										table.insert(unsupported_mods, uentry)
										table.insert(warnings, "Unsupported gem effect in PoB2: " .. uentry)
									end
								end
							end
						end
					end
				end
			end
		end
	end
	for _, mg in ipairs(missing_gems) do
		table.insert(unsupported_mods, mg)
		table.insert(warnings, mg)
	end

	local unmet_requirements = {}
	if out.ReqStr and out.Str and out.ReqStr > out.Str then
		local m = string.format("Unmet Strength requirement: have %d, need %d", out.Str, out.ReqStr)
		table.insert(warnings, m)
		table.insert(unmet_requirements, m)
	end
	if out.ReqDex and out.Dex and out.ReqDex > out.Dex then
		local m = string.format("Unmet Dexterity requirement: have %d, need %d", out.Dex, out.ReqDex)
		table.insert(warnings, m)
		table.insert(unmet_requirements, m)
	end
	if out.ReqInt and out.Int and out.ReqInt > out.Int then
		local m = string.format("Unmet Intelligence requirement: have %d, need %d", out.Int, out.ReqInt)
		table.insert(warnings, m)
		table.insert(unmet_requirements, m)
	end
	if out.SpiritUnreserved and out.SpiritUnreserved < 0 then
		local m = string.format("Negative unreserved Spirit: %d", out.SpiritUnreserved)
		table.insert(warnings, m)
		table.insert(unmet_requirements, m)
	end
	if out.ManaUnreserved and out.ManaUnreserved < 0 then
		local m = string.format("Negative unreserved Mana: %d", out.ManaUnreserved)
		table.insert(warnings, m)
		table.insert(unmet_requirements, m)
	end
	if out.ManaCost and out.ManaUnreserved and out.ManaCost > out.ManaUnreserved then
		local m = string.format("Skill ManaCost (%d) exceeds ManaUnreserved (%d)", out.ManaCost, out.ManaUnreserved)
		table.insert(warnings, m)
		table.insert(unmet_requirements, m)
	end
	if out.LifeUnreserved and out.LifeUnreserved <= 0 then
		local m = string.format("Unreserved Life <= 0: %d", out.LifeUnreserved)
		table.insert(warnings, m)
		table.insert(unmet_requirements, m)
	end
	if not any_full_dps then
		table.insert(warnings, "No socket group has includeInFullDPS=true; FullDPS may be 0 or omitted")
	end

	local main_env = build.calcsTab and build.calcsTab.mainEnv or nil
	local skill_type_rev = {}
	if type(SkillType) == "table" then
		for st_name, st_num in pairs(SkillType) do
			if type(st_num) == "number" then
				skill_type_rev[st_num] = st_name
			end
		end
	end

	local main_group = socket_groups[build.mainSocketGroup or 1]
	local active_skill_name = nil
	local active_skill_id = nil
	local skill_part_name = nil
	local main_skill_flags = {}
	local main_skill_types = {}

	local resolved_active = nil
	if main_group and main_group.displaySkillList and main_group.displaySkillList[main_group.mainActiveSkill or 1] then
		resolved_active = main_group.displaySkillList[main_group.mainActiveSkill or 1]
	elseif main_env and main_env.player and main_env.player.mainSkill then
		resolved_active = main_env.player.mainSkill
	end
	if resolved_active then
		if resolved_active.activeEffect and resolved_active.activeEffect.grantedEffect then
			active_skill_name = resolved_active.activeEffect.grantedEffect.name
			active_skill_id = resolved_active.activeEffect.grantedEffect.id
		end
		if resolved_active.activeEffect and resolved_active.activeEffect.srcInstance then
			skill_part_name = resolved_active.activeEffect.srcInstance.skillPartName
		end
		local fl_tbl = resolved_active.skillFlags
			or (resolved_active.activeEffect and resolved_active.activeEffect.statSet and resolved_active.activeEffect.statSet.skillFlags)
			or (resolved_active.activeEffect and resolved_active.activeEffect.statSetCalcs and resolved_active.activeEffect.statSetCalcs.skillFlags)
		if type(fl_tbl) == "table" then
			for fk, fv in pairs(fl_tbl) do
				if fv == true and type(fk) == "string" then
					table.insert(main_skill_flags, fk)
				end
			end
			table.sort(main_skill_flags)
		end
		if type(resolved_active.skillTypes) == "table" then
			for tk, tv in pairs(resolved_active.skillTypes) do
				if tv == true and skill_type_rev[tk] then
					table.insert(main_skill_types, skill_type_rev[tk])
				end
			end
			table.sort(main_skill_types)
		end
	end

	local socket_groups_detail = {}
	for g_idx, grp in ipairs(socket_groups) do
		local act_list = {}
		local supporting_src_set = {}
		for _, act_sk in ipairs(grp.displaySkillList or {}) do
			local ge = act_sk.activeEffect and act_sk.activeEffect.grantedEffect
			local sup_names = {}
			for e_i = 2, #(act_sk.effectList or {}) do
				local eff = act_sk.effectList[e_i]
				if eff and eff.grantedEffect then
					table.insert(sup_names, eff.grantedEffect.name or eff.grantedEffect.id or "?")
				end
				if eff and eff.srcInstance then
					supporting_src_set[eff.srcInstance] = true
				end
			end
			local act_stypes = {}
			if type(act_sk.skillTypes) == "table" then
				for tk, tv in pairs(act_sk.skillTypes) do
					if tv == true and skill_type_rev[tk] then
						table.insert(act_stypes, skill_type_rev[tk])
					end
				end
				table.sort(act_stypes)
			end
			table.insert(act_list, {
				name = (ge and ge.name) or "Unknown",
				skill_id = (ge and ge.id) or dkjson.null,
				skill_types = act_stypes,
				supported_by = sup_names,
			})
		end
		local gem_details = {}
		for slot_i, gm in ipairs(grp.gemList or {}) do
			local gd = gm.gemData
			local ge = gd and gd.grantedEffect
			local is_sup = (ge and ge.support == true) or false
			local fam = (gd and gd.gemFamily) or (ge and ge.gemFamily and ge.gemFamily[1]) or nil
			table.insert(gem_details, {
				gem_index = slot_i,
				name = (gd and gd.name) or gm.nameSpec or "",
				gem_id = (gd and gd.id) or gm.gemId or dkjson.null,
				skill_id = (ge and ge.id) or gm.skillId or dkjson.null,
				is_support = is_sup,
				gem_family = fam or dkjson.null,
				level = tonumber(gm.level) or 1,
				quality = tonumber(gm.quality) or 0,
				natural_max_level = (gd and gd.naturalMaxLevel) or dkjson.null,
				enabled = (gm.enabled ~= false),
				is_active_supporting = is_sup and (supporting_src_set[gm] == true),
			})
		end
		table.insert(socket_groups_detail, {
			group_index = g_idx,
			label = grp.label or "",
			slot = grp.slot or dkjson.null,
			enabled = (grp.enabled ~= false),
			include_in_full_dps = (grp.includeInFullDPS == true),
			active_skills = act_list,
			gems = gem_details,
		})
	end

	local active_buffs = {}
	local active_debuffs = {}
	if main_env then
		if type(main_env.buffs) == "table" then
			for bk, _ in pairs(main_env.buffs) do
				table.insert(active_buffs, tostring(bk))
			end
			table.sort(active_buffs)
		end
		if type(main_env.debuffs) == "table" then
			for dk_name, _ in pairs(main_env.debuffs) do
				table.insert(active_debuffs, tostring(dk_name))
			end
			table.sort(active_debuffs)
		end
	end

	local weapon_types = {}
	if build.itemsTab and build.itemsTab.activeItemSet and build.itemsTab.items then
		for _, wslot in ipairs({ "Weapon 1", "Weapon 2", "Weapon 1 Swap", "Weapon 2 Swap" }) do
			local sd = build.itemsTab.activeItemSet[wslot]
			if type(sd) == "table" and type(sd.selItemId) == "number" and sd.selItemId > 0 then
				local it = build.itemsTab.items[sd.selItemId]
				if it then
					weapon_types[wslot] = {
						name = it.name or "",
						base_name = it.baseName or "",
						item_type = it.type or "",
						rarity = it.rarity or "",
					}
				end
			end
		end
	end

	-- Exact Maximum Resistances mirrored from CalcDefence.lua lines 952-962
	local computed_extra = {}
	if main_env and main_env.player and main_env.player.modDB and build.data and build.data.misc then
		local pmod = main_env.player.modDB
		local max_cap = build.data.misc.MaxResistCap or 90
		local block_applies = pmod:Flag(nil, "MaxBlockChanceModsApplyMaxResist")
		local block_bonus = 0
		if block_applies then
			block_bonus = pmod:Override(nil, "BlockChanceMax") and 0 or pmod:Sum("BASE", nil, "BlockChanceMax")
		end
		local is_elem = { Fire = true, Cold = true, Lightning = true, Chaos = false }
		for _, elem in ipairs({ "Fire", "Cold", "Lightning", "Chaos" }) do
			local rmax = pmod:Override(nil, elem .. "ResistMax")
			if not rmax then
				local s = pmod:Sum("BASE", nil, elem .. "ResistMax", is_elem[elem] and "ElementalResistMax" or nil)
				if block_applies then
					s = s + block_bonus
				end
				rmax = math.min(max_cap, s)
			end
			local trun = math.modf(rmax)
			computed_extra[elem .. "ResistMax"] = trun
		end
	end

	local allocated_nodes = 0
	if build.spec and build.spec.CountAllocNodes then
		local n = build.spec:CountAllocNodes()
		allocated_nodes = tonumber(n) or 0
	end

	local field_list = request.fields or {}
	local raw_metrics = {}
	for _, field_name in ipairs(field_list) do
		local val = out[field_name]
		if val == nil then
			val = computed_extra[field_name]
		end
		if type(val) == "number" then
			if val ~= val or val == math.huge or val == -math.huge then
				raw_metrics[field_name] = dkjson.null
			else
				raw_metrics[field_name] = val
			end
		else
			raw_metrics[field_name] = dkjson.null
		end
	end

	local exported_xml = nil
	if request.skip_export_xml ~= true then
		local save_ok, saved_or_err = pcall(function()
			return build:SaveDB("exilemind_export")
		end)
		if save_ok and type(saved_or_err) == "string" then
			exported_xml = saved_or_err
		else
			table.insert(warnings, "SaveDB failed: " .. tostring(saved_or_err))
		end
	end

	local status = "ok"
	local rejection_reason = dkjson.null
	local error_message = dkjson.null

	if #duplicate_reasons > 0 and request.enforce_legality ~= false then
		status = "invalid"
		rejection_reason = "duplicate_support_gem"
		error_message = table.concat(duplicate_reasons, "; ")
	elseif #incompatible_reasons > 0 and request.enforce_legality ~= false then
		status = "invalid"
		rejection_reason = "incompatible_skill_type"
		error_message = table.concat(incompatible_reasons, "; ")
	elseif #unsupported_mods > 0 and request.fail_on_unsupported ~= false then
		status = "unsupported"
		rejection_reason = "unsupported_effect"
		error_message = table.concat(unsupported_mods, "; ")
	elseif #unmet_requirements > 0 and request.enforce_requirements == true then
		status = "invalid"
		rejection_reason = "unmet_requirements"
		error_message = table.concat(unmet_requirements, "; ")
	end

	local lua_eval_ms = (os.clock() - eval_t0) * 1000.0
	collectgarbage("step", 200)

	return {
		status = status,
		rejection_reason = rejection_reason,
		error_message = error_message,
		engine = engine_info,
		build_summary = {
			class_name = (build.spec and build.spec.curClassName) or nil,
			ascendancy_name = (build.spec and build.spec.curAscendClassName) or nil,
			character_level = build.characterLevel or nil,
			target_version = build.targetVersion or nil,
			tree_version = (build.spec and build.spec.treeVersion) or nil,
			allocated_nodes = allocated_nodes,
			socket_groups_count = #socket_groups,
			main_socket_group = build.mainSocketGroup or 1,
			active_skill_name = active_skill_name or dkjson.null,
			active_skill_id = active_skill_id or dkjson.null,
			skill_part_name = skill_part_name or dkjson.null,
			skill_flags = main_skill_flags,
			skill_types = main_skill_types,
			socket_groups_detail = socket_groups_detail,
			active_buffs = active_buffs,
			active_debuffs = active_debuffs,
			has_active_minions = (main_env and main_env.minion ~= nil) or false,
			weapon_types = weapon_types,
			equipped_items_count = equipped_items_count,
			any_include_in_full_dps = any_full_dps,
		},
		raw_metrics = raw_metrics,
		unsupported_mods = unsupported_mods,
		warnings = warnings,
		exported_xml = exported_xml or dkjson.null,
		timing = {
			lua_boot_ms = boot_ms_for_call,
			lua_eval_ms = lua_eval_ms,
		},
	}
end

if EXILEMIND_DAEMON_MODE then
	-- Signal readiness immediately after one-time boot
	protocol_stdout:write("EXILEMIND_JSONL:" .. dkjson.encode({
		event = "ready",
		status = boot_ok and "ok" or "error",
		engine = engine_info,
		lua_boot_ms = initial_lua_boot_ms,
	}) .. "\n")
	protocol_stdout:flush()

	while true do
		local line = real_io_read("*l")
		if not line then
			break
		end
		local trimmed = line:match("^%s*(.-)%s*$")
		if #trimmed > 0 then
			local req, _, dec_err = dkjson.decode(trimmed, 1, nil)
			if not req then
				protocol_stdout:write("EXILEMIND_JSONL:" .. dkjson.encode({
					status = "error",
					error_message = "Invalid JSONL request: " .. tostring(dec_err),
					timing = { lua_boot_ms = 0.0, lua_eval_ms = 0.0 },
				}) .. "\n")
				protocol_stdout:flush()
			elseif req.action == "shutdown" then
				protocol_stdout:write("EXILEMIND_JSONL:" .. dkjson.encode({ status = "ok", event = "shutdown" }) .. "\n")
				protocol_stdout:flush()
				break
			else
				local ok_call, resp_or_err = pcall(handle_request, req, 0.0)
				local out_payload
				if ok_call and type(resp_or_err) == "table" then
					out_payload = resp_or_err
				else
					out_payload = {
						status = "error",
						error_message = "Unhandled daemon bridge exception: " .. strip_pob_colors(tostring(resp_or_err)),
						timing = { lua_boot_ms = 0.0, lua_eval_ms = 0.0 },
					}
				end
				protocol_stdout:write("EXILEMIND_JSONL:" .. dkjson.encode(out_payload, { indent = false }) .. "\n")
				protocol_stdout:flush()
			end
		end
	end
else
	local function write_file_response(payload)
		local encoded = dkjson.encode(payload, { indent = false })
		local f, err = io.open(EXILEMIND_RESPONSE_PATH, "wb")
		if not f then
			error("Cannot open response file: " .. tostring(err))
		end
		f:write(encoded)
		f:close()
	end

	local req_raw, req_err = read_file(EXILEMIND_REQUEST_PATH)
	if not req_raw then
		write_file_response({
			status = "error",
			error_message = "Failed to read request JSON: " .. tostring(req_err),
		})
		return
	end
	local request, _, decode_err = dkjson.decode(req_raw, 1, nil)
	if not request then
		write_file_response({
			status = "error",
			error_message = "Failed to decode request JSON: " .. tostring(decode_err),
		})
		return
	end
	local resp = handle_request(request, initial_lua_boot_ms)
	write_file_response(resp)
end
