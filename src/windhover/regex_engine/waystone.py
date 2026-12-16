"""The waystone builder: rarity, tier, revives, corrupted, property minimums and mods.

Written from docs/regex-engine-spec.md (sections 3.2, 3.7, 3.8 and 6). No Qt, no network.
"""
from __future__ import annotations

import re

from dataclasses import dataclass, field

from ..regex_builder.naming import lead_mods, name_with_kind
from .common import (capitalised, data_date, either, facts, mod_text, own, range_text,
                     split_lines)
from . import cache
from .fixed import (contexts, minimum_term, rarity_options, set_options, shortest_query)
from .lines import (Lines, add_common, add_headers, add_outside, escape, name_guard,
                    shortest_piece)
from .mods import merged, pair, search_pattern, shorten

RARITIES = ("Normal", "Magic", "Rare")


@dataclass
class Property:
    key: str
    label: str
    short: str
    note: str


@dataclass
class WaystoneMod:
    id: int
    text: str
    raw_text: str
    prefix: bool
    affix: str
    regex: str
    search_regex: str
    tags: tuple = ()
    remaining: tuple = ()
    fixed: str = ""


@dataclass
class Catalogue:
    data_date: str
    properties: list
    mods: list
    max_tier: int = 16
    max_revives: int = 6
    property_max: int = 300
    lines: Lines = field(default=None, repr=False)
    snippets: dict = field(default_factory=dict, repr=False)

    def mod(self, mod_id):
        return self._by_id.get(mod_id)


@dataclass
class Picks:
    tier_min: int = 1
    tier_max: int = 16
    revives_min: int = 0
    revives_max: int = 6
    normal: bool = False
    magic: bool = False
    rare: bool = False
    corrupted: str = "any"
    minimums: dict = field(default_factory=dict)
    round10: bool = False
    wanted: list = field(default_factory=list)
    wanted_mode: str = "any"
    unwanted: list = field(default_factory=list)


def has_value(mod) -> bool:
    return False


def load() -> Catalogue:
    W = facts()["waystone"]
    props = [Property(p["key"], p["label"], p["short"], p.get("note", p["label"]))
             for p in W["properties"]]   # "note": the maintainer's word in the note (v0.37.2)
    mods = []
    for t in own("Waystone.json")["tokens"]:
        o = t.get("options", {})
        regex, search = search_pattern(t["regex"])
        mods.append(WaystoneMod(t["id"], mod_text(t["rawText"]), t["rawText"],
                                bool(o.get("prefix")), o.get("name", ""), regex, search,
                                tuple(o.get("tags", ())), tuple(t.get("remaining", ()))))
    cat = Catalogue(data_date(), props, mods, max_tier=W["tiers"][1], max_revives=W["revives"][1],
                    property_max=W["property_max"])
    cat._by_id = {m.id: m for m in mods}
    cat.lines = _lines(W, mods)
    # kept between runs (cache.py, v0.71.5): the same data and code find the same pieces
    cat.snippets = cache.pieces("waystone", lambda: _snippets(W, cat))
    return cat


def _lines(W, mods) -> Lines:
    c = facts()["common"]
    lines = Lines()
    add_common(lines)
    lines.add(c["class_line"].format(item_class=W["item_class"]), "class")
    lines.add(W["footer"], "footer")
    lo, hi = W["tiers"]
    prefixes = [m.affix for m in mods if m.prefix and m.affix]
    suffixes = [m.affix for m in mods if not m.prefix and m.affix]
    for tier in range(lo, hi + 1):
        base = W["base"].format(tier=tier)
        lines.add(base, "base")
        for p in prefixes:
            lines.add(f"{p} {base}", "base")
        for s in suffixes:
            lines.add(f"{base} {s}", "base")
        for p, s in zip(prefixes, suffixes):
            lines.add(f"{p} {base} {s}", "base")
    aug = c["augmented"]
    rlo, rhi = W["revives"]
    for n in range(rlo, rhi + 1):
        for a in ("", aug):
            lines.add(W["revives_line"].format(revives=n) + a, "revives")
    for p in W["properties"]:
        for v in (1, 5, 9, 10, 11, 19, 20, 55, 99, 100, 105, 199, 200, W["property_max"]):
            for a in ("", aug):
                lines.add(W["property_line"].format(label=p["label"], value=v) + a,
                          "prop:" + p["key"])
    for m in mods:
        for line in split_lines(m.raw_text):
            lines.add_template(line)
    add_headers(lines, prefixes, suffixes)
    add_outside(lines)
    name = re.compile(re.escape(W["base"].split("{")[0]) + r"\d+\)", re.I)
    for line in list(lines.out_key_of):     # waystone names in real copies are own lines
        if name.search(line) and not line.startswith("{"):
            lines.add(line, "base")
    return lines


def _snippets(W, cat: Catalogue) -> dict:
    lines = cat.lines
    s = {}
    base_lines = lines.lines_of({"base"})
    s["tier"] = contexts(W["base"].split("{")[0], lines, {"base"}, base_lines)
    rev = W["revives_line"].split("{")[0]
    s["revives"] = contexts(rev, lines, {"revives"}, lines.lines_of({"revives"}))
    for name, before in (("tier", W["base"].split("{")[0]), ("revives", rev)):
        low = before.lower()
        s[name + ":more"] = [escape(low[i:]) for i in range(len(low)) if low[i:].strip()]
    corrupted = facts()["common"]["corrupted_line"]
    s["corrupted"] = shortest_piece([corrupted], [corrupted], lines, {"corrupted"})
    for p in W["properties"]:
        key = "prop:" + p["key"]
        own_lines = lines.lines_of({key})
        before = W["property_line"].split("{value}")[0].format(label=p["label"])
        s[key] = contexts(before, lines, {key}, own_lines, label=p["label"])
        s["has:" + p["key"]] = shortest_piece([before], own_lines, lines, {key})
    return s


