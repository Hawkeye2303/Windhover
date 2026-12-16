"""A saved regex's builder picks, worked out from the regex itself with our own engine
(v0.71.6, the maintainer's prompt of 2026-12-10: entries saved before v0.60.0 stored no picks,
so they had no "Open in builder").

Each search term of the saved regex (`search.split_terms`) is tried against the lines our
engine knows for a builder kind: the tier, revives, rarity and corrupted lines, each
waystone property and each tablet's uses at every value they can show, each tablet
type's lines, and every mod's lines (a mod with a minimum at every roll it can have, in
the ranged form the game's search sees, "2(1-2)"). What a term finds says what it is: a
tier range, a minimum of at least N, a wanted mod, an excluded one (a "!" term). From
that the picks follow; the few choices the lines can't tell apart (want any or all,
"round to 10s") are each tried.

**Never guessed:** picks are only offered when our engine, given them, writes the saved
regex again term for term (`same_terms`: the same terms in the same order; only the
spaces between terms may differ). Otherwise `Rebuilt.reason` says why: a term that finds
nothing or several kinds of lines, a range with gaps, or what the builder would write
instead. Items aren't worked out (their class, base and affix names would have to be
searched for): the reason says so. No Qt, no network, nothing saved here.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from itertools import product

from . import engines
from .search import split_terms

NEUTRAL, WANT, EXCLUDE = 0, 1, 2
"""As the builders' mod rows (ui/pages/regex_builder.py)."""
TABS = ("waystone", "tablet", "relic")
KIND_TAB = {"Waystone": "waystone", "Tablet": "tablet", "Relic": "relic", "Item": "item"}
TAB_LABEL = {"waystone": "Waystones", "tablet": "Tablets", "relic": "Relics",
             "item": "Items"}


@dataclass
class Rebuilt:
    """The outcome for one saved regex."""
    tab: str = ""
    state: dict | None = None
    """The builder state to store (BuilderPage.state's format) when the engine writes the
    saved regex again from it; None otherwise."""
    reason: str = ""
    """Why there is no state (empty when there is one)."""
    written: str = ""
    """What the builder writes for the picks found (when picks were found)."""
    picks: str = ""
    """The picks found, in a few words."""


def same_terms(a: str, b: str) -> bool:
    """The same search terms in the same order (only the spaces between them may differ)."""
    try:
        return split_terms(a) == split_terms(b)
    except ValueError:
        return False


@dataclass
class _Found:
    """What the terms say, for one kind."""
    options: dict = field(default_factory=dict)
    wanted: list = field(default_factory=list)
    unwanted: list = field(default_factory=list)
    values: dict = field(default_factory=dict)
    words: list = field(default_factory=list)


def _finder(regex: str):
    try:
        pattern = re.compile(regex, re.I)
    except re.error:
        return None
    return lambda line: bool(pattern.search(line))


def _alternatives(regex: str) -> list[str]:
    """A term's top-level "a|b|c" parts (one part when it has none)."""
    parts, depth, start, i = [], 0, 0, 0
    while i < len(regex):
        c = regex[i]
        if c == "\\":
            i += 2
            continue
        if c in "([":
            depth += 1
        elif c in ")]":
            depth -= 1
        elif c == "|" and depth == 0:
            parts.append(regex[start:i])
            start = i + 1
        i += 1
    parts.append(regex[start:])
    return parts


def _in_term_order(body: str, mods: list[int], fams: dict) -> list[int]:
    """The mods a term finds, in the order of its "a|b" parts (the order they were picked
    in: the engine writes them so); a mod no single part finds goes last."""
    order = []
    for part in _alternatives(body):
        finds = _finder(part)
        if finds is None:
            continue
        for mod_id in mods:
            if mod_id not in order and any(finds(line) for line, _v in
                                           fams[f"mod:{mod_id}"]):
                order.append(mod_id)
    return order + [m for m in mods if m not in order]


def _range_of(values, allowed) -> tuple[int, int] | None:
    """The values as one unbroken range of `allowed` (None when there are gaps)."""
    chosen = sorted(set(values))
    if not chosen:
        return None
    order = list(allowed)
    lo, hi = order.index(chosen[0]), order.index(chosen[-1])
    return (chosen[0], chosen[-1]) if order[lo:hi + 1] == chosen else None


