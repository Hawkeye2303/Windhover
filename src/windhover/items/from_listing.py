"""A fetched trade listing's item (pricing/trade.py `Listing.item`) as item copy text.

The build comparison (CLAUDE.md 4g) works on the game's **advanced copy**: PoB's own item
parser reads it, and so does ours (items/parser.py). `listing_text` writes a listing's item in
that format, so a search result goes through exactly the path a Ctrl+Alt+B copy takes
(pob/rules.py `to_pob_text`, the worker's `compare`), with nothing new for PoB to learn.

What is written, in the advanced copy's order (checked against the maintainer's real copies in
samples/items/ and every saved fetch in samples/trade_fetch/, tests/test_from_listing.py):
- "Item Class:" (from the listing's category line, data/trade_matching.json
  `category_labels`; else the base type's class from the bundled poe2.re base list),
  "Rarity:", the name and the base (a magic or normal item: its type line only);
- the properties as "Name: value" ("(augmented)" after a value raised by mods or quality,
  the element after an elemental damage value), the charm and flask lines with their
  numbers filled in, and the charm's buff lines (`utilityMods`) after them, as the game
  shows them;
- "Requires: Level 68, 67 Str, 67 Int";
- "Sockets: S S" (one S per augment socket), "Item Level: 80";
- enchants, one per line with "(enchant)" (the corruption enchant and anoints);
- rune and soul core lines with "(rune)", **once**: the listing's `runeMods` are already
  the sum of what the socketed runes give, so the runes themselves (`socketedItems`) are
  not written again; "Bonded:" lines stay as such (PoB counts them only for a build that
  can use them);
- "{ Implicit Modifier }" and its lines;
- the skills the item grants, "Grants Skill: Level 18 Chaos Bolt", one per line in a section
  of their own (1.0.12.4; the real copies of an Absent Amulet and a Withered Wand have it
  there), the site's level as it stands;
- the item's own mods, each group under its header as the game writes it:
  `{ Desecrated Prefix Modifier "Blazing" (Tier: 1) }`, `{ Unique Modifier }`; lines
  without tier data under a header without one. Values as the site shows them, without
  roll ranges: a typed quality ("Quality (Caster Modifiers)") is already in them (checked
  2026-12-22, `_properties`), so that line is left out and nothing counts it again;
- after them its unrevealed (desecrated) mods as the game copies them, "{ Prefix Modifier
  "" }" over "Desecrated Prefix" (the listing's `veiledMods`);
- the flags: Mirrored, Sanctified, Corrupted or Twice Corrupted, Fractured Item.

Not written: the seller (never kept), the note, the flavour and usage texts, prices.
An unidentified item raises `ListingTextError` ("can't be compared"): its mods are hidden.
No Qt, no network.
"""
import json
import re
from collections.abc import Mapping
from functools import lru_cache

from ..config.paths import DATA_DIR
from .parser import default_rules, drop_invisible

SEPARATOR = "--------"
_TAG = re.compile(r"\[([^\]|]*)\|([^\]]*)\]")
_BARE_TAG = re.compile(r"\[([^\]|]*)\]")
ELEMENTS = {4: "Fire", 5: "Cold", 6: "Lightning", 7: "Chaos"}
"""The trade data's value types for damage (the game's colours)."""
AUGMENTED = 1
CATEGORY_TYPE = 109
"""The property type of the category line ('Gloves', '[Bow]'): not a property."""
ORIGINS = (("fractured", "Fractured"), ("desecrated", "Desecrated"), ("crafted", "Crafted"))
FRAME_RARITY = {0: "Normal", 1: "Magic", 2: "Rare", 3: "Unique"}
"""Older fetches name the rarity only by the frame type."""
UNIDENTIFIED = "An unidentified item can't be compared: its modifiers are hidden."


class ListingTextError(ValueError):
    """The listing's item can't be written as item text (unidentified, no base)."""


def clean(text) -> str:
    """'[EnergyShield|Energy Shield]' -> 'Energy Shield', '[Quiver]' -> 'Quiver'; no
    invisible characters."""
    return _BARE_TAG.sub(r"\1", _TAG.sub(r"\2", drop_invisible(str(text))))


@lru_cache(maxsize=1)
def _category_classes() -> dict[str, str]:
    raw = json.loads((DATA_DIR / "trade_matching.json").read_text(encoding="utf-8"))
    return {label: cls for cls, label in (raw.get("category_labels") or {}).items()
            if not cls.startswith("_")}


