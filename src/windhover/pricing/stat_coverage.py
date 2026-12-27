"""Offline coverage audit of the item line -> trade stat matching (tools/trade_stat_coverage.py).

Two directions, both through the real item parser (items/parser.py) and the real matcher
(pricing/stat_match.py), never a request:

a) game -> site: every mod text in the bundled regex data (tablets, waystones, relics and
   the item classes, released classes first) and every line of our item copies, as the
   advanced copy writes them: the lowest and the highest roll, a roll of 1 where the range
   allows it (also in the singular wording the game uses for one: "1 Vaal Relic"), a
   "reduced" / negative form, each line of a multi-line mod;
b) site -> game: every stat of the downloaded /data/stats a copied item can have, filled
   with numbers and matched back: it must give its own id, or a known equivalent (the same
   stat in another group, or a count group that contains it).

Failures are grouped by cause (`diagnose`). The causes are found with looser comparisons
than the matcher may use: they explain a failure, they never make a match.
Pure: no Qt, no network.
"""
import difflib
import json
import re
from collections import Counter
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from ..items import parse_item
from ..items.parser import ItemParseError, default_rules, parse_stat_line
from .stat_match import LOCAL, StatMatch, TradeStats, singular_forms

RANGE = re.compile(r"\((-?\d+(?:\.\d+)?)-(-?\d+(?:\.\d+)?)\)")
SITE_GROUPS = {"explicit": ("prefix", None), "implicit": ("implicit", None),
               "enchant": ("enchant", None), "rune": ("rune", None),
               "sanctum": ("prefix", "Relics")}
"""/data/stats groups a copied item's lines can be in -> (mod kind, item class) to match
with. Left out: pseudo (computed), fractured / crafted / desecrated (the same stats as
explicit: a fractured line is searched as explicit), skill (granted skills, not mod lines),
and the sanctum group's trial effects (ids without 'stat_': never on an item)."""
CAUSES = ("parser", "wording", "singular/plural", "fixed number", "combined lines",
          "wrong stat group", "ambiguous text", "no such stat")


@dataclass(frozen=True)
class GameLine:
    source: str
    """'tablet', 'waystone', 'relic', 'item:<class>', 'sample:<file>'."""
    item_class: str | None
    kind: str
    line: str
    """As the advanced copy writes it, e.g. '6(5-7)% increased Pack Size in Map'."""
    form: str = "low"
    """low, high, one (a roll of 1), one-singular, reduced, sample."""
    released: bool = True
    before: tuple[str, ...] = ()
    after: tuple[str, ...] = ()
    """The mod's other lines: a site stat can span several (TradeStats.mod_lines)."""

    @property
    def next_line(self) -> str | None:
        return self.after[0] if self.after else None


@dataclass
class LineResult:
    line: GameLine
    template: str
    match: StatMatch | None
    cause: str = ""
    detail: str = ""

    @property
    def ok(self) -> bool:
        return self.match is not None


@dataclass
class SiteResult:
    group: str
    id: str
    text: str
    line: str
    match: StatMatch | None
    ok: bool
    cause: str = ""
    detail: str = ""


@dataclass
class Report:
    game: list[LineResult] = field(default_factory=list)
    site: list[SiteResult] = field(default_factory=list)

    def game_counts(self) -> dict[str, tuple[int, int]]:
        """source kind ('tablet', 'item', ...) -> (distinct templates matched, all)."""
        seen: dict[str, dict[tuple, bool]] = {}
        for r in self.game:
            kind = r.line.source.split(":", 1)[0]
            key = (r.line.item_class, r.line.kind, r.template)
            bucket = seen.setdefault(kind, {})
            bucket[key] = bucket.get(key, False) or r.ok
        return {k: (sum(v.values()), len(v)) for k, v in seen.items()}


def match_ids(match: StatMatch | None) -> tuple[str, ...]:
    if match is None:
        return ()
    return tuple(getattr(match, "ids", ()) or (match.id,))


# ---- game -> site ----

