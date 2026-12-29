"""What the price window shows for one parsed item: pure data, no Qt (tested without it).

Layout ideas follow Exiled Exchange 2 (interaction only, our own code and look):
- header chips: item class (base type <-> category), Corrupted / Not corrupted, Magic only /
  Normal only (v0.79.27, RARITY_ONLY), other flags, and editable numbers for Item Level,
  Sockets, Quality (Gem Level, Tier);
- "N of M stats": ticked searchable rows;
- rows: toggle, text, tier and kind badges, min and max. The same trade stat from several
  mods (e.g. a hybrid's +Life and a single +Life) is one row with the summed value and
  both tiers. Pseudo totals (resistances, attributes, life, ...) come first, unticked.

Defaults (CLAUDE.md 4d, updated by the user 2026-12-05):
- mods ticked (like EE2), or all unticked with the Settings option;
  rune (augment) lines, waystone map mods and pseudo totals start unticked;
- equipment: Armour / Evasion / Energy Shield totals ticked, the local defence mods they
  cover unticked; weapons: total DPS ticked, physical / elemental DPS unticked, the local
  damage mods (adds, % physical, local attack speed) unticked; total maximum Life ticked, its '+# to maximum Life' lines unticked;
- min slightly below the value; 'lower is better' rolls (a waystone's range written
  high-to-low, and negative values) get a max slightly above instead; a waystone's rows
  (properties and mods) start at the exact value instead (1.0.15.2);
- item level: a chip for equipment, on for normal and unidentified items; none for an
  unidentified unique (1.0.1.2: item level doesn't change a unique's rolls);
- sockets off; quality on for gems only; waystones: tier + summary properties on;
- tablets: uses remaining on;
- unrevealed (desecrated) mods: one row with their number, on; beside other mods also the
  number of prefixes and of suffixes, off;
- Currency Exchange items: the exchange layout instead (unit price, stack value).
Nothing here searches: pricing/query_builder.py turns the state into a trade query.
"""
import math
import re
from dataclasses import dataclass, field, replace

from ..items import Item, StatLine
from ..items.fixed_lines import always_there
from ..items.parser import default_rules, without_ranges
from ..items.without_runes import without_runes
from ..number_format import plain
from ..pricing.exchange_ids import ExchangeMatch
from ..pricing.manual_matches import any_fit
from ..pricing.stat_match import LOCAL, TradeStats

BELOW = 0.10
"""'Slightly below': the default minimum is the value minus 10 % (whole numbers below 10
keep their value, e.g. +2 to Level of all Projectile Skills)."""

WAYSTONE_LABELS = {
    "revives": "Revives Available", "item_rarity": "Item Rarity", "pack_size": "Pack Size",
    "monster_rarity": "Monster Rarity", "monster_effectiveness": "Monster Effectiveness",
    "waystone_drop_chance": "Waystone Drop Chance",
}
FLAG_DEFAULTS = {"corrupted": True, "twice_corrupted": True, "mirrored": True,
                 "unidentified": True, "fractured": False, "sanctified": False}
"""Start state of a flag chip shown for an item that has the flag (False: 'any')."""
THREE_WAY_FLAGS = {"mirrored", "fractured", "sanctified"}
"""Flags (besides Corrupted, always three-way) that cycle has it / doesn't / any.
Twice Corrupted and Unidentified stay on/off."""
THREE_WAY_TIP = "Click to cycle: has it, doesn't have it, any (no filter)"
EXCEPTIONAL_SOCKETS_TIP = ("On: at least this many sockets, so the search finds items with "
                           "the Exceptional base's bonus socket. Off: any.")
RARITY_ONLY = {"Magic": ("magic", "Magic only"), "Normal": ("normal", "Normal only")}
"""v0.79.27 (the maintainer's request): a magic or normal item gets a chip, on by default, that
searches only its own rarity (the site's type_filters.rarity "magic" / "normal"): with good
mods it is worth more as a crafting base than a rare with the same lines. Off: the usual
"nonunique" (normal, magic and rare). Rares and uniques get no chip."""
SECTION_OF_KIND = {
    "enchant": "Enchants", "enhancement": "Enchants", "corruption_enhancement": "Enchants",
    "rune": "Augments", "implicit": "Implicit",
}
BADGE_ORIGINS = ("fractured", "crafted", "desecrated")
"""The only mod kinds with a badge on their row, besides 'Pseudo' on pseudo totals (decided
by the user 2026-12-05): no Explicit, Implicit, Vaal or Corrupted badge; enchant, augment
and implicit lines sit in their own sections."""
UNTICKED_SECTIONS = ("Enchants", "Augments", "Map mods")
"""Rows of these sections start unticked (enchants such as 'Allocates <notable>': decided by
the user 2026-12-05)."""
NOT_EQUIPMENT_CLASSES = {"Waystones", "Tablet"}
USES_STAT = "pseudo.pseudo_number_of_uses_remaining"
SECTION_ORDER = ("Defences", "Damage", "Pseudo", "Waystone", "Tablet", "Enchants", "Implicit", "Augments", "Mods",
                 "Map mods", "Not recognised")
TOTAL_SECTIONS = ("Defences", "Damage", "Pseudo")
"""The rows worked out from the whole item: the Runes switch changes them (1.0.15.35)."""
RUNES_UNKNOWN = ("With its runes: how much they add here can't be worked out for certain, so "
                 "this is the number shown on the item.")
IDENTIFY_NOTE = "Unidentified: identify it (Scroll of Wisdom) for an exact price."
"""On an unidentified magic or rare item (1.0.1.4): its price is that of unidentified
copies of the base, a guess at what its hidden mods are worth."""
PICK_NOTE = ("Unidentified unique: one of {n} uniques on this base. Click the one it is: "
             "one search for its unidentified copies.")
ONLY_UNIQUE_NOTE = "Only unique on this base: searched as {name}, unidentified copies."
PICKED_NOTE = "You picked {name}: searched as its unidentified copies."
NO_UNIQUE_KNOWN_NOTE = ("Unidentified unique: the trade site's item list names no unique on "
                        "this base (Settings → Update trade data): searched as any unique "
                        "of this base.")
"""Notes of an unidentified unique (1.0.1.6, docs/price-checker.md "Unidentified
uniques")."""
NOT_RECOGNISED = "Not recognised"
UNRECOGNISED_NOTE = ("Some of this item's text isn't recognised (new game text?): it's listed "
                     "at the bottom and not searched.")


@dataclass
class Chip:
    key: str
    """'class', 'flag:corrupted', 'rarity', 'ilvl', 'sockets', 'quality', 'gem_level',
    'tier'; 1.0.2.15: 'req_level', 'area_level', 'skill:<stat id>' (a granted skill's
    level)."""
    mode: str
    """'cycle' (click switches between options), 'toggle' (click turns it on/off), 'static'."""
    options: tuple[str, ...]
    """Label per choice; a 'toggle' chip has one."""
    choice: int = 0
    enabled: bool = True
    value: float | None = None
    """Editable minimum of a number chip (None: no number)."""
    step: float = 1
    tooltip: str = ""
    any_choice: int | None = None
    """A 'cycle' chip's choice that means 'any' (no filter); drawn as off."""
    max_value: float | None = None
    """1.0.3.1, a level chip: its ceiling, inclusive (None: none). `value` is its floor."""
    span: tuple[int, int] | None = None
    """1.0.3.1, a level chip (LEVEL_CHIPS): the range panel's slider range, lowest and
    highest whole number (data/trade_matching.json "level_ranges", widened to the item's own
    value); None for every other chip."""
    own: float | None = None
    """1.0.3.1, a level chip: the item's own value (the quick picks sit around it)."""

    @property
    def label(self) -> str:
        return self.options[self.choice]

    @property
    def ranged(self) -> bool:
        """A level chip with a floor and a ceiling, set in the range panel (1.0.3.1)."""
        return self.span is not None

    @property
    def text(self) -> str:
        """What the chip shows: a level chip its range ("Item Level 78–82"), any other its
        label."""
        if self.ranged:
            return range_text(self.options[0], self.value, self.max_value)
        return self.label

    @property
    def range_invalid(self) -> bool:
        """A level chip whose floor is above its ceiling: never searched."""
        return (self.ranged and self.value is not None and self.max_value is not None
                and self.value > self.max_value)

    @property
    def is_any(self) -> bool:
        return self.any_choice is not None and self.choice == self.any_choice