def item_class(item: Mapping) -> str:
    """The item class as the game copies it ('Body Armours'), or '' when unknown."""
    for prop in item.get("properties") or ():
        if isinstance(prop, Mapping) and prop.get("type") == CATEGORY_TYPE:
            label = clean(prop.get("name") or "")
            if label in _category_classes():
                return _category_classes()[label]
            break
    from ..pob.item_kind import item_class as by_base
    return by_base(str(item.get("baseType") or item.get("typeLine") or ""))


def _lines(mod) -> list[str]:
    """One mod entry's shown lines ('a\\nb' is two lines)."""
    text = mod.get("description") if isinstance(mod, Mapping) else mod
    return [clean(line).strip() for line in str(text or "").replace("\r", "").split("\n")
            if clean(line).strip()]


def _value(value, code) -> str:
    text = str(value)
    if code == AUGMENTED:
        return f"{text} (augmented)"
    if code in ELEMENTS:
        return f"{text} ({ELEMENTS[code].lower()})"
    return text


def granted_skills(item: Mapping) -> list[str]:
    """"Grants Skill: Level 17 Impurity" for each skill the item grants, as the site and the
    game word it. The listing's `grantedSkills` hold them like properties, {"name": "Grants
    Skill", "values": [["Level 17 Impurity", 25]]} (a real listing of 2026-12-22). The level
    is the site's own text: nothing is added to it. [] without the field."""
    skills = item.get("grantedSkills")
    out = []
    for skill in skills if isinstance(skills, list) else ():
        if not isinstance(skill, Mapping):
            continue
        values = skill.get("values")
        shown = ", ".join(clean(v[0]).strip() for v in
                          (values if isinstance(values, list) else ())
                          if isinstance(v, (list, tuple)) and v)
        name = clean(skill.get("name") or "").strip()
        if name and shown:
            out.append(f"{name}: {shown}")
    return out


def _properties(item: Mapping) -> list[str]:
    """The property lines. A typed quality's is left out: the site's values always hold it
    (1.0.12.2, a real search of 2026-12-22: ten Gold Amulets with +34 to +40% Caster quality
    all show "+4 to Level of all Spell Skills" on a mod that rolls 3, and are found with a
    minimum of 4). With the line, PoB or our parser could raise them a second time; until
    1.0.12.1 it stayed whenever no value lay above its roll range, which a low roll raised
    within its range doesn't."""
    out = []
    for prop in item.get("properties") or ():
        if not isinstance(prop, Mapping) or prop.get("type") == CATEGORY_TYPE:
            continue
        name = clean(prop.get("name") or "")
        if name.startswith("Quality (") and name.endswith("Modifiers)"):   # typed quality
            continue
        values = [v for v in prop.get("values") or () if isinstance(v, (list, tuple)) and v]
        if prop.get("displayMode") == 3:   # 'Lasts {0} Seconds'
            text = name
            for i, (value, *code) in enumerate(values):
                text = text.replace("{%d}" % i, _value(value, code[0] if code else 0))
            out.append(text)
        elif name.endswith("Damage") and len(values) > 1 and all(
                (v[1] if len(v) > 1 else 0) in ELEMENTS for v in values):
            # the site's "Elemental Damage: 13-16, 1-30": the game shows one line per element
            for value, code in values:
                out.append(f"{ELEMENTS[code]} Damage: {_value(value, code)}")
        elif values:
            if name == "Elemental Damage" and len(values) == 1 and values[0][1] in ELEMENTS:
                name = f"{ELEMENTS[values[0][1]]} Damage"
            shown = ", ".join(_value(v[0], v[1] if len(v) > 1 else 0) for v in values)
            out.append(f"{name}: {shown}")
        elif name:
            out.append(name)
    for mod in item.get("utilityMods") or ():   # a charm's buff: shown with its properties
        out += _lines(mod)
    return out


def _requirements(item: Mapping) -> str:
    parts = []
    for req in item.get("requirements") or ():
        if not isinstance(req, Mapping):
            continue
        name = clean(req.get("name") or "")
        values = [v for v in req.get("values") or () if isinstance(v, (list, tuple)) and v]
        if not values:
            continue
        value = _value(values[0][0], values[0][1] if len(values[0]) > 1 else 0)
        parts.append(f"{name} {value}" if name == "Level" else f"{value} {name}")
    return "Requires: " + ", ".join(parts) if parts else ""


def _header(mod: Mapping, unique: bool) -> str:
    """The advanced copy's header for one of the item's own mods."""
    flags = mod.get("flags") or {}
    domain = mod.get("domain") or ""
    # every one, as the game writes it ('Fractured Crafted Prefix Modifier', 1.0.12.2)
    origin = " ".join(word for key, word in ORIGINS if flags.get(key) or domain == key)
    info = next((m for m in mod.get("mods") or () if isinstance(m, Mapping)), {})
    tier = str(info.get("tier") or "")
    name = str(info.get("name") or "")
    if unique and not tier:
        return "{ " + (f"{origin} " if origin else "") + "Unique Modifier }"
    kind = {"P": "Prefix", "S": "Suffix"}.get(tier[:1], "")
    words = " ".join(w for w in (origin, kind, "Modifier") if w)
    if name:
        words += f' "{name}"'
    if tier[1:].isdigit() and int(tier[1:]) > 0:   # 'P0': a special mod, no tier in game
        words += f" (Tier: {int(tier[1:])})"
    return "{ " + words + " }"


