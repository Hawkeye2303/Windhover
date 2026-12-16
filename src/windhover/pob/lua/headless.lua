-- Adapted from Path of Building Community (PoE2), https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2,
-- tag v0.23.1 (commit 7d6f530cbdab20389ff8bc6ba97a37ac27f74e41), file src/HeadlessWrapper.lua.
-- MIT licence, Copyright (c) 2016 David Gowor (full text in THIRD_PARTY_NOTICES.md).
-- Changed for this project (windhover) on 2026-12-07: PoB's network, updater, sub-scripts,
-- processes and every file write are switched off; GetTime counts real time; print goes to
-- stderr (stdout carries the worker's answers); a start-up prompt raises an error instead of
-- waiting for a key; the helper functions newBuild/loadBuildFromJSON are left out.
--
-- Loaded by windhover/pob/worker.py with the working directory set to the user's PoB folder.
-- The PoB folder and the build file are only ever read.

-- Nothing in this process may write files, start programs or use the network -------------
local real_open = io.open
local function refuse(what)
	return function() return nil, "windhover: " .. what .. " is switched off" end
end
io.open = function(path, mode)
	mode = mode or "r"
	if mode:find("[wa+]") then
		return nil, "windhover: writing files is switched off"
	end
	-- "first.run" would make PoB run its updater on start
	if type(path) == "string" and path:match("first%.run$") then
		return nil, "windhover: not read"
	end
	return real_open(path, mode)
end
local real_output = io.output
io.output = function(file)
	if file == nil then return real_output() end
	error("windhover: writing files is switched off")
end
io.popen = refuse("io.popen")
os.execute = refuse("os.execute")
os.remove = refuse("os.remove")
os.rename = refuse("os.rename")
os.tmpname = refuse("os.tmpname")
os.exit = function() error("windhover: os.exit is switched off") end
local blockedModules = { ["lcurl"] = true, ["lcurl.safe"] = true, ["socket"] = true,
	["socket.core"] = true, ["ssl"] = true, ["ssl.https"] = true }
local real_require = require
function require(name)
	-- PoB's update checks, build-site imports and trade queries go through lcurl:
	-- without it they can't run. Returning nothing is what PoB's own headless wrapper does.
	if blockedModules[name] then
		return nil
	end
	return real_require(name)
end
package.loadlib = function(path, func)
	local lower = tostring(path):lower()
	if lower:find("curl") or lower:find("socket") or lower:find("ssl") then
		return nil, "windhover: network libraries are switched off"
	end
	return nil, "windhover: package.loadlib is switched off"
end
function print(...)
	local parts = { }
	for i = 1, select("#", ...) do
		parts[#parts + 1] = tostring(select(i, ...))
	end
	io.stderr:write(table.concat(parts, "\t"), "\n")
end
arg = { }

-- Callbacks
local callbackTable = { }
local mainObject
function runCallback(name, ...)
	if callbackTable[name] then
		return callbackTable[name](...)
	elseif mainObject and mainObject[name] then
		return mainObject[name](mainObject, ...)
	end
end
function SetCallback(name, func)
	callbackTable[name] = func
end
function GetCallback(name)
	return callbackTable[name]
end
function SetMainObject(obj)
	mainObject = obj
end

-- Image Handles
local imageHandleClass = { }
imageHandleClass.__index = imageHandleClass
function NewImageHandle()
	return setmetatable({ }, imageHandleClass)
end
function imageHandleClass:Load(fileName, ...)
	self.valid = true
end
function imageHandleClass:Unload()
	self.valid = false
end
function imageHandleClass:IsValid()
	return self.valid
end
function imageHandleClass:SetLoadingPriority(pri) end
function imageHandleClass:ImageSize()
	return 1, 1
end

-- Rendering
function RenderInit(flag, ...) end
function GetScreenSize()
	return 1920, 1080
end
function GetScreenScale()
	return 1
end
function GetVirtualScreenSize()
	return GetScreenSize()
end
function GetDPIScaleOverridePercent()
	return 1
end
function SetDPIScaleOverridePercent(scale) end
function SetClearColor(r, g, b, a) end
function SetDrawLayer(layer, subLayer) end
function SetViewport(x, y, width, height) end
function SetDrawColor(r, g, b, a) end
function GetDrawColor(r, g, b, a) end
function DrawImage(imgHandle, left, top, width, height, tcLeft, tcTop, tcRight, tcBottom) end
function DrawImageQuad(imageHandle, x1, y1, x2, y2, x3, y3, x4, y4, s1, t1, s2, t2, s3, t3, s4, t4) end
function DrawString(left, top, align, height, font, text) end
function DrawStringWidth(height, font, text)
	return 1
end
function DrawStringCursorIndex(height, font, text, cursorX, cursorY)
	return 0
end
function StripEscapes(text)
	return text:gsub("%^%d",""):gsub("%^x%x%x%x%x%x%x","")
end
function GetAsyncCount()
	return 0
end

-- Search Handles
function NewFileSearch() end

-- General Functions
function SetWindowTitle(title) end
function GetCursorPos()
	return 0, 0
end
function SetCursorPos(x, y) end
function ShowCursor(doShow) end
function IsKeyDown(keyName) end
function Copy(text) end
function Paste() end
function Deflate(data)
	return ""
end
function Inflate(data)
	return ""
end
function GetTime()
	return math.floor(os.clock() * 1000)
end
function GetScriptPath()
	return ""
end
function GetRuntimePath()
	return ""
end
function GetUserPath()
	-- As in PoB's own headless wrapper: PoB's user folder (settings, builds) is not used;
	-- the build comes from the worker
	return ""
end
function MakeDir(path)
	return nil, "windhover: making folders is switched off"
end
function RemoveDir(path)
	return nil, "windhover: removing folders is switched off"
end
function SetWorkDir(path) end
function GetWorkDir()
	return ""
end
function LaunchSubScript(scriptText, funcList, subList, ...) end
function AbortSubScript(ssID) end
function IsSubScriptRunning(ssID) end
function LoadModule(fileName, ...)
	if not fileName:match("%.lua") then
		fileName = fileName .. ".lua"
	end
	local func, err = loadfile(fileName)
	if func then
		return func(...)
	else
		error("LoadModule() error loading '"..fileName.."': "..err)
	end
end
function PLoadModule(fileName, ...)
	if not fileName:match("%.lua") then
		fileName = fileName .. ".lua"
	end
	local func, err = loadfile(fileName)
	if func then
		return PCall(func, ...)
	else
		error("PLoadModule() error loading '"..fileName.."': "..err)
	end
end
function PCall(func, ...)
	local ret = { pcall(func, ...) }
	if ret[1] then
		table.remove(ret, 1)
		return nil, unpack(ret)
	else
		return ret[2]
	end
end
function ConPrintf(fmt, ...)
	io.stderr:write(string.format(fmt, ...), "\n")
end
function ConPrintTable(tbl, noRecurse) end
function ConExecute(cmd) end
function ConClear() end
function SpawnProcess(cmdName, args) end
function OpenURL(url) end
function SetProfiling(isEnabled) end
function Restart() end
function Exit() end
function TakeScreenshot() end
function SetForeground() end

---@return string? provider
---@return string? version
---@return number? status
function GetCloudProvider(fullPath)
	return nil, nil, nil
end

dofile("Launch.lua")

-- Uses PoB's mod cache (Data/ModCache.lua), as the installed PoB does
mainObject.continuousIntegrationMode = false
-- Never check for or apply PoB updates
mainObject.CheckForUpdate = function() end
mainObject.ApplyUpdate = function() end

runCallback("OnInit")
runCallback("OnFrame") -- Need at least one frame for everything to initialise

if mainObject.promptMsg then
	error("Path of Building could not start: " .. tostring(mainObject.promptMsg))
end

-- PoB's Launch.lua lets memory grow fourfold between collections (setpause 400): fine for
-- its window, too much for a helper next to the game. Collect what start-up left behind and
-- use Lua's normal pace from here on.
collectgarbage("collect")
collectgarbage("setpause", 150)

-- The build module; once a build is loaded, you can find all the good stuff in here
build = mainObject.main.modes["BUILD"]
pobLaunch = mainObject

function loadBuildFromXML(xmlText, name)
	mainObject.main:SetMode("BUILD", false, name or "", xmlText)
	runCallback("OnFrame")
end