def _fill(text: str, pick) -> str:
    """'(5-7)% increased X' -> '6(5-7)% increased X' with pick(low, high) as the roll."""
    def one(m: re.Match) -> str:
        low, high = float(m.group(1)), float(m.group(2))
        value = pick(low, high)
        shown = int(value) if float(value).is_integer() else value
        return f"{shown}{m.group(0)}"
    return RANGE.sub(one, text)


def singular_after_number(line: str) -> str | None:
    """'Expeditions contain 1(1-2) Vaal Relics in Map' -> '... 1(1-2) Vaal Relic in Map':
    the game's wording for a count of one (seen: 'Expeditions contain 1 Vaal Relic in Map'
    where the data writes '(1-2) Vaal Relics'). None when no word after the 1 is plural."""
    if len(RANGE.findall(line)) != 1:
        return None   # only a line with one number: '1 to 3 Physical Thorns' stays plural
    m = re.search(r"(?<![\d.])1(\([^)]*\))? ", line)
    if not m:
        return None
    rest = line[m.end():].split(" ")
    for i, word in enumerate(rest[:4]):
        forms = singular_forms(word)
        if forms:
            rest[i] = forms[0]
            if i + 1 < len(rest) and rest[i + 1] in ("are", "have"):
                rest[i + 1] = {"are": "is", "have": "has"}[rest[i + 1]]
            return line[:m.end()] + " ".join(rest)
    return None


def _reduced(line: str) -> str | None:
    for word, other in (("increased", "reduced"), ("more", "less")):
        if re.search(rf"\b{word}\b", line):
            return re.sub(rf"\b{word}\b", other, line, count=1)
    if line.startswith("+"):
        return "-" + line[1:]
    return None


def roll_forms(text: str) -> Iterator[tuple[str, str]]:
    """The forms of one mod line (the data's text with '(low-high)' ranges) to check."""
    if not RANGE.search(text):
        yield text, "low"
        return
    yield _fill(text, lambda lo, hi: min(lo, hi)), "low"
    yield _fill(text, lambda lo, hi: max(lo, hi)), "high"
    ranges = [(float(a), float(b)) for a, b in RANGE.findall(text)]
    if any(min(a, b) <= 1 <= max(a, b) for a, b in ranges):
        one = _fill(text, lambda lo, hi: 1 if min(lo, hi) <= 1 <= max(lo, hi) else min(lo, hi))
        yield one, "one"
        singular = singular_after_number(one)
        if singular:
            yield singular, "one-singular"
    reduced = _reduced(_fill(text, lambda lo, hi: min(lo, hi)))
    if reduced:
        yield reduced, "reduced"


def _lines_with_rest(lines: list[str]) -> Iterator[tuple[str, dict[str, tuple[str, ...]]]]:
    """Each line of a mod with its other lines, filled with their lowest rolls."""
    filled = tuple(_fill(line, min) for line in lines)
    for i, line in enumerate(lines):
        yield line, {"before": filled[:i], "after": filled[i + 1:]}


def mod_lines() -> Iterator[GameLine]:
    """Every mod of the bundled regex data (data/regex_own/, read through the regex builder's
    catalogues), released item classes first."""
    from ..regex_engine import item, relic, tablet, waystone
    for mod in tablet.load().mods:
        kind = "suffix" if mod.prefix is False else "prefix"
        for line, rest in _lines_with_rest(re.split(r"[|\n]", str(mod.raw_text))):
            for text, form in roll_forms(line):
                yield GameLine("tablet", "Tablet", kind, text, form, **rest)
    for mod in waystone.load().mods:
        kind = "prefix" if mod.prefix else "suffix"
        for line, rest in _lines_with_rest(re.split(r"[|\n]", mod.raw_text)):
            for text, form in roll_forms(line):
                yield GameLine("waystone", "Waystones", kind, text, form, **rest)
    for mod in relic.load().mods:
        ranges = iter(mod.ranges)
        raw = re.sub(r"#", lambda m: "({0:g}-{1:g})".format(*next(ranges, (1, 1))), mod.text)
        kind = "prefix" if mod.prefix else "suffix"
        for line, rest in _lines_with_rest(raw.split("|")):
            for text, form in roll_forms(line):
                yield GameLine("relic", "Relics", kind, text, form, **rest)
    data = item.load()
    kinds = {"prefix": "prefix", "suffix": "suffix", "unique": "unique",
             "corrupted": "corruption_enhancement"}
    classes = sorted(data.classes.values(), key=lambda c: (not c.released, c.name))
    for cls in classes:
        if cls.name in ("Tablet", "Relics"):
            continue   # covered above, with the tablet and relic data
        for mod in cls.mods:
            tiers = sorted(mod.tiers, key=lambda t: t.tier)
            if not tiers:
                continue
            for tier, forms in ((tiers[-1], ("low", "one", "one-singular", "reduced")),
                                (tiers[0], ("high",))):
                lines = tier.text.split("|")
                for line, rest in _lines_with_rest(lines):
                    for text, form in roll_forms(line):
                        if form in forms:
                            yield GameLine(f"item:{cls.name}", cls.name,
                                           kinds.get(mod.category, "prefix"), text, form,
                                           cls.released, **rest)