def _mod_key(mod: Mapping) -> tuple:
    """Lines of one mod (a hybrid) share their mod's name and tier."""
    info = next((m for m in mod.get("mods") or () if isinstance(m, Mapping)), {})
    return (info.get("name"), info.get("tier"), (mod.get("domain") or ""))


def _explicit(item: Mapping, unique: bool) -> list[str]:
    out: list[str] = []
    last = None
    for mod in item.get("explicitMods") or ():
        if not isinstance(mod, Mapping):
            continue
        key = _mod_key(mod)
        named = key[0] or key[1]
        if not (named and key == last):   # a hybrid's next line stays under its header
            out.append(_header(mod, unique))
        last = key if named else None
        out += _lines(mod)
    return out


def unrevealed_mods(item: Mapping) -> list[tuple[str, str]]:
    """(header, line) of each mod that isn't revealed yet, as the game's copy has them:
    ('{ Prefix Modifier "" }', 'Desecrated Prefix'). The site lists them apart from the item's
    other mods, `veiledMods`: {"description": 'Prefix Modifier ""', "image": "Prefix02",
    "flags": {"veiled": true}} (a real search of 2026-12-27). [] without the field; an entry
    that names neither a prefix nor a suffix is left out."""
    words = {kind: line for line, kind in default_rules().unrevealed.items()}
    mods = item.get("veiledMods")
    out = []
    for mod in mods if isinstance(mods, list) else ():
        header = " ".join(_lines(mod))
        line = words.get(header.partition(" ")[0].lower())
        if line:
            out.append(("{ " + header + " }", line))
    return out


def listing_text(item: Mapping) -> str:
    """The listing's item as advanced copy text (see the module doc)."""
    if not item or not (item.get("baseType") or item.get("typeLine")):
        raise ListingTextError("The listing has no item.")
    if item.get("identified") is False:
        raise ListingTextError(UNIDENTIFIED)
    rarity = str(item.get("rarity") or FRAME_RARITY.get(item.get("frameType"), ""))
    unique = rarity == "Unique"
    base = str(item.get("baseType") or item.get("typeLine") or "")
    head = []
    cls = item_class(item)
    if cls:
        head.append(f"Item Class: {cls}")
    head.append(f"Rarity: {rarity or 'Normal'}")
    if rarity in ("Rare", "Unique") and item.get("name"):
        head += [clean(item["name"]), base]
    else:
        head.append(clean(item.get("typeLine") or base))
    sections = [head]
    props = _properties(item)
    if props:
        sections.append(props)
    requires = _requirements(item)
    if requires:
        sections.append([requires])
    sockets = [s for s in item.get("sockets") or () if isinstance(s, Mapping)
               and s.get("type") in ("rune", "soulcore", "augment", None)]
    if sockets:
        sections.append(["Sockets: " + " ".join("S" for _ in sockets)])
    if isinstance(item.get("ilvl"), int) and item["ilvl"] > 0:
        sections.append([f"Item Level: {item['ilvl']}"])
    enchants = [f"{line} (enchant)" for mod in item.get("enchantMods") or ()
                for line in _lines(mod)]
    if enchants:
        sections.append(enchants)
    runes = [f"{line} (rune)" for mod in item.get("runeMods") or () for line in _lines(mod)]
    if runes:
        sections.append(runes)
    implicits = [line for mod in item.get("implicitMods") or () for line in _lines(mod)]
    if implicits:
        sections.append(["{ Implicit Modifier }"] + implicits)
    granted = granted_skills(item)
    if granted:
        sections.append(granted)
    explicit = _explicit(item, unique) + [
        line for mod in unrevealed_mods(item) for line in mod]
    if explicit:
        sections.append(explicit)
    flags = []
    if item.get("mirrored"):
        flags.append("Mirrored")
    if item.get("sanctified"):
        flags.append("Sanctified")
    if item.get("doubleCorrupted"):
        flags.append("Twice Corrupted")
    elif item.get("corrupted"):
        flags.append("Corrupted")
    if flags:
        sections.append(flags)
    if item.get("fractured"):
        sections.append(["Fractured Item"])
    return f"\n{SEPARATOR}\n".join("\n".join(s) for s in sections) + "\n"
