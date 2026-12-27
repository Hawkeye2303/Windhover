"""Item copy text -> Item.

Reference format: the **advanced copy** (Ctrl+Alt+C), verified against real copies in
samples/items/ (2026-12-05): sections separated by '--------', mods under '{ … }' headers
with roll ranges. The **plain copy** (Ctrl+C: no headers, '(implicit)' etc. after lines)
is best effort, built from trade-site exports only and **not verified against real game
output** (on the maintainer's machine Ctrl+C gives the advanced text too).

Game text lives in data/item_text.json. No Qt, no network, no game files.
"""
import json
import math
import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field, replace
from functools import lru_cache
from pathlib import Path

from ..config.paths import DATA_DIR
from .model import Item, Mod, Property, Requirements, StatLine

ITEM_TEXT_FILE = DATA_DIR / "item_text.json"

# A number with an optional roll range: 15(10-20), 9.09(9-9.9), 29(30-25), -1; or with its
# one fixed value in brackets (1.0.4.3): a corrupted unique's "Gain 13(12)% ..." and "every
# 1.2(1) seconds" are the value now (13, 1.2) and the unique's normal value (12, 1), read as
# the range 12-12. Not part of a word ('Tier1') or of a longer number. Either end may have its
# own sign (1.0.17, Ventor's Gamble: "+12(-40-+40)% to Fire Resistance"), the dash may be any
# dash. Last group: a bracket with numbers that is none of these; it belongs to the number too,
# and the line is `StatLine.unread`.
_DASH = "\u2010-\u2015\u2212-"   # inside [...]: the plain hyphen last
_RANGE_END = rf"\s*([+{_DASH}]?\d+(?:\.\d+)?)\s*%?\s*"
_ROLL = rf"\({_RANGE_END}(?:(?:[{_DASH}]|to\b){_RANGE_END})?\)"
_NUMBER = re.compile(r"(?<![\w.])([+-]?)(\d+(?:\.\d+)?)"
                     rf"(?:{_ROLL}|(\((?=[^()]*\d)[^()]*\)))?")
_ROLLED = re.compile(rf"(\d)(?:{_ROLL}|(\((?=[^()]*\d)[^()]*\)))")
ROLL_RANGE = re.compile(rf"(?<=\d){_ROLL}")
"""A roll range right after its value, as the advanced copy writes it: '35(31-40)'."""
_FIRST_DASH = re.compile(rf"^[{_DASH}](?=\d)")
_PLAIN_NUMBER = re.compile(r"\d+(?:\.\d+)?")
_ANNOTATION = re.compile(r" \(([a-z]+)\)$")
_KEY_VALUE = re.compile(r"^([^:]+): (.+)$")
_FLAG_LIKE = re.compile(r"[A-Z][a-z]+(?: [A-Z][a-z]+){0,2}")
"""A line like 'Corrupted' or 'Fractured Item': up to three capitalised words, nothing else."""
_DIGIT = re.compile(r"\d")
_SAID_BY = re.compile(r"[-–—] [^\W\d].*")
"""'- Icius Perandus, Antiquities Collection, Item 202': who said a unique's flavour text."""
_QUOTE_END = re.compile(r'["”](?: [-–—] [^\W\d].*)?')
"""The end of a quote, or of one with its speaker on the same line ('now." - Dimos')."""
_SENTENCE_END = (".", "!", "?", "…", '"', "”", "'", "’")
EQUIPMENT_RARITIES = frozenset({"Normal", "Magic", "Rare", "Unique"})
"""Items the price window searches by their lines: text they hold that the parser can't
place is reported (Item.unrecognised). Currency and gem descriptions are free prose."""


class ItemParseError(ValueError):
    """The text isn't an item copy (e.g. the copy failed and the clipboard held something else)."""