def sample_lines(paths: Iterable[Path]) -> Iterator[GameLine]:
    """Every mod line of real item copies (advanced or plain)."""
    for path in paths:
        try:
            item = parse_item(path.read_text(encoding="utf-8"))
        except (OSError, ItemParseError, ValueError):
            continue
        for mod in item.mods:
            if mod.unrevealed:
                continue   # counted in a row of its own, not a line with a stat
            raws = [s.raw for s in mod.stats]
            for stat, rest in _lines_with_rest(raws):
                if item.uses_remaining is not None and re.fullmatch(r"\d+ uses? remaining", stat):
                    continue   # the Uses Remaining row
                yield GameLine(f"sample:{path.name}", item.item_class, mod.kind, stat, "sample",
                               **rest)


OTHER_KINDS = {"unique": ("implicit", "corruption_enhancement")}
"""The data files some base implicits and corruption outcomes under 'unique'; a copy shows
them under their real header, so those kinds are tried too."""


def _in_mod(stats: TradeStats, gl: GameLine):
    """The stat line the price window searches for `gl`: itself, or the mod's lines that are
    one stat together."""
    mod = [parse_stat_line(line) for line in (*gl.before, gl.line, *gl.after)]
    at = len(gl.before)
    if len(mod) == 1:
        return mod[0]
    return [line for start, line in stats.mod_lines(mod, gl.kind, gl.item_class) if start <= at][-1]


def check_game(stats: TradeStats, lines: Iterable[GameLine]) -> list[LineResult]:
    out = []
    for gl in lines:
        stat = _in_mod(stats, gl)
        match = stats.match(stat.template, gl.kind, gl.item_class, stat.values)
        if match is None and gl.source.startswith("item:"):
            for kind in OTHER_KINDS.get(gl.kind, ()):
                match = stats.match(stat.template, kind, gl.item_class, stat.values)
                if match is not None:
                    break
        result = LineResult(gl, stat.template, match)
        if match is None:
            result.cause, result.detail = diagnose(stats, stat.template, gl.kind, gl.item_class,
                                                   gl.line, gl.next_line)
        out.append(result)
    return out


# ---- why a line doesn't match (looser than the matcher: explains, never matches) ----

def _site_texts(stats: TradeStats) -> dict[str, dict[str, list[str]]]:
    if not hasattr(stats, "_coverage_texts"):
        texts: dict[str, dict[str, list[str]]] = {}
        for group, entries in stats.by_group.items():
            bucket = texts.setdefault(group, {})
            for text, ids in stats.all_ids(group).items():
                bucket[text] = list(ids)
        stats._coverage_texts = texts
    return stats._coverage_texts


def _numberless(text: str) -> str:
    return re.sub(r"\d+(?:\.\d+)?", "#", text)


def _bare(template: str) -> str:
    return template[1:] if template[:1] in "+-" else template


