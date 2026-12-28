"""Where is the game's Client.txt? (1.0.0.1, docs/tracking.md "Finding Client.txt")

A player's Steam was installed inside the Downloads folder of the Windows user, so the three fixed
Program Files paths of before found nothing. The places looked at, in this order:

1. Steam: its folder from the registry (HKCU\\Software\\Valve\\Steam "SteamPath", then
   HKLM\\SOFTWARE\\WOW6432Node\\Valve\\Steam "InstallPath"), **read only**, and every library
   listed in its steamapps\\libraryfolders.vdf (the game's folder name from its app manifest
   when there is one);
2. the Epic Games Launcher's install manifests (%ProgramData%\\Epic\\...\\Manifests\\*.item);
3. the standalone client's and Steam's default folders under Program Files.

On macOS (`mac_candidates`): the native client's own folder in the user's Library, then every
Steam library as above, from Steam's folder in the same place.

Only reads: registry values, Steam's two small text files and Epic's manifests, and whether a
Client.txt exists (and when it was last written). No game file is opened. Works with any
Windows language and folder names in any script: registry values come as Unicode, the files
are read as UTF-8, paths stay `str`/`Path` throughout. When several exist, the one written to
last wins (the game in use); equal times keep the order above.
"""
from __future__ import annotations

import json
import os
import re
import sys
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path

GAME_FOLDER = "Path of Exile 2"
STEAM_APP_ID = "2694490"
"""Path of Exile 2's Steam app id: only used to read its app manifest's install folder name."""
LOG_PARTS = ("logs", "Client.txt")
MAC_LOG_PARTS = ("Cache", "Logs", "Client.txt")
"""Where the native macOS client writes it, in its own folder."""
EPIC_NAME = "path of exile 2"
"""An Epic manifest whose DisplayName is this (case ignored) is the game."""

RegistryReader = Callable[[str, str, str], "str | None"]
"""(hive "HKCU" or "HKLM", key, value name) -> the value as text, or None."""