def _checker(cat: Catalogue, key: str, number: str):
    """check(regex, values) for fixed.set_options: on the lines of this key the regex finds
    exactly those whose number (the group of `number`) is one of values, and it finds no
    line of another key."""
    own = [(line, int(re.search(number, line, re.I).group(1)))
           for line in cat.lines.lines_of({key})]

    def check(regex: str, values) -> bool:
        pattern = re.compile(regex, re.I)
        if any(bool(pattern.search(line)) != (v in values) for line, v in own):
            return False
        return cat.lines.clear_of(regex, {key})
    return check


def _effective(minimum: int, round10: bool) -> int:
    return minimum // 10 * 10 if round10 else minimum


def build(picks: Picks, catalogue: Catalogue) -> str:
    cat, s = catalogue, catalogue.snippets
    terms, excluded, choices = [], [], []
    ticked = [r for r, on in zip(RARITIES, (picks.normal, picks.magic, picks.rare)) if on]
    opts = rarity_options(ticked, RARITIES, cat.lines)
    if opts:
        choices.append([[o] for o in opts])
    lo, hi = max(1, picks.tier_min), min(cat.max_tier, picks.tier_max)
    if (lo, hi) != (1, cat.max_tier):
        opts = set_options(s["tier"], range(lo, hi + 1), range(1, cat.max_tier + 1), r"\)",
                           s["tier:more"], _checker(cat, "base", r"\(tier (\d+)\)"))
        if opts:
            choices.append([[o] for o in opts])
        else:
            terms.append(s["tier"][0] + "0")    # an empty range: nothing matches
    lo, hi = max(0, picks.revives_min), min(cat.max_revives, picks.revives_max)
    if (lo, hi) != (0, cat.max_revives):
        opts = set_options(s["revives"], range(lo, hi + 1), range(0, cat.max_revives + 1), "",
                           s["revives:more"], _checker(cat, "revives", r": (\d+)"))
        if opts:
            choices.append([[o] for o in opts])
        else:
            terms.append(s["revives"][0] + "9")
    if picks.corrupted == "yes":
        terms.append(s["corrupted"])
    elif picks.corrupted == "no":
        excluded.append(s["corrupted"])
    for p in cat.properties:
        minimum = picks.minimums.get(p.key, 0) or 0
        if minimum <= 0:
            continue
        n = _effective(minimum, picks.round10)
        if n <= 0:
            terms.append(s["has:" + p.key])
        else:
            terms.append(min((minimum_term(x, n, lo=1, hi=cat.property_max)
                              for x in s["prop:" + p.key]),
                             key=lambda t: (len(t) + (2 if " " in t else 0), t)))
    by_id = cat._by_id
    wanted = [by_id[i] for i in picks.wanted if i in by_id]
    unwanted = [by_id[i] for i in picks.unwanted if i in by_id]
    _shorten(cat, wanted + unwanted)
    if wanted:
        if picks.wanted_mode == "all":
            terms += [m.search_regex for m in wanted]
        else:
            terms.append(either(merged([pair(m) for m in wanted])))
    if unwanted:
        own = merged([pair(m) for m in unwanted])
        if any(" " in x for x in excluded):     # quoted anyway: the shortest ones
            own = [m.search_regex for m in unwanted]
        excluded += own
    return shortest_query(terms, excluded, choices)


def _shorten(cat: Catalogue, mods) -> None:
    """The picked mods' own shortest pieces, found once (mods.shorten)."""
    shorten(cat.mods, cat.lines, lambda m: [split_lines(m.raw_text)],
            lambda m: (m.text, m.prefix), only=mods, guard=name_guard())


def describe(picks: Picks, catalogue: Catalogue) -> tuple[str, str]:
    cat = catalogue
    by_id = cat._by_id
    wanted = [by_id[i] for i in picks.wanted if i in by_id]
    unwanted = [by_id[i] for i in picks.unwanted if i in by_id]
    lead, note = [], []
    lo, hi = max(1, picks.tier_min), min(cat.max_tier, picks.tier_max)
    if (lo, hi) != (1, cat.max_tier):
        lead.append("T" + range_text(lo, hi))
        note.append("Tier " + range_text(lo, hi))
    ticked = [r.lower() for r, on in zip(RARITIES, (picks.normal, picks.magic, picks.rare)) if on]
    if 0 < len(ticked) < 3:
        note.append(" or ".join(ticked))
    rlo, rhi = max(0, picks.revives_min), min(cat.max_revives, picks.revives_max)
    if (rlo, rhi) != (0, cat.max_revives):
        note.append("revives " + range_text(rlo, rhi))
    if picks.corrupted == "yes":
        lead.append("corrupted")
        note.append("corrupted")
    elif picks.corrupted == "no":
        lead.append("uncorrupted")
        note.append("not corrupted")
    for p in cat.properties:
        minimum = picks.minimums.get(p.key, 0) or 0
        if minimum > 0:
            n = _effective(minimum, picks.round10)
            note.append(f"{p.note} ≥ {n} %" if n > 0 else f"has {p.note}")
    if wanted:
        mode = "all" if picks.wanted_mode == "all" else "any"
        from .common import mods_note
        note.append(mods_note([m.text for m in wanted], mode))
        lead.append(lead_mods([m.text for m in wanted]))
    if unwanted:
        note.append("none of: " + ", ".join(m.text for m in unwanted))
    return (name_with_kind(" · ".join(x for x in lead if x), "Waystone"),
            capitalised("; ".join(note)))
