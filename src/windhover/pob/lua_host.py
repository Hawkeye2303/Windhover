# Adapted from ExileLens, https://github.com/arewoz/ExileLens, commit d606045ddc61cac24d76543a962b8e380e6cda92,
# file src/exilelens/pob/lua_host.py. MIT licence, Copyright (c) 2026 ExileLens contributors
# (full text in THIRD_PARTY_NOTICES.md).
# Changed for this project (windhover) on 2026-12-07: our own names and errors; the working
# directory is set once for the whole worker process; no curl DLLs are preloaded (PoB's
# network is switched off); one `call(name, text)` instead of ExileLens's dispatch; values are
# returned with their length (lua_tolstring), so text with NUL bytes isn't cut.
# Changed again on 2026-12-28: the system layer opens the library
# (system/windows/path_of_building.py).
"""Runs Lua code inside the user's installed Path of Building: loads PoB's own `lua51.dll`
(LuaJIT) with ctypes. Used only inside the PoB worker process (pob/worker.py), never in the
app's process."""
import ctypes
from ctypes import c_char_p, c_int, c_size_t, c_void_p
from pathlib import Path

from .. import system


class LuaError(RuntimeError):
    """Lua code raised an error (the message is PoB's or our bridge's)."""


class LuaHost:
    LUA_MULTRET = -1
    LUA_GLOBALSINDEX = -10002

    def __init__(self, pob_folder: Path):
        self.folder = Path(pob_folder)
        lua = system.path_of_building.open_lua(self.folder)
        lua.luaL_newstate.restype = c_void_p
        lua.luaL_openlibs.argtypes = [c_void_p]
        lua.luaL_loadfile.argtypes = [c_void_p, c_char_p]
        lua.luaL_loadfile.restype = c_int
        lua.luaL_loadbuffer.argtypes = [c_void_p, c_char_p, c_size_t, c_char_p]
        lua.luaL_loadbuffer.restype = c_int
        lua.lua_pcall.argtypes = [c_void_p, c_int, c_int, c_int]
        lua.lua_pcall.restype = c_int
        lua.lua_tolstring.argtypes = [c_void_p, c_int, ctypes.POINTER(c_size_t)]
        lua.lua_tolstring.restype = c_void_p
        lua.lua_settop.argtypes = [c_void_p, c_int]
        lua.lua_getfield.argtypes = [c_void_p, c_int, c_char_p]
        lua.lua_pushlstring.argtypes = [c_void_p, c_char_p, c_size_t]
        lua.lua_close.argtypes = [c_void_p]
        self.lua = lua
        self.state = lua.luaL_newstate()
        if not self.state:
            raise LuaError("could not create a Lua state")
        lua.luaL_openlibs(self.state)

    def _text(self, index: int) -> str:
        size = c_size_t(0)
        ptr = self.lua.lua_tolstring(self.state, index, ctypes.byref(size))
        if not ptr:
            return ""
        return ctypes.string_at(ptr, size.value).decode("utf-8", "replace")

    def _check(self, status: int, what: str) -> None:
        if status != 0:
            message = self._text(-1) or "?"
            self.lua.lua_settop(self.state, 0)
            raise LuaError(f"{what}: {message}")

    def run(self, code: str, name: str = "chunk") -> None:
        data = code.encode("utf-8")
        self._check(self.lua.luaL_loadbuffer(self.state, data, len(data), name.encode()), name)
        self._check(self.lua.lua_pcall(self.state, 0, 0, 0), name)

    def run_file(self, path: Path) -> None:
        self._check(self.lua.luaL_loadfile(self.state, str(path).encode("utf-8")), path.name)
        self._check(self.lua.lua_pcall(self.state, 0, 0, 0), path.name)

    def call(self, function: str, text: str) -> str:
        """Calls the global Lua function with one string and returns its string result."""
        self.lua.lua_getfield(self.state, self.LUA_GLOBALSINDEX, function.encode("ascii"))
        data = text.encode("utf-8")
        self.lua.lua_pushlstring(self.state, data, len(data))
        self._check(self.lua.lua_pcall(self.state, 1, 1, 0), function)
        result = self._text(-1)
        self.lua.lua_settop(self.state, 0)
        return result

    def close(self) -> None:
        if self.state:
            self.lua.lua_close(self.state)
            self.state = None