@dataclass
class StatRow:
    key: str
    section: str
    text: str
    value: float | None = None
    """The item's value (the sum when several mods give the same stat)."""
    value_text: str = ""
    min: float | None = None
    max: float | None = None
    enabled: bool = False
    tiers: tuple[str, ...] = ()
    kinds: tuple[str, ...] = ()
    stat_id: str | None = None
    stat_text: str = ""
    """The trade site's text of stat_id (e.g. '# to maximum Life'; '(Local)' kept)."""
    negate: bool = False
    """The trade filter wants the value negated ('reduced' lines -> 'increased' stat)."""
    filter: tuple[str, str] | None = None
    """(filter group, key) for rows searched as a filter, e.g. waystone properties."""
    note: str = ""
    step: float = 1
    fractured_id: str | None = None
    """The site's fractured.stat_… id, for rows with a fractured line whose stat has one."""
    fractured_only: bool = False
    """The row's 'fractured only' toggle: searched with fractured_id instead of stat_id
    (off by default: a ticked fractured line is searched as an explicit stat)."""
    fractured_always: bool = False
    """1.0.12.5: a mod that only exists as fractured (trade_matching.json
    "always_fractured"): searched with fractured_id, and the row has no toggle."""
    rule: str = ""
    """How the line was matched (StatMatch.rule: exact, note, fixed number, count for one…)."""
    unverified: bool = False
    """Matched by a rule not yet checked on the trade site (shown as 'unverified match')."""
    proven: int = 0
    """Saved trade listings that showed this line with this stat id (data/stat_evidence.json)."""
    stat_ids: tuple[str, ...] = ()
    """Every stat the line's text fits when there are several (stat_id is the first): the
    row is searched as a count group, at least 1 of them (UNVERIFIED)."""
    stat_texts: tuple[str, ...] = ()
    """The site's text of each of stat_ids."""
    template: str = ""
    """The item line's template (numbers as '#') when the row is one line: what a manual
    match is saved under (pricing/manual_matches.py)."""
    values: tuple[float, ...] = ()
    """That line's numbers."""
    kind: str = ""
    """That line's mod kind (prefix, suffix, implicit, …)."""
    either_sign: bool = False
    """1.0.17: the value can roll negative or positive, and higher is better."""
    not_on_site: bool = False
    """Confirmed: a saved trade listing showed this line without a stat id."""
    family: bool = False
    """stat_ids are a count family: the same stat worded for one and for more."""
    fixed_value: bool = False
    """A unique's fixed line (fix/unknown-stat): every copy of this unique has it with this
    value (no roll range in the advanced copy, `fixed_line`), so it adds nothing to a search
    by the unique's name; starts unticked, whatever "Tick all mods" says, and can be ticked
    by hand."""
    refused: bool = False
    """The trade site refused this row's stat in this window ("Unknown stat provided",
    fix/unknown-stat): highlighted, never unticked by itself."""
    searched_as: str = ""
    """1.0.6.7: a line matched through an opposite word ('fewer' -> 'additional'): the
    site's wording with the negated value, shown in grey under the item's own words
    ("searched as: −4 additional enemies to be Surrounded"); '' otherwise."""
    fixed_unique: bool = False
    """A unique's line no trade stat fits (1.0.1.19) that every copy of it has, the same
    (since 1.0.16.45 only when Path of Building's data says so, items/fixed_lines.py): the
    search by the unique's name covers it. Grey, unticked, no 'match…' and no right-click
    choice (a wrong pick would be saved for every roll of the line)."""
    exact_line: str = ""
    """1.0.16.45: the whole line, when the site can only search it with any name in it
    (`StatMatch.named`): the listings found are compared with it (ui/enchant_listings.py)."""
    made_of: str = ""
    """1.0.15.30: where a pseudo total that counts an attribute comes from ("168 from life,
    94 from 47 Strength"), for the row's tooltip; '' for every other row. 1.0.15.32: also what
    the Runes switch leaves out ("…; runes left out: 30")."""
    default_on: bool = False
    """1.0.15.32: the tick the row opens with in the Runes switch's present state."""
    by_hand: bool = False
    """The user changed the tick (noticed at a switch): the Runes switch never moves it."""
    uncovered_on: bool = False
    """The same tick if no total summed this line (a lead total unticks its lines)."""
    extra_of: str = ""
    """1.0.17.3: a further line of the mod whose main line is the row above (that row's key):
    shown under it, indented and without the tier; '' for every other row."""
    extra_fixed: bool = False
    """Such a line without a roll of its own, unticked: every item with the mod has it."""
    typed: set[str] = field(default_factory=set)
    """'min' / 'max': set by the user (typed or scrolled), so the Runes switch keeps it."""

    @property
    def manual(self) -> bool:
        return self.rule == "manual"

    @property
    def can_choose_stat(self) -> bool:
        """One item line (not a sum of several, not a pseudo or property row): a stat can
        be chosen for it by hand (right-click), also over an automatic match; never on a
        unique's line the site doesn't index."""
        return (bool(self.template and self.kind) and not self.fixed_unique
                and (self.not_on_site or self.note != CANT_SEARCH))

    @property
    def can_match_by_hand(self) -> bool:
        """'no match known' (or a manual match, to change or remove it)."""
        return bool(self.template) and (self.manual or (not self.searchable
                                                        and not self.not_on_site
                                                        and self.note == NO_MATCH))

    @property
    def count_group(self) -> bool:
        return len(self.stat_ids) > 1

    @property
    def searchable(self) -> bool:
        return bool(self.stat_id or self.filter)

    @property
    def search_id(self) -> str | None:
        if (self.fractured_only or self.fractured_always) and self.fractured_id:
            return self.fractured_id
        return self.stat_id

    def start(self, on: bool) -> None:
        """The tick the row opens with now (1.0.15.32); one the user changed stays."""
        self.by_hand = self.by_hand or self.enabled != self.default_on
        if not self.by_hand:
            self.enabled = on
        self.default_on = on

    def follow(self, other: "StatRow") -> None:
        """This total takes over from the same total with the Runes switch the other way:
        its tick if the user changed it, and the bounds the user set."""
        self.by_hand = other.by_hand or other.enabled != other.default_on
        self.enabled = other.enabled if self.by_hand else self.default_on
        for bound in other.typed:
            setattr(self, bound, getattr(other, bound))
        self.typed = set(other.typed)
        self.refused = other.refused


@dataclass
class Totals:
    """An item's Defences, Damage and pseudo rows, and the trade texts of the lines they
    sum."""
    rows: list[StatRow]
    covered: set[str]
    covered_local: set[str] = field(default_factory=set)
    """The local mods the Defences and Damage rows cover (texts without ' (Local)')."""

    def cover(self, rows: list[StatRow]) -> None:
        """The item's lines a lead total sums start unticked, the others as they would."""
        for r in rows:
            if r.stat_text and r.section not in TOTAL_SECTIONS:
                r.start(r.uncovered_on and r.stat_text not in self.covered
                        and r.stat_text.removesuffix(" (Local)") not in self.covered_local)


@dataclass
class ExchangeView:
    exchange_id: str
    """Empty when the item is in the exchange catalogue but its id isn't known."""
    stack: tuple[int, int] | None
    verified: bool = True
    unit_price: str = "—"
    stack_value: str = "—"
    detail: str = ""
    """Under the prices: the traded range, volume and age of the price."""
    message: str = ""
    """e.g. 'Getting the exchange price…' or 'No recent exchange price (last 24 h).'"""
    known: bool = True


@dataclass
class PriceView:
    title: str
    subtitle: str
    rarity: str
    info: str
    chips: list[Chip] = field(default_factory=list)
    rows: list[StatRow] = field(default_factory=list)
    exchange: ExchangeView | None = None
    notes: list[str] = field(default_factory=list)
    category: str | None = None
    """The trade category of the item's class: data/trade_matching.json, else the site's
    downloaded category list by the class's name (v0.25.4)."""
    base_unknown: bool = False
    """The base type isn't on the trade site's downloaded list: never sent as the type
    (searched by the category, else by rarity and mods; v0.25.4)."""
    unrecognised: list[str] = field(default_factory=list)
    """Item text the parser couldn't place (Item.unrecognised): listed, never searched."""
    unread: bool = False
    """1.0.17: a mod's line has a number the parser couldn't read: "Save item text" is offered."""
    candidates: tuple[str, ...] = ()
    """An unidentified unique's possible uniques, from the trade site's downloaded item list
    (its base type; 1.0.1.6). Two or more: the window shows the picker until one is picked;
    one: it is picked at once. Kept for this item only."""
    names_missing: bool = False
    """Its price needs the item names, and there are none yet: the window says so (1.0.20.8)."""
    picked: str | None = None
    """The unique an unidentified unique is searched as (by name): picked on the picker, or
    the only unique on its base."""
    base: str = ""
    """The item's base type (the title of an unidentified unique until one is picked)."""
    totals: dict[bool, Totals] = field(default_factory=dict)
    """1.0.15.32: the pseudo totals without (False) and with (True) what runes and other
    augments give; `rows` holds those of `runes`. 1.0.15.35: the Defences and Damage rows
    too."""
    runes: bool = True
    """The Runes switch: on, these rows count runes and other augments. On for every new
    price check (1.0.15.51); switched off, for this item only."""

    @property
    def runes_matter(self) -> bool:
        """A rune or augment changes one of this item's Defences, Damage or pseudo rows: only
        then the window shows the Runes switch."""
        without, with_runes = (
            {r.key: r.text for r in self.totals[on].rows} if on in self.totals else {}
            for on in (False, True))
        return without != with_runes

    def set_runes(self, on: bool) -> None:
        """The Runes switch (1.0.15.32): the Defences, Damage and pseudo rows with or without
        runes, nothing searched. A total keeps its tick and the numbers the user set; the rest follows. When a total
        comes or goes (total Resistance with a rune's chaos resistance), the lines it sums
        take the tick they open with in that state, unless the user changed it."""
        if on == self.runes or on not in self.totals:
            return
        before = {r.key: r for r in self.totals[self.runes].rows}
        self.runes = on
        totals = self.totals[on]
        for row in totals.rows:
            if row.key in before:
                row.follow(before[row.key])
        self.rows = totals.rows + [r for r in self.rows if r.section not in TOTAL_SECTIONS]
        self.rows.sort(key=lambda r: SECTION_ORDER.index(r.section))
        totals.cover(self.rows)

    @property
    def picking(self) -> bool:
        """An unidentified unique with several possible uniques and none picked yet: the
        window shows the picker instead of a search."""
        return len(self.candidates) > 1 and self.picked is None

    def counts(self) -> tuple[int, int]:
        """(ticked, all) searchable stat rows: the header's 'N of M stats'."""
        searchable = [r for r in self.rows if r.searchable]
        return sum(r.enabled for r in searchable), len(searchable)

    def chip(self, key: str) -> Chip | None:
        return next((c for c in self.chips if c.key == key), None)

    def range_problem(self) -> str:
        """Why Search can't run (1.0.3.1): a ticked level chip whose min is above its max;
        empty when none is."""
        for c in self.chips:
            if c.enabled and c.range_invalid:
                return (f"{c.options[0]}: the min ({_fmt(c.value)}) is above the max "
                        f"({_fmt(c.max_value)}). Change one of them to search.")
        return ""


