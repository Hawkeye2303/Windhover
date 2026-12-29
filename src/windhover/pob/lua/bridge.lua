-- windhover's bridge to Path of Building's calculations (our own code, MIT like the rest
-- of the project). It follows the calls PoB's own item tooltip makes for its "Equipping
-- this item will give you" lines (ItemsTab:AddItemTooltip: GetMiscCalculator, repSlotName,
-- repItem, then Build:AddStatComparesToTooltip over PoB's own display stat list): a side
-- calculation that never changes the loaded build.
--
-- One JSON request in, one JSON answer out: handle_json('{"method": ..., "params": {...}}').
-- Nothing here writes a file, touches the network or reads anything but its arguments.
-- The only state it changes is in this process's memory: the build's main skill when the user
-- chose another skill for DPS (set_dps_skill), and for the length of one calculation the
-- active weapon set, an off-hand that can't stay and PoB's list entry for sceptres (sideCalc;
-- each put back at once).

local json = require("dkjson")

local bridge = { }
local handlers = { }

local function settle(maxFrames)
	-- PoB recalculates on its next frame after something set buildFlag
	for _ = 1, maxFrames or 30 do
		if not build.buildFlag and build.calcsTab and build.calcsTab.mainOutput then
			return
		end
		runCallback("OnFrame")
	end
	if build.buildFlag then
		error("Path of Building did not finish calculating")
	end
end

local function finite(v)
	return type(v) == "number" and v == v and v ~= math.huge and v ~= -math.huge
end

-- Numbers we read from PoB's output table (calcsTab.mainOutput or a side calculation): the
-- tiles, the requirement and resistance warnings, and the tool's checks
local METRICS = {
	"CombinedDPS", "TotalDPS", "TotalDot", "FullDPS", "AverageDamage", "Speed",
	"Life", "LifeUnreserved", "EnergyShield", "Mana", "ManaUnreserved", "Spirit", "TotalEHP",
	"Armour", "Evasion", "Ward",
	"FireResist", "ColdResist", "LightningResist", "ChaosResist",
	"FireResistTotal", "ColdResistTotal", "LightningResistTotal", "ChaosResistTotal",
	"FireResistOverCap", "ColdResistOverCap", "LightningResistOverCap", "ChaosResistOverCap",
	"MissingFireResist", "MissingColdResist", "MissingLightningResist", "MissingChaosResist",
	"Str", "Dex", "Int", "ReqStr", "ReqDex", "ReqInt",
	"PhysicalMaximumHitTaken", "FireMaximumHitTaken", "ColdMaximumHitTaken",
	"LightningMaximumHitTaken", "ChaosMaximumHitTaken", "EffectiveMovementSpeedMod",
}

-- More keys the app asks for (data/pob_stats.json, the numbers the Build page's All stats
-- and the upgrade search's goals show; v0.47.0): set_keys, read by every metrics() call
local extraKeys = { }

local function metrics(output)
	local out = { }
	for _, key in ipairs(METRICS) do
		if finite(output[key]) then out[key] = output[key] end
	end
	for _, key in ipairs(extraKeys) do
		if finite(output[key]) then out[key] = output[key] end
	end
	out.ChaosInoculation = output.ChaosInoculation and true or nil
	return out
end

-- PoB's comparison list, as Build:CompareStatList builds its tooltip lines (same filters:
-- the main skill's flags, childStat and SkillDPS left out, a change above 0.001, the stat's
-- condition on either side). Returned as data, not text: the app formats it (pob/view.py) and
-- tools/pob_compare.py --tooltip checks that the text equals PoB's own tooltip line by line.
local function skillFlagOn(actor, flag)
	local skill = actor and actor.mainSkill
	local effect = skill and skill.activeEffect
	local flags = effect and effect.statSet and effect.statSet.skillFlags
	return flags and flags[flag] and true or false
end

local function condition(statData, value, output)
	if not statData.condFunc then return true end
	local ok, res = pcall(statData.condFunc, value, output)
	return ok and res and true or false
end

local function compareList(lines, statList, actor, baseOutput, compareOutput, minion)
	local section = 0
	for index, statData in ipairs(statList) do
		if not statData.stat and not statData.label then
			section = section + 1      -- PoB's blank entries separate the sidebar's groups
		end
		if statData.stat and (not statData.flag or skillFlagOn(actor, statData.flag))
				and not statData.childStat and statData.stat ~= "SkillDPS" then
			local after = compareOutput[statData.stat] or 0
			local before = baseOutput[statData.stat] or 0
			if type(after) == "number" and type(before) == "number" then
				local diff = after - before
				if statData.stat == "FullDPS" and not compareOutput[statData.stat] then
					diff = 0
				end
				if (diff > 0.001 or diff < -0.001) and finite(diff)
						and (condition(statData, after, compareOutput)
							or condition(statData, before, baseOutput)) then
					lines[#lines + 1] = {
						stat = statData.stat, label = statData.label, fmt = statData.fmt or "d",
						scale = (statData.pc or statData.mod) and 100 or 1,
						compPercent = statData.compPercent and true or false,
						lowerIsBetter = statData.lowerIsBetter and true or false,
						-- exact: dkjson writes numbers with 14 digits, a value at a
						-- rounding edge could then format differently from PoB's own line
						before = string.format("%.17g", before),
						after = string.format("%.17g", after), minion = minion or nil,
						section = section, order = index,
					}
				end
			end
		end
	end
end

local function statChanges(baseOutput, compareOutput)
	local lines = { }
	local env = build.calcsTab.mainEnv
	if env.player.mainSkill.minion and baseOutput.Minion and compareOutput.Minion then
		compareList(lines, build.minionDisplayStats, env.minion, baseOutput.Minion,
			compareOutput.Minion, true)
	end
	compareList(lines, build.displayStats, env.player, baseOutput, compareOutput, false)
	return lines
