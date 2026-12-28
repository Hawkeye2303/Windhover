"""Where is the game's Client.txt? (1.0.0.1, docs/tracking.md "Finding Client.txt")

A player's Steam was installed inside the Downloads folder of the Windows user, so the three fixed
Program Files paths of before found nothing. The places looked at are the system's
`game_log` part (system/windows/game_log.py, system/macos/game_log.py).
Steam's files are the same on every system, so reading them is here: every library listed in its
steamapps/libraryfolders.vdf, and the game's folder name from its app manifest when there is one.

Only reads: registry values, Steam's two small text files and Epic's manifests, and whether a
Client.txt exists (and when it was last written). No game file is opened. Works with any
Windows language and folder names in any script: registry values come as Unicode, the files
are read as UTF-8, paths stay `str`/`Path` throughout. When several exist, the one written to
last wins (the game in use); equal times keep the part's order.
"""
from __future__ import annotations

import os
import re
from collections.abc import Iterable
from pathlib import Path

from . import system

GAME_FOLDER = "Path of Exile 2"
STEAM_APP_ID = "2694490"
"""Path of Exile 2's Steam app id: only used to read its app manifest's install folder name."""
LOG_PARTS = ("logs", "Client.txt")

_VDF_PATH = re.compile(r'"path"\s+"((?:[^"\\]|\\.)*)"', re.IGNORECASE)
_ACF_DIR = re.compile(r'"installdir"\s+"((?:[^"\\]|\\.)*)"', re.IGNORECASE)
_MAX_TEXT = 1_000_000
"""Steam's and Epic's small text files: anything larger isn't one of them."""


def small_text(path: Path) -> str:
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


def folder_from(text: str) -> Path | None:
    text = text.strip()
    return Path(text) if text else None


def steam_libraries(root: Path) -> list[Path]:
    """Steam's library folders: its own folder first, then every "path" of
    steamapps/libraryfolders.vdf."""
    out = [root]
    for match in _VDF_PATH.finditer(small_text(root / "steamapps" / "libraryfolders.vdf")):
        folder = folder_from(_unescape(match.group(1)))
        if folder is not None and folder not in out:
            out.append(folder)
    return out


def steam_candidates(roots: Iterable[Path]) -> list[Path]:
    """The game's log in every library of these Steam folders."""
    out: list[Path] = []
    for root in roots:
        for library in steam_libraries(root):
            apps = library / "steamapps"
            names = [GAME_FOLDER]
            found = _ACF_DIR.search(small_text(apps / f"appmanifest_{STEAM_APP_ID}.acf"))
            if found and _unescape(found.group(1)).strip():
                names.insert(0, _unescape(found.group(1)).strip())
            out.extend(apps / "common" / name / Path(*LOG_PARTS) for name in names)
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
a test saved an empty Client.txt field and its scan read the real log). Tests of the places
pass their own registry and environment readers and are not affected."""


def find() -> Path | None:
    """The game's Client.txt, or None when none of the places has one."""
    if os.environ.get(FIND_OFF_ENV):
        return None
    return newest(system.game_log.candidates())