# ---- numbers ----

def _fmt(value: float) -> str:
    return plain(value)   # never in exponent form (v0.68.2)


def _num(value: float) -> float:
    return int(value) if float(value).is_integer() else round(value, 2)


def slightly_below(value: float) -> float:
    if isinstance(value, int) and abs(value) < 10:
        return value
    lowered = value - abs(value) * BELOW
    return math.floor(lowered) if isinstance(value, int) else math.floor(lowered * 10) / 10


def worse_roll(value: float) -> float:
    """1.0.17: the minimum for a roll that can be negative or positive: as for any other
    value, but a negative one's is always below the item (-5 -> -6)."""
    low = slightly_below(value)
    return low if value >= 0 or low < value else _num(value - _step(value))


def slightly_above(value: float) -> float:
    if isinstance(value, int) and abs(value) < 10:
        return value
    raised = value + abs(value) * BELOW
    return math.ceil(raised) if isinstance(value, int) else math.ceil(raised * 10) / 10


def _step(value: float) -> float:
    return 1 if isinstance(value, int) else 0.1


def _line_value(stat: StatLine, slots: tuple[int, ...] | None = None) -> float | None:
    """One number per line: the average for 'Adds # to #'; only the given numbers when the
    trade stat's value is some of them (StatMatch.value_slots: an alias's "value", a number
    the site writes into its text); none when the site's text has every number written in."""
    if not stat.values:
        return None
    if slots is not None:
        picked = [stat.values[i] for i in slots if i < len(stat.values)]
        if not picked:
            return None
        return picked[0] if len(picked) == 1 else _num(sum(picked) / len(picked))
    if len(stat.values) == 1:
        return stat.values[0]
    return _num(sum(stat.values) / len(stat.values))


def _is_waystone(item: Item) -> bool:
    return item.waystone_tier is not None or item.item_class == "Waystones"


def _bounds(value: float | None, lower_is_better: bool,
            exact: bool = False) -> tuple[float | None, float | None]:
    """The row's default min and max. `exact` (a waystone, the maintainer's request of
    2026-12-24): the item's own number, not slightly below or above it."""
    if value is None:
        return None, None
    if exact:
        return (None, value) if lower_is_better else (value, None)
    if lower_is_better:
        return None, slightly_above(value)
    return slightly_below(value), None


# ---- building ----

def _info(item: Item) -> str:
    parts = [item.item_class or item.rarity]
    if item.item_level is not None:
        parts.append(f"Item Level {item.item_level}")
    if item.quality is not None:
        parts.append(f"Quality +{item.quality}%"
                     + (f" ({item.quality_kind})" if item.quality_kind else ""))
    if item.stack_size:
        parts.append(f"Stack {item.stack_size[0]}/{item.stack_size[1]}")
    if item.unidentified_tier is not None:   # 1.0.1.5: shown, not searched yet
        parts.append(f"Unidentified tier {item.unidentified_tier}")
    return " · ".join(parts)


def _kind_badges(mod) -> list[str]:
    """'Fractured' / 'Crafted' / 'Desecrated', each one the mod's header names (1.0.12.2:
    'Fractured Crafted Prefix Modifier' has two); [] for an ordinary mod."""
    return [o.capitalize() for o in mod.origins or (mod.origin,) if o in BADGE_ORIGINS]


TIER_LETTER = {"prefix": "P", "suffix": "S"}


def _tier_badge(mod) -> str | None:
    """'P1' / 'S2' (prefix / suffix, as the trade site shows them; decided by the maintainer
    2026-12-05), 'T1' when the kind isn't known (plain copy)."""
    if not mod.tier:
        return None
    return f"{TIER_LETTER.get(mod.kind, 'T')}{mod.tier}"


def _is_equipment(item: Item) -> bool:
    return (item.rarity in ("Normal", "Magic", "Rare", "Unique")
            and item.item_class not in NOT_EQUIPMENT_CLASSES and item.waystone_tier is None)


def at_max_quality(value: float, item: Item, max_quality: int = 20) -> float:
    """The value at max quality, as the trade site compares physical damage and defences
    (both verified by the user with real listings, 2026-12-05, incl. local and hybrid
    '% increased' mods): shown value x (1 + max) / (1 + quality). Items at or above max
    quality, and catalyst quality kinds, keep their value; so do corrupted items, which
    can't get more quality (1.0.15.52, PA-8; the site gives a corrupted bow as shown)."""
    if item.quality_kind is not None or "corrupted" in item.flags:
        return value
    quality = item.quality or 0
    if quality >= max_quality:
        return value
    return value * (100 + max_quality) / (100 + quality)


def round_half_up(value: float, digits: int = 0) -> float:
    """Rounds .5 up, as the trade site shows DPS (336.405 -> 336.41; Python's round() gives
    336.4 because of binary floats)."""
    scale = 10 ** digits
    return math.floor(value * scale + 0.5 + 1e-9) / scale


def _dec1(value: float) -> str:
    return _fmt(_num(round_half_up(value, 1)))


TOTAL_KEY_PREFIX = {"Defences": "def", "Damage": "dps"}


def _total_row(key: str, section: str, label: str, current: float, at_max: float,
               max_quality: int, ticked: bool, digits: int) -> StatRow:
    """A total searched as an equipment filter: the text shows both values when quality
    changes it ('Physical DPS: 77.6 → 93.2 at Q20'); the minimum comes from the max-quality
    value, which is what the trade site compares. Defences (whole numbers): the game scales
    the exact defence, the item text shows it rounded, so ours can be 1 off the site's;
    the minimum starts from the value rounded down (more results, never fewer)."""
    show = _dec1 if digits else (lambda v: str(int(round_half_up(v))))
    value = _num(round_half_up(at_max, digits)) if digits else int(round_half_up(at_max))
    text = f"{label}: {show(current)}"
    if show(current) != show(at_max):
        text += f" → {show(at_max)} at Q{max_quality}"
    low, _ = _bounds(value if digits else int(math.floor(at_max + 1e-9)), False)
    return StatRow(f"{TOTAL_KEY_PREFIX[section]}:{key}", section, text, value, _fmt(value), low,
                   enabled=ticked, filter=("equipment_filters", key),
                   step=0.1 if digits else 1)


def _defence_rows(item: Item, rules, ticked: bool) -> list[StatRow]:
    """Armour / Evasion / Energy Shield as shown on the item (quality and local mods
    included), searched as equipment_filters ar / ev / es at max quality (verified)."""
    numbers = defence_numbers(item, rules)
    return [_total_row(key, "Defences", name, *numbers[key], rules.max_quality, ticked, 0)
            for name, key in rules.defence_filters.items() if key in numbers]


def defence_numbers(item: Item, rules) -> dict[str, tuple[float, float]]:
    """{'ar' | 'ev' | 'es': (shown value, value at max quality)}, only those the item has."""
    numbers = {}
    for name, key in rules.defence_filters.items():
        prop = item.property(name)
        if prop is not None and prop.values and prop.values[0] > 0:
            current = prop.values[0]
            numbers[key] = (current, at_max_quality(current, item, rules.max_quality))
    return numbers


DPS_ROWS = (("dps", "Total DPS"), ("pdps", "Physical DPS"), ("edps", "Elemental DPS"))


def weapon_dps(item: Item, rules) -> dict[str, tuple[float, float]] | None:
    """{'dps' | 'pdps' | 'edps': (shown value, value at max quality)} from the item's damage
    lines: average hit x attacks per second. Verified against trade-site listings (user,
    2026-12-05): elemental = fire + cold + lightning, total adds chaos, only physical
    scales with quality. None when the item has no attack damage."""
    aps = item.property(rules.weapon_aps)
    if aps is None or not aps.values:
        return None
    per_kind = {"physical": 0.0, "elemental": 0.0, "chaos": 0.0}
    for prop in item.properties:
        kind = rules.weapon_damage.get(prop.name)
        if kind and prop.values:   # 'min-max' pairs (several on a combined line): avg each
            per_kind[kind] += sum(prop.values) / 2
    speed = aps.values[0]
    pdps = per_kind["physical"] * speed
    pdps_max = at_max_quality(pdps, item, rules.max_quality)
    rest = (per_kind["elemental"] + per_kind["chaos"]) * speed
    if pdps + rest <= 0:
        return None
    edps = per_kind["elemental"] * speed
    return {"dps": (pdps + rest, pdps_max + rest), "pdps": (pdps, pdps_max),
            "edps": (edps, edps)}