@dataclass(frozen=True)
class ItemText:
    """The rules from data/item_text.json, compiled."""
    separator: str
    item_class: str
    rarity: str
    notices: Mapping[str, str]
    flags: Mapping[str, str]
    labels: Mapping[str, str]
    attributes: Mapping[str, str]
    mod_kinds: tuple[tuple[str, str], ...]
    """Longest label first, so 'Vaal Unique Modifier' wins over 'Unique Modifier'."""
    mod_origins: Mapping[str, str]
    unscalable_suffix: str
    header_separator: str
    quality_boost: re.Pattern
    line_annotations: Mapping[str, str]
    property_annotations: frozenset[str]
    uses_remaining: re.Pattern
    waystone_tier: re.Pattern
    level_in_name: re.Pattern
    waystone_properties: Mapping[str, str]
    description_starts: tuple[str, ...]
    known_properties: frozenset[str] = frozenset()
    unidentified_tier: tuple[re.Pattern, ...] = ()
    """Lines that give an unidentified item's tier (UNVERIFIED wording, 1.0.1.5)."""
    rolled_choice_markers: tuple[str, ...] = ()
    """1.0.8.2: "(…)" after rolled words in an advanced copy (`StatLine.rolled_choice`)."""
    unidentified_base_prefixes: tuple[str, ...] = ()
    """1.0.10.2: words before an unidentified item's base name ('Superior Gold Ring'),
    taken off for its base type (`_without_display_prefix`); 1.0.11.1: on every rarity."""
    prefixed_real_bases: frozenset[str] = frozenset()
    """1.0.11.1: real bases that start with one of those words ('Exceptional Idol'): never
    changed ("unidentified_base_prefixes" "keep")."""
    quality_tags: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    """1.0.12.2: 'Defence Modifiers' -> the header tags that quality raises."""
    constant_after: frozenset[str] = frozenset()
    """1.0.12.2: words whose next number is wording, not a roll ('per 10 Dexterity')."""
    unrevealed: Mapping[str, str] = field(default_factory=dict)
    """The line shown for a mod that isn't revealed yet -> 'prefix' / 'suffix'."""
    bonus_socket_prefixes: frozenset[str] = frozenset()
    """1.0.11.1: those words whose base may carry a bonus socket ('Exceptional'): the price
    window's Sockets chip starts ticked on such an item, not corrupted."""

    @classmethod
    def from_file(cls, path: Path = ITEM_TEXT_FILE) -> "ItemText":
        raw = json.loads(path.read_text(encoding="utf-8"))
        return cls(
            separator=raw["separator"], item_class=raw["item_class"], rarity=raw["rarity"],
            notices=raw["notices"], flags=raw["flags"], labels=raw["labels"],
            attributes=raw["attributes"],
            mod_kinds=tuple(sorted(raw["mod_kinds"].items(), key=lambda kv: -len(kv[0]))),
            mod_origins=raw["mod_origins"], unscalable_suffix=raw["unscalable_suffix"],
            header_separator=raw["header_separator"],
            quality_boost=re.compile(raw["quality_boost"]),
            line_annotations={k: v for k, v in raw["line_annotations"].items()
                              if not k.startswith("_")},
            property_annotations=frozenset(raw["property_annotations"]),
            uses_remaining=re.compile(raw["uses_remaining"]),
            waystone_tier=re.compile(raw["waystone_tier"]),
            level_in_name=re.compile(raw["level_in_name"]),
            waystone_properties=raw["waystone_properties"],
            description_starts=tuple(raw["description_starts"]["starts"]),
            known_properties=frozenset(raw.get("known_properties", {}).get("names", ())),
            unidentified_tier=tuple(re.compile(p) for p in
                                    raw.get("unidentified_tier", {}).get("patterns", ())),
            rolled_choice_markers=tuple(raw.get("rolled_choice", {}).get("markers", ())),
            unidentified_base_prefixes=tuple(
                raw.get("unidentified_base_prefixes", {}).get("prefixes", ())),
            prefixed_real_bases=frozenset(
                raw.get("unidentified_base_prefixes", {}).get("keep", ())),
            quality_tags={k: tuple(v) for k, v in
                          raw.get("typed_quality", {}).get("tags", {}).items()},
            constant_after=frozenset(raw.get("typed_quality", {}).get("constant_after", ())),
            unrevealed=raw.get("unrevealed", {}).get("lines", {}),
            bonus_socket_prefixes=frozenset(
                raw.get("unidentified_base_prefixes", {}).get("bonus_socket", ())),
        )


