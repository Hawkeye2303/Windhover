"""One item tooltip for the whole app (v0.36.0): what it shows, as pure data (no Qt).

Three sources give the same view, drawn by ui/item_card.py:
- `from_trade(item)`: a fetched trade listing's item (the price window's results);
- `from_pob(raw, ...)`: Path of Building's own item text (the Build page);
- `from_copy(item)`: the game's copied text, parsed (the Runs page's loot, v0.51.4).

The order and the line colours follow the game's item box (the maintainer's screenshots of
2026-12-08, Bramble Mitts and Drillneck), with our own frame and no game artwork:
1. the name and base in the rarity colour (a rare's base too);
2. the item class with the item level, then one line per property ("Quality: +25%",
   "Energy Shield: 308"): labels grey, plain values white, values raised by mods or quality
   in the augmented blue;
3. "Requires: Level 80, 101 Int" (labels grey, values white);
4. enchants, runes (with the socketed runes' pictures), implicits, the skills the item grants
   (a trade listing's, 1.0.12.3), then the item's own mods
   (prefixes before suffixes when the tiers say which is which), each line in its kind's
   colour; a mod's tier sits in its own column on the left and its kind (fractured, crafted,
   desecrated, inactive) as a word on the right;
5. the flags (Corrupted, Twice Corrupted, ...), the flavour text, a usage note.

Only what the source says is shown: a kind comes from the trade data's line flags or from
PoB's own tags ({crafted}, {fractured}, {desecrated}, {enchant}, {rune}); nothing is
guessed from the wording. Roll ranges ("35(31-40)") are dimmed and appear only when the
item text has them.

Trade data format: see result_view (verified against real fetches 2026-12-05).
"""
from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

from ..items.from_listing import granted_skills
from ..items.parser import drop_invisible

LINE_KINDS = ("enchant", "corruption", "rune", "implicit", "granted", "fractured", "explicit",
              "desecrated", "crafted")
LINE_FLAGS = ("fractured", "desecrated", "crafted")
"""Kinds marked on the line itself ('flags' / 'domain'), checked in this order."""
KIND_WORDS = {"fractured": "fractured", "desecrated": "desecrated", "crafted": "crafted"}
"""The word on the right of a line whose kind isn't an ordinary mod."""
ANOINT_PREFIX = "Allocates "
ITEM_FLAGS = (("mirrored", "Mirrored"), ("sanctified", "Sanctified"))
RARITY_BY_FRAME = {0: "Normal", 1: "Magic", 2: "Rare", 3: "Unique", 4: "Gem", 5: "Currency"}
SECTION_TITLES = {"enchant": "Enchant", "rune": "Runes", "implicit": "Implicit",
                  "granted": "Granted skills", "explicit": "Mods"}
VALUE_TONES = {0: "value", 1: "augmented", 2: "bad", 3: "value", 4: "fire", 5: "cold",
               6: "lightning", 7: "chaos"}
"""The trade data's value types (the game's own value colours) -> our tones."""
BONDED_PREFIX = "Bonded: "
_TAG = re.compile(r"\[([^\]|]*)\|([^\]]*)\]")
_BARE_TAG = re.compile(r"\[([^\]|]*)\]")
_RANGE = re.compile(r"(?<=\d)\((-?\d+(?:\.\d+)?-\d+(?:\.\d+)?)\)")
"""A roll range right after its value, as the advanced copy writes it: '35(31-40)'."""


def clean_markup(text: str) -> str:
    """'[LegacyOfBasalt|Basalt]' -> 'Basalt', '[Charm]' -> 'Charm'."""
    return _BARE_TAG.sub(r"\1", _TAG.sub(r"\2", drop_invisible(str(text))))


@dataclass(frozen=True)
class Segment:
    text: str
    tone: str = "value"
    """'label' (grey), 'value' (white), 'augmented' (blue), 'bad', 'fire', 'cold',
    'lightning', 'chaos'."""


