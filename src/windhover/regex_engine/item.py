"""The item builder, one item class at a time: rare mode (mod lines: all, any, or a prefix
and a suffix; minimum values; excluded mods) and magic mode (the name line, magic.py).

Written from docs/regex-engine-spec.md (sections 3.5, 3.6, 3.7, 3.8 and 6). No Qt, no
network.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from functools import cached_property

from ..regex_builder.naming import lead_mods, name_with_kind
from .common import capitalised, data, data_date, facts, mods_note, own, split_lines
from .fixed import shortest_query
from .lines import Lines, add_common, add_headers, outside_lines
from .mods import mod_terms, search_pattern, shorten
from .values import Values, value_lines, value_range

AFFIX_GROUPS = ("prefix", "suffix")


@dataclass
class Tier:
    tier: int          # 1 = best
    name: str          # the affix name ("" when it has none)
    text: str          # the tier's line(s) with its rolls, joined by "|"


class ItemMod:
    """One mod of an item class (a category's mod with all its tiers)."""

    def __init__(self, category: str, entry: dict):
        self.category = category
        self.desc = entry["desc"]
        self.key = f"{category}|{self.desc}"
        self.id = self.key
        self.text = " / ".join(split_lines(self.desc))
        self.regex, self.search_regex = search_pattern(entry["regex"])
        self.fixed = ""
        self.remaining = tuple(entry.get("remaining", ()))
        affixes = entry.get("affixes", [])
        n = len(affixes)
        self.tiers = [Tier(n - i, a.get("desc", ""), a["name"]) for i, a in enumerate(affixes)]

    @property
    def group(self) -> str:
        return self.category if self.category in AFFIX_GROUPS else "other"

    @cached_property
    def tier_lines(self) -> list[list[str]]:
        return [split_lines(t.text) for t in self.tiers] or [split_lines(self.desc)]

    @cached_property
    def value_lines(self):
        return value_lines(self.tier_lines)

    @cached_property
    def value_range(self):
        return value_range(self.tier_lines)


class ItemClass:
    def __init__(self, name: str, mods: list, bases: list, unreleased_bases: set, released: bool):
        self.name = name
        self.mods = mods
        self.bases = bases
        self.unreleased_bases = set(unreleased_bases)
        self.released = released
        self._by_key = {m.key: m for m in mods}

    def shown_bases(self, show_unreleased: bool = False) -> list[str]:
        if show_unreleased:
            return list(self.bases)
        return [b for b in self.bases if b not in self.unreleased_bases]

    def mod(self, key):
        return self._by_key.get(key)

    def affix_names(self, category: str) -> list[str]:
        out = {}
        for m in self.mods:
            if m.category == category:
                for t in m.tiers:
                    if t.name:
                        out.setdefault(t.name, m)
        return list(out)

    @cached_property
    def lines(self) -> Lines:
        """Every line an item of the class can show (for minimum values)."""
        c = facts()["common"]
        lines = Lines()
        add_common(lines)
        lines.add(c["class_line"].format(item_class=self.name), "class")
        for b in self.bases:
            lines.add(b, "base")
        for m in self.mods:
            for tier in m.tier_lines:
                for line in tier:
                    lines.add_template(line)
        add_headers(lines, self.affix_names("prefix"), self.affix_names("suffix"))
        return lines

    @cached_property
    def values(self) -> Values:
        return Values(self.lines)


@dataclass
class Catalogue:
    data_date: str
    rules: dict
    classes: dict

    def class_names(self, show_unreleased: bool = False) -> list[str]:
        return [n for n, c in self.classes.items() if c.released or show_unreleased]


@dataclass
class Picks:
    item_class: str = ""
    base: str = ""
    rarity: str = "rare"
    rare_mode: str = "all"
    wanted: list = field(default_factory=list)
    unwanted: list = field(default_factory=list)
    values: dict = field(default_factory=dict)
    magic_wanted: list = field(default_factory=list)
    magic_unwanted: list = field(default_factory=list)
    only_if_both: bool = False
    match_open_affix: bool = False
    match_similar: bool = False


def has_value(mod) -> bool:
    return getattr(mod, "value_range", None) is not None


def load() -> Catalogue:
    rules = data("regex_item.json")
    removed = set(rules.get("removed_classes", {}).get("names", []))
    unreleased = set(rules.get("unreleased_classes", {}).get("names", []))
    unreleased_bases = rules.get("unreleased_bases", {}).get("by_class", {})
    bases = {e["name"]: [b for b in e["items"] if not b.startswith("[")]
             for e in own("Basetypes.json")}
    classes = {}
    for entry in own("Item.json"):
        name = entry["basetype"]
        if name in removed:
            continue
        mods = [ItemMod(cat["category"], m) for cat in entry["categoryRegex"]
                for m in cat["modifiers"]]
        classes[name] = ItemClass(name, mods, bases.get(name, []),
                                  set(unreleased_bases.get(name, [])), name not in unreleased)
    classes = dict(sorted(classes.items()))
    return Catalogue(data_date(), rules, classes)


def build(picks: Picks, catalogue: Catalogue) -> str:
    cls = catalogue.classes.get(picks.item_class)
    if cls is None:
        return ""
    if picks.rarity == "magic":
        from .magic import build_magic
        return build_magic(picks, cls)
    wanted = [m for m in (cls.mod(k) for k in picks.wanted) if m]
    unwanted = [m for m in (cls.mod(k) for k in picks.unwanted) if m]
    shorten(cls.mods, cls.lines, lambda m: m.tier_lines, lambda m: (m.text, m.group),
            extra=outside_lines(), only=wanted + unwanted)
    mode = {"all": "all", "any": "any"}.get(picks.rare_mode, "groups")
    values = picks.values or {}
    needs_values = any(values.get(m.key) for m in wanted)
    terms, excluded = mod_terms(wanted, unwanted, mode, values,
                                cls.values if needs_values else None,
                                group_of=lambda m: m.group)
    return shortest_query(terms, excluded, [])


def describe(picks: Picks, catalogue: Catalogue) -> tuple[str, str]:
    cls = catalogue.classes.get(picks.item_class)
    if cls is None:
        return "Item", ""
    note = []
    if picks.rarity == "magic":
        base = picks.base or (cls.shown_bases(True)[:1] or [""])[0]
        wanted = [n for _c, n in picks.magic_wanted]
        unwanted = [n for _c, n in picks.magic_unwanted]
        lead = f"Magic {base}" if base else "Magic"
        if wanted:
            lead += " · " + ", ".join(wanted[:2]) + (" (+%d more)" % (len(wanted) - 2)
                                                     if len(wanted) > 2 else "")
            note.append(("any of: " if len(wanted) > 1 else "with ") + ", ".join(wanted))
        if picks.only_if_both:
            note.append("prefix and suffix as wanted")
        if picks.match_open_affix:
            note.append("or an open affix")
        if picks.match_similar:
            note.append("similar bases too")
        if unwanted:
            note.append("none of: " + ", ".join(unwanted))
        if not (wanted or unwanted or picks.match_open_affix):
            return "Item", ""
        return name_with_kind(lead, "Item"), capitalised("; ".join(note))
    wanted = [m for m in (cls.mod(k) for k in picks.wanted) if m]
    unwanted = [m for m in (cls.mod(k) for k in picks.unwanted) if m]
    if not (wanted or unwanted):
        return "Item", ""
    texts = []
    for m in wanted:
        v = (picks.values or {}).get(m.key)
        texts.append(f"{m.text} (≥ {int(v)})" if v and has_value(m) else m.text)
    if texts:
        note.append(mods_note(texts, picks.rare_mode))
    if unwanted:
        note.append("none of: " + ", ".join(m.text for m in unwanted))
    lead = f"Rare {cls.name}"
    if wanted:
        lead += " · " + lead_mods([m.text for m in wanted])
    return name_with_kind(lead, "Item"), capitalised("; ".join(note))