@lru_cache(maxsize=1)
def default_rules() -> ItemText:
    return ItemText.from_file()


# ---- lines ----

def _number(text: str) -> float:
    value = float("-" + text[1:] if re.match(f"[{_DASH}]", text) else text)
    return int(value) if value.is_integer() else value


def _minus(line: str) -> str:
    """A real minus sign, or any dash before the line's first number, as '-'."""
    return _FIRST_DASH.sub("-", line.replace("\u2212", "-"))


def without_ranges(line: str) -> str:
    """'+12(-40-+40)% to Fire Resistance' -> '+12% to Fire Resistance'."""
    return _ROLLED.sub(r"\1", line)


def plain_ranges(line: str) -> str:
    """Every roll range written '(low-high)' without a plus sign or another dash, as Path of
    Building reads it (1.0.17: it knows '(-40-40)', not the game's '(-40-+40)'); a bracket
    that can't be read is left out."""
    def one(m: re.Match) -> str:
        low, high = m.group(2), m.group(3)
        if low is None:
            return m.group(1)
        ends = [re.sub(f"^[{_DASH}]", "-", end).lstrip("+")
                for end in (low, high) if end is not None]
        return f"{m.group(1)}({'-'.join(ends)})"
    return _ROLLED.sub(one, _minus(line))


def parse_stat_line(line: str, rules: ItemText | None = None) -> StatLine:
    """'+113(100-119) to maximum Life — Unscalable Value' -> StatLine."""
    rules = rules or default_rules()
    line = _minus(line)
    unscalable = line.endswith(rules.unscalable_suffix)
    if unscalable:
        line = line[:-len(rules.unscalable_suffix)]
    rolled_choice = unread = False
    for marker in rules.rolled_choice_markers:   # 1.0.8.2: 'Grants Lesser Impact Affinity(…)'
        if marker in line:
            line = " ".join(line.replace(marker, " ").split())
            rolled_choice = True
    values, ranges = [], []

    def text_part(m: re.Match) -> str:
        return m.group(1) + m.group(2)

    def template_part(m: re.Match) -> str:
        nonlocal unread
        sign, number, low, high, odd = m.groups()
        values.append(-_number(number) if sign == "-" else _number(number))
        if odd is not None:   # rolled, but between what isn't known
            unread = True
            ranges.append((values[-1], values[-1]))
            return sign + "#"
        if low is not None and high is None:   # '13(12)': the one fixed value
            high = low
        ranges.append((_number(low), _number(high)) if low is not None else None)
        return sign + "#"

    template = _NUMBER.sub(template_part, line)
    return StatLine(raw=line, text=_NUMBER.sub(text_part, line), template=template,
                    values=tuple(values), ranges=tuple(ranges), unscalable=unscalable,
                    rolled_choice=rolled_choice, unread=unread)


def _annotation(line: str, known: Collection[str]) -> tuple[str, str | None]:
    """'+30 to Armour (rune)' -> ('+30 to Armour', 'rune') when the word is known."""
    m = _ANNOTATION.search(line)
    if m and m.group(1) in known:
        return line[:m.start()], m.group(1)
    return line, None


def _looks_like_data(line: str, rules: ItemText) -> bool:
    """A line in a section the parser would skip (flavour or help text) that looks like
    item data instead: 'Name: value', a number, or a flag-like word. Flavour and help text
    are prose (checked against every real copy: none of their lines match)."""
    if line.startswith(rules.description_starts):
        return False
    return bool(_KEY_VALUE.match(line) or _DIGIT.search(line) or _FLAG_LIKE.fullmatch(line))