@dataclass(frozen=True)
class TooltipLine:
    text: str
    kind: str = "explicit"
    """'enchant', 'corruption' (an enchant line on a corrupted item that isn't an anoint),
    'rune', 'implicit', 'granted' ("Grants Skill: …"), 'explicit', 'fractured', 'crafted',
    'desecrated'."""
    tier: str = ""
    """'P1', 'S2' (the trade site's tiers); '' when the source has none."""
    badge: str = ""
    """The kind's word on the right ('fractured', 'crafted', 'desecrated', 'inactive')."""
    inactive: bool = False
    """A Bonded line the build can't use (Path of Building's rule): dimmed."""

    def parts(self) -> list[tuple[str, bool]]:
        """The text split into (piece, is a roll range): ranges are dimmed."""
        out, at = [], 0
        for m in _RANGE.finditer(self.text):
            if m.start() > at:
                out.append((self.text[at:m.start()], False))
            out.append((m.group(0), True))
            at = m.end()
        if at < len(self.text):
            out.append((self.text[at:], False))
        return out


@dataclass(frozen=True)
class SocketView:
    kind: str = "rune"
    filled_by: str = ""
    """The socketed rune / soul core's name; '' = empty."""
    icon: str = ""
    """Its picture link ('' when none is known)."""


@dataclass
class Section:
    kind: str          # 'enchant', 'rune', 'implicit', 'granted', 'explicit'
    lines: list[TooltipLine] = field(default_factory=list)

    @property
    def title(self) -> str:
        return SECTION_TITLES.get(self.kind, "Mods")

    @property
    def tiered(self) -> bool:
        """Mods: a tier column on the left, lines left-aligned."""
        return self.kind == "explicit"


@dataclass
class ItemView:
    name: str
    base: str = ""
    rarity: str = "Normal"
    item_class: str = ""
    item_level: int | None = None
    properties: list[list[Segment]] = field(default_factory=list)
    requirements: list[Segment] = field(default_factory=list)
    sections: list[Section] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)
    flavour: str = ""
    usage: str = ""
    """A grey note at the bottom (the trade data's description text)."""
    sockets: list[SocketView] = field(default_factory=list)
    icon: str = ""
    """The item's picture link ('' = none known)."""
    cells: tuple[int, int] = (1, 1)
    note: str = ""
    """A line under the name (the Build page: the slot, "changed here")."""
    footnote: str = ""
    """A small line at the bottom (why Bonded lines are dimmed)."""

    # the older names, still read by tests and the price window
    @property
    def blocks(self) -> list[list[TooltipLine]]:
        return [s.lines for s in self.sections]

    def lines(self) -> list[TooltipLine]:
        return [l for s in self.sections for l in s.lines]


# ---- the trade site's item data ----------------------------------------------------------

def _values(prop: Mapping) -> list[tuple[str, int]]:
    out = []
    for v in prop.get("values") or ():
        if isinstance(v, (list, tuple)) and v:
            out.append((str(v[0]), v[1] if len(v) > 1 and isinstance(v[1], int) else 0))
    return out


def _property(prop: Mapping) -> list[Segment]:
    name = clean_markup(prop.get("name", ""))
    values = _values(prop)
    if "{0}" in name:   # 'Stack Size: {0}' style templates
        out, rest = [], name
        for i, (text, kind) in enumerate(values):
            head, _, rest = rest.partition(f"{{{i}}}")
            if head:
                out.append(Segment(head, "label"))
            out.append(Segment(text, VALUE_TONES.get(kind, "value")))
        if rest:
            out.append(Segment(rest, "label"))
        return out
    out = [Segment(f"{name}: " if values else name, "label")]
    for i, (text, kind) in enumerate(values):
        if i:
            out.append(Segment(", ", "label"))
        out.append(Segment(text, VALUE_TONES.get(kind, "value")))
    return out


def _requirement(req: Mapping) -> list[Segment]:
    """'Level 80' (displayMode 0: name first), '89 Int' (displayMode 1: value first)."""
    name = clean_markup(req.get("name", ""))
    values = _values(req)
    if not values:
        return [Segment(name, "label")]
    value = Segment(", ".join(v for v, _ in values), VALUE_TONES.get(values[0][1], "value"))
    if req.get("displayMode") == 1:
        return [value, Segment(f" {name}", "label")]
    return [Segment(f"{name} ", "label"), value]


def _join_requirements(parts: Iterable[list[Segment]]) -> list[Segment]:
    out: list[Segment] = []
    for part in parts:
        if not part:
            continue
        out.append(Segment("Requires: " if not out else ", ", "label"))
        out.extend(part)
    return out