def _at_least(values, allowed) -> int | None:
    """The values as "N or more" of `allowed` (None otherwise)."""
    chosen = sorted(set(values))
    if not chosen:
        return None
    rest = [v for v in allowed if v >= chosen[0]]
    return chosen[0] if chosen == rest else None


# ---- the families of lines a term can find ------------------------------------------------

def _mod_lines(engine, mod) -> list[tuple[str, int | None]]:
    """(line, value or None) of a mod: every line at each roll it can show in both forms;
    for a mod with a minimum, its value line at every whole value of its range."""
    from ..regex_engine.common import Template, split_lines
    out = []
    has_value = engine.has_value(mod)
    lo_hi = getattr(mod, "value_range", None) if has_value else None
    value_keys = {v.key: v.slot for v in (getattr(mod, "value_lines", None) or [])}
    raw = getattr(mod, "raw_text", None)
    texts = split_lines(raw) if raw else [line for line in getattr(mod, "lines", [])]
    for text in texts:
        t = Template(text)
        if lo_hi is not None and t.key in value_keys and t.slots:
            slot = value_keys[t.key]
            lo, hi = int(lo_hi[0]), int(lo_hi[1])
            for v in range(lo, hi + 1):
                row = [s.samples()[min(1, len(s.samples()) - 1)] for s in t.slots]
                row[slot] = str(v)
                out.append((t.render(row, True), v))
            continue
        rows = [[s.samples()[min(i, len(s.samples()) - 1)] for s in t.slots]
                for i in range(3)] if t.slots else [[]]
        for row in rows:
            out.append((t.render(row, True), None))
            out.append((t.render(row, False), None))
    return out


def _families(tab: str, engine, cat) -> list[tuple[str, list[tuple[str, int | None]]]]:
    """(family, [(line, value)]) of everything a term can say for this kind."""
    from ..regex_engine.common import facts
    c = facts()["common"]
    fams = []
    if tab in ("waystone", "tablet"):
        for r in ("Normal", "Magic", "Rare"):
            fams.append((f"rarity:{r.lower()}", [(c["rarity_line"].format(rarity=r), None)]))
    if tab == "waystone":
        W = facts()["waystone"]
        fams.append(("corrupted", [(c["corrupted_line"], None)]))
        fams.append(("tier", [(W["base"].format(tier=t), t)
                              for t in range(1, cat.max_tier + 1)]))
        aug = c["augmented"]
        fams.append(("revives", [(W["revives_line"].format(revives=n) + a, n)
                                 for n in range(0, cat.max_revives + 1) for a in ("", aug)]))
        for p in cat.properties:
            fams.append((f"min.{p.key}", [(W["property_line"].format(label=p.label, value=v)
                                           + a, v)
                                          for v in range(0, cat.property_max + 1)
                                          for a in ("", aug)]))
    if tab == "tablet":
        T = facts()["tablet"]
        for t in cat.types:
            fams.append((f"type.{t.key}", [(t.base, None), (t.implicit, None)]))
        fams.append(("uses", [(T["uses_line_one"] if n == 1 else
                               T["uses_line"].format(uses=n), n)
                              for n in range(1, cat.max_uses + 1)]))
    for mod in cat.mods:
        fams.append((f"mod:{mod.id}", _mod_lines(engine, mod)))
    return fams


