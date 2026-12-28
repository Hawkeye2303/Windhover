"""Where Path of Exile 2's Client.txt may be on Windows, in this order:

1. Steam: its folder from the registry (HKCU\\Software\\Valve\\Steam "SteamPath", then
   HKLM\\SOFTWARE\\WOW6432Node\\Valve\\Steam "InstallPath"), **read only**, and every library
   listed in its steamapps\\libraryfolders.vdf (the game's folder name from its app manifest
   when there is one);
2. the Epic Games Launcher's install manifests (%ProgramData%\\Epic\\...\\Manifests\\*.item);
3. the standalone client's and Steam's default folders under Program Files.

Only reads: registry values and Epic's small manifests. client_txt_finder.py reads Steam's files
and takes the newest log that exists.
"""
from __future__ import annotations

import json
import os
from collections.abc import Callable, Mapping
from pathlib import Path

from ...client_txt_finder import (GAME_FOLDER, LOG_PARTS, folder_from, small_text,
                                  steam_candidates)

EPIC_NAME = "path of exile 2"
"""An Epic manifest whose DisplayName is this (case ignored) is the game."""

RegistryReader = Callable[[str, str, str], "str | None"]
"""(hive "HKCU" or "HKLM", key, value name) -> the value as text, or None."""

STEAM_KEYS = (("HKCU", r"Software\Valve\Steam", "SteamPath"),
              ("HKLM", r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
              ("HKLM", r"SOFTWARE\Valve\Steam", "InstallPath"))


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


def steam_roots(read: RegistryReader = read_registry) -> list[Path]:
    """Steam's own folders from the registry, each once (SteamPath is written c:/x/y)."""
    out: list[Path] = []
    for hive, key, value in STEAM_KEYS:
        folder = folder_from(read(hive, key, value) or "")
        if folder is not None and folder not in out:
            out.append(folder)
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
            info = json.loads(small_text(item) or "{}")
        except ValueError:
            continue
        if not isinstance(info, dict):
            continue
        name = str(info.get("DisplayName") or "").strip().casefold()
        folder = folder_from(str(info.get("InstallLocation") or ""))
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


def candidates(read: RegistryReader = read_registry,
               env: Mapping[str, str] = os.environ) -> list[Path]:
    """Every place looked at, in order, each once (compared without case, like Windows)."""
    out: list[Path] = []
    seen: set[str] = set()
    for path in [*steam_candidates(steam_roots(read)), *epic_candidates(env), *standard_candidates(env)]:
        key = os.path.normcase(os.path.normpath(str(path)))
        if key not in seen:
            seen.add(key)
            out.append(path)
    return out