def diagnose(stats: TradeStats, template: str, kind: str, item_class: str | None,
             line: str = "", next_line: str | None = None) -> tuple[str, str]:
    texts = _site_texts(stats)
    bare = _bare(template)
    own = [g for g in (stats.group_for(kind, item_class), stats.group_for(kind)) if g]
    item_groups = [g for g in ("explicit", "implicit", "enchant", "rune", "sanctum") if g in texts]
    if re.search(r"\d", template):
        return "parser", f"numbers left in the template: {template!r}"
    for g in own:
        found = [t for t in texts.get(g, {}) if _bare(t.split(" (")[0]) == bare
                 or t.removesuffix(LOCAL) == bare]
        ids = {i for t in found for i in texts[g][t]}
        if len(ids) > 1:
            return "ambiguous text", f"{len(ids)} stats: " + ", ".join(sorted(ids))
        if found:
            return "ambiguous text", f"only with a note: {found[0]!r}"
        numberless = [t for t in texts.get(g, {}) if _numberless(t) == bare]
        if numberless:
            return "fixed number", f"site: {numberless[0]!r}"
        words = bare.split(" ")
        for i, word in enumerate(words):
            for single in singular_forms(word):
                variant = " ".join(words[:i] + [single] + words[i + 1:])
                for t in texts.get(g, {}):
                    if _numberless(t) == variant or _numberless(t).replace("an ", "# ") == variant:
                        return "singular/plural", f"site: {t!r}"
        for t in texts.get(g, {}):
            first, _, rest = t.partition("\n")
            if rest and next_line is not None and _bare(first) == bare:
                return "combined lines", f"site: {t!r}"
        for t in texts.get(g, {}):
            if "\n" in t and bare in t:
                return "combined lines", f"site: {t!r}"
            first = _bare(t.split("\n")[0])
            if len(first) > 8 and bare.startswith(first + " #"):   # '…Map 10 uses remaining'
                return "combined lines", f"two lines on one; site: {t.split(chr(10))[0]!r}"
    for g in item_groups:
        if g in own:
            continue
        if bare in texts[g] or bare + LOCAL in texts[g]:
            return "wrong stat group", f"in {g!r}, not in {own!r}"
    pool = [t for g in own for t in texts.get(g, {})]
    close = difflib.get_close_matches(bare, pool, n=1, cutoff=0.9)
    if close:
        return "wording", f"closest site text: {close[0]!r}"
    return "no such stat", ""


# ---- site -> game ----

def _fill_site(text: str) -> str:
    """'# to # Fire Damage' -> '10 to 20 Fire Damage' (each '#' a different number)."""
    numbers = iter((10, 20, 30, 40, 50, 60))
    return re.sub(r"#", lambda m: str(next(numbers, 70)), text)


NOTE = re.compile(r" \(([^()]*)\)$")


def site_lines(stats: TradeStats) -> Iterator[tuple[str, str, str, str, str, str | None]]:
    """(group, id, site text, item line, kind, item class) for every stat a copied item
    can have."""
    note_classes = stats.rules.note_classes
    for group, (kind, cls) in SITE_GROUPS.items():
        for text, ids in stats.all_ids(group).items():
            for stat_id in ids:
                if group == "sanctum" and ".stat_" not in stat_id:
                    continue
                line, item_class = text, cls
                m = NOTE.search(text)
                if m:
                    line = text[:m.start()]
                    note = m.group(1)
                    if note == "Local":
                        item_class = ("Bows" if line in stats.rules.weapon_local_stats
                                      else "Body Armours")
                    elif note_classes.get(note):
                        item_class = note_classes[note][0]
                yield group, stat_id, text, _fill_site(line), kind, item_class


def _same_stat(a: str, b: str) -> bool:
    """explicit.stat_123 and implicit.stat_123 are the same game stat in two groups."""
    return a.partition(".")[2].partition("|")[0] == b.partition(".")[2].partition("|")[0]