def _is_flavour(section: list[str], rules: ItemText, after_mods: bool) -> bool:
    """A unique's flavour text, judged as one section by its shape, never by a list of names or
    texts (1.0.15.55): a quote from its first to its last line, or text that ends in "- who said
    it"; either may hold numbers and colons. Without those, only after the mods, and only plain
    sentences: no number, no word that could be a flag, and a colon only inside a sentence
    that runs on from the line above ("one rule: never let them see you flinch."). False means
    "not certain": its lines are then judged one by one, so new game text is still reported."""
    text = section[:-1] if len(section) > 1 and _SAID_BY.fullmatch(section[-1]) else section
    ends = text[-1].endswith(_SENTENCE_END)
    if len(text) < len(section) and ends:
        return True
    if text[0].startswith(('"', "“")) and any(
            m.end() == len(text[-1]) for m in _QUOTE_END.finditer(text[-1])):
        return True
    return (after_mods and ends and text[0].lstrip('"“')[:1].isupper()
            and not any(_DIGIT.search(line) or _FLAG_LIKE.fullmatch(line)
                        or (_KEY_VALUE.match(line) and not line[0].islower())
                        for line in section))


def _known_property(name: str, rules: ItemText) -> bool:
    return (name in rules.known_properties or name.startswith(rules.labels["quality"])
            or name in rules.waystone_properties)


def _is_header(line: str) -> bool:
    return line.startswith("{ ") and line.endswith(" }")


def _parse_header(line: str, rules: ItemText) -> dict:
    """'{ Fractured Prefix Modifier "Countess'" (Tier: 1) — Life — 41% Increased }' -> fields."""
    parts = line[2:-2].split(rules.header_separator)
    first, rest = parts[0].strip(), [p.strip() for p in parts[1:]]
    fields: dict = {"header": line, "kind": "other"}
    if rest and (boost := rules.quality_boost.fullmatch(rest[-1])):
        fields["quality_boost"] = int(boost.group(1))
        rest.pop()
    if rest:
        fields["tags"] = tuple(t.strip() for t in rest[0].split(","))
    found = set()   # any number of them, in any order ('Fractured Crafted', 1.0.12.2)
    while True:
        word = next((w for w in rules.mod_origins if first.startswith(w + " ")), None)
        if word is None:
            break
        found.add(rules.mod_origins[word])
        first = first[len(word) + 1:]
    if found:
        fields["origins"] = tuple(o for o in dict.fromkeys(rules.mod_origins.values())
                                  if o in found)
        fields["origin"] = fields["origins"][0]
    for label, kind in rules.mod_kinds:
        if first.startswith(label):
            fields["kind"] = kind
            tail = first[len(label):]
            if name := re.search(r'"([^"]*)"', tail):
                fields["name"] = name.group(1)
            if tier := re.search(r"\(Tier: (\d+)\)", tail):
                fields["tier"] = int(tier.group(1))
            break
    return fields


def _parse_requirements(line: str, rules: ItemText) -> Requirements:
    """'Requires: Level 59, 83 (augmented) Dex' / 'Requires: 87 Intelligence'."""
    found: dict[str, int] = {}
    body = line.split(":", 1)[1] if ":" in line else line[len(rules.labels["requires"]):]
    for part in body.split(","):
        part = part.replace("(augmented)", "").split()
        if len(part) == 2 and part[0] == "Level" and part[1].isdigit():
            found["level"] = int(part[1])
        elif len(part) == 2 and part[0].isdigit() and part[1] in rules.attributes:
            found[rules.attributes[part[1]]] = int(part[0])
    return Requirements(**found)


def _parse_property(line: str, rules: ItemText) -> Property | None:
    m = _KEY_VALUE.match(line)
    if not m:
        return None
    name, value = m.groups()
    augmented = False
    while True:
        value, word = _annotation(value, rules.property_annotations)
        if word is None:
            break
        augmented |= word == "augmented"
    numbers = tuple(_number(n) for n in _PLAIN_NUMBER.findall(value))
    return Property(name, value, numbers, augmented)


# ---- sections ----

_INVISIBLE = dict.fromkeys(map(ord, "\u00ad\u200b\u200c\u200d\u200e\u200f\u2060\ufeff"))
"""Characters nobody sees (soft hyphen, zero-width spaces and joiners, direction marks)."""


