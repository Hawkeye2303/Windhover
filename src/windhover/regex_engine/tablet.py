"""The tablet builder: rarity, types, uses remaining, mods with minimum values.

Written from docs/regex-engine-spec.md (sections 3.3, 3.6, 3.7, 3.8 and 6). No Qt, no
network.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..regex_builder.naming import lead_mods, name_with_kind
from .common import (Template, capitalised, data_date, either, facts, mod_text, mods_note, own,
                     split_lines)
from . import cache
from .fixed import rarity_options, set_options, shortest_query
from .lines import (Lines, add_common, add_headers, add_outside, escape, name_guard,
                    shortest_piece)
from .mods import effective, mod_terms, search_pattern, shorten
from .values import Values, value_lines, value_range

RARITIES = ("Normal", "Magic", "Rare", "Unique")
# Our data has no affix names for tablets: magic names are made with stand-ins, so the
# type's piece is found on a magic name line too.
STAND_IN = ("Abcde's", "of Abcde")


@dataclass
class TabletType:
    key: str
    label: str
    base: str
    implicit: str
    tag: str


@dataclass
class TabletMod:
    id: int
    text: str
    raw_text: str
    prefix: bool | None
    ranges: list
    regex: str
    search_regex: str
    tags: tuple = ()
    remaining: tuple = ()
    fixed: str = ""
    value_lines: list | None = None
    value_range: tuple | None = None


@dataclass
class Catalogue:
    data_date: str
    types: list
    mods: list
    max_uses: int = 18
    lines: Lines = field(default=None, repr=False)
    snippets: dict = field(default_factory=dict, repr=False)
    values: Values = field(default=None, repr=False)

    def type_of(self, mod) -> list[TabletType]:
        """The types the mod belongs to, as the objects of `types` (empty: any type)."""
        any_tag = facts()["tablet"]["any_type_tag"]
        if any_tag in mod.tags:
            return []
        return [t for t in self.types if t.tag and t.tag in mod.tags]


@dataclass
class Picks:
    normal: bool = False
    magic: bool = False
    rare: bool = False
    types: list = field(default_factory=list)
    uses_min: int = 0
    round10: bool = False
    wanted: list = field(default_factory=list)
    match: str = "any"
    unwanted: list = field(default_factory=list)
    values: dict = field(default_factory=dict)


def has_value(mod) -> bool:
    return getattr(mod, "value_range", None) is not None


def _ranges(raw: str) -> list:
    out = []
    for line in split_lines(raw):
        for s in Template(line).slots:
            if s.rolls:
                out.append((s.low, s.high))
    return out


def load() -> Catalogue:
    T = facts()["tablet"]
    types = [TabletType(t["key"], t["label"], t["base"], t["implicit"], t["tag"])
             for t in T["types"]]
    mods = []
    for t in own("Tablet.json")["tokens"]:
        o = t.get("options", {})
        regex, search = search_pattern(t["regex"])
        tiers = [split_lines(t["rawText"])]
        mods.append(TabletMod(t["id"], mod_text(t["rawText"]), t["rawText"], o.get("prefix"),
                              _ranges(t["rawText"]), regex, search, tuple(o.get("tags", ())),
                              tuple(t.get("remaining", ())), "", value_lines(tiers),
                              value_range(tiers)))
    cat = Catalogue(data_date(), types, mods, max_uses=T["uses"][1])
    cat._by_id = {m.id: m for m in mods}
    cat.lines = _lines(T, types, mods)
    cat.values = Values(cat.lines)
    # kept between runs (cache.py, v0.71.5): the same data and code find the same pieces
    cat.snippets = cache.pieces("tablet", lambda: _snippets(T, cat))
    return cat


def _lines(T, types, mods) -> Lines:
    c = facts()["common"]
    lines = Lines()
    add_common(lines)
    lines.add(c["class_line"].format(item_class=T["item_class"]), "class")
    lines.add(T["footer"], "footer")
    p, s = STAND_IN
    for t in types:
        key = "type:" + t.key
        for form in (t.base, f"{p} {t.base}", f"{t.base} {s}", f"{p} {t.base} {s}"):
            lines.add(form, key)
        lines.add(t.implicit, key)
        lines.add(t.implicit + c["unscalable"], key)
    lo, hi = T["uses"]
    for n in range(lo, hi + 1):
        lines.add(T["uses_line_one"] if n == 1 else T["uses_line"].format(uses=n), "uses")
    for m in mods:
        for line in split_lines(m.raw_text):
            lines.add_template(line)
    add_headers(lines, [p], [s])
    add_outside(lines)
    bases = [(t.base.lower(), "type:" + t.key) for t in types]
    for line in list(lines.out_key_of):     # tablet names in real copies are their type's
        if not line.startswith("{"):
            low = line.lower()      # once per line (1.0.0.40: 388,000 lower() calls before)
            for base, key in bases:
                if base in low:
                    lines.add(line, key)
                    break
    return lines


def _snippets(T, cat: Catalogue) -> dict:
    lines = cat.lines
    s = {}
    p, x = STAND_IN
    for t in cat.types:
        key = "type:" + t.key
        found = []
        for forms in ([t.base, f"{p} {t.base}", f"{t.base} {x}", f"{p} {t.base} {x}"],
                      [t.implicit]):
            piece = shortest_piece([forms[0]], forms, lines, {key})
            if piece:
                found.append(piece)
        s[key] = min(found, key=len)
    # uses: "10 uses remaining" / "1 use remaining": the number starts the line
    word = T["uses_line"].split("{uses}")[1]
    one = T["uses_line_one"].split("1", 1)[1]
    common = ""
    for a, b in zip(word, one):
        if a != b:
            break
        common += a
    uses_lines = lines.lines_of({"uses"})
    s["uses"] = None
    for n in range(2, len(common) + 1):
        y = escape(common[:n].lower())
        if lines.clear_of(r"^\d" + y, {"uses"}) and all(
                re.search(r"^\d+" + y, u, re.I) for u in uses_lines):
            s["uses"] = y
            break
    return s


def build(picks: Picks, catalogue: Catalogue) -> str:
    cat, s = catalogue, catalogue.snippets
    terms, excluded, choices = [], [], []
    ticked = [r for r, on in zip(RARITIES, (picks.normal, picks.magic, picks.rare)) if on]
    if 0 < len(ticked) < 3:
        opts = rarity_options(ticked, RARITIES, cat.lines)
        if opts:
            choices.append([[o] for o in opts])
    keys = [t.key for t in cat.types]
    ticked_types = [k for k in keys if k in set(picks.types)]
    if ticked_types and len(ticked_types) < len(keys):
        pos = either(s["type:" + k] for k in ticked_types)
        neg = either(s["type:" + k] for k in keys if k not in ticked_types)
        choices.append([[(pos, False)], [(neg, True)]])
    n = int(picks.uses_min or 0)
    if n > 1 and s.get("uses"):
        domain = range(1, cat.max_uses + 1)
        opts = set_options(["^"], range(n, cat.max_uses + 1), domain, "")
        opts = [(r + s["uses"] if not r.endswith(s["uses"]) else r, neg) for r, neg in opts]
        if opts:
            choices.append([[o] for o in opts])
        else:
            terms.append("^99" + s["uses"])
    by_id = cat._by_id
    wanted = [by_id[i] for i in picks.wanted if i in by_id]
    unwanted = [by_id[i] for i in picks.unwanted if i in by_id]
    shorten(cat.mods, cat.lines, lambda m: [split_lines(m.raw_text)],
            lambda m: (m.text, m.prefix), only=wanted + unwanted, guard=name_guard())
    t, e = mod_terms(wanted, unwanted, "all" if picks.match == "all" else "any",
                     picks.values or {}, cat.values, picks.round10)
    return shortest_query(terms + t, excluded + e, choices)


def describe(picks: Picks, catalogue: Catalogue) -> tuple[str, str]:
    cat = catalogue
    by_id = cat._by_id
    wanted = [by_id[i] for i in picks.wanted if i in by_id]
    unwanted = [by_id[i] for i in picks.unwanted if i in by_id]
    labels = {t.key: t.label for t in cat.types}
    types = [labels[k] for k in labels if k in set(picks.types)]
    if len(types) == len(labels):
        types = []
    lead, note = [], []
    if types:
        lead.append(" + ".join(types[:2]) + (" …" if len(types) > 2 else ""))
    ticked = [r.lower() for r, on in zip(RARITIES, (picks.normal, picks.magic, picks.rare)) if on]
    if 0 < len(ticked) < 3:
        note.append(" or ".join(ticked))
    if types:
        note.append(" or ".join(types))
    if int(picks.uses_min or 0) > 1:
        note.append(f"uses ≥ {int(picks.uses_min)}")
    texts = [_with_value(m, picks) for m in wanted]
    if texts:
        note.append(mods_note(texts, "all" if picks.match == "all" else "any"))
        lead.append(lead_mods([m.text for m in wanted]))
    if unwanted:
        note.append("none of: " + ", ".join(m.text for m in unwanted))
    return (name_with_kind(" · ".join(x for x in lead if x), "Tablet"),
            capitalised("; ".join(note)))


def _with_value(mod, picks) -> str:
    v = (picks.values or {}).get(mod.id)
    if v and has_value(mod):
        return f"{mod.text} (≥ {effective(v, picks.round10)})"
    return mod.text