def _read_terms(tab: str, engine, cat, regex: str) -> _Found | str:
    """What each term says, or why a term can't be read."""
    try:
        terms = split_terms(regex)
    except ValueError:
        return "Its quotes aren't closed."
    if not terms:
        return "It is empty."
    fams = _families(tab, engine, cat)
    found = _Found()
    tiers, revives = set(range(1, getattr(cat, "max_tier", 0) + 1)), \
        set(range(0, getattr(cat, "max_revives", -1) + 1))
    rarity: set | None = None
    types: set = set()
    by_id = {m.id: m for m in cat.mods}
    # "!a|b" leaves out a and b alike: each part is read as its own "!" term.
    terms = [(negated, part) for negated, body in terms
             for part in (_alternatives(body) if negated else [body])]
    for negated, body in terms:
        finds = _finder(body)
        shown = ("!" if negated else "") + body
        if finds is None:
            return f"The term “{shown}” isn't a regex our engine can read."
        hits: dict[str, list] = {}
        for name, lines in fams:
            got = [v for line, v in lines if finds(line)]
            if got:
                hits[name] = got
        if not hits:
            return f"The term “{shown}” finds no line the {TAB_LABEL[tab]} builder knows."
        kinds = {name.split(":")[0].split(".")[0] if not name.startswith("min.")
                 else name for name in hits}
        mods = [int(n.split(":")[1]) for n in hits if n.startswith("mod:")]
        if mods and len(kinds) > 1:
            return f"The term “{shown}” finds mods and other lines at once."
        if len(kinds) > 1 and not all(k.startswith("rarity") for k in kinds) \
                and not all(k.startswith("type") for k in kinds):
            return f"The term “{shown}” finds several kinds of lines at once."
        if mods:
            for mod_id in _in_term_order(body, mods, dict(fams)):
                mod = by_id[mod_id]
                values = [v for v in hits[f"mod:{mod_id}"] if v is not None]
                if values and not negated:
                    allowed = range(int(mod.value_range[0]), int(mod.value_range[1]) + 1)
                    least = _at_least(values, allowed)
                    if least is None:
                        return (f"The term “{shown}” finds “{mod.text}” only at some "
                                "rolls, not at one minimum and above.")
                    if least > allowed[0]:
                        found.values[mod_id] = least
                (found.unwanted if negated else found.wanted).append(mod_id)
            continue
        name = next(iter(hits))
        if name == "tier" or name == "revives":
            got = set(hits[name])
            allowed = tiers if name == "tier" else revives
            chosen = (allowed - got) if negated else got
            if name == "tier":
                tiers &= chosen
            else:
                revives &= chosen
            continue
        if name == "corrupted":
            found.options["corrupted"] = "no" if negated else "yes"
            continue
        if name.startswith("rarity"):
            got = {n.split(":")[1] for n in hits}
            chosen = ({"normal", "magic", "rare"} - got) if negated else got
            rarity = chosen if rarity is None else rarity & chosen
            continue
        if name.startswith("type"):
            if negated:
                return f"The term “{shown}” leaves tablet types out: the builder only picks them."
            types |= {n.split(".", 1)[1] for n in hits}
            continue
        if name.startswith("min.") or name == "uses":
            allowed = sorted({v for line, v in dict(fams)[name]})
            got = sorted(set(allowed) - set(hits[name])) if negated else hits[name]
            least = _at_least(got, allowed)
            if least is None:
                return f"The term “{shown}” finds some values, not one minimum and above."
            found.options["uses" if name == "uses" else name] = least
            continue
        return f"The term “{shown}” finds lines the builder doesn't set."
    if tab == "waystone":
        for key, values, allowed in (("tier", tiers, range(1, cat.max_tier + 1)),
                                     ("revives", revives, range(0, cat.max_revives + 1))):
            span = _range_of(values, allowed)
            if span is None:
                return (f"Its {key} terms leave no {key}." if not values else
                        f"Its {key} terms find {key}s with gaps between them.")
            found.options[f"{key}_min"], found.options[f"{key}_max"] = span
    if rarity is not None:
        for r in ("normal", "magic", "rare"):
            found.options[f"rarity.{r}"] = r in rarity
    for t in types:
        found.options[f"type.{t}"] = True
    return found


# ---- picks, states and the check ----------------------------------------------------------

def _picks(tab: str, engine, found: _Found, match: str, round10: bool):
    o = found.options
    if tab == "waystone":
        return engine.Picks(
            tier_min=o.get("tier_min", 1), tier_max=o.get("tier_max", 16),
            revives_min=o.get("revives_min", 0), revives_max=o.get("revives_max", 6),
            normal=o.get("rarity.normal", False), magic=o.get("rarity.magic", False),
            rare=o.get("rarity.rare", False), corrupted=o.get("corrupted", "any"),
            minimums={k[4:]: v for k, v in o.items() if k.startswith("min.") and v > 0},
            round10=round10, wanted=list(found.wanted), wanted_mode=match,
            unwanted=list(found.unwanted))
    if tab == "tablet":
        return engine.Picks(
            normal=o.get("rarity.normal", False), magic=o.get("rarity.magic", False),
            rare=o.get("rarity.rare", False),
            types=[k[5:] for k, v in o.items() if k.startswith("type.") and v],
            uses_min=o.get("uses", 0), round10=round10, wanted=list(found.wanted),
            match=match, unwanted=list(found.unwanted), values=dict(found.values))
    return engine.Picks(wanted=list(found.wanted), match=match,
                        unwanted=list(found.unwanted), values=dict(found.values))


