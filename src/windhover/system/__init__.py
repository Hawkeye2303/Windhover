"""The one place that asks which system this is (docs/porting.md).

Everything that talks to the operating system is a *part*: one small module in this system's
folder (windows/, macos/, linux/), named in that folder's `PARTS`. The rest of the app uses a
part by its name and never asks where it runs:

    from . import system
    system.clipboard.read_text()
    if system.picture.missing:          # why it isn't here, "" when it is
        ...

What each part must offer is in parts.py. A part a system doesn't have (or one that can't start)
is replaced by its harmless stand-in from missing.py: the feature is off, `missing` says why, and
nothing crashes. A part's module is loaded at its first use, so starting costs nothing extra and
the small helper programs load only what they need.

The rules of the project (docs/rules.md) are kept by the shared code that calls the parts, never
by a part: a part only answers "which window is in front?" or does "send exactly these keys now".
"""
from __future__ import annotations

import importlib
import sys
from collections.abc import Mapping

from . import missing as _stand_ins
from .missing import NOT_HERE  # noqa: F401  (what Settings says about a missing part)


def _folder(platform: str) -> str:
    """This system's folder here ("" for one that has none)."""
    if platform.startswith("linux"):
        return "linux"
    return {"win32": "windows", "darwin": "macos"}.get(platform, "")


class Part:
    """One part of the system in use: its functions are this object's attributes."""

    def __init__(self, name: str):
        self._name = name
        self._loaded = None
        self._missing = ""

    @property
    def missing(self) -> str:
        """"" when this system has the part, else why not, as Settings shows it."""
        self._load()
        return self._missing

    @property
    def module(self) -> str:
        """The part's module, to start as a program of its own (`python -m …`)."""
        return self._load().__name__

    def _load(self):
        if self._loaded is None:
            self._loaded, self._missing = _find(self._name)
        return self._loaded

    def __getattr__(self, attribute: str):   # only for what isn't above
        if attribute.startswith("__"):
            raise AttributeError(attribute)
        return getattr(self._load(), attribute)


_table: Mapping[str, object] | None = None
"""{part: its module's name, or (tests) the part itself}; None: not looked up yet."""
_package = ""


def _find(name: str):
    global _table, _package
    if _table is None:
        folder = _folder(sys.platform)
        _package = f"{__name__}.{folder}"
        _table = importlib.import_module(_package).PARTS if folder else {}
    entry = _table.get(name)
    if entry is None:
        return getattr(_stand_ins, name), NOT_HERE
    if not isinstance(entry, str):
        return entry, ""
    try:
        return importlib.import_module(f"{_package}.{entry}"), ""
    except Exception as exc:   # a part that can't start is a missing one, never a crash
        import logging   # not at the top: the helper programs start without it
        logging.getLogger("windhover.system").exception("the part %r can't start", name)
        return getattr(_stand_ins, name), f"Not available: it couldn't start here ({exc})."


def use(table: Mapping[str, object] | None) -> None:
    """Another set of parts, {name: an object with its functions}; None: this system's own. For
    the tests, before what they start has asked for a part."""
    global _table
    _table = table
    for part in PARTS.values():
        part._loaded, part._missing = None, ""


PARTS: dict[str, Part] = {}
"""Every part by its name; each is also this module's attribute of that name."""


def _part(name: str) -> Part:
    PARTS[name] = Part(name)
    return PARTS[name]


clipboard = _part("clipboard")
keys = _part("keys")
keyboard_helper = _part("keyboard_helper")
game_windows = _part("game_windows")
mouse = _part("mouse")
picture = _part("picture")
text_recognition = _part("text_recognition")
game_log = _part("game_log")
login = _part("login")
one_copy = _part("one_copy")
discord = _part("discord")
browser_install = _part("browser_install")
browser_host = _part("browser_host")
processes = _part("processes")
path_of_building = _part("path_of_building")
updates = _part("updates")
folders = _part("folders")
desktop = _part("desktop")