def _tier(mod: object) -> str:
    if not isinstance(mod, Mapping):
        return ""
    tiers = []
    for entry in mod.get("mods") or ():
        tier = entry.get("tier") if isinstance(entry, Mapping) else None
        text = str(tier or "").strip().upper()
        digits = re.sub(r"\D", "", text)
        if digits:   # 'P1' / 'S2' as the site shows them; 'T1' for a bare number
            tiers.append(f"{text[0] if text[0] in 'PS' else 'T'}{digits}")
    return "/".join(dict.fromkeys(tiers))


def _line_kind(mod: object, default: str) -> str:
    if not isinstance(mod, Mapping):
        return default
    flags = mod.get("flags") if isinstance(mod.get("flags"), Mapping) else {}
    for kind in LINE_FLAGS:
        if flags.get(kind) or mod.get("domain") == kind:
            return kind
    return default


def _mod_text(mod: object) -> str:
    if isinstance(mod, Mapping):
        return clean_markup(mod.get("description", ""))
    return clean_markup(str(mod))


def prefixes_first(lines: list[TooltipLine]) -> list[TooltipLine]:
    """Prefixes before suffixes, as the game lists them, when the tiers say which is which;
    lines without a P/S tier keep their place after them (a stable sort)."""
    order = {"P": 0, "S": 1}
    return sorted(lines, key=lambda l: order.get(l.tier[:1], 2))


TRADE_BLOCKS = (("enchantMods", "enchant"), ("runeMods", "rune"),
                ("implicitMods", "implicit"), ("explicitMods", "explicit"))


def _sockets(item: Mapping) -> list[SocketView]:
    sockets = item.get("sockets")
    if not isinstance(sockets, list):
        return []
    filled = {}
    for entry in item.get("socketedItems") or ():
        if isinstance(entry, Mapping) and isinstance(entry.get("socket"), int):
            filled[entry["socket"]] = entry
    views = []
    for i, socket in enumerate(sockets[:6]):
        kind = str(socket.get("type") or "rune") if isinstance(socket, Mapping) else "rune"
        entry = filled.get(i) or {}
        icon = entry.get("icon")
        views.append(SocketView(kind, clean_markup(entry.get("typeLine") or entry.get("name")
                                                   or entry.get("baseType") or ""),
                                icon if isinstance(icon, str) else ""))
    return views


def from_trade(item: Mapping) -> ItemView:
    """A fetched listing's item (trade.Listing.item)."""
    rarity = item.get("rarity") or RARITY_BY_FRAME.get(item.get("frameType"), "")
    name = clean_markup(item.get("name") or "")
    base = clean_markup(item.get("typeLine") or item.get("baseType") or "")
    icon = item.get("icon")
    cells = tuple(max(1, min(4, int(item.get(k) or 1))) if isinstance(item.get(k), int)
                  else 1 for k in ("w", "h"))
    view = ItemView(name or base, base if name else "", rarity or "Normal",
                    icon=icon if isinstance(icon, str) else "", cells=cells)
    view.sockets = _sockets(item)
    for prop in item.get("properties") or ():
        if not isinstance(prop, Mapping):
            continue
        if not _values(prop) and not view.item_class and not view.properties \
                and "{0}" not in str(prop.get("name", "")):
            view.item_class = clean_markup(prop.get("name", ""))   # 'Gloves' (no values)
            continue
        view.properties.append(_property(prop))
    if isinstance(item.get("ilvl"), int):
        view.item_level = item["ilvl"]
    view.requirements = _join_requirements(
        _requirement(r) for r in item.get("requirements") or () if isinstance(r, Mapping))
    corrupted = bool(item.get("corrupted") or item.get("doubleCorrupted"))
    for key, default in TRADE_BLOCKS:
        lines = []
        for m in item.get(key) or ():
            kind = _line_kind(m, default)
            text = _mod_text(m)
            if kind == "enchant" and corrupted and not text.startswith(ANOINT_PREFIX):
                kind = "corruption"   # the corruption enchant
            if text:
                lines.append(TooltipLine(text, kind, _tier(m), KIND_WORDS.get(kind, "")))
        if default == "explicit":
            lines = prefixes_first(lines)
            # above the mods, where the game has them (1.0.12.3)
            granted = [TooltipLine(text, "granted") for text in granted_skills(item)]
            if granted:
                view.sections.append(Section("granted", granted))
        if lines:
            view.sections.append(Section(default, lines))
    view.flags = [label for key, label in ITEM_FLAGS if item.get(key)]
    if item.get("identified") is False:
        view.flags.insert(0, "Unidentified")
    if item.get("doubleCorrupted"):
        view.flags.append("Twice Corrupted")   # implies corrupted: not both
    elif item.get("corrupted"):
        view.flags.append("Corrupted")
    flavour = item.get("flavourText")
    if flavour:
        text = "\n".join(clean_markup(f) for f in flavour) if isinstance(flavour, list) \
            else clean_markup(flavour)
        view.flavour = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    usage = item.get("descrText")
    if isinstance(usage, str) and usage.strip():
        view.usage = clean_markup(usage).strip()
    return view