def check_site(stats: TradeStats) -> list[SiteResult]:
    out = []
    for group, stat_id, text, line, kind, item_class in site_lines(stats):
        stat = parse_stat_line(line)
        match = stats.match(stat.template, kind, item_class, stat.values)
        ids = match_ids(match)
        ok = stat_id in ids or any(_same_stat(stat_id, i) and i.split(".")[0] == group
                                   for i in ids)
        result = SiteResult(group, stat_id, text, line, match, ok)
        if not ok:
            if match is None:
                result.cause, result.detail = diagnose(stats, stat.template, kind, item_class)
            elif any(_same_stat(stat_id, i) for i in ids):
                result.cause, result.detail = "wrong stat group", f"matched {ids}"
            else:
                result.cause, result.detail = "ambiguous text", f"matched {ids}"
        out.append(result)
    return out


# ---- evidence from saved trade fetches ----

MARKUP = re.compile(r"\[([^\]|]*)\|?([^\]]*)\]")
MOD_LISTS = {"explicitMods": "prefix", "implicitMods": "implicit", "enchantMods": "enchant",
             "runeMods": "rune", "craftedMods": "prefix", "fracturedMods": "prefix",
             "desecratedMods": "prefix", "sanctumMods": "prefix"}
LIST_GROUP = {"explicitMods": "explicit", "implicitMods": "implicit",
              "enchantMods": "enchant", "runeMods": "rune"}
"""The group of a line listed without a 'hash' (its id is then '': not on the site)."""
DOMAIN_GROUP = {"fractured": "explicit", "crafted": "explicit", "desecrated": "explicit"}
"""A fractured / crafted / desecrated line is searched as explicit (CLAUDE.md 4d): the
evidence's own id (fractured.stat_X) is checked against our explicit.stat_X."""


def clean_markup(text: str) -> str:
    """'+33 to [Resistances|Cold Resistance]' -> '+33 to Cold Resistance'."""
    return MARKUP.sub(lambda m: m.group(2) or m.group(1), text)


@dataclass(frozen=True)
class Evidence:
    group: str
    """The /data/stats group of the id as searched (fractured -> explicit)."""
    template: str
    item_class: str | None
    id: str
    source: str
    """The saved fetch file's name (a timestamp)."""
    line: str = ""
    """The line as listed (its numbers matter for fixed-number stats)."""
    values: tuple[float, ...] = ()
    """The listed line's numbers: a listing proves its stat for these values only (a
    count stat seen with 1 says nothing about 2)."""


def evidence_from_fetch(data: dict, source: str, class_of_category=None) -> Iterator[Evidence]:
    """(line template, item class, stat id) pairs from one saved fetch response. A line
    with a 'hash' is the trade site's own proof of which stat that text is; a line without
    one is listed with the id '' (the site doesn't index it)."""
    for entry in data.get("result") or ():
        if not isinstance(entry, dict):
            continue
        item = entry.get("item") or {}
        category = None
        props = item.get("properties") or ()
        if props and isinstance(props[0], dict) and not props[0].get("values"):
            category = clean_markup(str(props[0].get("name", "")))
        item_class = class_of_category(category) if class_of_category else category
        for key in MOD_LISTS:
            for mod in item.get(key) or ():
                if not isinstance(mod, dict) or not mod.get("description"):
                    continue
                if mod.get("hash"):
                    stat_id = str(mod["hash"]).removeprefix("stat.")
                    group, dot, rest = stat_id.partition(".")
                    if not dot:
                        continue
                    group = DOMAIN_GROUP.get(group, group)
                    stat_id = f"{group}.{rest}"
                elif key in LIST_GROUP:   # listed without a stat id: not on the trade site
                    group, stat_id = LIST_GROUP[key], ""
                else:
                    continue
                lines = [part.strip() for part in
                         clean_markup(str(mod["description"])).split("\n") if part.strip()]
                if not lines:
                    continue
                if default_rules().uses_remaining.fullmatch(lines[-1]):
                    lines = lines[:1]   # a tablet's uses: a row of their own
                line = " ".join(lines)   # one stat over several lines (1.0.16.44)
                parsed = parse_stat_line(line)
                yield Evidence(group, parsed.template, item_class, stat_id, source, line,
                               tuple(parsed.values))


def read_evidence(paths: Iterable[Path], class_of_category=None) -> list[Evidence]:
    out = []
    for path in paths:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        out += evidence_from_fetch(data, path.name, class_of_category)
    return out


