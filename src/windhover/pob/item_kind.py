"""What kind of item a build's slot holds, for the Build page's inventory (no Qt).

The item class comes from the base type, looked up in the bundled copy of poe2.re's base
type list (data/regex_own/Basetypes.json, never downloaded), else from the slot (a ring slot holds a ring)
or the last word of the base type ("Penetrating Quiver"). The kind picks our own symbol;
two-handed classes are data/pob.json "two_handed" (the same list the comparison uses).
"""
import json
from functools import lru_cache

from ..config.paths import DATA_DIR
from .rules import DATA as POB_FILE

BASES_FILE = DATA_DIR / "regex_own" / "Basetypes.json"
"""The same bundled file the Items regex builder reads (regex_engine/item.py)."""

SLOT_CLASSES = {
    "Helmet": "Helmets", "Body Armour": "Body Armours", "Gloves": "Gloves", "Boots": "Boots",
    "Amulet": "Amulets", "Belt": "Belts", "Ring 1": "Rings", "Ring 2": "Rings",
    "Ring 3": "Rings", "Charm 1": "Charms", "Charm 2": "Charms", "Charm 3": "Charms",
}
"""Slots that hold one class only."""

KINDS = {
    "Bows": "bow", "Crossbows": "crossbow", "Staves": "staff", "Quarterstaves": "quarterstaff",
    "Wands": "wand", "Sceptres": "sceptre", "One Hand Maces": "mace", "Two Hand Maces": "mace",
    "One Hand Swords": "sword", "Two Hand Swords": "sword", "One Hand Axes": "axe",
    "Two Hand Axes": "axe", "Daggers": "dagger", "Claws": "claw", "Spears": "spear",
    "Flails": "flail", "Talismans": "talisman", "Traps": "trap", "Foci": "focus",
    "Shields": "shield", "Bucklers": "shield", "Quivers": "quiver",
    "Helmets": "helmet", "Body Armours": "body", "Gloves": "gloves", "Boots": "boots",
    "Amulets": "amulet", "Rings": "ring", "Belts": "belt", "Life Flasks": "flask_life",
    "Mana Flasks": "flask_mana", "Charms": "charm", "Jewels": "jewel",
}
"""Item class to our symbol's name (ui/inventory.py draws them)."""

LAST_WORDS = {
    "bow": "Bows", "crossbow": "Crossbows", "staff": "Staves", "quarterstaff": "Quarterstaves",
    "wand": "Wands", "sceptre": "Sceptres", "dagger": "Daggers", "claw": "Claws",
    "spear": "Spears", "flail": "Flails", "talisman": "Talismans", "focus": "Foci",
    "shield": "Shields", "buckler": "Bucklers", "quiver": "Quivers", "trap": "Traps",
}
"""A base type's last word, for bases the bundled list doesn't have yet (a 1.0 base)."""


@lru_cache(maxsize=1)
def _classes() -> dict[str, str]:
    try:
        groups = json.loads(BASES_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out: dict[str, str] = {}
    for group in groups:
        name = group.get("name") or ""
        if name in KINDS:
            for base in group.get("items") or ():
                out.setdefault(base, name)
    return out


@lru_cache(maxsize=1)
def _two_handed() -> frozenset:
    try:
        return frozenset(json.loads(POB_FILE.read_text(encoding="utf-8")).get("two_handed") or ())
    except (OSError, ValueError):
        return frozenset()


def _within(name: str) -> str:
    """The longest known base type inside a magic item's name ('Hale Wand of the Ember')."""
    found = ""
    for base in _classes():
        if len(base) > len(found) and base in name:
            found = base
    return found


def item_class(base: str, slot: str = "") -> str:
    """The item class ('Bows', 'Rings', …) or '' when unknown. `base` may also be a magic
    item's whole name."""
    if slot.startswith("Jewel"):
        return "Jewels"
    if slot in SLOT_CLASSES:
        return SLOT_CLASSES[slot]
    if base in _classes():
        return _classes()[base]
    inside = _within(base) if base else ""
    if inside:
        return _classes()[inside]
    words = (base or "").lower().split()
    if words and words[-1] in LAST_WORDS:
        return LAST_WORDS[words[-1]]
    if slot.startswith("Flask"):
        return "Mana Flasks" if "mana" in words else "Life Flasks"
    return ""


def kind(base: str, slot: str = "") -> str:
    """Our symbol for the item, or for the empty slot when there's no base."""
    cls = item_class(base, slot)
    if cls in KINDS:
        return KINDS[cls]
    if slot.startswith("Weapon 2"):
        return "shield"
    if slot.startswith("Weapon"):
        return "sword"
    if slot.startswith("Flask"):
        return "flask_life" if slot.endswith("1") else "flask_mana"
    return "unknown"


def two_handed(base: str, slot: str = "") -> bool:
    return item_class(base, slot) in _two_handed()