def _state(found: _Found, match: str, round10: bool, tab: str) -> dict:
    options = {k: v for k, v in found.options.items()}
    if tab in ("waystone", "tablet"):
        options["round10"] = round10
    mods = [[m, WANT, found.values.get(m)] for m in found.wanted]
    mods += [[m, EXCLUDE, None] for m in found.unwanted]
    return {"options": options, "match": match, "mods": mods}


MATCHES = {"waystone": ("any", "all"), "tablet": ("any", "all"), "relic": ("any", "both")}


def _summary(tab: str, found: _Found, cat) -> str:
    o, parts = found.options, []
    if "tier_min" in o and (o["tier_min"], o["tier_max"]) != (1, cat.max_tier):
        parts.append(f"tier {o['tier_min']}–{o['tier_max']}")
    if "revives_min" in o and (o["revives_min"], o["revives_max"]) != (0, cat.max_revives):
        parts.append(f"revives {o['revives_min']}–{o['revives_max']}")
    if o.get("corrupted") in ("yes", "no"):
        parts.append("corrupted" if o["corrupted"] == "yes" else "not corrupted")
    labels = {p.key: p.label for p in getattr(cat, "properties", [])}
    for k, v in o.items():
        if k.startswith("min."):
            parts.append(f"{labels.get(k[4:], k[4:])} ≥ {v} %")
    if o.get("uses"):
        parts.append(f"{o['uses']}+ uses")
    by_id = {m.id: m for m in cat.mods}
    for m in found.wanted:
        least = found.values.get(m)
        parts.append(by_id[m].text + (f" ≥ {least}" if least else ""))
    for m in found.unwanted:
        parts.append("not " + by_id[m].text)
    return "; ".join(parts)


def rebuild(regex: str, kind: str = "", loaded: dict | None = None) -> Rebuilt:
    """The picks of a saved regex for its builder (`kind` "Waystone", …; empty: each
    builder is tried). `loaded`: tab -> catalogue already loaded (the open builders')."""
    loaded = loaded if loaded is not None else {}
    tab = KIND_TAB.get(kind, "")
    if tab == "item":
        return Rebuilt("item", reason="Item entries aren't worked out from their regex: "
                       "their class, base and affix names would have to be guessed.")
    tabs = (tab,) if tab else TABS
    reasons = []
    best: Rebuilt | None = None
    for t in tabs:
        engine = engines.module(t)
        cat = loaded.get(t) or engine.load()
        found = _read_terms(t, engine, cat, regex)
        if isinstance(found, str):
            reasons.append((t, found))
            continue
        written, wanted_terms = "", len(split_terms(regex))
        for match, round10 in product(MATCHES[t], (False, True)):
            if round10 and t == "relic":
                continue
            text = engine.build(_picks(t, engine, found, match, round10), cat)
            # the note shows the writing nearest the saved one (its number of terms)
            if not written or abs(len(split_terms(text)) - wanted_terms) < \
                    abs(len(split_terms(written)) - wanted_terms):
                written = text
            if same_terms(text, regex):
                return Rebuilt(t, _state(found, match, round10, t), "", text,
                               _summary(t, found, cat))
        best = best or Rebuilt(t, None, "", written, _summary(t, found, cat))
    if best is not None:
        best.reason = (f"The {TAB_LABEL[best.tab]} builder reads it as: {best.picks or 'no picks'}; "
                       f"for these it writes “{best.written}”, not the saved regex. Saving from "
                       "the builder would replace the saved regex with that one, so it isn't "
                       "offered. It was probably made by an earlier version.")
        return best
    if len(reasons) == 1:
        t, why = reasons[0]
        return Rebuilt(t, reason=why)
    return Rebuilt("", reason="None of the builders reads it: " + " ".join(
        f"{TAB_LABEL[t]}: {why}" for t, why in reasons))