# ---- the game's copied text (loot logging, v0.51.4) ---------------------------------------

COPY_FLAGS = (("unidentified", "Unidentified"), ("mirrored", "Mirrored"),
              ("sanctified", "Sanctified"))
COPY_SECTIONS = {"enchant": "enchant", "corruption_enhancement": "enchant", "rune": "rune",
                 "implicit": "implicit"}
"""The parser's mod kinds and the tooltip's sections; every other kind is a mod."""


def from_copy(item) -> ItemView:
    """An item as the game's copy describes it (items.model.Item, from the advanced copy
    stored with a loot item): the same view as the other sources, tiers from the copy's own
    mod headers ('P1' a prefix of tier 1), roll ranges as copied. Nothing is looked up."""
    name = item.name or item.type_line or item.base_type
    view = ItemView(name, item.base_type if item.name else "", item.rarity or "Normal",
                    item_class=item.item_class or "", item_level=item.item_level)
    if item.stack_size:
        view.properties.append([Segment("Stack Size: ", "label"),
                                Segment(f"{item.stack_size[0]:,}/{item.stack_size[1]:,}")])
    if item.quality is not None and item.property("Quality") is None:
        kind = f" ({item.quality_kind})" if item.quality_kind else ""
        view.properties.append([Segment(f"Quality{kind}: ", "label"),
                                Segment(f"+{item.quality}%", "augmented")])
    for prop in item.properties:
        view.properties.append([Segment(f"{prop.name}: ", "label"),
                                Segment(prop.text, "augmented" if prop.augmented else "value")])
    for line in item.property_lines:
        view.properties.append([Segment(line, "label")])
    req = item.requirements
    parts = []
    if req.level:
        parts.append([Segment("Level ", "label"), Segment(str(req.level))])
    for value, short in ((req.strength, "Str"), (req.dexterity, "Dex"),
                         (req.intelligence, "Int")):
        if value:
            parts.append([Segment(str(value)), Segment(f" {short}", "label")])
    view.requirements = _join_requirements(parts)
    corrupted = bool({"corrupted", "twice_corrupted"} & set(item.flags))
    sections: dict[str, list[TooltipLine]] = {}
    for mod in item.mods:
        section = COPY_SECTIONS.get(mod.kind, "explicit")
        kind = section
        if section == "explicit" and mod.origin in LINE_FLAGS:
            kind = mod.origin
        tier = ""
        if mod.tier is not None and mod.kind in ("prefix", "suffix"):
            tier = f"{mod.kind[0].upper()}{mod.tier}"
        for stat in mod.stats:
            line_kind = kind
            if section == "enchant" and (mod.kind == "corruption_enhancement" or (
                    corrupted and not stat.raw.startswith(ANOINT_PREFIX))):
                line_kind = "corruption"
            sections.setdefault(section, []).append(
                # a line raised by quality: the value the game shows (1.0.12.2)
                TooltipLine(stat.text if stat.rolled_values else stat.raw, line_kind, tier,
                            KIND_WORDS.get(line_kind, "")))
    for section in ("enchant", "rune", "implicit", "explicit"):
        lines = sections.get(section)
        if lines:
            view.sections.append(Section(section, prefixes_first(lines)
                                         if section == "explicit" else lines))
    flags = set(item.flags)
    view.flags = [label for key, label in COPY_FLAGS if key in flags]
    if "twice_corrupted" in flags:
        view.flags.append("Twice Corrupted")
    elif "corrupted" in flags:
        view.flags.append("Corrupted")
    return view