STEAM_KEYS = (("HKCU", r"Software\Valve\Steam", "SteamPath"),
              ("HKLM", r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
              ("HKLM", r"SOFTWARE\Valve\Steam", "InstallPath"))

_VDF_PATH = re.compile(r'"path"\s+"((?:[^"\\]|\\.)*)"', re.IGNORECASE)
_ACF_DIR = re.compile(r'"installdir"\s+"((?:[^"\\]|\\.)*)"', re.IGNORECASE)
_MAX_TEXT = 1_000_000
"""Steam's and Epic's small text files: anything larger isn't one of them."""


def read_registry(hive: str, key: str, value: str) -> str | None:
    """One registry value, opened read only; None when it isn't there (or not on Windows)."""
    try:
        import winreg
    except ImportError:
        return None
    root = {"HKCU": winreg.HKEY_CURRENT_USER, "HKLM": winreg.HKEY_LOCAL_MACHINE}[hive]
    try:
        with winreg.OpenKey(root, key, 0, winreg.KEY_READ) as handle:
            data, kind = winreg.QueryValueEx(handle, value)
    except OSError:
        return None
    if kind not in (winreg.REG_SZ, winreg.REG_EXPAND_SZ) or not isinstance(data, str):
        return None
    return os.path.expandvars(data) if kind == winreg.REG_EXPAND_SZ else data


def _text(path: Path) -> str:
    """A small UTF-8 text file (a BOM allowed), or "" when it can't be read."""
    try:
        if path.stat().st_size > _MAX_TEXT:
            return ""
        return path.read_bytes().decode("utf-8-sig", errors="replace")
    except OSError:
        return ""


def _unescape(value: str) -> str:
    """A VDF string's escapes: two backslashes are one, a backslash and a quote a quote."""
    return re.sub(r"\\(.)", r"\1", value)


def _folder(text: str) -> Path | None:
    text = text.strip()
    return Path(text) if text else None


def steam_roots(read: RegistryReader = read_registry) -> list[Path]:
    """Steam's own folders from the registry, each once (SteamPath is written c:/x/y)."""
    out: list[Path] = []
    for hive, key, value in STEAM_KEYS:
        folder = _folder(read(hive, key, value) or "")
        if folder is not None and folder not in out:
            out.append(folder)
    return out


def steam_libraries(root: Path) -> list[Path]:
    """Steam's library folders: its own folder first, then every "path" of
    steamapps/libraryfolders.vdf."""
    out = [root]
    for match in _VDF_PATH.finditer(_text(root / "steamapps" / "libraryfolders.vdf")):
        folder = _folder(_unescape(match.group(1)))
        if folder is not None and folder not in out:
            out.append(folder)
    return out


def steam_candidates(read: RegistryReader = read_registry) -> list[Path]:
    out: list[Path] = []
    for root in steam_roots(read):
        for library in steam_libraries(root):
            apps = library / "steamapps"
            names = [GAME_FOLDER]
            found = _ACF_DIR.search(_text(apps / f"appmanifest_{STEAM_APP_ID}.acf"))
            if found and _unescape(found.group(1)).strip():
                names.insert(0, _unescape(found.group(1)).strip())
            out.extend(apps / "common" / name / Path(*LOG_PARTS) for name in names)
    return out


def epic_candidates(env: Mapping[str, str] = os.environ) -> list[Path]:
    """Install folders from the Epic Games Launcher's manifests (JSON) naming the game."""
    data = Path(env.get("ProgramData") or r"C:\ProgramData")
    manifests = data / "Epic" / "EpicGamesLauncher" / "Data" / "Manifests"
    out: list[Path] = []
    try:
        files = sorted(manifests.glob("*.item"))
    except OSError:
        return out
    for item in files:
        try:
            info = json.loads(_text(item) or "{}")
        except ValueError:
            continue
        if not isinstance(info, dict):
            continue
        name = str(info.get("DisplayName") or "").strip().casefold()
        folder = _folder(str(info.get("InstallLocation") or ""))
        if name == EPIC_NAME and folder is not None:
            out.append(folder / Path(*LOG_PARTS))
    return out


def standard_candidates(env: Mapping[str, str] = os.environ) -> list[Path]:
    """The standalone client's and Steam's default folders, under Program Files where this
    Windows has it (C:\\Program Files… when the environment doesn't say)."""
    x86 = env.get("ProgramFiles(x86)") or r"C:\Program Files (x86)"
    x64 = env.get("ProgramW6432") or env.get("ProgramFiles") or r"C:\Program Files"
    return [Path(x86) / "Steam" / "steamapps" / "common" / GAME_FOLDER / Path(*LOG_PARTS),
            *(Path(base) / "Grinding Gear Games" / GAME_FOLDER / Path(*LOG_PARTS)
              for base in (x86, x64))]


def mac_candidates(home: Path) -> list[Path]:
    """The native macOS client's log: in the user's Library, or in the game's folder of any
    Steam library (with either folder layout)."""
    support = home / "Library" / "Application Support"
    out = [support / GAME_FOLDER / Path(*MAC_LOG_PARTS)]
    for library in steam_libraries(support / "Steam"):
        game = library / "steamapps" / "common" / GAME_FOLDER
        out += [game / Path(*MAC_LOG_PARTS), game / Path(*LOG_PARTS)]
    return out


def candidates(read: RegistryReader = read_registry,
               env: Mapping[str, str] = os.environ) -> list[Path]:
    """Every place looked at, in order, each once (compared without case, like Windows)."""
    out: list[Path] = []
    seen: set[str] = set()
    for path in [*steam_candidates(read), *epic_candidates(env), *standard_candidates(env)]:
        key = os.path.normcase(os.path.normpath(str(path)))
        if key not in seen:
            seen.add(key)
            out.append(path)
    return out


def newest(paths: Iterable[Path]) -> Path | None:
    """The existing file written to last; on equal times the first."""
    best, best_time = None, None
    for path in paths:
        try:
            if not path.is_file():
                continue
            written = path.stat().st_mtime
        except OSError:
            continue
        if best_time is None or written > best_time:
            best, best_time = path, written
    return best


FIND_OFF_ENV = "WINDHOVER_FIND_CLIENT_TXT_OFF"
"""Set (by tests/__init__.py for the whole suite): the real places are never looked at, so no
test can find and read the player's own Client.txt (feature/char-suggestions, 2026-12-18:
a test saved an empty Client.txt field and its scan read the real log). Tests of the finder
pass their own registry and environment readers and are not affected."""


def find(read: RegistryReader = read_registry,
         env: Mapping[str, str] = os.environ) -> Path | None:
    """The game's Client.txt, or None when none of the places has one."""
    if read is read_registry and env is os.environ and os.environ.get(FIND_OFF_ENV):
        return None
    if sys.platform == "darwin" and read is read_registry:
        return newest(mac_candidates(Path.home()))
    return newest(candidates(read, env))