def class_of_category(category: str | None, rules=None) -> str | None:
    """A fetched item's category line ('Gloves', 'Belt', 'Tablet') -> our item class
    ('Gloves', 'Belts', 'Tablet'), through data/trade_matching.json category_labels."""
    if not category:
        return None
    rules = rules or _rules()
    for cls, label in rules.category_labels.items():
        if label == category:
            return cls
    return category


def _rules():
    from .stat_match import MatchingRules
    if not hasattr(_rules, "cached"):
        _rules.cached = MatchingRules.from_file()
    return _rules.cached


def group_kind(group: str) -> str:
    return {"implicit": "implicit", "enchant": "enchant", "rune": "rune"}.get(group, "prefix")


def rules_only(stats: TradeStats) -> TradeStats:
    """The same stat list matched by the rules alone (no evidence file)."""
    from dataclasses import replace
    return TradeStats(stats.by_group, replace(stats.rules, evidence={}), stats.entries,
                      stats.count_groups)


EVIDENCE_VERDICTS = ("agrees", "picks", "family", "confirms unverified", "differs", "new",
                     "not on site")
"""What one evidence pair says about the rules' match for that line: the same single stat;
one of several (ambiguous) stats; one stat of the line's count family (all of them stay in
the search: a listing shows one value, not which values a stat can have); a match by an
UNVERIFIED rule; another stat (the rules are wrong there); a line the rules don't match; a
line listed without a stat id that the rules don't match either (a match there is
"differs": the site doesn't index that line)."""


def evidence_verdict(rules: TradeStats, ev: Evidence) -> tuple[str, tuple[str, ...]]:
    stat = parse_stat_line(ev.line) if ev.line else None
    found = rules.lookup(ev.template, group_kind(ev.group), ev.item_class,
                         stat.values if stat else None)
    ids = match_ids(found)
    if found is None:
        return ("not on site" if not ev.id else "new"), ids
    if ev.id not in ids:
        return "differs", ids
    if found.family:
        return "family", ids
    if len(ids) > 1:
        return "picks", ids
    return ("agrees" if found.verified else "confirms unverified"), ids


def check_evidence(stats: TradeStats, evidence: Iterable[Evidence]) -> list[tuple[Evidence, str, tuple[str, ...]]]:
    """Each distinct evidence pair with its verdict on the rules alone and their ids."""
    rules = rules_only(stats)
    out, seen = [], set()
    for ev in evidence:
        key = (ev.group, ev.template, ev.item_class, ev.id)
        if key in seen:
            continue
        seen.add(key)
        verdict, ids = evidence_verdict(rules, ev)
        out.append((ev, verdict, ids))
    return out


EVIDENCE_COMMENT = (
    "The trade site's own stat id for item lines, from saved fetches (Settings -> Format "
    "check, samples/trade_fetch/; the trade probe). Written by tools/trade_stat_coverage.py "
    "--write-evidence, which merges new fetches in and keeps the rest. Per pair: the /data/"
    "stats group, the item class, the line's template, one listed line, the stat id, the "
    "values listed with it (a listing proves its stat for those values only: a count stat "
    "seen with 1 says nothing about 2) and the fetch files that showed it. Item text only: "
    "no seller, account, note or price data. Used by pricing/stat_match.py to confirm or "
    "pick a line's stat; never to remove a member of a count family.")
EVIDENCE_KEYS = ("group", "class", "template", "line", "id", "values", "files")
MAX_VALUES = 20
"""Distinct listed values kept per pair."""