# ---- Path of Building's item text ------------------------------------------------------

POB_TAGS = ("crafted", "fractured", "desecrated", "enchant", "rune", "implicit", "mutated",
            "custom")
POB_FLAGS = {"Corrupted": "Corrupted", "Twice Corrupted": "Twice Corrupted",
             "Mirrored": "Mirrored", "Sanctified": "Sanctified", "Unidentified": "Unidentified"}
POB_PROPERTIES = {"Armour": "Armour", "Evasion": "Evasion Rating",
                  "Evasion Rating": "Evasion Rating", "Energy Shield": "Energy Shield",
                  "Ward": "Ward", "Spirit": "Spirit"}
"""PoB's defence lines and the game's names for them; base_data's keys for each."""
POB_BASE_KEYS = {"Armour": "Armour", "Evasion Rating": "Evasion",
                 "Energy Shield": "EnergyShield", "Ward": "Ward"}
POB_SHOWN_SPECS = ("Radius", "Limited to")
"""Other "Name: value" lines PoB keeps that the game shows as properties."""
_SPEC = re.compile(r"^([A-Za-z][A-Za-z ]*?):\s*(.*)$")
_POB_TAG = re.compile(r"\{(\w*):?([^}]*)\}")
_POB_SUFFIX_TAG = re.compile(r" \((crafted|fractured|desecrated|enchant|rune|implicit)\)$")
ATTRIBUTES = (("str", "Str"), ("dex", "Dex"), ("int", "Int"))


def pob_line(line: str) -> tuple[str, set[str]]:
    """One of PoB's mod lines -> (the text, its tags). Bookkeeping tags ({range:…},
    {variant:…}, {tags:…}) are dropped."""
    tags: set[str] = set()

    def take(m):
        if m.group(1) in POB_TAGS:
            tags.add(m.group(1))
        return ""
    text = _POB_TAG.sub(take, line)
    m = _POB_SUFFIX_TAG.search(text)
    if m:
        tags.add(m.group(1))
        text = text[:m.start()]
    return text.strip(), tags


