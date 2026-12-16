"""Mod patterns, and the search for picked mods (wanted, excluded, minimum values).

Written from docs/regex-engine-spec.md (sections 3.1, 3.6 and 3.7). No Qt, no network.

Our mod data (data/regex_own/) holds one pattern per mod; a number pattern in it is made to
read a number with its roll range ("18(15-20)") as well as without (ranges.range_tolerant).
"""
from __future__ import annotations

import re

from ..regex_builder.ranges import range_tolerant
from .common import Template, either
from .lines import PIECE_CHARS, Lines, clear_in, escape, finds_all, own_keys_of
from .values import Values


def search_pattern(regex: str) -> tuple[str, str]:
    """(regex, search_regex) of a mod from our data's pattern."""
    return regex, range_tolerant(regex)


def shorten(mods, lines: Lines, tiers_of, identity, extra: Lines | None = None,
            only=None, guard=None) -> None:
    """Give each mod a shorter pattern where one exists (spec 3.7, "the shortest piece"):
    a piece of one of its lines that every tier of the mod shows, that no other mod of the
    kind shows (`identity`: mods that are the same for the search), and that finds no other
    line of the kind (nor of `extra`, the other text a search meets, when given). The
    data's pattern stays where nothing shorter is found. Shorter means fewer characters in
    the search text: a pattern with a space costs two more (its term is quoted).

    tiers_of(mod): the mod's tiers, each a list of its lines with roll ranges. only: the
    mods to shorten (all when None); a mod is shortened once. guard: see _shortest."""
    owners: dict[str, set] = {}
    keyed = []
    for m in mods:
        tiers = tiers_of(m)
        per_tier = [{Template(line).key: line for line in tier} for tier in tiers]
        common = set(per_tier[0]).intersection(*per_tier[1:]) if per_tier else set()
        for tier in per_tier:
            for k in tier:
                owners.setdefault(k, set()).add(identity(m))
        keyed.append((m, per_tier, common))
    only_ids = None if only is None else {id(x) for x in only}
    for m, per_tier, common in keyed:
        if (only_ids is not None and id(m) not in only_ids) or getattr(m, "shortened", False):
            continue
        m.shortened = True
        best = m.search_regex
        plain = None if " " in best else best       # the best without a space
        short = best                                # the fewest characters, quoted or not
        for k in sorted(common):
            if owners[k] != {identity(m)}:
                continue
            own_lines = lines.lines_of({k})
            if not own_lines:
                continue
            keys = own_keys_of({k}, own_lines, lines)
            for src in dict.fromkeys(t[k] for t in per_tier):
                # the best alone in its term (a space costs the quotes), the best without
                # a space, and the fewest characters (for a term that is quoted anyway)
                for aim in ("alone", "plain", "short"):
                    # a version without a space can only be shorter when the best has a
                    # space; one with fewer characters only when the best has none (a
                    # shorter piece with a space would have been the best)
                    if (aim == "plain") != (" " in best) and aim != "alone":
                        continue
                    if aim == "alone":
                        limit, cost = _cost(best), _cost
                    elif aim == "plain":
                        limit, cost = (len(plain) if plain else _cost(best) + 3), _cost
                    else:
                        limit, cost = min(len(short), len(best), len(plain or best)), len
                    for regex in _shortest(lines, keys, src.lower(), own_lines, limit,
                                           guard, aim != "plain", cost):
                        if extra is None or _clear_extra(extra, regex, keys):
                            if aim == "alone":
                                best = regex
                            if " " not in regex:
                                plain = regex
                            if len(regex) < len(short):
                                short = regex
                            break
        m.search_regex = best
        m.search_plain = plain if plain != best else None
        m.search_short = short if len(short) < len(best) else None
    lines.forget()


COMMON = 800   # an end piece on more lines than this is not tried for two pieces


def _cost(regex: str) -> int:
    """What a pattern adds to a search text: a space needs the term quoted."""
    return len(regex) + (2 if " " in regex else 0)