def _weapon_rows(item: Item, rules, ticked: bool) -> list[StatRow]:
    """Total DPS ticked like mods, physical and elemental unticked (shown when > 0); each is
    its own equipment_filters key (dps / pdps / edps), so any combination searches."""
    dps = weapon_dps(item, rules)
    if dps is None:
        return []
    return [_total_row(key, "Damage", label, *dps[key], rules.max_quality,
                       ticked and key == "dps", 2)
            for key, label in DPS_ROWS if round_half_up(dps[key][0], 2) > 0]


DPS_PROPERTIES = {"pdps": ("physical",), "edps": ("elemental",),
                  "dps": ("physical", "elemental", "chaos")}


def _number_totals(item: Item, rules, ticked: bool) -> dict[bool, Totals]:
    """The Defences and Damage rows as the item shows them (True) and without its runes
    (False, 1.0.15.35: items/without_runes.py). A row a rune's effect can't be worked out
    for keeps the item's number and says so; one only runes gave is left out."""
    def rows_of(it):
        return _defence_rows(it, rules, ticked), _weapon_rows(it, rules, ticked)

    defences, damage = rows_of(item)
    covered = (set(rules.local_defence_mods) if defences else set()) | (
        set(rules.local_weapon_mods) if damage else set())   # start unticked
    shown = {r.key: r for r in defences + damage}
    result = without_runes(item, rules.weapon_damage)
    free = {r.key: r for part in rows_of(result.item) for r in part}
    unknown = rune_unknown_keys(result, rules)
    rows = []
    for key, own in shown.items():
        row = replace(own) if key in unknown else free.get(key)
        if row is None:
            continue
        if key in unknown:
            row.made_of = RUNES_UNKNOWN
        elif row.text != own.text:
            row.made_of = _left_out(row, own)
        row.typed = set()
        rows.append(row)
    for row in defences + damage + rows:
        row.default_on = row.enabled
    return {True: Totals(defences + damage, set(), covered), False: Totals(rows, set(), covered)}


def rune_unknown_keys(result, rules) -> set[str]:
    """The Defences and Damage rows (keys) whose number without runes isn't certain
    (`result`: without_runes)."""
    return ({f"def:{key}" for name, key in rules.defence_filters.items()
             if name in result.uncertain}
            | {f"dps:{key}" for key, kinds in DPS_PROPERTIES.items()
               if rules.weapon_aps in result.uncertain
               or any(rules.weapon_damage.get(name) in kinds for name in result.uncertain)})


def _left_out(row: StatRow, own: StatRow) -> str:
    """'255 without runes, 285 with them', and at max quality where that is another number."""
    (now, best), (own_now, own_best) = (
        (r.text.partition(": ")[2].partition(" → ")[::2]) for r in (row, own))
    text = f"{now} without runes, {own_now} with them"
    if best or own_best:
        quality = (best or own_best).rpartition(" at ")[2]
        now, own_now = (b.partition(" at ")[0] or n for b, n in ((best, now), (own_best, own_now)))
        text += f" ({now} and {own_now} at {quality})"
    return text


def item_category(item: Item, rules, site=None) -> str | None:
    """The trade category of the item's class: our table first, then the site's list."""
    category = rules.categories.get(item.item_class or "") if rules else None
    if category is None and site is not None:
        category = site.category_for(item.item_class)
    return category


def granted_skill_levels(item: Item) -> list[tuple[int, str]]:
    """(level, skill) of each 'Grants Skill: Level 16 Soulrend' line (1.0.2.15); a granted
    skill without a level ('Grants Skill: Heart of Ice') has none."""
    word = default_rules().labels.get("skill_level", "Level ")
    out = []
    for text in item.granted_skills:
        if text.startswith(word):
            level, _, skill = text[len(word):].partition(" ")
            if level.isdigit() and skill.strip():
                out.append((int(level), skill.strip()))
    return out


LEVEL_CHIPS = ("ilvl", "gem_level", "req_level", "area_level")
"""1.0.3.1: the level chips with a floor and a ceiling (and every 'skill:<id>' chip)."""
RANGE_TIP = "Click to set a range (min and max, both included). The box turns it on or off."


def range_text(name: str, low: float | None, high: float | None) -> str:
    """A level chip's text (1.0.3.1, the maintainer's card): "Item Level 80+" (floor only),
    "Item Level ≤ 80" (ceiling only), "Item Level 78–82" (both), "Item Level 80" (both the
    same: exactly that), "Item Level" (neither: no limit, nothing sent)."""
    if low is None and high is None:
        return name
    if high is None:
        return f"{name} {_fmt(low)}+"
    if low is None:
        return f"{name} ≤ {_fmt(high)}"
    if low == high:
        return f"{name} {_fmt(low)}"
    return f"{name} {_fmt(low)}–{_fmt(high)}"


_RULES_FILE_CACHE: list = []


def _level_rules(stats: TradeStats | None):
    """The matching rules for the level ranges: the trade stats' own, else the data file's
    (read once)."""
    if stats is not None:
        return stats.rules
    if not _RULES_FILE_CACHE:
        from ..pricing.stat_match import MatchingRules
        _RULES_FILE_CACHE.append(MatchingRules.from_file())
    return _RULES_FILE_CACHE[0]


def level_span(stats: TradeStats | None, kind: str, own: float | None) -> tuple[int, int]:
    """A level chip's slider range: data/trade_matching.json "level_ranges" (`kind`: 'ilvl',
    'gem_level', 'req_level', 'area_level', 'skill'), widened so the item's own value is on
    it (a level-21 gem, say)."""
    low, high = _level_rules(stats).level_ranges.get(kind, (1, 100))
    if own is not None:
        low, high = min(low, math.floor(own)), max(high, math.ceil(own))
    return int(low), int(high)


WINDOW_RADIUS = {"ilvl": 10, "area_level": 10, "req_level": 10, "skill": 5, "gem_level": None}
"""1.0.3.2 (the maintainer's tweak): how far the range panel's slider reaches either side of
the item's own value; None: the whole range (Gem Level, 1–20)."""


def level_kind(key: str) -> str:
    """A level chip's kind in "level_ranges" and WINDOW_RADIUS ('skill' for 'skill:<id>')."""
    return "skill" if key.startswith("skill:") else key


def slider_window(chip: Chip) -> tuple[int, int]:
    """The range panel's slider (1.0.3.2): the item's own value ± its kind's radius, clamped
    to the chip's whole range (Chip.span), and widened so the current min and max are on
    it. Its ends stay "no min" and "no max"."""
    low, high = chip.span
    radius = WINDOW_RADIUS.get(level_kind(chip.key))
    if radius is not None and chip.own is not None:
        own = int(round(chip.own))
        low, high = max(low, own - radius), min(high, own + radius)
    for value in (chip.value, chip.max_value):
        if value is not None:
            low, high = min(low, int(math.floor(value))), max(high, int(math.ceil(value)))
    return low, high


def clamp_to_span(chip: Chip, value: float | None) -> int | None:
    """A typed min or max, whole and inside the chip's whole range (the boxes accept any
    value there)."""
    if value is None:
        return None
    low, high = chip.span
    return max(low, min(high, int(round(value))))


