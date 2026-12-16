"""Path of Building's own base item data, read from the user's installed PoB (no Qt, no
Lua run): the item class, base defences and base requirements of each base type, for the
Build page's item tooltip (v0.36.0).

PoB keeps them in Data/Bases/*.lua as plain tables (PoB 1.0: keyed by the base's metadata
path, with the name in a `name = "…"` field; both forms are read):

    itemBases["Sirenscale Gloves"] = {
        type = "Gloves",
        ...
        armour = { EnergyShield = 54, },
        req = { level = 80, int = 101, },
    }

Since Path of Building 0.25.0 (2026-12-11) a table's key is the game's own id and the name
is a field (Runeforged bases can share a name):

    itemBases["Metadata/Items/Armours/BodyArmours/FourBodyStrDexInt1"] = {
        name = "Grand Regalia",
        ...

Both forms are read; of two bases with one name the first in the files is kept.

Since Path of Building 0.26.0 (2026-12-14) `Data/RenamedBases_1_0.lua` maps 29 base names
from before 1.0 to their 1.0 names (`["Armoured Vest"] = "Adorned Coat",`; names reused by
another base are commented out there and stay as they are). They are read too (1.0.0.33),
so an item text with a pre-1.0 base name finds its base, as in PoB itself.

Only these simple "key = { a = 1, b = 2, }" lines are read, with regular expressions; the
files are read once per PoB folder (about 0.7 MB) and nothing is written. Without PoB (or
with a base it doesn't know) the tooltip simply leaves the class and the attribute
requirements out.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

_BLOCK = re.compile(r'^itemBases\["((?:[^"\\]|\\.)*)"\]\s*=\s*\{(.*?)^\}', re.M | re.S)
_FIELD = re.compile(r'^\s*(type|subType)\s*=\s*"([^"]*)"', re.M)
_NAME = re.compile(r'^\s*name\s*=\s*"((?:[^"\\]|\\.)*)"', re.M)
"""PoB's 1.0 release (2026-12-11) keys each base by its metadata path
('itemBases["Metadata/Items/Armours/Helmets/FourHelmetStr1"]') and names it in a field
(name = "Rusted Greathelm"); before, the key was the name. Both are read (v0.79.8)."""
_TABLE = re.compile(r"^\s*(armour|req)\s*=\s*\{([^}]*)\}", re.M)
_PAIR = re.compile(r"(\w+)\s*=\s*(-?\d+(?:\.\d+)?)")
_TAGS = re.compile(r"^\s*tags\s*=\s*\{([^}]*)\}", re.M)
_RENAMED = re.compile(r'^\s*\["((?:[^"\\]|\\.)*)"\]\s*=\s*"((?:[^"\\]|\\.)*)"', re.M)
"""RenamedBases_1_0.lua's `["Old name"] = "New name",` lines; a commented line ("-- [...")
doesn't match."""
_TAG = re.compile(r"(\w+)\s*=\s*true")

CLASS_NAMES = {"TrapTool": "Trap", "Flask": "Flask"}
"""PoB's type to the game's class word, where they differ ("Life Flask" is built from the
sub type below)."""


@dataclass(frozen=True)
class BaseInfo:
    name: str
    type: str = ""
    sub_type: str = ""
    armour: dict = field(default_factory=dict)
    req: dict = field(default_factory=dict)
    tags: frozenset = frozenset()
    """PoB's base tags ('strjewel', 'jewel', ...): which mods can roll (v0.68.0)."""

    @property
    def item_class(self) -> str:
        if self.type == "Flask" and self.sub_type:
            return f"{self.sub_type} Flask"
        return CLASS_NAMES.get(self.type, self.type)


def parse_bases(text: str) -> dict[str, BaseInfo]:
    out = {}
    for m in _BLOCK.finditer(text):
        body = m.group(2)
        fields = dict(_FIELD.findall(body))
        tables = {k: {a: float(b) if "." in b else int(b) for a, b in _PAIR.findall(v)}
                  for k, v in _TABLE.findall(body)}
        named = _NAME.search(body)
        name = (named.group(1) if named else m.group(1)).replace('\\"', '"')
        if named and name in out:
            continue   # PoB 1.0: one name, several bases (Runeforged, a unique's own copy):
                       # the first in the files is the plain base (Fur Plate 66 armour, not 275)
        tags = _TAGS.search(body)
        out[name] = BaseInfo(name, fields.get("type", ""), fields.get("subType", ""),
                             tables.get("armour", {}), tables.get("req", {}),
                             frozenset(_TAG.findall(tags.group(1))) if tags else frozenset())
    return out


def parse_renamed(text: str) -> dict[str, str]:
    """{old name: 1.0 name} from PoB's RenamedBases file."""
    return {old.replace('\\"', '"'): new.replace('\\"', '"')
            for old, new in _RENAMED.findall(text)}


def add_renamed(bases: dict[str, BaseInfo], renamed: dict[str, str]) -> None:
    """Each old name finds its 1.0 base, as PoB's own Data.lua does; a name that is still a
    base of its own is never taken over."""
    for old, new in renamed.items():
        if new in bases and old not in bases:
            bases[old] = bases[new]


_CACHE: dict[str, dict[str, BaseInfo]] = {}


def load_bases(pob_folder) -> dict[str, BaseInfo]:
    """Every base PoB knows, by name; {} without a readable PoB folder."""
    if pob_folder is None:
        return {}
    folder = Path(pob_folder) / "Data" / "Bases"
    key = str(folder)
    if key not in _CACHE:
        bases: dict[str, BaseInfo] = {}
        try:
            files = sorted(folder.glob("*.lua"))
        except OSError:
            files = []
        for file in files:
            try:
                bases.update(parse_bases(file.read_text(encoding="utf-8", errors="replace")))
            except OSError:
                continue
        try:
            renames = sorted((Path(pob_folder) / "Data").glob("RenamedBases_*.lua"))
        except OSError:
            renames = []
        for file in renames:
            try:
                add_renamed(bases, parse_renamed(file.read_text(encoding="utf-8",
                                                                errors="replace")))
            except OSError:
                continue
        _CACHE[key] = bases
    return _CACHE[key]