def drop_invisible(text: str) -> str:
    """The text without characters nobody sees, everything else as it was (1.0.15.34). The
    game copies a zero-width space (U+200B) where it draws an icon in a line: "Quantity of
    \\u200bExpedition Logbooks", the ordinary space before it. For text passed on: Path of
    Building, the loot log, a copied listing, a saved regex."""
    return text.translate(_INVISIBLE)


def plain_spaces(line: str) -> str:
    """The line with every kind of space (non-breaking, thin, a tab, several in a row) as one
    ordinary space and without invisible characters (1.0.15.31): such a line looks the same
    in the price window, but would match no trade stat."""
    return " ".join(drop_invisible(line).split())


def _sections(text: str, rules: ItemText) -> list[list[str]]:
    lines = text.replace("\r\n", "\n").replace("\r", "\n").strip().split("\n")
    sections: list[list[str]] = [[]]
    for line in lines:
        line = plain_spaces(line)
        if line == rules.separator:
            sections.append([])
        elif line:
            sections[-1].append(line)
    return sections


def _advanced_mods(section: list[str], rules: ItemText) -> list[Mod]:
    mods: list[Mod] = []
    header: dict | None = None
    stats: list[StatLine] = []

    def close():
        if header is not None:
            mods.append(Mod(stats=tuple(stats), **header))
        elif stats:   # lines before any header: keep them as explicit lines
            mods.extend(Mod(kind="explicit", stats=(s,)) for s in stats)

    for line in section:
        if _is_header(line):
            close()
            header, stats = _parse_header(line, rules), []
        else:
            stats.append(parse_stat_line(line, rules))
    close()
    return mods


def _annotated_mod(line: str, word: str, rules: ItemText) -> Mod:
    kind = rules.line_annotations[word]
    stat = parse_stat_line(_annotation(line, rules.line_annotations)[0], rules)
    if kind in rules.mod_origins.values():   # plain copy: '(crafted)' etc.
        return Mod(kind="explicit", origin=kind, origins=(kind,), stats=(stat,))
    return Mod(kind=kind, stats=(stat,))


def _longest_base(type_line: str, base_types: Collection[str]) -> str | None:
    best = None
    for base in base_types:
        if (best is None or len(base) > len(best)) and re.search(
                rf"(?:^| ){re.escape(base)}(?: |$)", type_line):
            best = base
    return best


def _without_display_prefix(type_line: str, rules: ItemText,
                            base_types: Collection[str] | None) -> tuple[str, str | None]:
    """An item's base line without the word the game puts in front of it, and that word
    ('Superior Gold Ring' -> ('Gold Ring', 'Superior'); data/item_text.json
    "unidentified_base_prefixes"). Unchanged (and None) when no word fits, when nothing
    would be left, when the line is one of the real bases that start with the word ("keep"),
    or, with the site's base list, when the whole line is a base or what is left isn't one."""
    if type_line in rules.prefixed_real_bases or (
            base_types is not None and type_line in base_types):
        return type_line, None
    for prefix in rules.unidentified_base_prefixes:
        rest = type_line[len(prefix) + 1:].strip()
        if (type_line.startswith(prefix + " ") and rest
                and (base_types is None or rest in base_types)):
            return rest, prefix
    return type_line, None


def _take_unidentified_tier(section: list[str], item: Item, rules: ItemText) -> list[str]:
    """The section without its unidentified-tier line (UNVERIFIED wording, 1.0.1.5): a
    line that fits one of data/item_text.json's patterns whole sets the item's tier and
    marks it unidentified; every other line is kept as it was."""
    kept = []
    for line in section:
        found = next((m for p in rules.unidentified_tier if (m := p.fullmatch(line))), None)
        if found is None:
            kept.append(line)
        else:
            item.unidentified_tier = int(found.group(1))
            item.flags.add("unidentified")
    return kept