end

-- The skill the DPS tile follows: the build's main skill (or the one the user chose on the
-- Build page, set_dps_skill), or PoB's Full DPS. The number is the first of these PoB has
-- for the skill, from its minion's output for a minion skill.
local DPS_KEYS = { "CombinedDPS", "TotalDPS", "TotalDotDPS", "CombinedAvg", "AverageDamage" }
local dpsMode = "main"

local function dpsChange(baseOutput, compareOutput)
	if dpsMode == "full" then
		return { stat = "FullDPS", before = baseOutput.FullDPS or 0,
			after = compareOutput.FullDPS or baseOutput.FullDPS or 0, full = true }
	end
	local env = build.calcsTab.mainEnv
	local minion = env.player.mainSkill.minion and baseOutput.Minion and compareOutput.Minion
	local b = minion and baseOutput.Minion or baseOutput
	local a = minion and compareOutput.Minion or compareOutput
	for _, key in ipairs(DPS_KEYS) do
		if finite(b[key]) and b[key] > 0 then
			return { stat = key, before = b[key], after = finite(a[key]) and a[key] or 0,
				minion = minion and true or nil }
		end
	end
	return { stat = "CombinedDPS", before = 0, after = finite(a.CombinedDPS) and a.CombinedDPS or 0 }
end

local function mainSkillName()
	local env = build.calcsTab.mainEnv
	local skill = env and env.player and env.player.mainSkill
	if skill and skill.activeEffect and skill.activeEffect.grantedEffect then
		return skill.activeEffect.grantedEffect.name
	end
	local group = build.skillsTab.socketGroupList[build.mainSocketGroup]
	return group and group.displayLabel or nil
end

-- The build's skills for the Build page's DPS choice: every active skill of every socket
-- group, keyed by group label and skill name (indices change when the build is edited)
local function skillList()
	local out = { }
	for gi, group in ipairs(build.skillsTab.socketGroupList) do
		for si, skill in ipairs(group.displaySkillList or { }) do
			local effect = skill.activeEffect
			local name = effect and effect.grantedEffect and effect.grantedEffect.name
			if name then
				out[#out + 1] = { group = group.displayLabel or "", skill = name,
					enabled = group.enabled and true or false,
					fullDPS = group.includeInFullDPS and true or false,
					main = gi == build.mainSocketGroup
						and si == (group.mainActiveSkill or 1) or nil }
			end
		end
	end
	return out
end

local function usesFullDPS()
	for _, group in ipairs(build.skillsTab.socketGroupList) do
		if group.includeInFullDPS and group.enabled then return true end
	end
	return false
end

local function titleOf(list, id)
	local entry = list and list[id]
	return entry and (entry.title or "Default") or nil
end

local function itemInfo(item)
	if not item then return nil end
	return { name = item.name, base = item.baseName, rarity = item.rarity, type = item.type,
		raw = item:BuildRaw() }
end

-- The item set's active weapon set as a number. Path of Building 0.25.0 (2026-12-11, a third
-- weapon set) keeps it as `weaponSet` (1, 2 or 3); before, as the flag `useSecondWeaponSet`.
-- Both are served; the app itself only ever asks for set 1 or 2, and a build whose own set
-- is the third is put back to it.
local function activeSet()
	local set = build.itemsTab.activeItemSet
	if not set then return 1 end
	if set.weaponSet ~= nil then return tonumber(set.weaponSet) or 1 end
	return set.useSecondWeaponSet and 2 or 1
end

