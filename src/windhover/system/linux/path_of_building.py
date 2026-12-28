"""Path of Building for PoE2 on Linux: the Flatpak community.pathofbuilding.PathOfBuilding (Rusty Path
of Building), whose folders are used as they are: only read, never changed.

Its own Lua is built into its program, so a LuaJIT of this system runs its code. PoB's code uses newer
Lua syntax than most distributions' LuaJIT knows: tools/linux/build_luajit.sh builds a fitting one."""
import ctypes
import os
from pathlib import Path

_DATA = Path(".var/app/community.pathofbuilding.PathOfBuilding/data")
LUA_ENV = "WINDHOVER_LUAJIT"
"""The library's full path, for one this doesn't find."""
_LUA_NAME = "libluajit-5.1.so.2"
LUA_MODULES = "?.so"


def lua_library(environ=os.environ) -> str:
    """The library's full path (so it isn't looked for in PoB's folder), else its name alone."""
    if environ.get(LUA_ENV):
        return environ[LUA_ENV]
    folders = [f for f in environ.get("LD_LIBRARY_PATH", "").split(":") if f]
    folders += ["/app/lib", "/usr/local/lib", "/usr/lib/x86_64-linux-gnu", "/usr/lib64", "/usr/lib"]
    return next((str(Path(f) / _LUA_NAME) for f in folders if (Path(f) / _LUA_NAME).is_file()), _LUA_NAME)


LUA_LIBRARY = lua_library()

# PoB for Linux has lua-utf8 built into its own program. PoB's calculations need it only to
# put separators into numbers: the string functions, and `reverse` by whole characters.
LUA_SETUP = r'''
package.preload["lua-utf8"] = function()
	local chars = "[%z\1-\127\194-\244][\128-\191]*"
	local utf8 = { find = string.find, match = string.match, gsub = string.gsub }
	function utf8.reverse(s)
		local out = { }
		for c in s:gmatch(chars) do table.insert(out, 1, c) end
		return table.concat(out)
	end
	function utf8.sub(s, i, j)
		local all = { }
		for c in s:gmatch(chars) do all[#all + 1] = c end
		local n = #all
		i, j = i or 1, j or -1
		if i < 0 then i = math.max(n + i + 1, 1) elseif i == 0 then i = 1 end
		if j < 0 then j = n + j + 1 elseif j > n then j = n end
		return i > j and "" or table.concat(all, "", i, j)
	end
	return utf8
end
-- PoB's scripts start with "#@ SimpleGraphic", which the newer LuaJIT doesn't skip
local real_dofile = dofile
function dofile(path)
	local file = path and io.open(path, "rb")
	local text = file and file:read("*a")
	if file then file:close() end
	if not text or text:sub(1, 2) ~= "#@" then return real_dofile(path) end
	return assert(loadstring("--" .. text, "@" .. path))()
end
'''


def default_folder() -> Path:
    return Path.home() / _DATA / "RustyPathOfBuilding2"


def builds_folder() -> Path:
    data = Path.home() / _DATA
    found = [p for p in (data / "RustyPathOfBuilding2/userdata/Path of Building (PoE2)/Builds",
                         data / "Path of Building (PoE2)/Builds") if p.is_dir()]
    return found[0] if found else data


def open_lua(folder: Path) -> ctypes.CDLL:
    return ctypes.CDLL(LUA_LIBRARY)