def parse_item(text: str, base_types: Collection[str] | None = None,
               rules: ItemText | None = None) -> Item:
    """Parse one item copy. `base_types` (from the trade site's /data/items) lets a plain-copy
    magic item's base be found; advanced copies don't need it."""
    rules = rules or default_rules()
    sections = _sections(text, rules)
    head, rest = sections[0], sections[1:]
    item_class = rarity = None
    names: list[str] = []
    flags: set[str] = set()
    for line in head:
        if line.startswith(rules.item_class):
            item_class = line[len(rules.item_class):]
        elif line.startswith(rules.rarity):
            rarity = line[len(rules.rarity):]
        elif line in rules.notices:
            flags.add(rules.notices[line])
        else:
            names.append(line)
    if not rarity:
        raise ItemParseError("not an item copy (no rarity line)")
    if not names and flags and rest:   # a notice took the header section; names follow
        names, rest = rest[0], rest[1:]
    if not names:
        raise ItemParseError("item copy without a name or base type")
    name = names[0] if rarity in ("Rare", "Unique") and len(names) >= 2 else None
    type_line = names[1] if name else names[0]

    advanced = any(_is_header(line) for sec in rest for line in sec)
    item = Item(rarity=rarity, type_line=type_line, base_type=type_line, name=name,
                item_class=item_class, flags=flags)
    rest = [_take_unidentified_tier(sec, item, rules) for sec in rest]
    equipment = rarity in EQUIPMENT_RARITIES
    if equipment:
        item.unrecognised.extend(names[2 if name else 1:])   # an extra name line
    in_top = True          # before the Requires / Item Level sections
    explicit_taken = False
    for sec in rest:
        if not sec:
            continue
        first = sec[0]
        if all(line in rules.flags for line in sec):
            item.flags.update(rules.flags[line] for line in sec)
        elif (not in_top and any(line in rules.flags for line in sec)
              and all(line in rules.flags or _looks_like_data(line, rules) for line in sec)):
            # known flags next to one we don't know: keep the known ones, report the rest
            # (1.0.1.5: also a data-like line, e.g. a tier line in a wording we don't know
            # yet beside "Unidentified": the item stays unidentified)
            item.flags.update(rules.flags[line] for line in sec if line in rules.flags)
            item.unrecognised.extend(line for line in sec if line not in rules.flags)
        elif all(line.startswith(rules.labels["price_note"]) for line in sec):
            # 1.0.8.6: the seller's price note of a listed item ("Note: ~b/o 330 chaos",
            # a merchant's or the trade site's copy): not a mod and not new game text
            item.price_note = "\n".join(line[len(rules.labels["price_note"]):] for line in sec)
        elif first.startswith(rules.labels["item_level"]):
            item.item_level = int(_PLAIN_NUMBER.search(first).group())
            in_top = False
        elif first.startswith(rules.labels["requires"]):
            item.requirements = _parse_requirements(first, rules)
            in_top = False
        elif first.startswith(rules.labels["sockets"]):
            item.sockets = len(first[len(rules.labels["sockets"]):].split())
        elif first.startswith(rules.labels["stack_size"]):
            count, _, size = first[len(rules.labels["stack_size"]):].partition("/")
            item.stack_size = (int(count.replace(",", "")), int(size.replace(",", "") or 0))
            item.property_lines.extend(sec[1:])
        elif all(line.startswith(rules.labels["grants_skill"]) for line in sec):
            item.granted_skills.extend(line[len(rules.labels["grants_skill"]):] for line in sec)
        elif any(_is_header(line) for line in sec):
            mods = _advanced_mods(sec, rules)
            item.mods.extend(mods)
            item.unrecognised.extend(m.header for m in mods if m.kind == "other" and m.header)
        elif all(_annotation(line, rules.line_annotations)[1] for line in sec):
            item.mods.extend(_annotated_mod(line, _annotation(line, rules.line_annotations)[1],
                                            rules) for line in sec)
        elif (rarity == "Unique" and not in_top and not item.flavour
              and _is_flavour(sec, rules, bool(item.mods) and (advanced or explicit_taken))):
            item.flavour = tuple(sec)   # one per unique; a later section is judged by itself
        elif in_top:
            for line in sec:
                prop = _parse_property(line, rules)
                if prop:
                    item.properties.append(prop)
                    if equipment and not _known_property(prop.name, rules):
                        item.unrecognised.append(line)
                else:
                    item.property_lines.append(line)
        elif (not advanced and not explicit_taken and rarity in ("Magic", "Rare", "Unique")
              and not first.startswith(rules.description_starts)):
            # plain copy: the first unmarked section after Item Level holds the explicit mods
            item.mods.extend(Mod(kind="explicit", stats=(parse_stat_line(line, rules),))
                             for line in sec)
            explicit_taken = True
        elif equipment:
            # flavour or help text: not needed, unless a line looks like item data
            item.unrecognised.extend(line for line in sec if _looks_like_data(line, rules))
        # anything else: currency and gem descriptions -> not needed

    item.copy_format = "plain" if not advanced and any(
        m.kind in ("explicit", "implicit", "enchant") or m.origin for m in item.mods) else "advanced"
    _derive(item, base_types, rules)
    return item


