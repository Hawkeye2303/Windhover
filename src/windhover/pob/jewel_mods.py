"""Which jewel type can roll which mod, from Path of Building's own mod data (v0.68.0, the
user's in-game test of Find upgrades, point 7).

The bundled mod list (data/regex_own/Item.json, "Jewels") is one list for every jewel
type: it has the texts and roll ranges, not which of Ruby, Emerald, Sapphire or Diamond can
roll a mod. PoB's Data/ModJewel.lua (in the user's installed PoB, read like its base data,
pob/base_data.py) has, per mod, PoB's crafting rule:

    ["JewelAccuracy"] = { type = "Prefix", affix = "Accurate", "(5-10)% increased Accuracy
        Rating", statOrder = { 1332 }, ..., weightKey = { "dexjewel", "jewel", },
        weightVal = { 1, 0 }, ... },

A base rolls a mod when the first weightKey entry among the base's tags (Data/Bases/
jewel.lua, "strjewel", "dexjewel", "intjewel") has a weight above 0. Only these simple
one-line entries are read, with regular expressions; read once per PoB folder, nothing is
written. A bundled mod whose text and affix PoB doesn't list is uncertain: the caller
leaves it out and lists it.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

_ENTRY = re.compile(r'^\s*\["(?:[^"\\]|\\.)*"\]\s*=\s*\{\s*type\s*=\s*"(\w+)",\s*'
                    r'affix\s*=\s*"(?:[^"\\]|\\.)*",(.*?)\bstatOrder\b(.*)$', re.M)
_STRING = re.compile(r'"((?:[^"\\]|\\.)*)"')
_KEYS = re.compile(r"\bweightKey\s*=\s*\{([^}]*)\}")
_VALS = re.compile(r"\bweightVal\s*=\s*\{([^}]*)\}")
_RANGE = re.compile(r"\(-?\d+(?:\.\d+)?--?\d+(?:\.\d+)?\)")
_NUMBER = re.compile(r"\d+(?:\.\d+)?")


def template(text: str) -> str:
    """'+(4-6) to Strength' -> '+# to Strength' (the bundled data's way of writing it)."""
    return _NUMBER.sub("#", _RANGE.sub("#", text))


@dataclass(frozen=True)
class JewelMod:
    affix: str               # 'prefix' or 'suffix'
    template: str            # lines joined by '|', numbers as '#'
    weights: tuple           # ((tag, weight), ...) in PoB's order
    text: str = ""           # PoB's text with its ranges, lines joined by '|'
    """'(5-10)% increased Accuracy Rating': the roll range of this mod (a tier)."""

    def rolls_on(self, tags) -> bool:
        """PoB's rule: the first of the mod's keys the base has decides."""
        for tag, weight in self.weights:
            if tag in tags:
                return weight > 0
        return False


def parse_mods(text: str) -> list[JewelMod]:
    out = []
    for m in _ENTRY.finditer(text):
        kind = m.group(1).lower()
        if kind not in ("prefix", "suffix"):
            continue
        lines = [s.replace('\\"', '"') for s in _STRING.findall(m.group(2))]
        keys_m, vals_m = _KEYS.search(m.group(3)), _VALS.search(m.group(3))
        if not lines or keys_m is None or vals_m is None:
            continue
        keys = _STRING.findall(keys_m.group(1))
        try:
            vals = [float(v) for v in re.findall(r"-?\d+(?:\.\d+)?", vals_m.group(1))]
        except ValueError:
            continue
        if len(keys) != len(vals):
            continue
        out.append(JewelMod(kind, "|".join(template(l) for l in lines),
                            tuple(zip(keys, vals)), "|".join(lines)))
    return out


_CACHE: dict[str, list[JewelMod]] = {}


def load_mods(pob_folder) -> list[JewelMod]:
    """PoB's jewel mods; [] without a readable PoB folder."""
    if pob_folder is None:
        return []
    path = Path(pob_folder) / "Data" / "ModJewel.lua"
    key = str(path)
    if key not in _CACHE:
        try:
            _CACHE[key] = parse_mods(path.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            _CACHE[key] = []
    return _CACHE[key]


class Rolls(dict):
    """rolls()'s answer, looked up regardless of letter case (v0.79.8): the bundled data of
    1.0 (RePoE-fork 1.0.0.2.8) writes "#% increased Crossbow Reload speed" where PoB 1.0
    writes "... Reload Speed"; the same mod either way."""

    def _folded(self) -> dict:
        folded = self.__dict__.get("_fold")
        if folded is None or len(folded) != len(self):
            folded = {(a, t.lower()): v for (a, t), v in self.items()}
            self.__dict__["_fold"] = folded
        return folded

    def __missing__(self, key):
        affix, template = key
        return self._folded()[(affix, template.lower())]

    def get(self, key, default=None):
        try:
            return self[key]
        except KeyError:
            return default


def rolls(mods: list[JewelMod], tags) -> dict[tuple[str, str], list[str]]:
    """(affix, template) -> the roll ranges (PoB's texts, its tiers) a base with these tags
    can roll; [] when it can't roll it at all. A text PoB lists more than once (a jewel mod
    and its Time-Lost twin, "(5-10)%" and "(1-2)%") keeps only the ranges of the mods this
    type rolls: the bundled list mixes both into one mod's tiers. Looked up regardless of
    letter case (Rolls)."""
    out: Rolls = Rolls()
    for mod in mods:
        texts = out.setdefault((mod.affix, mod.template), [])
        if mod.rolls_on(tags) and mod.text not in texts:
            texts.append(mod.text)
    return out