def quick_picks(chip: Chip, count: int = 5) -> list[int]:
    """The range panel's quick picks: `count` whole numbers around the item's own value,
    inside the chip's range (shifted, not cut, at either end)."""
    if not chip.ranged:
        return []
    low, high = chip.span
    centre = int(round(chip.own)) if chip.own is not None else low
    count = min(count, high - low + 1)
    start = max(low, min(centre - count // 2, high - count + 1))
    return list(range(start, start + count))


def _level_chip(key: str, name: str, own: float, stats: TradeStats | None, kind: str,
                enabled: bool = True, tooltip: str = "", floor_default: bool = True) -> Chip:
    """A level chip (1.0.3.1): by default min = the item's own value and no max, so nothing
    changes until the user changes it; `floor_default` False: the other way round (Required
    Level: max = the item's, no min)."""
    return Chip(key, "toggle", (name,), enabled=enabled,
                value=own if floor_default else None,
                max_value=None if floor_default else own,
                span=level_span(stats, kind, own), own=own,
                tooltip=(tooltip + "\n" if tooltip else "") + RANGE_TIP)


def _number_chips(item: Item, stats: TradeStats | None, req_level_ticked: bool) -> list[Chip]:
    """1.0.2.15, beside Item Level: Required Level (unticked unless Settings ticks it), each
    granted skill's level and the Area Level (both ticked), each a filter or stat the trade
    site has (data/trade_matching.json "number_filters", "granted_skill"). 1.0.3.1: each
    with a floor and a ceiling (_level_chip); Required Level's default is a ceiling (the
    maintainer's card: for items worth more to low-level characters)."""
    chips = []
    level = item.requirements.level
    if level is not None:
        chips.append(_level_chip("req_level", "Required Level", level, stats, "req_level",
                                 enabled=req_level_ticked, floor_default=False,
                                 tooltip="On: only items a character of at most this level "
                                         "can use (Settings → League and price checks can "
                                         "tick it by default)."))
    skills = granted_skill_levels(item)
    for skill_level, skill in skills:
        stat_id = stats.granted_skill_id(skill) if stats else None
        if stat_id is None:
            continue   # not on the site's list (or under several ids): never a guess
        label = "Skill Level" if len(skills) == 1 else f"{skill} Level"
        chips.append(_level_chip(f"skill:{stat_id}", label, skill_level, stats, "skill",
                                 tooltip=f"Grants Skill: {skill}, at this level."))
    area = item.property(default_rules().labels.get("area_level", "Area Level"))
    if area is not None and area.values:
        chips.append(_level_chip("area_level", "Area Level", area.values[0], stats,
                                 "area_level"))
    return chips


def _chips(item: Item, stats: TradeStats | None, category: str | None = None,
           base_unknown: bool = False, req_level_ticked: bool = False) -> list[Chip]:
    chips: list[Chip] = []
    rules = stats.rules if stats is not None else None
    if item.rarity == "Unique" or item.rarity == "Gem":
        label = item.item_class or item.rarity
        if rules:
            label = rules.category_labels.get(label, label)
        chips.append(Chip("class", "static", (label,)))
    else:
        label = (rules.category_labels.get(item.item_class or "", item.item_class)
                 if rules else item.item_class)
        if base_unknown:   # never sent as the type: the class's category, if known
            chips.append(Chip("class", "static", ((label or category) if category
                                                  else item.base_type or item.rarity,),
                              tooltip="This base type isn't on the trade site's list "
                                      "(Settings → Update trade data)."))
        elif category and item.base_type:
            chips.append(Chip("class", "cycle", (item.base_type, label or category),
                              tooltip="Search this base type, or click: any item of the class"))
        else:
            chips.append(Chip("class", "static", (item.base_type or item.rarity,)))
    corrupted = "corrupted" in item.flags
    chips.append(Chip("flag:corrupted", "cycle", ("Corrupted", "Not corrupted", "Corrupted: any"),
                      choice=0 if corrupted else 1, any_choice=2, tooltip=THREE_WAY_TIP))
    if item.rarity in RARITY_ONLY:
        word = item.rarity.lower()
        chips.append(Chip("rarity", "toggle", (RARITY_ONLY[item.rarity][1],), enabled=True,
                          tooltip=f"On: only {word} items (a {word} base with good mods is "
                                  f"worth more than a rare with the same lines). "
                                  f"Off: normal, magic and rare."))
    for flag, default in FLAG_DEFAULTS.items():
        if flag != "corrupted" and flag in item.flags:
            rule = rules.flags.get(flag, {}) if rules else {}
            label = rule.get("label", flag.title())
            if flag in THREE_WAY_FLAGS:
                chips.append(Chip(f"flag:{flag}", "cycle",
                                  (label, rule.get("off_label", f"Not {label.lower()}"),
                                   f"{label}: any"),
                                  choice=0 if default else 2, any_choice=2,
                                  tooltip=THREE_WAY_TIP))
            else:
                chips.append(Chip(f"flag:{flag}", "toggle", (label,), enabled=default,
                                  tooltip="On: must have it. Off: any."))
    equipment = _is_equipment(item)
    if item.waystone_tier is not None:
        chips.append(Chip("tier", "toggle", ("Tier",), enabled=True, value=item.waystone_tier))
    unidentified_unique = item.rarity == "Unique" and "unidentified" in item.flags
    if equipment and item.item_level is not None and not unidentified_unique:
        # 1.0.1.2: no Item Level on an unidentified unique (its level doesn't change a
        # unique's rolls); unidentified rares and magic items keep it, on
        chips.append(_level_chip("ilvl", "Item Level", item.item_level, stats, "ilvl",
                                 enabled=item.rarity == "Normal" or "unidentified" in item.flags))
    elif item.rarity == "Currency" and item.item_level is not None:
        # 1.0.6.4: a currency-frame item with an item level is priced by trade search (a
        # Wombgift, pricing.json `trade_search_names`): its level sets what it grows into,
        # so the range chip is on, min = its own level and no max, like a normal base's
        chips.append(_level_chip("ilvl", "Item Level", item.item_level, stats, "ilvl"))
    chips += _number_chips(item, stats, req_level_ticked)
    if item.gem_level is not None and item.rarity == "Gem":
        chips.append(_level_chip("gem_level", "Gem Level", item.gem_level, stats, "gem_level"))
    if item.sockets:
        # 1.0.11.1: an Exceptional base not corrupted may carry a bonus socket (the user's
        # report of 2026-12-21): its search asks for at least its sockets, on every rarity;
        # corrupted (the sockets may be the corruption's) and every other item: off
        bonus = (item.display_prefix in default_rules().bonus_socket_prefixes
                 and not corrupted)
        chips.append(Chip("sockets", "toggle", ("Sockets",), enabled=bonus, value=item.sockets,
                          tooltip=EXCEPTIONAL_SOCKETS_TIP if bonus else ""))
    if item.quality is not None:
        chips.append(Chip("quality", "toggle", ("Quality",), enabled=item.rarity == "Gem",
                          value=item.quality))
    return chips


@dataclass
class _Line:
    mod_index: int
    stat: StatLine
    mod: object
    value: float | None
    match: object   # StatMatch | None


SIMILAR = "also finds similar mods"
"""A line that fits several trade stats that don't mean quite the same (1.0.16.42; 'any of 2
stats, unverified' before)."""
NO_MATCH = "no match known"
CANT_SEARCH = "the trade site can't search this"
"""1.0.16.45: a line a saved listing showed without a stat, or a unique's line no trade stat
fits. 1.0.17: only when its words aren't in the downloaded stat list at all."""
UNREAD = "not recognised"
"""1.0.17: a line with a number the parser couldn't read (`StatLine.unread`), or none it knows."""
FIXED_UNIQUE = "fixed on this unique, not searchable"
"""Such a line of a unique that every copy has, the same: only one of Path of Building's data
(items/fixed_lines.py), never an enchant, a rune or a line with a roll range."""
NOT_LISTED_NOW = "not searchable on the trade site right now"
"""1.0.8.6: a rolled choice ('Grants Lesser Impact Affinity(…)') whose words the downloaded
stat list doesn't have: never guessed, left unticked (Update trade data may bring it)."""
FIXED_KINDS = ("unique", "implicit")
"""Mod kinds whose unranged lines are the same on every copy of a unique: its own mods and
its base's implicits. Not runes, enchants or corruption's additions (they differ per copy),
and not Vaal unique mods (unsure)."""


def fixed_line(item: Item, mod, stat) -> bool:
    """fix/unknown-stat: a line every copy of this (identified) unique has with this very
    value: an advanced copy shows a roll range on every value that can differ ('15(10-20)%',
    and a corrupted value as '13(12)%'), so a line without one, or without numbers at all,
    is fixed. A plain copy shows no ranges: never fixed there. A line whose rolled words the
    copy marks with "(…)" (1.0.8.2, `StatLine.rolled_choice`: an affinity) is rolled."""
    return (item.rarity == "Unique" and bool(item.name) and "unidentified" not in item.flags
            and item.copy_format == "advanced" and mod.header is not None
            and mod.kind in FIXED_KINDS and mod.origin is None
            and not stat.rolled_choice and all(r is None for r in stat.ranges))
MANUAL_NOTE = "matched by you"


def _own_section(item: Item) -> str:
    """The section of an item's own mods (not its implicits, runes or enchants)."""
    return "Map mods" if item.waystone_tier else "Mods"


def _unrevealed_rows(item: Item, stats: TradeStats | None) -> list[StatRow]:
    """An item's unrevealed (desecrated) mods as one row with their number, ticked: at least
    that many, by the trade site's own count. Beside other mods, revealed or ordinary, also how
    many are prefixes and how many suffixes, unticked: which of the two is still hidden then
    differs between copies."""
    rows = []
    others = any(not m.unrevealed and m.kind not in SECTION_OF_KIND for m in item.mods)
    for which, name in (("all", ""), ("prefix", "Prefix "), ("suffix", "Suffix ")):
        count = item.unrevealed_count(None if which == "all" else which)
        if not count or (which != "all" and not others):
            continue
        stat_id = stats.unrevealed_id(which) if stats else None
        on = which == "all" and stat_id is not None
        rows.append(StatRow(
            f"unrevealed:{which}", _own_section(item),
            f"{count} Unrevealed {name}Modifier{'s' if count > 1 else ''}", count, str(count),
            count, enabled=on, default_on=on, kinds=("Desecrated",), stat_id=stat_id,
            note=NOT_LISTED_NOW if stats and stat_id is None else ""))
    return rows


def _one_mod(item: Item) -> list[tuple[int, list[StatLine]]]:
    """(the first mod's index, the lines) of what may be one mod: a mod with a "{ … }" header
    is; lines without one, each parsed as a mod of its own, together with their neighbours of
    the same kind (TradeStats.mod_lines then joins only what the site has word for word)."""
    out: list[tuple[int, list[StatLine]]] = []
    last = None
    for index, mod in enumerate(item.mods):
        same = (mod.kind, mod.origin) if mod.header is None else None
        if mod.unrevealed:
            last = None
            continue
        if same is not None and same == last:
            out[-1][1].extend(mod.stats)
        else:
            out.append((index, list(mod.stats)))
        last = same
    return out


def _rolls(stat: StatLine) -> bool:
    """The advanced copy shows that the line's value (or its words) can differ."""
    return stat.rolled_choice or any(r is not None for r in stat.ranges)


def _extra_lines(merged: dict[tuple[str, str], list[_Line]]) -> dict[tuple[str, str],
                                                                     tuple[str, str]]:
    """1.0.17.3: {row: the row it goes under} for mods with several lines. A mod's main line
    is its first that rolls (Light Radius stands before Accuracy in "of Shining"), else its
    first. Only a row made of nothing but such further lines goes under another: a line that
    is also a mod of its own ('+ to maximum Life', alone and in a hybrid) keeps its place."""
    mods: dict[int, list[tuple[tuple[str, str], _Line]]] = {}
    for key, lines in merged.items():
        for line in lines:
            if line.mod.header is not None:   # without headers nobody knows what is one mod
                mods.setdefault(line.mod_index, []).append((key, line))
    main = {i: next((k for k, l in lines if _rolls(l.stat)), lines[0][0])
            for i, lines in mods.items()}
    return {key: main[lines[0].mod_index] for key, lines in merged.items()
            if all(main.get(l.mod_index, key) != key for l in lines)}


def _under_main(rows: list[StatRow]) -> list[StatRow]:
    """Every extra line directly under its mod's main line, the rest in the item's order."""
    under: dict[str, list[StatRow]] = {}
    for r in rows:
        if r.extra_of:
            under.setdefault(r.extra_of, []).append(r)
    return [x for r in rows if not r.extra_of for x in (r, *under.get(r.key, ()))]


def _mod_rows(item: Item, stats: TradeStats | None, mods_ticked: bool) -> list[StatRow]:
    uses_line = default_rules().uses_remaining
    merged: dict[tuple[str, str], list[_Line]] = {}
    order: list[tuple[str, str]] = []
    # unrevealed mods are counted in rows of their own (_unrevealed_rows)
    for m_index, lines in _one_mod(item):
        mod = item.mods[m_index]
        section = SECTION_OF_KIND.get(mod.kind, _own_section(item))
        lines = [s for s in lines   # '10 uses remaining' is the Uses Remaining row
                 if item.uses_remaining is None or not uses_line.fullmatch(s.text)]
        for s_index, stat in (stats.mod_lines(lines, mod.kind, item.item_class,
                                              exact=mod.header is None)
                              if stats else enumerate(lines)):
            match = (stats.match(stat.template, mod.kind, item.item_class, stat.values)
                     if stats else None)
            key = (section, match.id) if match else (section, f"mod:{m_index}:{s_index}")
            if key not in merged:
                merged[key] = []
                order.append(key)
            slots = match.value_slots if match else None
            value = (match.const_value if match and match.const_value is not None
                     else _line_value(stat, slots))
            merged[key].append(_Line(m_index, stat, mod, value, match))
    rows = []
    extras = _extra_lines(merged)
    rules = stats.rules if stats else None
    for section, ident in order:
        lines = merged[(section, ident)]
        under = extras.get((section, ident))
        # 1.0.17.4: a further line of a mod that can't roll is always this very number
        exact = _is_waystone(item) or bool(under and not any(_rolls(l.stat) for l in lines))
        first = lines[0]
        values = [l.value for l in lines if l.value is not None]
        value = _num(sum(values)) if values else None
        if len(lines) == 1:
            text = first.stat.text
        else:   # same stat from several mods: the summed line
            text = fill_template(first.stat.template,
                         [sum(l.stat.values[i] for l in lines if len(l.stat.values) > i)
                          for i in range(len(first.stat.values))])
        # a negative value is a drawback (decided by the maintainer 2026-12-06): unticked, and a
        # maximum slightly above it, so a search finds items at least as bad
        # 1.0.17: a value that can roll negative or positive ('-15(-40-+40)% to Fire
        # Resistance', '10(25--25)% reduced Rarity') is only a bad roll of a good stat: its
        # minimum is slightly below the item, on the site's scale
        either_sign = bool(value is not None and any(l.stat.either_sign for l in lines) and not (
            first.match and stats.rules.is_lower_better(first.match.id)))
        turned = bool(first.match and first.match.negate)
        negative = value is not None and (-value if either_sign and turned else value) < 0
        # A range written high-to-low ("30(35-30)% reduced Flask Charges") is how the game
        # prints a negative stat. On a waystone such a line is a drawback for the player, so
        # lower is better; elsewhere (relics: "Traps deal 5(7-5)% reduced Damage") the reduction
        # is the bonus and a higher value is better.
        lower_is_better = negative or (item.waystone_tier is not None and any(
            r is not None and r[0] > r[1] for l in lines for r in l.stat.ranges))
        if either_sign:
            on_site = -value if turned else value
            worse = on_site if _is_waystone(item) else worse_roll(on_site)
            low, high = (None, -worse) if turned else (worse, None)
        else:
            low, high = _bounds(value, lower_is_better, exact)
        value_text = ""
        if first.match is not None and first.match.value_slots is not None:
            value_text = _fmt(value) if value is not None else ""
        elif len(first.stat.values) > 1 and len(lines) == 1:
            value_text = "–".join(_fmt(v) for v in first.stat.values) + f" (avg {_fmt(value)})"
        elif value is not None:
            value_text = _fmt(value)
        tiers = tuple(t for l in lines if (t := _tier_badge(l.mod)))   # one per mod
        kinds = tuple(k for k in dict.fromkeys(b for l in lines for b in _kind_badges(l.mod)))
        match = first.match
        fractured_id = None
        fractured = any(l.mod.origin == "fractured" for l in lines)
        if match and not match.ambiguous and stats and fractured:
            fractured_id = stats.fractured_id(match.id)
        # 1.0.12.5: every line of the row a fractured mod that exists only as fractured
        fractured_always = bool(fractured_id and all(
            l.mod.origin == "fractured" and l.mod.name in stats.rules.always_fractured
            for l in lines))
        searchable = match is not None
        fixed_value = all(fixed_line(item, l.mod, l.stat) for l in lines)
        # 1.0.9.4: on a stat whose negative value is the bonus (trade_matching.json
        # "lower_is_better": "Enemies in your Storms have -17% …") it isn't a drawback: the
        # section's usual tick; the bounds stay a maximum only
        bonus = bool(negative and stats and first.match is not None and all(
            stats.rules.is_lower_better(i) for i in (first.match.ids or (first.match.id,))))
        default_on = (mods_ticked and section not in UNTICKED_SECTIONS
                      and (not negative or bonus)
                      and not fixed_value)   # a unique's fixed line adds nothing to its name
        # 1.0.17.3: on everything but uniques a fixed line beside its mod's rolled one ('15%
        # increased Light Radius' with Mana Regeneration) adds nothing to a search either
        extra_fixed = False
        if rules and item.rarity != "Unique":
            extra_fixed = bool(
                under and not any(_rolls(l.stat) for l in lines)
                and any(_rolls(l.stat) for l in merged[under])
                and not all(rules.extra_matters(l.stat.template) for l in lines))
            if extra_fixed or all(rules.worthless(l.stat.template) for l in lines):
                default_on = False
        # 1.0.16.42: several ids under one and the same text, or worded for one and for more:
        # "at least 1 of these" finds just what the line says, so there is nothing to note
        same = bool(match and match.ambiguous
                    and (match.family or len(set(match.texts)) == 1))
        unverified = bool(match and not same and (not match.verified or match.ambiguous))
        single = len(lines) == 1
        listed = bool(not searchable and stats and single
                      and stats.knows_words(first.stat.template))
        off_site = bool(not searchable and stats and single and not listed and stats.not_on_site(
            first.stat.template, first.mod.kind, item.item_class))
        if match and match.rule == "manual":
            note = MANUAL_NOTE
        elif match and match.ambiguous:
            note = "" if same else SIMILAR
        else:
            note = "unverified match" if unverified else ""
        not_listed = single and first.stat.rolled_choice   # a choice of words, 1.0.8.2
        # 1.0.9.3: a blood vial line the downloaded list doesn't have ('of Blood',
        # trade_matching.json "not_listed_now"): never guessed, as a rolled choice
        not_listed = not_listed or bool(single and stats and first.mod.name
                                    and first.mod.name in stats.rules.not_listed_names)
        # 1.0.15.31: a stat saved listings showed for this line, but not in this list
        not_listed = not_listed or bool(single and stats and not off_site
                                        and stats.missing_from_list(
                                            first.stat.template, first.mod.kind,
                                            item.item_class))
        no_stat = bool(not searchable and not off_site and stats and single
                       and not not_listed and not listed and item.rarity == "Unique" and item.name
                       and not any_fit(stats, first.stat.template, first.mod.kind,
                                       item.item_class))
        fixed_unique = bool(no_stat and first.mod.kind in FIXED_KINDS and always_there(
            item.name, first.stat.text) and all(
            r is None for s in first.mod.stats for r in s.ranges))
        if not searchable:
            note = ("" if not stats else UNREAD if any(l.stat.unread for l in lines)
                    else CANT_SEARCH if off_site
                    else NOT_LISTED_NOW if not_listed
                    else FIXED_UNIQUE if fixed_unique else CANT_SEARCH if no_stat
                    else NO_MATCH)
            if note in (CANT_SEARCH, FIXED_UNIQUE, UNREAD):   # 1.0.16.45: no boxes nobody can use
                low = high = None
        negate = bool(match and match.negate)
        searched_as = exact_line = ""
        if match and match.named and single:   # 1.0.16.45: worth a lot, so ticked
            searched_as = match.text.replace("#", stats.rules.named_numbers["any"], 1)
            exact_line, default_on = first.stat.text, mods_ticked
        if negate and value is not None and (not match.ambiguous or either_sign):
            # 1.0.6.6 (the maintainer's "Require 4 fewer enemies to be Surrounded"): a line the
            # site words the other way ('fewer' / 'reduced' / 'less' ...) is searched with its
            # value negated and the bounds turned round: max -4 and no min (the same search
            # as before; a negative value: lower is better). 1.0.6.7: the row keeps the
            # item's own words, and a grey note under them says what is searched
            value, low, high = (-value, -high if high is not None else None,
                                -low if low is not None else None)
            site = match.text.removesuffix(LOCAL)
            shown = _fmt(value).replace("-", "\u2212", 1)   # a real minus sign
            searched_as = (site.replace("#", shown) if site.count("#") == 1
                           else f"{site} ({shown})")
            value_text = _fmt(value) if value_text else value_text
            negate = False
        rows.append(StatRow(
            f"stat:{section}:{ident}", section, text, value, value_text, low, high,
            enabled=searchable and default_on, tiers=tiers, kinds=kinds,
            stat_id=match.id if match else None, stat_text=match.text if match else "",
            negate=negate, fractured_id=fractured_id, fractured_always=fractured_always,
            note=note, step=_step(value) if value is not None else 1,
            rule=match.rule if match else "", unverified=unverified,
            proven=match.proven if match else 0,
            stat_ids=match.ids if match else (), stat_texts=match.texts if match else (),
            template=first.stat.template if single else "",
            values=tuple(first.stat.values) if single else (),
            kind=first.mod.kind if single else "", not_on_site=off_site,
            family=bool(match and match.family), fixed_unique=fixed_unique,
            fixed_value=fixed_value, searched_as=searched_as, exact_line=exact_line,
            either_sign=either_sign,
            extra_of=f"stat:{under[0]}:{under[1]}" if under else "", extra_fixed=extra_fixed))
    return _under_main(rows)


_SIGNED_SLOT = re.compile(r"(?<![\w#.])([+-]?)#")
"""A '#' with the line's sign; like the parser, a '-' right after a number or '#' is a
dash ('Adds #-# Fire Damage'), not a sign."""


def fill_template(template: str, values: list[float]) -> str:
    """Display text: each '#' gets its value. A slot written with a sign ('+#', '-#': the
    parser keeps the line's own sign, pseudo labels say '+#') gets the value's sign, '+' or
    '-', never both ('+-20%' / '--40%' before); a slot without one shows the plain number.
    For display only: stat ids are matched from the parser's template, never from this."""
    it = iter(values)

    def slot(m: re.Match) -> str:
        value = _num(next(it, 0))
        if not m.group(1):
            return _fmt(value)
        return ("-" if value < 0 else "+") + _fmt(abs(value))
    return _SIGNED_SLOT.sub(slot, template)


def _pseudo_totals(rows: list[StatRow], stats: TradeStats, ticked: bool,
                   exact: bool = False) -> dict[bool, Totals]:
    """The totals without and with what runes and other augments give (the window's Runes
    switch, 1.0.15.32: PriceView.totals). A total that something else gives too is in both,
    so the rows don't jump when switched; what the runes add is said in its tooltip."""
    with_runes = _pseudo_rows(rows, stats, ticked, exact)
    own = [r for r in rows if r.section != "Augments"]
    if len(own) == len(rows):
        without = _pseudo_rows(rows, stats, ticked, exact)
    else:
        without = _pseudo_rows(own, stats, ticked, exact,
                               keep={r.stat_id for r in with_runes.rows})
        full = {r.key: r.value for r in with_runes.rows}
        for r in without.rows:
            left_out = _num(full[r.key] - r.value)
            if left_out:
                r.made_of = (f"{r.made_of}; runes left out: {_fmt(left_out)}" if r.made_of
                             else f"Runes left out: {_fmt(left_out)}")
    return {False: without, True: with_runes}


def _total_parts(rows: list[StatRow], stats: TradeStats) -> dict[str, list[tuple[str, float]]]:
    """Total id -> what each matched line adds to it: (trade text, value)."""
    by_text: dict[str, list[float]] = {}
    for r in rows:
        if r.stat_text and r.value is not None and r.section != "Map mods":
            by_text.setdefault(r.stat_text, []).append(-r.value if r.negate else r.value)
    return {p["id"]: [(text, v * factor) for text, factor in p["terms"].items()
                      for v in by_text.get(text, [])]
            for p in stats.rules.pseudo}


def site_totals(item: Item, stats: TradeStats) -> tuple[dict[str, float], dict[str, float], bool]:
    """(total id -> what the trade site sums for this item, the same without runes and other
    augments, whether every line of its own is known). For a listing (1.0.15.36): every total,
    also one the window wouldn't show as a row."""
    rows = _mod_rows(item, stats, False)
    own = [r for r in rows if r.section != "Augments"]

    def sums(of):
        parts = {i: sum(v for _, v in p) for i, p in _total_parts(of, stats).items()}
        return {p["id"]: _num(parts[p["id"]] + (
            parts[p["attribute"]["total"]] * p["attribute"]["per_point"]
            if p.get("attribute") else 0)) for p in stats.rules.pseudo}
    return (sums(rows), sums(own),
            not any(r.note in (NO_MATCH, UNREAD) and r.value is not None for r in own))


def _pseudo_rows(rows: list[StatRow], stats: TradeStats, ticked: bool,
                 exact: bool = False, keep: set[str] | None = None) -> Totals:
    """Totals from the matched lines (value per trade text), shown when they add something.
    A 'lead' pseudo (total Life, total ES, total elemental resistance; total resistance,
    shown only when the item has both elemental and chaos resistance: 'requires') is shown whenever one of its lines
    is there, ticked like mods, and the lines it sums start unticked (trade_matching.json).
    A negative total starts unticked with a maximum, and its lines keep their defaults.
    1.0.15.30: total Life counts Strength and total Mana Intelligence ("attribute"), as the
    trade site does; only beside a life (mana) line, and without a say in the ticks.
    `keep`: totals (ids) shown even when one line alone says the same."""
    parts_of = _total_parts(rows, stats)
    fixed: dict[str, bool] = {}   # every line of this text is a unique's fixed line
    for r in rows:
        if r.stat_text and r.value is not None and r.section != "Map mods":
            fixed[r.stat_text] = fixed.get(r.stat_text, True) and r.fixed_value
    out = []
    covered: set[str] = set()
    for p in stats.rules.pseudo:
        terms: dict[str, float] = p["terms"]
        own = next(iter(terms))
        parts = parts_of[p["id"]]
        if not all(parts_of.get(r) for r in p.get("requires", ())):
            continue   # e.g. total Resistance without chaos = the elemental total
        lead = bool(p.get("lead"))
        attribute = p.get("attribute")
        given_by = parts_of.get(attribute["total"], []) if attribute else []
        points = _num(sum(v for _, v in given_by))
        if not parts or (not lead and not p.get("show_always") and not points
                         and p["id"] not in (keep or ())
                         and len(parts) == 1 and parts[0][0] == own):
            continue
        own_total = total = _num(sum(v for _, v in parts))
        made_of = ""
        if points:
            given = _num(points * attribute["per_point"])
            total = _num(own_total + given)
            made_of = (f"{_fmt(own_total)} from {attribute['gives']}, {_fmt(given)} from "
                       f"{_fmt(points)} {attribute['name']}")
        # negative totals count on the site too (verified 2026-12-06); a negative total is a
        # drawback: unticked, a maximum, and its lines keep their own defaults
        negative = total < 0
        # 1.0.17: below zero only by rolls that can be negative or positive: a minimum
        swing = any(r.either_sign and r.stat_text in terms for r in rows)
        low, high = ((worse_roll(total), None) if swing and not exact
                     else _bounds(total, negative and not swing, exact))
        all_fixed = all(fixed.get(text, False) for text, _ in parts)   # fix/unknown-stat:
        on = lead and ticked and not negative and not all_fixed   # a unique's fixed lines
        out.append(StatRow(f"pseudo:{p['id']}", "Pseudo", fill_template(p["label"], [total]),
                           total, _fmt(total), low, high, enabled=on, default_on=on,
                           kinds=("Pseudo",), stat_id=p["id"], step=_step(total),
                           # an attribute that rolls: not the same on every copy, but the
                           # tick stays the life (mana) lines' own (1.0.15.30)
                           fixed_value=all_fixed and all(fixed.get(text, False)
                                                         for text, _ in given_by),
                           made_of=made_of))
        if lead and not negative:
            covered.update(terms)
    return Totals(out, covered)


def _unidentified_unique(view: PriceView, item: Item, site) -> None:
    """Which uniques an unidentified unique can be (1.0.1.6): the trade site's downloaded
    item list, by its base type; nothing is sent. One: searched as it at once; several: the
    picker (PriceView.picking); none known: the old search, every unique of the base. Only
    for rarity Unique: a rare of the same base (a rare Diamond) is searched as a rare."""
    names = site.uniques_on(item.base_type) if site is not None else ()
    if len(names) == 1:
        view.candidates = tuple(names)
        pick_unique(view, names[0], ONLY_UNIQUE_NOTE.format(name=names[0]))
    elif names:
        view.candidates = tuple(names)
        view.notes.append(PICK_NOTE.format(n=len(names)))
    else:
        view.notes.append(NO_UNIQUE_KNOWN_NOTE)


def pick_unique(view: PriceView, name: str, note: str | None = None) -> None:
    """Search an unidentified unique as `name` (one of its candidates): its title becomes
    the unique's name over the base, its note says so. Sends nothing."""
    if name not in view.candidates:
        raise ValueError(f"{name!r} isn't a unique on {view.base!r}")
    _drop_unique_notes(view)
    view.picked = name
    view.title, view.subtitle = name, view.base
    view.notes.append(note or PICKED_NOTE.format(name=name))


def unpick_unique(view: PriceView) -> None:
    """Back to the picker ("Choose another"): nothing picked, the base as the title."""
    if len(view.candidates) < 2:
        return
    _drop_unique_notes(view)
    view.picked = None
    view.title, view.subtitle = view.base, ""
    view.notes.append(PICK_NOTE.format(n=len(view.candidates)))


def _drop_unique_notes(view: PriceView) -> None:
    starts = tuple(t.split("{", 1)[0] for t in (PICK_NOTE, ONLY_UNIQUE_NOTE, PICKED_NOTE))
    view.notes = [n for n in view.notes if not n.startswith(starts)]


def build_price_view(item: Item, exchange: ExchangeMatch | str | None = None,
                     stats: TradeStats | None = None, *, mods_ticked: bool = True,
                     site=None, req_level_ticked: bool = False,
                     runes: bool = True) -> PriceView:
    """The window's content for one item. `runes`: the Runes switch, the totals count runes
    and other augments (1.0.15.32; on by default since 1.0.15.51). `stats` = the trade site's stat lists (None if
    not downloaded: rows are shown but can't be searched); `site` = pricing.site_lists.
    SiteLists (the downloaded base types and categories) or None."""
    if isinstance(exchange, str):
        exchange = ExchangeMatch(exchange)
    shown = item.base_type
    if item.display_prefix and not (item.rarity == "Unique" and "unidentified" in item.flags):
        # 1.0.11.1: the base as the game names it ('Exceptional Blacksteel Gauntlets'); the
        # search and the class chip use the plain base. An unidentified unique's picker keeps
        # the plain base (1.0.10.2)
        shown = f"{item.display_prefix} {item.base_type}"
    title = item.name or shown
    subtitle = shown if item.name else ""
    view = PriceView(title, subtitle, item.rarity, _info(item))
    if item.copy_format == "plain":
        view.notes.append("Plain copy: this format isn't verified against the game yet.")
    if not item.base_type_certain:
        view.notes.append("Base type uncertain (Settings → Update trade data).")
    if item.rarity in ("Magic", "Rare") and "unidentified" in item.flags:
        view.notes.append(IDENTIFY_NOTE)
    if exchange and (exchange.any_rarity or item.rarity not in ("Magic", "Rare", "Unique")):
        view.exchange = ExchangeView(exchange.id, item.stack_size, exchange.verified,
                                     known=exchange.known)
        if not exchange.known:
            view.exchange.message = ("No exchange price known yet: this item is traded on the "
                                     "Currency Exchange, but its exchange id isn't in our list. "
                                     "Exchange ↗ opens the exchange page.")
        if not exchange.verified:
            view.notes.append("Exchange id assumed for this level (not seen in exchange data yet).")
        return view
    if not stats:
        view.notes.append("Trade stat lists not downloaded (Settings → Update trade data): "
                          "mods can't be searched yet.")
    rules = stats.rules if stats else None
    view.category = item_category(item, rules, site)
    view.base_unknown = bool(site is not None and item.base_type
                             and site.knows_base(item.base_type) is False)
    if view.base_unknown:
        how = ("any item of its class" if view.category and item.rarity != "Unique"
               else "its name" if item.rarity == "Unique" and item.name
               else "its rarity and ticked mods")
        view.notes.append(f"Base type “{item.base_type}” isn't on the trade site's list "
                          f"(Settings → Update trade data): searched as {how}.")
    if (rules and item.item_class and view.category is None and _is_equipment(item)
            and item.rarity != "Unique" and not view.base_unknown):
        view.notes.append(f"Item class “{item.item_class}” isn't in our data or the trade "
                          f"site's categories: searched by its base type only.")
    view.chips = _chips(item, stats, view.category, view.base_unknown, req_level_ticked)
    view.base = item.base_type or ""
    if item.rarity == "Unique" and "unidentified" in item.flags:
        _unidentified_unique(view, item, site)

    rows: list[StatRow] = []
    for key, label in WAYSTONE_LABELS.items():
        if key in item.waystone:
            value = item.waystone[key]
            low, _ = _bounds(value, False, exact=True)
            group_key = rules.waystone_filters.get(key) if rules else None
            rows.append(StatRow(f"way:{key}", "Waystone", label, value, _fmt(value), low,
                                enabled=group_key is not None,
                                filter=("map_filters", group_key) if group_key else None,
                                note="" if group_key else CANT_SEARCH,
                                step=_step(value)))
    if item.uses_remaining is not None:
        rows.append(StatRow("uses", "Tablet", "Uses Remaining", item.uses_remaining,
                            str(item.uses_remaining), item.uses_remaining, enabled=True,
                            stat_id=USES_STAT))
    mod_rows = _mod_rows(item, stats, mods_ticked)
    for r in mod_rows:
        r.default_on = r.uncovered_on = r.enabled
    view.runes = runes
    if stats:
        view.totals = _pseudo_totals(mod_rows, stats, mods_ticked, _is_waystone(item))
        if _is_equipment(item):
            for on, numbers in _number_totals(item, rules, mods_ticked).items():
                totals = view.totals[on]
                totals.rows = numbers.rows + totals.rows
                totals.covered_local = numbers.covered_local
        view.totals[runes].cover(mod_rows)
    totals = view.totals[runes].rows if stats else []
    view.unrecognised = list(item.unrecognised)
    unknown = [StatRow(f"unrec:{i}", NOT_RECOGNISED, without_ranges(line), note=UNREAD)
               for i, line in enumerate(view.unrecognised)]
    view.unread = any(r.note == UNREAD for r in mod_rows)
    if unknown or view.unread:
        view.notes.append(UNRECOGNISED_NOTE)
    view.rows = totals + rows + mod_rows + _unrevealed_rows(item, stats) + unknown
    view.rows.sort(key=lambda r: SECTION_ORDER.index(r.section))   # stable within sections
    return view


# ---- Currency Exchange prices (step 4) ----

def fill_exchange(ex: ExchangeView, result, rates, config, now: float,
                  lookback_hours: int = 24) -> None:
    """Put a Currency Exchange price into the view (pure). `result` is a
    pricing.prices.PriceResult or None (no trade in the look-back); `rates` the latest
    hour's table, used to show every price in one display currency (pricing/money.py).
    Stack value = unit price x stack size. Always shown as an estimate: the hour's traded
    range, how many traded, and how old the price is."""
    from ..pricing import money
    from ..pricing.prices import response_age_text
    if result is None:
        ex.unit_price = ex.stack_value = "—"
        ex.detail = ""
        ex.message = (f"No recent exchange price (last {lookback_hours} h). "
                      "Exchange ↗ opens the exchange page.")
        return
    table = rates or result.table
    price = result.price
    # a price from an earlier hour is measured in that hour's anchor: shown with the latest
    # hour's rates only through a rate one of them has (v0.25.1), else with its own hour's
    value = money.rebase(price.value, result.table, table)
    if value is None:
        table, value = result.table, price.value
    factor = value / price.value if price.value else 1.0
    unit = money.unit_for(value, table, config)
    ex.unit_price = money.show(value, table, config, unit)
    if ex.stack and ex.stack[0] > 1:
        total = value * ex.stack[0]
        ex.stack_value = money.show(total, table, config)
    else:
        ex.stack_value = ex.unit_price
    parts = []
    note = money.anchor_note(table, config)
    if note:
        parts.append(note)
    if price.low is not None and price.high is not None:
        low = money.show(price.low * factor, table, config, unit)
        high = money.show(price.high * factor, table, config, unit)
        parts.append(f"traded at {low} – {high}" if low != high else f"traded at {low}")
    if price.volume_units is not None:
        parts.append(f"{price.volume_units:,.0f} traded in that hour")
    from ..pricing.exchange_rates import pair_notes   # 1.0.0.42: how the price was found
    parts += pair_notes(price, {i: p.name for i, p in result.table.by_id.items()},
                        dict(config.display))
    if price.low_volume:
        parts.append("thin market")
    try:
        hour_end = int(result.table.etag) + 3600
        age = response_age_text(max(0.0, now - hour_end))
        parts.append("price from the last full hour" if now - hour_end < 3600
                     else f"price from {age}")
    except (TypeError, ValueError):
        parts.append(f"price from {response_age_text(result.age_seconds)}")
    if result.stale:
        parts.append("offline copy")
    ex.detail = " · ".join(parts)
    ex.message = "Priced on the Currency Exchange (no trade search). An estimate, not a quote."