def evidence_file_data(existing: Mapping | None, evidence: Iterable[Evidence]) -> dict:
    """data/stat_evidence.json's content: the existing pairs with the new evidence merged in
    (a fetch file already listed is not counted twice)."""
    pairs: dict[tuple, dict] = {}
    for p in (existing or {}).get("pairs") or ():
        try:
            key = (p["group"], p.get("class") or "", p["template"], p["id"])
        except (KeyError, TypeError):
            continue
        pairs[key] = {k: p.get(k) for k in EVIDENCE_KEYS}
        pairs[key]["files"] = sorted(set(p.get("files") or ()))
        pairs[key]["values"] = [list(v) for v in p.get("values") or ()]
    for ev in evidence:
        key = (ev.group, ev.item_class or "", ev.template, ev.id)
        entry = pairs.setdefault(key, {"group": ev.group, "class": ev.item_class or "",
                                       "template": ev.template, "line": ev.line,
                                       "id": ev.id, "values": [], "files": []})
        if ev.source not in entry["files"]:
            entry["files"] = sorted(entry["files"] + [ev.source])
        values = [v for v in ev.values]
        if values not in entry["values"] and len(entry["values"]) < MAX_VALUES:
            entry["values"] = sorted(entry["values"] + [values])
    return {"_comment": EVIDENCE_COMMENT,
            "pairs": [pairs[k] for k in sorted(pairs, key=lambda k: (k[1], k[0], k[2], k[3]))]}


def summarise_causes(results) -> Counter:
    return Counter(r.cause for r in results if not r.ok)


# ---- the user's manual matches (userdata/stat_matches.json) ----

@dataclass
class ManualReport:
    key: str
    choice: object   # pricing.manual_matches.ManualChoice
    exists: bool
    """The stat id is in the current list (else the price window ignores the choice)."""
    rules: tuple[str, ...]
    """What the rules alone give for the line now (a new rule may have made it redundant)."""


def manual_report(stats: TradeStats, manual) -> list[ManualReport]:
    """Each saved choice: does its id still exist, and what do the rules say now."""
    from .manual_matches import class_group
    rules = rules_only(stats)
    by_group: dict[str, str] = {}
    for cls in rules.rules.categories:
        by_group.setdefault(class_group(cls, rules.rules.categories), cls)
    out = []
    for key, choice in sorted(manual.choices.items()):
        group, cls_group, template = key.split("|", 2)
        item_class = by_group.get(cls_group, cls_group)
        kind = {"implicit": "implicit", "enchant": "enchant", "rune": "rune"}.get(group, "prefix")
        found = rules.lookup(template, kind, item_class)
        out.append(ManualReport(key, choice, stats.has_id(choice.id), match_ids(found)))
    return out


# ---- regression baseline (tests/test_stat_coverage.py) ----

def baseline_entries(stats: TradeStats, lines) -> dict[str, dict[str, str]]:
    """(line, kind, item class) triples -> {'<kind>|<line>': {'<id>[,<id>…]': 'Class1,
    Class2'}} for every line that matches (all ids of an ambiguous one). One line per
    template stands for all its rolls (grouped to keep the file small); the line, not just
    its template, because a rule may compare its numbers."""
    seen: set[tuple] = set()
    first_line: dict[tuple[str, str], str] = {}
    out: dict[str, dict[str, list[str]]] = {}
    for line, kind, item_class in lines:
        stat = parse_stat_line(line)
        key = (item_class or "", kind, stat.template)
        if key in seen:
            continue
        seen.add(key)
        found = stats.match(stat.template, kind, item_class, stat.values)
        if found is None:
            continue
        shown = first_line.setdefault((kind, stat.template), line)
        if shown != line and parse_stat_line(shown).values != stat.values:
            found_shown = stats.match(stat.template, kind, item_class,
                                      parse_stat_line(shown).values)
            if found_shown is None or match_ids(found_shown) != match_ids(found):
                shown = line   # this roll matters (a fixed number): keep it on its own
        ids = ",".join(sorted(match_ids(found)))
        out.setdefault(f"{kind}|{shown}", {}).setdefault(ids, []).append(item_class or "")
    return {k: {i: ",".join(sorted(c)) for i, c in v.items()} for k, v in sorted(out.items())}


def baseline_lines(baseline: dict) -> list[tuple[str | None, str, str, set[str]]]:
    """The baseline file's entries as (item class, kind, line, ids)."""
    out = []
    for key, by_ids in baseline.items():
        kind, line = key.split("|", 1)
        for ids, classes in by_ids.items():
            for cls in classes.split(","):
                out.append((cls or None, kind, line, set(ids.split(","))))
    return out