def from_pob(raw: str, *, item_class: str = "", base_values: Mapping | None = None,
             base_req: Mapping | None = None, bonded_active: bool | None = None,
             picture=None) -> ItemView:
    """PoB's item text (pob.builds.GearItem.raw) as the game shows it.

    item_class, base_values (PoB's base defences, e.g. {'EnergyShield': 54}) and base_req
    ({'level': 80, 'int': 101}) come from PoB's own base data (pob/base_data.py), when
    found; bonded_active: whether the build can use Bonded lines (pob/bonded.py; only
    True shows them, as the game does: mark_bonded); picture(name) -> link for socketed runes ('' =
    none). No tiers: PoB's text has none, and the ones worked out from PoB's mod data
    (v0.44.0) were removed in v0.44.3 (the maintainer's decision: half-filled tiers look broken);
    tiers come only from the game's copied text or the trade site."""
    lines = [l.strip() for l in (raw or "").strip().splitlines() if l.strip()]
    rarity = "Normal"
    if lines and lines[0].lower().startswith("rarity:"):
        rarity = {"UNIQUE": "Unique", "RELIC": "Unique", "RARE": "Rare", "MAGIC": "Magic",
                  "NORMAL": "Normal"}.get(lines[0].split(":", 1)[1].strip().upper(), "Normal")
        lines = lines[1:]
    name = lines.pop(0) if lines else ""
    base = ""
    if rarity in ("Unique", "Rare") and lines and not _SPEC.match(lines[0]):
        base = lines.pop(0)
    view = ItemView(name, base, rarity, item_class=item_class)
    specs: dict[str, str] = {}
    runes: list[str] = []
    implicits: int | None = None
    mods: list[str] = []
    for i, line in enumerate(lines):
        if implicits is not None:
            mods = lines[i:]
            break
        m = _SPEC.match(line)
        if m and m.group(1) == "Implicits":
            try:
                implicits = int(m.group(2))
            except ValueError:
                implicits = 0
            continue
        if m and m.group(1) == "Rune":
            runes.append(m.group(2).strip())
            continue
        if m:
            specs.setdefault(m.group(1), m.group(2).strip())
            continue
        if line in POB_FLAGS:
            view.flags.append(POB_FLAGS[line])
    if implicits is None:
        implicits = 0
    if specs.get("Item Level", "").isdigit():
        view.item_level = int(specs["Item Level"])
    quality = specs.get("Quality", "")
    if quality.lstrip("+").isdigit() and int(quality.lstrip("+")) > 0:
        view.properties.append([Segment("Quality: ", "label"),
                                Segment(f"+{int(quality.lstrip('+'))}%", "augmented")])
    for pob_name, shown in POB_PROPERTIES.items():
        value = specs.get(pob_name, "")
        if not value or shown in {s[0].text.rstrip(": ") for s in view.properties}:
            continue
        key = POB_BASE_KEYS.get(shown)
        base_value = (base_values or {}).get(key) if key else None
        raised = base_value is not None and str(base_value) != value
        view.properties.append([Segment(f"{shown}: ", "label"),
                                Segment(value, "augmented" if raised else "value")])
    for spec in POB_SHOWN_SPECS:
        if specs.get(spec):
            view.properties.append([Segment(f"{spec}: ", "label"),
                                    Segment(specs[spec], "value")])
    # requirements: PoB's level requirement, the base's attributes (PoB's base data); left
    # out when a mod changes attribute requirements (PoB would recompute them)
    reqs: list[list[Segment]] = []
    level = specs.get("LevelReq", "")
    if level.isdigit() and int(level) > 0:
        reqs.append([Segment("Level ", "label"), Segment(level, "value")])
    changes_reqs = any("attribute requirements" in l.lower() for l in mods)
    if base_req and not changes_reqs:
        for key, short in ATTRIBUTES:
            amount = base_req.get(key)
            if isinstance(amount, (int, float)) and amount > 0:
                reqs.append([Segment(f"{int(amount)}", "value"), Segment(f" {short}", "label")])
    view.requirements = _join_requirements(reqs)
    # sockets and runes
    socket_count = len(specs.get("Sockets", "").split())
    for i in range(max(socket_count, len(runes))):
        rune = runes[i] if i < len(runes) else ""
        view.sockets.append(SocketView("rune", rune, picture(rune) if picture and rune else ""))
    # mod lines: the first `implicits` are enchants, runes and implicits
    sections: dict[str, Section] = {}
    order = ("enchant", "rune", "implicit", "explicit")
    # PoB writes "Corrupted" after the mods
    corrupted = any(POB_FLAGS.get(l) in ("Corrupted", "Twice Corrupted") for l in lines)
    flags_seen = []
    for i, line in enumerate(mods):
        if line in POB_FLAGS:
            if POB_FLAGS[line] not in view.flags:
                flags_seen.append(POB_FLAGS[line])
            continue
        text, tags = pob_line(line)
        if not text or text.startswith("{") or _SPEC.match(text) and text.split(":")[0] in (
                "Prefix", "Suffix", "Crafted", "Variant", "Selected Variant"):
            continue
        if i < implicits:
            if "rune" in tags:
                section = "rune"
                kind = "rune"
            elif "enchant" in tags:
                section = "enchant"
                kind = "enchant" if text.startswith(ANOINT_PREFIX) or not corrupted \
                    else "corruption"
            else:
                section = kind = "implicit"
        else:
            section = "explicit"
            kind = next((k for k in LINE_FLAGS if k in tags), "explicit")
        sections.setdefault(section, Section(section)).lines.append(
            TooltipLine(text, kind, "", KIND_WORDS.get(kind, "")))
    view.flags.extend(flags_seen)
    if "Twice Corrupted" in view.flags and "Corrupted" in view.flags:
        view.flags.remove("Corrupted")
    view.sections = [sections[k] for k in order if k in sections]
    return mark_bonded(view, bonded_active)


def mark_bonded(view: ItemView, active: bool | None) -> ItemView:
    """Bonded lines (runes' and idols' "Bonded: …") are left out unless the build can use
    them (pob/bonded.py: active True), as the game hides them for a character without
    "Gain the benefits of Bonded modifiers on Runes and Idols" (decided by the maintainer
    2026-12-08, v0.44.0: no dimmed line, no note); without a build (None) they are left
    out too. A section left empty goes."""
    if active is True:
        return view
    for section in view.sections:
        section.lines = [l for l in section.lines if not l.text.startswith(BONDED_PREFIX)]
    view.sections = [s for s in view.sections if s.lines]
    return view
