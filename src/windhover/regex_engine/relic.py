"""The relic builder: mods (any, or a prefix and a suffix), minimum values, excluded mods.

Written from docs/regex-engine-spec.md (sections 3.4, 3.6, 3.7, 3.8 and 6). No Qt, no
network.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..regex_builder.naming import lead_mods, name_with_kind
from .common import capitalised, data_date, facts, mods_note, number_text, own, split_lines
from .fixed import shortest_query
from .lines import Lines, add_common, add_headers, add_outside, name_guard
from .mods import mod_terms, search_pattern, shorten
from .values import Values, value_lines, value_range

# Our data has no affix names for relics: magic names are made with stand-ins.
STAND_IN = ("Abcde's", "of Abcde")


@dataclass
class RelicMod:
    id: int
    text: str
    prefix: bool
    ranges: list
    regex: str
    search_regex: str
    lines: list = field(default_factory=list)       # the mod's line templates (all wordings)
    remaining: tuple = ()
    fixed: str = ""
    value_lines: list | None = None
    value_range: tuple | None = None


@dataclass
class Catalogue:
    data_date: str
    mods: list
    lines: Lines = field(default=None, repr=False)
    values: Values = field(default=None, repr=False)


@dataclass
class Picks:
    wanted: list = field(default_factory=list)
    match: str = "any"
    unwanted: list = field(default_factory=list)
    values: dict = field(default_factory=dict)


def has_value(mod) -> bool:
    return getattr(mod, "value_range", None) is not None


def template(name: str, ranges) -> list[str]:
    """A relic mod's lines with its roll ranges in place of '#' (a range of one value as
    the number)."""
    it = iter(ranges)

    def one(_m):
        lo, hi = next(it, (1, 1))
        return number_text(lo) if float(lo) == float(hi) else f"({number_text(lo)}-{number_text(hi)})"
    return split_lines(re.sub("#", one, name))


def load() -> Catalogue:
    R = facts()["relic"]
    others = R.get("other_wordings", {})
    mods = []
    tiers_of = {}
    for i, e in enumerate(own("Relic.json")):
        regex, search = search_pattern(e["regex"])
        tiers = [template(e["name"], e.get("ranges", []))]
        tiers += [split_lines(w) for w in others.get(e["name"], [])]
        tiers_of[i] = tiers
        mods.append(RelicMod(i, e["name"], e.get("affix") == "PREFIX",
                             [tuple(r) for r in e.get("ranges", [])], regex, search,
                             [line for t in tiers for line in t], tuple(e.get("remaining", ())),
                             "", value_lines(tiers), value_range(tiers)))
    cat = Catalogue(data_date(), mods)
    cat._by_id = {m.id: m for m in mods}
    cat.lines = _lines(R, mods)
    cat._tiers = tiers_of
    cat.values = Values(cat.lines)
    return cat


def _lines(R, mods) -> Lines:
    c = facts()["common"]
    lines = Lines()
    add_common(lines)
    lines.add(c["class_line"].format(item_class=R["item_class"]), "class")
    lines.add(R["footer"], "footer")
    p, s = STAND_IN
    for base in R["bases"]:
        for form in (base, f"{p} {base}", f"{base} {s}", f"{p} {base} {s}"):
            lines.add(form, "base")
    for m in mods:
        for line in m.lines:
            lines.add_template(line)
    add_headers(lines, [p], [s])
    add_outside(lines)
    return lines


def build(picks: Picks, catalogue: Catalogue) -> str:
    cat = catalogue
    by_id = cat._by_id
    wanted = [by_id[i] for i in picks.wanted if i in by_id]
    unwanted = [by_id[i] for i in picks.unwanted if i in by_id]
    shorten(cat.mods, cat.lines, lambda m: cat._tiers[m.id], lambda m: (m.text, m.prefix),
            only=wanted + unwanted, guard=name_guard())
    mode = "groups" if picks.match == "both" else "any"
    terms, excluded = mod_terms(wanted, unwanted, mode, picks.values or {}, cat.values,
                                group_of=lambda m: "prefix" if m.prefix else "suffix")
    return shortest_query(terms, excluded, [])


def describe(picks: Picks, catalogue: Catalogue) -> tuple[str, str]:
    cat = catalogue
    by_id = cat._by_id
    wanted = [by_id[i] for i in picks.wanted if i in by_id]
    unwanted = [by_id[i] for i in picks.unwanted if i in by_id]
    note = []
    texts = []
    for m in wanted:
        v = (picks.values or {}).get(m.id)
        texts.append(f"{m.text} (≥ {int(v)})" if v and has_value(m) else m.text)
    if texts:
        note.append(mods_note(texts, "both" if picks.match == "both" else "any"))
    if unwanted:
        note.append("none of: " + ", ".join(m.text for m in unwanted))
    return (name_with_kind(lead_mods([m.text for m in wanted]), "Relic"),
            capitalised("; ".join(note)))
