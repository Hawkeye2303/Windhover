"""The installed Path of Building on Windows: where its installer puts it, and its own Lua
(lua51.dll), loaded only inside the PoB worker (pob/lua_host.py)."""
import ctypes
import os
from pathlib import Path

LUA_LIBRARY = "lua51.dll"
LUA_MODULES = "?.dll"
LUA_SETUP = ""


def default_folder() -> Path | None:
    appdata = os.environ.get("APPDATA")
    return Path(appdata) / "Path of Building Community (PoE2)" if appdata else None


def builds_folder() -> None:
    return None   # in Documents


def open_lua(folder: Path) -> ctypes.CDLL:
    os.add_dll_directory(str(folder))
    return ctypes.CDLL(str(folder / LUA_LIBRARY))