def _shortest(lines: Lines, keys, low: str, own_lines, limit: int, guard=None,
              spaces: bool = True, cost=None):
    """Patterns made of the line's own words that find no line of another key, cheaper
    than `limit`, cheapest first: one piece ("piece", "^piece", "piece$"), or two joined
    with ".*" (the first may start the line, the second end it). guard: a
    lines.NameGuard; a pattern that could be on a name line it knows of is left out.
    cost: what "cheaper" counts (default `_cost`; `len` for a term quoted anyway)."""
    cost = cost or _cost
    n = len(low)
    places = []                 # (piece, start, end)
    for i in range(n):
        for j in range(i + 1, min(n, i + 12) + 1):
            if not PIECE_CHARS.fullmatch(low[j - 1]):
                break
            if low[i:j].strip() and (spaces or " " not in low[i:j]):
                places.append((low[i:j], i, j))
    every = lines.every_line()

    def others(piece):
        return [every[i][0] for i in lines.holding(piece) if every[i][1] not in keys]

    found = []
    bound = [limit]             # what a pattern must cost less than: falls as they come

    def named(a, b=None, start=False, end=False) -> bool:
        if guard is None:
            return False
        if b is None:
            return guard.may_hit(a, start, end)
        return guard.may_hit(a, start, False) and guard.may_hit(b, False, end)

    def offer(regex):
        if cost(regex) < bound[0] and ("^" not in regex and "$" not in regex
                                        or finds_all(regex, own_lines)):
            found.append(regex)
            bound[0] = cost(regex) + 1      # keep one as cheap in case `extra` refuses it

    # one piece
    for p, i, j in sorted(places, key=lambda x: (len(x[0]), x[1])):
        if len(p) >= bound[0]:
            break
        hold = lines.holding(p)
        if not any(every[x][1] not in keys for x in hold) and not named(p):
            offer(escape(p))
            continue
        if i == 0 and not any(every[x][1] not in keys and every[x][0].startswith(p)
                              for x in hold) and not named(p, start=True):
            offer("^" + escape(p))
        if j == n and not any(every[x][1] not in keys and every[x][0].endswith(p)
                              for x in hold) and not named(p, end=True):
            offer(escape(p) + "$")
        if i == 0 and j == n and not any(every[x][1] not in keys and every[x][0] == p
                                         for x in hold) and not named(p, None, True, True):
            offer("^" + escape(p) + "$")
    # two pieces: for each second piece, the text other lines have before it; the first
    # piece must not be in that text
    by_size = sorted(places, key=lambda x: (len(x[0]), x[1]))
    for b, bi, bj in by_size:
        if len(b) > 6 or len(b) + 3 >= bound[0]:
            continue
        if len(lines.holding(b)) > COMMON:
            continue
        other = others(b)
        for tail in (("", "$") if bj == n else ("",)):
            if tail:
                before = [o[:-len(b)] for o in other if o.endswith(b)]
            else:
                before = [o[:o.rfind(b)] for o in other]
            text = "\n" + "\n".join(before) + "\n"
            for a, ai, aj in by_size:
                if aj > bi or len(a) > 6:
                    continue
                size = len(a) + 2 + len(b) + len(tail)
                if size >= bound[0]:
                    break
                if a not in text and not named(a, b, False, bool(tail)):
                    offer(escape(a) + ".*" + escape(b) + tail)
                elif ai == 0 and "\n" + a not in text and not named(a, b, True, bool(tail)):
                    offer("^" + escape(a) + ".*" + escape(b) + tail)
    found.sort(key=lambda r: (cost(r), r.count(".*"), r))
    return found


def _clear_extra(extra: Lines, regex: str, keys) -> bool:
    """The regex finds no line of `extra` but lines that read like the mod's own."""
    text, low, all_lines = extra.others(frozenset(), True)
    if clear_in(regex, text, low):
        return True
    pattern = re.compile(regex, re.I)
    for line in all_lines:
        if pattern.search(line) and extra.out_key_of.get(line, extra.key_of.get(line)) not in keys:
            return False
    return True


def merged(pairs) -> list[str]:
    """Patterns for one "a|b|c" term from (best alone, without a space or None, fewest
    characters or None) triples: whichever choice makes the term shortest, its quotes
    counted: each one's best, each one's version without a space (no quotes), or each
    one's fewest characters (when the term is quoted anyway, a piece with a space is
    often the shorter)."""
    options = [[t[0] for t in pairs]]
    plain = [t[0] if " " not in t[0] else t[1] for t in pairs]
    if all(plain):
        options.append(plain)
    options.append([min((x for x in t if x), key=len) for t in pairs])
    return min(options, key=lambda o: _cost("|".join(o)))


def pair(mod, pattern=None):
    """(pattern, its version without a space or None, its fewest characters or None) of a
    mod; pattern: a value search in place of the mod's own one, which has no
    alternative."""
    if pattern is None or pattern == mod.search_regex:
        return (mod.search_regex, getattr(mod, "search_plain", None),
                getattr(mod, "search_short", None))
    return pattern, None, None


def effective(minimum, round10: bool = False) -> int:
    minimum = int(minimum or 0)
    return minimum // 10 * 10 if round10 else minimum


def wanted_pattern(mod, minimum: int, values: Values) -> str:
    """What finds a wanted mod: its pattern, or with a minimum above the lowest value its
    line can show, the value search on each of its wordings' value lines."""
    lines = getattr(mod, "value_lines", None)
    if minimum <= 0 or not lines:
        return mod.search_regex
    if all(minimum <= values.bounds(vl)[0] for vl in lines):
        return mod.search_regex
    terms = []
    for vl in lines:
        term = values.term(vl, minimum, (mod.search_regex,))
        if term is None:
            raise ValueError(f"no value search for {mod.text!r}")
        terms.append(term)
    return either(terms)


def mod_terms(wanted, unwanted, mode: str, minimums: dict, values: Values, round10=False,
              group_of=None):
    """(positive terms, excluded regexes) for picked mods. mode: "any", "all", or "groups"
    (one term per group of `group_of(mod)` that has wanted mods)."""
    pats = [(m, wanted_pattern(m, effective(minimums.get(m.id, 0), round10), values))
            for m in wanted]
    terms = []
    if pats:
        if mode == "all":
            terms = [p for _m, p in pats]
        elif mode == "groups":
            groups: dict[str, list] = {}
            for m, p in pats:
                groups.setdefault(group_of(m), []).append(pair(m, p))
            terms = [either(merged(ps)) for ps in groups.values()]
        else:
            terms = [either(merged([pair(m, p) for m, p in pats]))]
    return terms, merged([pair(m) for m in unwanted])