-- The weapon set the worker calculates in. PoB's side calculation reuses data of the last full
-- calculation (each passive node's final mods, the calculation cache), so the other weapon
-- set is calculated as PoB's own "I"/"II" buttons do it: switch the set (and, when the main
-- skill comes from the other set's weapon, the main group, as the buttons do), then a full
-- recalculation. The build's own set is put back the same way, lazily: before the next
-- request that needs it (ownSet), so comparing weapons one after another costs one
-- recalculation each. Never saved anywhere.
local ownSet       -- { number = the build's own weapon set, group = its main socket group }
local loadedMain   -- the build's own main skill selection (set_dps_skill restores it)

local function switchTo(set, group)
	local itemSet = build.itemsTab.activeItemSet
	if itemSet.weaponSet ~= nil then
		itemSet.weaponSet = set
	else
		itemSet.useSecondWeaponSet = set == 2
	end
	if group then
		build.mainSocketGroup = group
	else
		local current = build.skillsTab.socketGroupList[build.mainSocketGroup]
		local slots = build.itemsTab.slots
		if current and current.slot and slots[current.slot] and slots[current.slot].weaponSet ~= set then
			for index, other in ipairs(build.skillsTab.socketGroupList) do
				if other.slot and slots[other.slot] and slots[other.slot].weaponSet == set then
					build.mainSocketGroup = index
					break
				end
			end
		end
	end
	build.buildFlag = true
	settle(40)
end

local function inSet(set)
	set = tonumber(set) or 1
	if activeSet() == set then return end
	if not ownSet then
		ownSet = { number = activeSet(), group = build.mainSocketGroup }
	end
	if ownSet.number == set then
		local saved = ownSet
		ownSet = nil
		switchTo(saved.number, saved.group)
	else
		switchTo(set)
	end
end

local function backToOwnSet()
	if ownSet then
		local saved = ownSet
		ownSet = nil
		switchTo(saved.number, saved.group)
	end
end

local function ownSetNumber()
	if ownSet then return ownSet.number end
	return activeSet()
end

-- How many weapon sets the build has (v0.79.12). Path of Building 0.25.0 has a third one with
-- "Gain an additional Weapon Set" (or when it is the active set), and says so itself
-- (ItemsTab:GetWeaponSetCount); before, always two.
-- PoB counts 3 while the third set is the active one, and the worker may be in another set
-- for a while (inSet puts the build's own set back lazily): the build's own set counts too.
local function weaponSetCount()
	local items = build.itemsTab
	local count = 2
	if type(items.GetWeaponSetCount) == "function" then
		local ok, n = pcall(items.GetWeaponSetCount, items)
		if ok and tonumber(n) then count = tonumber(n) end
	end
	return math.max(count, ownSetNumber())
end

-- 'Weapon 1 Swap' / 'Weapon 1 Set 3' -> 'Weapon 1'. The app asks for weapon slots by name
-- (data/pob.json lists the first two sets'); a third set's slot is asked when its first
-- set's slot is
local function baseSlotName(name)
	return (name:gsub(" Swap$", ""):gsub(" Set 3$", ""))
end

-- 1.0.2.12: whether the main skill's socket group is switched on for weapon set `set` (PoB 2's
-- per-group "set1"/"set2"/"set3"; an older PoB has none: true). When it is off, PoB calculates
-- the main skill in the first set it is on for (SkillsTab:GetSocketGroupWeaponSet), so that
-- set's numbers are another set's.
local function mainUsedIn(set)
	local group = build.skillsTab.socketGroupList[build.mainSocketGroup]
	return not group or group["set" .. set] ~= false
end

-- 1.0.2.12: how many weapons (main hand and off-hand) weapon set `set` holds in the build
local function weaponsIn(set)
	local items = build.itemsTab
	local count = 0
	for name, slot in pairs(items.slots) do
		local base = baseSlotName(name)
		if slot.weaponSet == set and (base == "Weapon 1" or base == "Weapon 2")
				and (slot.selItemId or 0) ~= 0 and items.items[slot.selItemId] then
			count = count + 1
		end
	end
	return count
end

-- The slots PoB's tooltip compares: shown and active. `set` = 1 or 2 also takes that weapon
-- set's weapon slots (their shown() follows the active set, so they are matched by name).
local function slotsFor(set)
	local items = build.itemsTab
	local active = activeSet()
	set = set or active
	local list = { }
	for name, slot in pairs(items.slots) do
		local ok
		if slot.weaponSet then
			-- weapon slots and the jewel sockets of weapons: only the asked set's
			ok = not slot.inactive and slot.weaponSet == set
				and (set == active and (not slot.shown or slot.shown()) or set ~= active)
		else
			ok = not slot.inactive and (not slot.shown or slot.shown())
		end
		if ok then list[#list + 1] = { name = name, slot = slot } end
	end
	table.sort(list, function(a, b) return a.name < b.name end)
	return list
end

local function equipped()
	local out = { }
	for _, entry in ipairs(slotsFor()) do
		local item = build.itemsTab.items[entry.slot.selItemId]
		if item and not entry.slot.nodeId then
			out[entry.name] = itemInfo(item)
		end
	end
	return out
end

-- The main skill's flags that are on (projectile, attack, hit, …): PoB's sidebar shows some
-- numbers only for a skill with one of them (Projectile Count for projectile skills), and
-- the Build page's All stats does the same with Recalculate's numbers (v0.48.0)
local function mainSkillFlags()
	local env = build.calcsTab.mainEnv
	local skill = env and env.player and env.player.mainSkill
	local effect = skill and skill.activeEffect
	local flags = effect and effect.statSet and effect.statSet.skillFlags
	local out = { }
	for name, on in pairs(flags or { }) do
		if on == true and type(name) == "string" then out[#out + 1] = name end
	end
	table.sort(out)
	return out
end

local function summary()
	local spec = build.spec
	local items = build.itemsTab
	local skills = build.skillsTab
	return {
		name = build.buildName,
		level = build.characterLevel,
		class = spec and spec.curClassName,
		ascendancy = spec and spec.curAscendClassName,
		mainSkill = mainSkillName(),
		itemSet = titleOf(items.itemSets, items.activeItemSetId),
		skillSet = titleOf(skills.skillSets, skills.activeSkillSetId),
		tree = titleOf(build.treeTab.specList, build.treeTab.activeSpec),
		treeVersion = spec and spec.treeVersion,
		weaponSet = ownSetNumber(), weaponSets = weaponSetCount(),
		metrics = metrics(build.calcsTab.mainOutput),
		equipped = equipped(),
		skills = skillList(),
		fullDPS = usesFullDPS(),
		dpsMode = dpsMode,
		skillFlags = mainSkillFlags(),
	}
end

-- The item's mod lines as PoB reads them: its value for each roll range (the same as its own
-- tooltip shows) and whether PoB can calculate the line ("Not supported in PoB yet" when not)
local LINE_GROUPS = { { "enchant", "enchantModLines" }, { "rune", "runeModLines" },
	{ "implicit", "implicitModLines" }, { "explicit", "explicitModLines" } }

local function readLines(item)
	local out = { }
	for _, group in ipairs(LINE_GROUPS) do
		for _, modLine in ipairs(item[group[2]] or { }) do
			if item:CheckModLineVariant(modLine) then
				local scalar = modLine.displayValueScalar
					and (modLine.valueScalar or 1) * modLine.displayValueScalar or modLine.valueScalar
				local text = modLine.line
				if modLine.range or modLine.displayValueScalar then
					text = itemLib.applyRange(modLine.line, modLine.range or main.defaultItemAffixQuality,
						scalar, modLine.corruptedRange)
				end
				out[#out + 1] = { kind = group[1], text = (text:gsub("\n", " ")),
					counted = not modLine.extra }
			end
		end
	end
	return out
end

local function unsupported(item)
	local out = { }
	for _, line in ipairs(readLines(item)) do
		if not line.counted then out[#out + 1] = line.text end
	end
	return out
end

-- Path of Building 0.25.0 (2026-12-11) made a class's constructor a method of the object,
-- new("Item"):Item(raw), and refuses the older new("Item", raw); before it, only the older
-- form existed. Both versions are served: the method when the object has one.
local function construct(className, ...)
	local object = new(className)
	local init = object[className]
	if type(init) == "function" then return init(object, ...) end
	if select("#", ...) == 0 then return object end
	return new(className, ...)
end

local function parseItem(raw)
	local item = construct("Item", raw)
	if not item.base then
		return nil, "Path of Building doesn't know this item's base type"
	end
	item:BuildModList()
	return item
end

local function twoHanded(item)
	return item.base and item.base.tags and item.base.tags.twohand
end

-- What makes a jewel one PoB's side calculation can't show correctly. These are applied when
-- PoB builds the passive tree from the equipped items (PassiveSpec), not in the side
-- calculation its tooltip uses: Timeless conquests ("timeless"); passives that may be
-- allocated without being connected, from a radius or another class's start (From Nothing,
-- Intuitive Leap-like, Split Personality: "allocates"); jewel sockets a jewel adds (Voices:
-- "sockets"). Replacing such a jewel keeps its conquered or orphaned passives and sockets in
-- the calculation; putting one in doesn't add them. Checked against PoB 0.23.1's source
-- (PassiveSpec BuildAllDependsAndPaths, ResolveGrantedPassiveNodes) and its own tooltip.
-- Lines PoB doesn't support are counted separately (notCounted): the rest of the jewel is.
local function hasMod(item, name, test)
	for _, mod in ipairs(item.modList or { }) do
		if mod.name == name and (not test or test(mod)) then return true end
	end
	return false
end

local function jewelInfo(item)
	if not item or item.type ~= "Jewel" then return nil end
	local data = item.jewelData or { }
	local reasons = { }
	if data.conqueredBy then reasons[#reasons + 1] = "timeless" end
	if data.intuitiveLeapLike or data.fromNothingKeystone or hasMod(item, "AlternateClassStart") then
		reasons[#reasons + 1] = "allocates"
	end
	if hasMod(item, "GrantedPassive", function(mod)
			return type(mod.value) == "table" and mod.value.type == "SinisterJewelSockets" end) then
		reasons[#reasons + 1] = "sockets"
	end
	return { unique = (item.rarity == "UNIQUE" or item.rarity == "RELIC") or nil,
		radius = item.jewelRadiusIndex and true or nil,
		reasons = reasons, notCounted = unsupported(item) }
end

-- An off-hand that can't stay with `item` in the main hand (PoB's own rule,
-- IsItemValidForSlot with the new main hand: a quiver stays with a bow, a focus with a staff
-- under Instruments of Power, a two-handed axe/mace/sword under Giant's Blood, …)
local TEMP_ID = -73
local function displacedOffhand(slotName, item)
	if not slotName:match("^Weapon 1") then return nil end
	local items = build.itemsTab
	local offName = slotName:gsub("^Weapon 1", "Weapon 2")
	local off = items.slots[offName]
	local offItem = off and items.items[off.selItemId]
	if not offItem then return nil end
	local fake = { }
	for key, value in pairs(items.activeItemSet) do fake[key] = value end
	fake[slotName] = { selItemId = TEMP_ID }
	items.items[TEMP_ID] = item
	local ok, valid = pcall(items.IsItemValidForSlot, items, offItem, offName, fake)
	items.items[TEMP_ID] = nil
	if ok and valid then return nil end
	return off, offItem
end

-- 1.0.19.8: PoB's side calculation empties the off-hand when the new main hand isn't `oneHand`
-- in its weapon type list (Modules/CalcSetup.lua "overrideTwoHand"), and sceptres aren't in
-- that list (0.27.0 to 0.28.1), so a sceptre lost the shield, focus or second sceptre beside
-- it. For a sceptre in a main hand the list gets this entry for the length of one
-- calculation. Nothing else in it asks for a sceptre: the other readers look up a weapon's
-- damage data, which sceptres don't have. The entry holds `oneHand` alone, so a reader PoB
-- adds later that needs more fails instead of counting wrong. A PoB that lists sceptres
-- itself keeps its own entry. Answers the list to change, or nil.
local SCEPTRE = "Sceptre"
local function listWithoutSceptre(slotName, item)
	if not slotName:match("^Weapon 1") or not item.base or item.base.type ~= SCEPTRE then
		return nil
	end
	local list = build.data.weaponTypeInfo
	return type(list) == "table" and list[SCEPTRE] == nil and list or nil
end

-- One side calculation: the build with `item` in `slotName`; an off-hand that can't stay
-- with it is emptied for this one calculation (its selection is put back at once).
-- keepOffhand (the tooltip check only): exactly as PoB's tooltip, its mistakes included
local function sideCalc(calcFunc, slotName, item, keepOffhand, weaponSet)
	local off = not keepOffhand and displacedOffhand(slotName, item)
	local list = not keepOffhand and listWithoutSceptre(slotName, item)
	local saved = off and off.selItemId
	if off then off.selItemId = 0 end
	if list then list[SCEPTRE] = { oneHand = true } end
	local ok, result = pcall(calcFunc, { repSlotName = slotName, repItem = item,
		weaponSet = weaponSet })
	if list then list[SCEPTRE] = nil end
	if off then off.selItemId = saved end
	if not ok then error(result, 0) end
	return result
end

handlers.ping = function()
	return { pob = pobLaunch.versionNumber, branch = pobLaunch.versionBranch,
		latestTree = latestTreeVersion }
end

handlers.load_build = function(params)
	ownSet = nil
	loadedMain = nil
	loadBuildFromXML(params.xml, params.name or "")
	settle(40)
	if not build.calcsTab or not build.calcsTab.mainOutput then
		error("Path of Building could not load the build")
	end
	dpsMode = "main"
	local result = summary()
	collectgarbage("collect")      -- the previous build's data
	return result
end

handlers.summary = function()
	backToOwnSet()
	settle()
	return summary()
end

-- The skill for DPS (the Build page's choice; never saved anywhere): {} = the build's own
-- main skill as loaded, {full = true} = PoB's Full DPS, {group, skill} = that skill as the
-- main skill (PoB recalculates the build in memory). Answers what applies now.
handlers.set_dps_skill = function(params)
	backToOwnSet()
	settle()
	if not loadedMain or loadedMain.build ~= build.buildName then
		loadedMain = { build = build.buildName, group = build.mainSocketGroup, active = { } }
		for gi, group in ipairs(build.skillsTab.socketGroupList) do
			loadedMain.active[gi] = group.mainActiveSkill
		end
	end
	local function restore()
		build.mainSocketGroup = loadedMain.group
		for gi, group in ipairs(build.skillsTab.socketGroupList) do
			group.mainActiveSkill = loadedMain.active[gi]
		end
	end
	-- params: { index = the group's position, group = its label, skill = the skill's name },
	-- as read from the build file. Found by position and name first (the file's order is
	-- PoB's), then by label and name, then by name alone; a group PoB fills itself (no gem,
	-- e.g. "On Kill Monster Explosion") by its position and label.
	local found
	local groups = build.skillsTab.socketGroupList
	local function named(gi, wanted)
		local group = groups[gi]
		for si, skill in ipairs(group and group.displaySkillList or { }) do
			local effect = skill.activeEffect
			if effect and effect.grantedEffect and effect.grantedEffect.name == wanted then
				return { gi, si }
			end
		end
	end
	if params.skill then
		local index = tonumber(params.index)
		if index and groups[index] then
			found = named(index, params.skill)
			local group = groups[index]
			if not found and #(group.displaySkillList or { }) == 1
				and ((group.label or "") == (params.group or "") and (params.group or "") ~= ""
					or (group.displayLabel or "") == params.skill) then
				found = { index, 1 }
			end
		end
		for gi, group in ipairs(groups) do
			if found then break end
			if (params.group or "") ~= "" and (group.label or "") == params.group then
				found = named(gi, params.skill)
			end
		end
		for gi in ipairs(groups) do
			if found then break end
			found = named(gi, params.skill)
		end
	end
	local before = build.mainSocketGroup
	restore()
	if found then
		build.mainSocketGroup = found[1]
		build.skillsTab.socketGroupList[found[1]].mainActiveSkill = found[2]
	end
	dpsMode = params.full and usesFullDPS() and "full" or "main"
	build.buildFlag = true
	settle(40)
	return { found = found and true or false, mode = dpsMode, mainSkill = mainSkillName(),
		changed = before ~= build.mainSocketGroup }
end

handlers.parse_item = function(params)
	backToOwnSet()
	local item, err = parseItem(params.raw)
	if not item then return { known = false, error = err } end
	-- params.slot: the off-hand slot this item in that main-hand slot would empty, if any
	local displaces
	if params.slot then
		local off = displacedOffhand(params.slot, item)
		displaces = off and off.slotName or nil
	end
	return { known = true, name = item.name, base = item.baseName, type = item.type,
		rarity = item.rarity, unsupported = unsupported(item), lines = readLines(item),
		levelReq = item.requirements and item.requirements.level or 0,
		twoHanded = twoHanded(item) and true or false, raw = item:BuildRaw(),
		displaces = displaces,
		-- what PoB read from the header and flags (the listing conversion check)
		quality = item.quality or 0, itemLevel = item.itemLevel or 0,
		sockets = #(item.sockets or { }), runes = item.runes or { },
		corrupted = item.corrupted and true or false,
		doubleCorrupted = item.doubleCorrupted and true or false,
		mirrored = item.mirrored and true or false,
		sanctified = item.sanctified and true or false,
		fractured = item.fractured and true or false }
end

-- The upgrade search's fair comparison (v0.47.0, Part 6; params.fill of compare): the user's
-- own runes from the item now in `slotName` put into the listing's empty sockets (only runes
-- that work on this kind of item), and its quality raised to `fill.quality`. A corrupted,
-- mirrored or sanctified item is never changed; no socket is ever added; nothing is filled
-- when PoB can't tell which runes the listing already has. Answers the item to compare and
-- what was assumed (shown as an estimate).
local function fairItem(item, raw, slotName, fill)
	if not fill or (not fill.runes and not fill.quality) then return item, nil end
	local assumed, notes = { }, { }
	item = parseItem(raw)   -- a copy of its own: the one compared in other slots stays as it is
	if item.corrupted or item.mirrored or item.sanctified then
		return item, { notes = { "not changed: the item can't be modified" } }
	end
	local quality = tonumber(fill.quality)
	local changed = false
	if quality and item.base and item.base.quality and (item.quality or 0) < quality then
		assumed[#assumed + 1] = string.format("quality %d %% -> %d %%", item.quality or 0, quality)
		item.quality = quality
		changed = true
	end
	if fill.runes and (item.itemSocketCount or 0) > #(item.runes or { }) then
		local unexplained = false
		for _, modLine in ipairs(item.runeModLines or { }) do
			if not modLine.bonded and not modLine.runeCount then unexplained = true end
		end
		local slot = build.itemsTab.slots[slotName]
		local own = slot and build.itemsTab.items[slot.selItemId]
		local baseType, specificType = item:GetSocketedAugmentTypes()
		local mine = { }
		for _, name in ipairs(own and own.runes or { }) do
			local rune = name ~= "None" and data.itemMods.Runes[name]
			if rune and (rune[baseType] or rune[specificType]) then mine[#mine + 1] = name end
		end
		if unexplained then
			notes[#notes + 1] = "runes not added: Path of Building can't tell which runes it has"
		elseif #mine == 0 then
			notes[#notes + 1] = "runes not added: none of yours fit this item"
		else
			local put = { }
			local i = 1
			while #item.runes < item.itemSocketCount and i <= #mine do
				item.runes[#item.runes + 1] = mine[i]
				put[#put + 1] = mine[i]
				i = i + 1
			end
			if #put > 0 then
				assumed[#assumed + 1] = "your runes in its empty sockets: " .. table.concat(put, ", ")
				changed = true
			end
		end
	end
	if not changed then
		return item, (#notes > 0) and { notes = notes } or nil
	end
	if #(item.runes or { }) > 0 then item:UpdateRunes() end   -- the rune lines from the names
	local again = parseItem(item:BuildRaw())
	if not again then
		return item, { notes = { "not changed: Path of Building couldn't read the changed item" } }
	end
	return again, { assumed = assumed, notes = notes }
end

-- Compares the item against each slot it fits (or the slots asked for). Weapon slots are
-- compared in both weapon sets (params.sets, default the active one), each against the build
-- with that set active, so passives assigned to a set count.
handlers.compare = function(params)
	local sets = params.sets
	if params.allSets then   -- weapons: every weapon set the build has, each against its own
		sets = { }
		for set = 1, weaponSetCount() do sets[set] = set end
	end
	if not sets then backToOwnSet() end
	settle()
	local item, err = parseItem(params.raw)
	if not item then return { known = false, error = err } end
	local items = build.itemsTab
	local wanted
	if params.slots then
		wanted = { }
		for _, name in ipairs(params.slots) do wanted[name] = true end
	end
	local own = ownSetNumber()
	sets = sets or { own }
	-- the set the worker is in first: one recalculation at most
	local current = activeSet()
	table.sort(sets, function(a, b) return (a == current and 0 or 1) < (b == current and 0 or 1) end)
	-- limited uniques (Voices, …) as PoB's tooltip does: when as many are worn as allowed,
	-- only the slots that hold one are compared
	local sameUnique = { }
	local limited = item.limit and (item.rarity == "UNIQUE" or item.rarity == "RELIC")
	if limited then
		local count = 0
		for _, entry in ipairs(slotsFor()) do
			local worn = items.items[entry.slot.selItemId]
			if worn and worn.name == item.name then
				count = count + 1
				sameUnique[entry.name] = true
			end
		end
		limited = count >= item.limit
	end
	local bySet, bases = { }, { }
	local calcBase0
	for _, set in ipairs(sets) do
		inSet(set)
		local results = { }
		bySet[set] = results
		local calcFunc, calcBase = build.calcsTab:GetMiscCalculator()
		-- 1.0.2.12: a set the main skill isn't used with is calculated by PoB in another set
		-- (the set's items not worn at all); asked for in this set, so its defences are its
		-- own (its DPS isn't shown: the app says the skill isn't used with it)
		local mainUsed = mainUsedIn(set)
		local forced
		if not mainUsed then
			local ok, out = pcall(calcFunc, { weaponSet = set })
			if ok and type(out) == "table" then calcBase, forced = out, set end
		end
		if set == own then calcBase0 = calcBase end
		bases[tostring(set)] = { metrics = metrics(calcBase), dps = dpsChange(calcBase, calcBase),
			mainUsed = mainUsed, weapons = weaponsIn(set), skill = mainSkillName() }
		for _, entry in ipairs(slotsFor(set)) do
			local name = entry.name
			local socket = entry.slot.nodeId
			local weaponSlot = entry.slot.weaponSet ~= nil
			-- the other weapon set only adds weapon slots
			local inThisSet = set == own or weaponSlot
			local usable = not socket or (item.type == "Jewel" and build.spec.allocNodes[socket])
			local asked = not wanted or wanted[name] or (socket and wanted["Jewel*"])
				or (entry.slot.weaponSet == 3 and wanted[baseSlotName(name)])
			local allowed = not limited or sameUnique[name]
			if inThisSet and asked and usable and allowed and items:IsItemValidForSlot(item, name) then
				local current = items.items[entry.slot.selItemId]
				local used, fair = fairItem(item, params.raw, name, params.fill)
				-- keepOffhand (the tooltip check only): as PoB's tooltip, which keeps the off-hand
				local output = sideCalc(calcFunc, name, used, params.keepOffhand, forced)
				local res = { slot = name, label = entry.slot.label or name, socket = socket,
					set = weaponSlot and set or nil, base = tostring(set),
					replaces = current and { name = current.name, base = current.baseName,
						rarity = current.rarity, jewel = jewelInfo(current) } or nil,
					metrics = metrics(output), stats = statChanges(calcBase, output),
					dps = dpsChange(calcBase, output), fair = fair }
				local off, offItem = displacedOffhand(name, item)
				if offItem and not params.keepOffhand then
					res.alsoReplaces = { name = offItem.name, base = offItem.baseName,
						rarity = offItem.rarity }
				end
				results[#results + 1] = res
			end
		end
	end
	-- 1.0.3: the answer in one order whatever set the worker was left in (the calculation
	-- starts in that set, to save a recalculation): the build's own set, then the others
	local results = { }
	local order = { }
	for set in pairs(bySet) do order[#order + 1] = set end
	table.sort(order, function(a, b)
		if (a == own) ~= (b == own) then return a == own end
		return a < b
	end)
	for _, set in ipairs(order) do
		for _, res in ipairs(bySet[set]) do results[#results + 1] = res end
	end
	return {
		known = true, name = item.name, base = item.baseName, type = item.type,
		rarity = item.rarity, unsupported = unsupported(item), lines = readLines(item),
		levelReq = item.requirements and item.requirements.level or 0,
		characterLevel = build.characterLevel, jewel = jewelInfo(item),
		base_metrics = calcBase0 and metrics(calcBase0) or nil, bases = bases, active_set = own,
		dps_mode = dpsMode, dps_skill = mainSkillName(),
		results = results,
	}
end

-- For the checks only (tools/pob_compare.py --tooltip, the real-PoB tests): PoB's own item
-- tooltip for the item, as the lines it would draw (colour codes removed). `set` shows it as
-- PoB does with that weapon set active (switched as its buttons do; put back lazily).
local function plain(text)
	return (text:gsub("%^x%x%x%x%x%x%x", ""):gsub("%^%d", ""))
end

handlers.tooltip = function(params)
	inSet(params.set or ownSetNumber())
	settle()
	local item, err = parseItem(params.raw)
	if not item then return { known = false, error = err } end
	local tooltip = construct("Tooltip")
	build.itemsTab.showStatDifferences = true
	build.itemsTab:AddItemTooltip(tooltip, item)
	local lines = { }
	for _, line in ipairs(tooltip.lines) do
		if line.text then
			for part in (line.text .. "\n"):gmatch("(.-)\n") do
				lines[#lines + 1] = plain(part)
			end
		end
	end
	return { known = true, lines = lines }
end

-- The numbers the app shows besides METRICS (data/pob_stats.json, sent by the app once per
-- worker): only names of PoB's output values, never code
handlers.set_keys = function(params)
	extraKeys = { }
	for _, key in ipairs(params.keys or { }) do
		if type(key) == "string" and key:match("^[%w_]+$") then extraKeys[#extraKeys + 1] = key end
	end
	return { count = #extraKeys }
end

-- The upgrade search's stat ranking (v0.47.0): which mods help this slot. A plain copy of
-- the slot's item (its base type, item level and implicit lines, no other mods; or the
-- base text the app sends for an empty slot) is measured alone, then with each line added
-- as its one explicit mod, each in the same side calculation as the comparison (the loaded
-- build never changes). Answers PoB's numbers for each, and which lines PoB doesn't count.
local function rangedText(item, modLine)
	local scalar = modLine.displayValueScalar
		and (modLine.valueScalar or 1) * modLine.displayValueScalar or modLine.valueScalar
	local text = modLine.line
	if modLine.range or modLine.displayValueScalar then
		text = itemLib.applyRange(modLine.line, modLine.range or main.defaultItemAffixQuality,
			scalar, modLine.corruptedRange)
	end
	return (text:gsub("\n", " "))
end

local function plainCopy(item)
	local raw = { "Rarity: RARE", "Upgrade Probe", item.baseName,
		"Item Level: " .. tostring(item.itemLevel or 82) }
	local implicits = { }
	for _, modLine in ipairs(item.implicitModLines or { }) do
		if item:CheckModLineVariant(modLine) then implicits[#implicits + 1] = rangedText(item, modLine) end
	end
	raw[#raw + 1] = "Implicits: " .. #implicits
	for _, line in ipairs(implicits) do raw[#raw + 1] = line end
	return table.concat(raw, "\n")
end

-- The item's own numbers the upgrade search pre-fills its minimums with (v0.65.0): its total
-- armour, evasion and energy shield as PoB shows them on the item (quality included), and
-- the maximum life its lines add
local function itemNumbers(item)
	local armour = item.armourData or { }
	local life = 0
	local ok, value = pcall(function() return item.baseModList:Sum("BASE", nil, "Life") end)
	if ok and type(value) == "number" then life = value end
	local runes = 0
	for _, name in ipairs(item.runes or { }) do
		if name ~= "None" then runes = runes + 1 end
	end
	-- v0.72.0: an attack weapon's own numbers as PoB shows them on the item (quality and runes
	-- included): its physical and elemental DPS, critical hit chance and attacks per second
	local weapon = (item.weaponData or { })[1] or { }
	-- v0.66.0: its sockets and the runes in them (the minimum sockets)
	return { armour = armour.Armour or 0, evasion = armour.Evasion or 0,
		energyShield = armour.EnergyShield or 0, life = life,
		sockets = item.itemSocketCount or 0, runes = runes,
		physicalDps = weapon.PhysicalDPS or 0, elementalDps = weapon.ElementalDPS or 0,
		critChance = weapon.CritChance or 0, attackRate = weapon.AttackRate or 0 }
end

-- v1.0.0.11 (the maintainer's decision of 2026-12-11): the minimums are pre-filled from the worn item
-- without its runes, its own quality kept. The trade site counts a listing as it is listed,
-- and "Use my runes" puts the user's runes into the listing for the comparison afterwards,
-- so a floor that held them was stricter than "as good as mine". A copy from PoB's own text
-- of the item, its rune lines removed from PoB's line list and the mod list built again (as
-- Keep removes one line): the worn item and the loaded build never change.
local function numbersWithoutRunes(item)
	local ok, numbers = pcall(function()
		local copy = parseItem(item:BuildRaw())
		if not copy then return nil end
		local lines = copy.runeModLines
		if lines and #lines > 0 then
			for i = #lines, 1, -1 do table.remove(lines, i) end
			copy:BuildModList()
		end
		return itemNumbers(copy)
	end)
	return ok and numbers or nil
end

handlers.probe = function(params)
	local set = params.set or ownSetNumber()
	if params.set then inSet(set) else backToOwnSet() end
	settle()
	local items = build.itemsTab
	local entry
	for _, e in ipairs(slotsFor(set)) do
		if e.name == params.slot then entry = e end
	end
	if not entry then
		for name, slot in pairs(items.slots) do
			if name == params.slot then entry = { name = name, slot = slot } end
		end
	end
	if not entry then return { known = false, error = "no slot " .. tostring(params.slot) } end
	local current = items.items[entry.slot.selItemId]
	local baseRaw = params.base
	if not baseRaw then
		if not current then return { known = false, empty = true, error = "the slot is empty" } end
		baseRaw = plainCopy(current)
	end
	local plainItem, err = parseItem(baseRaw)
	if not plainItem then return { known = false, error = err } end
	local calcFunc, calcBase = build.calcsTab:GetMiscCalculator()
	local function measure(item)
		local output = sideCalc(calcFunc, entry.name, item)
		return { metrics = metrics(output), dps = dpsChange(calcBase, output) }
	end
	-- What the current item is worth (v0.63.0, "Keep"; params.keep, the first batch only):
	-- the current item measured once per explicit and rune line, as a copy without that one
	-- line (removed from PoB's own line list, the mod list built again), against the current
	-- item as it is. The loaded build never changes.
	local keep, keepBase
	if params.keep and current and not params.base then
		local raw = current:BuildRaw()
		local whole = parseItem(raw)
		if whole then
			keep = { }
			keepBase = measure(whole)
			for _, group in ipairs({ { "explicit", "explicitModLines" }, { "rune", "runeModLines" } }) do
				for i, modLine in ipairs(whole[group[2]] or { }) do
					if whole:CheckModLineVariant(modLine) then
						local copy = parseItem(raw)
						local r
						if copy and copy[group[2]] and copy[group[2]][i] then
							table.remove(copy[group[2]], i)
							copy:BuildModList()
							r = measure(copy)
						else
							r = { error = "not read" }
						end
						r.kind = group[1]
						r.index = i      -- its place in PoB's line list (v1.0.0.16: swap_line)
						r.text = rangedText(whole, modLine)
						r.counted = not modLine.extra
						keep[#keep + 1] = r
					end
				end
			end
		end
	end
	-- v1.0.0.16 (the maintainer's decision of 2026-12-11): each line is also measured on the item as
	-- worn, put on top of it as one more explicit line ("worn": the item as worn, measured the
	-- same way; each line's own "worn": with the line). A weapon's own crit, quality and runes
	-- multiply every other line, so the plain copy read each line too small, by another factor
	-- per stat. A copy from PoB's own text of the item: the worn item never changes.
	local wornRaw, worn
	if current and not params.base then
		wornRaw = current:BuildRaw()
		local whole = parseItem(wornRaw)
		if whole then worn = keepBase or measure(whole) else wornRaw = nil end
	end
	local plainUnsupported = #unsupported(plainItem)
	local lines = { }
	for i, line in ipairs(params.lines or { }) do
		local item = (type(line) == "string" and not line:find("\n")) and parseItem(baseRaw .. "\n" .. line)
		if not item then
			lines[i] = { error = "not read" }
		else
			local r = measure(item)
			r.counted = #unsupported(item) == plainUnsupported
			local onWorn = wornRaw and parseItem(wornRaw .. "\n" .. line)
			if onWorn then r.worn = measure(onWorn) end
			lines[i] = r
		end
	end
	return { known = true, slot = entry.name, base = plainItem.baseName, raw = baseRaw,
		levelReq = plainItem.requirements and plainItem.requirements.level or 0,
		build = { metrics = metrics(calcBase), dps = dpsChange(calcBase, calcBase) },
		plain = measure(plainItem),
		current = current and not entry.slot.nodeId and measure(current) or nil,
		keep = keep, keepBase = keepBase, worn = worn,
		currentItem = current and not entry.slot.nodeId and itemNumbers(current) or nil,
		currentItemBare = current and not entry.slot.nodeId and numbersWithoutRunes(current) or nil,
		lines = lines, characterLevel = build.characterLevel, dps_skill = mainSkillName() }
end

-- A cap's value (v1.0.0.16, the maintainer's decision of 2026-12-11): the worn item with one of its
-- explicit lines taken out (as Keep does) and each of `lines` put in its place, one at a
-- time: the same line with smaller numbers, which the app walks down until Path of Building
-- answers differently (pob/upgrade.py cap_search). The loaded build never changes.
handlers.swap_line = function(params)
	local set = params.set or ownSetNumber()
	if params.set then inSet(set) else backToOwnSet() end
	settle()
	local items = build.itemsTab
	local entry
	for _, e in ipairs(slotsFor(set)) do
		if e.name == params.slot then entry = e end
	end
	if not entry then
		for name, slot in pairs(items.slots) do
			if name == params.slot then entry = { name = name, slot = slot } end
		end
	end
	if not entry then return { known = false, error = "no slot " .. tostring(params.slot) } end
	local current = items.items[entry.slot.selItemId]
	if not current then return { known = false, empty = true, error = "the slot is empty" } end
	local copy = parseItem(current:BuildRaw())
	local index = tonumber(params.index)
	if not copy or not index or not copy.explicitModLines or not copy.explicitModLines[index] then
		return { known = false, error = "no such line" }
	end
	table.remove(copy.explicitModLines, index)
	copy:BuildModList()
	local without = copy:BuildRaw()
	local calcFunc, calcBase = build.calcsTab:GetMiscCalculator()
	local lines = { }
	for i, line in ipairs(params.lines or { }) do
		local item = (type(line) == "string" and not line:find("\n")) and parseItem(without .. "\n" .. line)
		if not item then
			lines[i] = { error = "not read" }
		else
			local output = sideCalc(calcFunc, entry.name, item)
			lines[i] = { metrics = metrics(output), dps = dpsChange(calcBase, output) }
		end
	end
	return { known = true, slot = entry.name, lines = lines }
end

function bridge.handle_json(text)
	local ok, answer = pcall(function()
		local request = json.decode(text)
		local handler = request and handlers[request.method]
		if not handler then
			error("unknown method " .. tostring(request and request.method))
		end
		return handler(request.params or { })
	end)
	if ok then
		return json.encode({ ok = true, result = answer })
	end
	return json.encode({ ok = false, error = tostring(answer) })
end

return bridge
