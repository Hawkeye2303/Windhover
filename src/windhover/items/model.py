"""What the item parser produces. Plain data, no game logic: the query builder decides
what is searchable and how (step 3)."""
from dataclasses import dataclass, field


@dataclass(frozen=True)
class StatLine:
    """One line of a mod, e.g. '+113(100-119) to maximum Life'."""
    raw: str
    """The line as copied (annotations like ' (rune)' and ' — Unscalable Value' removed)."""
    text: str
    """With roll ranges removed: '+113 to maximum Life'."""
    template: str
    """Numbers replaced by '#', signs kept: '+# to maximum Life' (the trade site's form)."""
    values: tuple[float, ...]
    """The rolled numbers, in order; negative when written with a leading '-'."""
    ranges: tuple[tuple[float, float] | None, ...]
    """(low, high) for each value, as written in the copy (reversed for 'less'/'reduced' mods,
    e.g. 29(30-25)); None when the copy shows no range."""
    unscalable: bool = False
    rolled_choice: bool = False
    """1.0.8.2: the advanced copy marked rolled words, not a number, with "(…)"
    (data/item_text.json "rolled_choice"; Pale Sovereign's Demand's affinities): the marker
    is taken off `raw`, `text` and `template`, and the line is rolled like one with a range."""
    unread: bool = False
    """1.0.17: a number of the line has a bracket with numbers that isn't a roll range as the
    parser knows them; it is left out of `text` and `template`."""
    rolled_values: tuple[float, ...] = ()
    """1.0.12.2: the numbers as the copy gives them, before the mod's quality raise, when
    `text` and `values` hold the raised ones ('+4 to Level of all Spell Skills' from a roll
    of 3 with '35% Increased'); () when nothing raised the line. `raw` and `ranges` stay as
    copied."""

    @property
    def either_sign(self) -> bool:
        """A value that can roll negative or positive ('+12(-40-+40)% to Fire Resistance')."""
        return any(r is not None and min(r) < 0 < max(r) for r in self.ranges)


@dataclass(frozen=True)
class Mod:
    kind: str
    """prefix, suffix, implicit, unique, vaal_unique, enhancement, corruption_enhancement,
    rune, enchant, explicit (plain copy: prefix/suffix unknown), or other (an unknown header)."""
    stats: tuple[StatLine, ...]
    origin: str | None = None
    """fractured, desecrated or crafted (from the header, or a plain copy's annotation).
    A header with several ('Fractured Crafted Prefix Modifier') gives the one the trade site
    files the mod under: the first in data/item_text.json "mod_origins"."""
    origins: tuple[str, ...] = ()
    """1.0.12.2: every one of the header's origins, in "mod_origins"' order."""
    name: str | None = None
    """Affix name, e.g. 'Countess'' (advanced copy only)."""
    tier: int | None = None
    tags: tuple[str, ...] = ()
    quality_boost: int | None = None
    """'— 41% Increased': this mod is raised by that much (the item's typed quality, or
    another mod's effect). The copy's numbers are the rolls before it; the parser puts the
    raised values into the lines (`StatLine.rolled_values`)."""
    header: str | None = None
    """The raw '{ … }' header (advanced copy), kept for debugging and unknown kinds."""
    unrevealed: str | None = None
    """'prefix' or 'suffix' for a desecrated mod that isn't revealed yet: its one line only
    says so ('Desecrated Prefix', data/item_text.json "unrevealed"). None for every other mod."""


@dataclass(frozen=True)
class Property:
    """A 'Name: value' line from the item's top sections, e.g. 'Energy Shield: 359 (augmented)'."""
    name: str
    text: str
    values: tuple[float, ...]
    augmented: bool = False


@dataclass(frozen=True)
class Requirements:
    level: int | None = None
    strength: int | None = None
    dexterity: int | None = None
    intelligence: int | None = None


@dataclass
class Item:
    rarity: str
    """As in the copy: Normal, Magic, Rare, Unique, Currency, Gem."""
    type_line: str
    """The base line as copied (for magic items it includes the affix names)."""
    base_type: str
    name: str | None = None
    """Rare/unique name; None for normal/magic/currency/gems and unidentified items."""
    item_class: str | None = None
    copy_format: str = "advanced"
    """advanced (mod headers present, or nothing that differs between the formats) or plain
    (best effort, unverified against real game output)."""
    display_prefix: str | None = None
    """1.0.11.1: the word the game put before the base ('Exceptional' in 'Exceptional
    Blacksteel Gauntlets', 'Superior'), taken off for `base_type`; None when there was none."""
    base_type_certain: bool = True
    """False for a plain-copy magic item whose base couldn't be checked against a base list."""
    item_level: int | None = None
    quality: int | None = None
    quality_kind: str | None = None
    """'Defence Modifiers' in 'Quality (Defence Modifiers): +41%'; None for plain quality."""
    stack_size: tuple[int, int] | None = None
    sockets: int = 0
    requirements: Requirements = field(default_factory=Requirements)
    properties: list[Property] = field(default_factory=list)
    property_lines: list[str] = field(default_factory=list)
    """Top-section lines that aren't 'Name: value' (charm effects, gem tags, …)."""
    mods: list[Mod] = field(default_factory=list)
    flags: set[str] = field(default_factory=set)
    """corrupted, twice_corrupted, mirrored, sanctified, fractured, unidentified, unusable."""
    flavour: tuple[str, ...] = ()
    """A unique's flavour text, its section's lines (1.0.15.55): never a mod, never reported."""
    unrecognised: list[str] = field(default_factory=list)
    """Text the parser kept but couldn't place (v0.25.4): an unknown property name, a line
    that looks like data in a section it would otherwise skip, an unknown flag or modifier
    header, an extra name line. Shown in the price window; never searched."""
    price_note: str = ""
    """1.0.8.6: the seller's note of a listed item, "Note: ~b/o 330 chaos" -> "~b/o 330
    chaos" (a merchant's or the trade site's copy); never a mod, never searched."""
    granted_skills: list[str] = field(default_factory=list)
    uses_remaining: int | None = None
    waystone_tier: int | None = None
    waystone: dict[str, float] = field(default_factory=dict)
    """Waystone summary properties present on the item, by key (revives, item_rarity,
    pack_size, monster_rarity, monster_effectiveness, waystone_drop_chance)."""
    gem_level: int | None = None
    """From 'Level: N' or a name ending in '(Level N)' (uncut gems)."""
    unidentified_tier: int | None = None
    """An unidentified item's tier (1.0.1.5; the trade site's misc_filters.unidentified_tier,
    a listing's "unidentifiedTier"). The copy's wording is UNVERIFIED: read from the lines
    data/item_text.json "unidentified_tier" lists; never searched until a real copy
    confirms it (data/trade_matching.json flags "unidentified_tier" "verified")."""

    def mods_of(self, *kinds: str) -> list[Mod]:
        return [m for m in self.mods if m.kind in kinds]

    def unrevealed_count(self, kind: str | None = None) -> int:
        """How many mods aren't revealed yet: all, or only the 'prefix' / 'suffix' ones."""
        return sum(m.unrevealed is not None and kind in (None, m.unrevealed) for m in self.mods)

    def property(self, name: str) -> Property | None:
        return next((p for p in self.properties if p.name == name), None)