# ---- typed quality (1.0.12.2) ----

def _decimals(number: float) -> int:
    text = f"{number:.6f}".rstrip("0")
    return len(text.partition(".")[2])


def raised(value: float, percent: int, decimals: int = 0) -> float:
    """A roll raised by `percent`, as the game shows it: whole numbers rounded **down**
    (toward zero), settled by a trade listing of 2026-12-22 (18% increased Cast Speed at
    +34% on a 13-14 roll: 14 x 1.34 = 18.76; no roll gives 18 by rounding to nearest) and
    what Path of Building does. A value shown with decimals (Life Regeneration per second)
    is kept in finer units by the game and rounded for display: to nearest here, as Path of
    Building does, UNVERIFIED (at most one last digit off)."""
    if decimals == 0:
        whole = abs(int(value)) * (100 + percent) // 100
        return -whole if value < 0 else whole
    scale = 10 ** decimals
    shown = math.floor(abs(value) * (100 + percent) / 100 * scale + 0.5 + 1e-9) / scale
    shown = int(shown) if float(shown).is_integer() else shown
    return -shown if value < 0 else shown


def raise_line(stat: StatLine, percent: int, rules: ItemText) -> StatLine:
    """The line with its rolls raised by `percent`. Never an "Unscalable Value" line. When a
    number shows a roll range, only the numbers with one (and the other end of 'Adds 1 to
    45(40-50)') are rolls; else every number not right after a "constant_after" word."""
    if stat.unscalable or not stat.values or percent <= 0:
        return stat
    ranged = any(r is not None for r in stat.ranges)
    slots = list(_NUMBER.finditer(stat.raw))
    values, parts, at = [], [], 0
    for i, m in enumerate(slots):
        value, rng = stat.values[i], stat.ranges[i]
        pair = any(0 <= k < len(slots) - 1 and stat.ranges[other] is not None
                   and stat.raw[slots[k].end():slots[k + 1].start()].strip() in ("to", "-")
                   for k, other in ((i, i + 1), (i - 1, i - 1)))
        words = stat.raw[:m.start()].split()
        after = words[-1] if words and stat.raw[m.start() - 1:m.start()] == " " else ""
        roll = (rng is not None or pair) if ranged else after not in rules.constant_after or (
            after == "to" and i > 0 and bool(re.fullmatch(
                r"\s*to\s*", stat.raw[slots[i - 1].end():m.start()])))
        if roll:
            value = raised(value, percent, max([_decimals(abs(value))]
                                               + [_decimals(abs(n)) for n in rng or ()]))
        values.append(value)
        parts += [stat.raw[at:m.start()], m.group(1), _plain(abs(value))]
        at = m.end()
    if tuple(values) == stat.values:
        return stat
    return replace(stat, text="".join(parts) + stat.raw[at:], values=tuple(values),
                   rolled_values=stat.values)


def _plain(value: float) -> str:
    return f"{value:.6f}".rstrip("0").rstrip(".") if isinstance(value, float) else str(value)


def _quality_raise(mod: Mod, item: Item, rules: ItemText) -> int | None:
    """By how much % this mod is raised: its header's own note; else the item's typed
    quality when one of its header tags is one the quality raises (data/item_text.json
    "typed_quality"); else None: the roll stays, never guessed."""
    if mod.quality_boost is not None:
        return mod.quality_boost
    if item.quality and set(rules.quality_tags.get(item.quality_kind or "", ())) & set(mod.tags):
        return item.quality
    return None


def _apply_quality(item: Item, rules: ItemText) -> None:
    """The values the game shows, and the trade site stores, in every raised mod's lines.
    Only headers carry notes and tags, so a plain or trade-site text, whose numbers may
    already hold the raise, is never touched."""
    for i, mod in enumerate(item.mods):
        percent = _quality_raise(mod, item, rules) if mod.header else None
        if percent:
            item.mods[i] = replace(mod, stats=tuple(raise_line(s, percent, rules)
                                                    for s in mod.stats))


def _mark_unrevealed(item: Item, rules: ItemText) -> None:
    """Which mods aren't revealed yet, by their line alone (`Mod.unrevealed`). The line stays
    the mod's only one, so an item's card shows it as the game does."""
    for i, mod in enumerate(item.mods):
        kind = rules.unrevealed.get(mod.stats[0].raw) if len(mod.stats) == 1 else None
        if kind:
            item.mods[i] = replace(mod, unrevealed=kind)


def _derive(item: Item, base_types: Collection[str] | None, rules: ItemText) -> None:
    """Fields computed from what was parsed: base type, quality, tier, uses, gem level."""
    if "twice_corrupted" in item.flags:   # the copy shows only 'Twice Corrupted'
        item.flags.add("corrupted")
    if item.rarity in EQUIPMENT_RARITIES and not (item.rarity == "Magic" and any(
            m.kind == "prefix" and m.name and item.type_line.startswith(m.name + " ")
            for m in item.mods)):
        # 1.0.10.2: 'Superior Gold Ring' is a Gold Ring (its picker, its search's type);
        # 1.0.11.1: on every rarity, identified or not (a rare's or unique's base line, the
        # name unchanged). A magic line holds its affix names, so the site's list can't
        # judge it here (_longest_base does below), and a prefix named like the word stays
        item.base_type, item.display_prefix = _without_display_prefix(
            item.type_line, rules, None if item.rarity == "Magic" else base_types)
    if item.rarity == "Magic":
        start = item.base_type   # the type line, without the game's prefix word
        base = start
        for mod in item.mods:
            if mod.kind == "prefix" and mod.name and base.startswith(mod.name + " "):
                base = base[len(mod.name) + 1:]
            elif mod.kind == "suffix" and mod.name and base.endswith(" " + mod.name):
                base = base[:-(len(mod.name) + 1)]
        if base_types is not None and base not in base_types:
            found = _longest_base(item.type_line, base_types)
            base, item.base_type_certain = (found, True) if found else (base, False)
        elif base_types is None and base == start and item.mods_of("prefix", "suffix") == []:
            item.base_type_certain = False   # plain copy: affix names unknown
        item.base_type = base
    for prop in item.properties:
        if prop.name.startswith(rules.labels["quality"]) and prop.values:
            item.quality = int(prop.values[0])
            kind = re.search(r"\((.+)\)", prop.name)
            item.quality_kind = kind.group(1) if kind else None
        elif prop.name in rules.waystone_properties and prop.values:
            item.waystone[rules.waystone_properties[prop.name]] = prop.values[0]
        elif prop.name + ": " == rules.labels["gem_level"] and prop.values:
            item.gem_level = int(prop.values[0])
    _apply_quality(item, rules)
    _mark_unrevealed(item, rules)
    if tier := rules.waystone_tier.search(item.base_type):
        item.waystone_tier = int(tier.group(1))
    if item.gem_level is None and (level := rules.level_in_name.search(item.base_type)):
        item.gem_level = int(level.group(1))
    for mod in item.mods_of("implicit"):
        for stat in mod.stats:
            if uses := rules.uses_remaining.search(stat.raw):
                item.uses_remaining = int(uses.group(1))
