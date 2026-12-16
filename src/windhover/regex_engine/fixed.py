r"""Search pieces for an item's fixed lines: rarity, tier, revives, waystone properties,
uses, and choosing the shortest search text when a pick can be searched for or against.

Written from docs/regex-engine-spec.md (sections 3.2, 3.3 and 3.7). No Qt, no network.

A fixed line with a number is searched as a context that only that line has right before
its number ("r " in "Waystone (Tier 15)", "y: \+" in "Item Rarity: +20%"), then a number
pattern (numbers.py). Every context is checked against all lines of the kind and the other
text a search meets (lines.Lines), with any number in its place.
"""
from __future__ import annotations

import re
from itertools import product

from .common import Query, group
from .lines import Lines, PIECE_CHARS, escape, finds_all, own_keys_of
from .numbers import at_least, at_least_within, in_set


def contexts(before: str, lines: Lines, own_keys, own_lines, label: str = "",
             limit: int = 8) -> list[str]:
    """Patterns X, shortest first, such that X followed by a digit finds every own line and
    no other line. X is the end of the text before the number ("r " of "Waystone (Tier "),
    the whole of it after "^", or a piece of `label` joined with ".*" to such an end."""
    low = before.lower()
    ends = [escape(low[i:]) for i in range(len(low) - 1, -1, -1)]
    ends.append("^" + escape(low))
    cands = list(ends)
    src = (label or before).lower()
    for i in range(len(src)):
        for j in range(i + 1, min(len(src), i + 6) + 1):
            if not PIECE_CHARS.fullmatch(src[j - 1]):
                break
            for e in ends[:4]:
                cands.append(escape(src[i:j]) + ".*" + e)
                if i == 0:
                    cands.append("^" + escape(src[i:j]) + ".*" + e)
    cands = sorted(dict.fromkeys(cands), key=lambda c: (len(c) + (2 if " " in c else 0), c))
    keys = own_keys_of(own_keys, own_lines, lines)
    out = []
    for c in cands:
        probe = c + r"\d"
        if finds_all(probe, own_lines) and lines.clear_of(probe, keys):
            out.append(c)
            if len(out) >= limit:
                break
    return out


def set_options(xs: list[str], target, domain, end: str, more=(), check=None
                ) -> list[tuple[str, bool]]:
    """Ways to search "the number after context x is in target" (domain: the values that
    exist): [(regex, excluded)]. end: the character that follows the number. more: shorter
    contexts that only work with some numbers after them; check(regex, values) says
    whether the whole term finds exactly the lines with those values and no other line."""
    target = frozenset(v for v in target if v in domain)
    rest = frozenset(domain) - target
    out = []
    for negated, values in ((False, target), (True, rest)):
        if not values:
            continue
        for pattern, exact in in_set(values, frozenset(domain)):
            for x in xs[:2]:
                out.append((x + group(pattern) + (end if exact else ""), negated))
            if check is None:
                continue
            for x in sorted(set(more) - set(xs[:2]), key=lambda c: (len(c), c)):
                if len(x) >= len(xs[0]):
                    break
                regex = x + group(pattern) + (end if exact else "")
                if check(regex, values):
                    out.append((regex, negated))
                    break
    return out


def minimum_term(x: str, n: int, digits: int = 3, lo: int | None = None,
                 hi: int | None = None) -> str:
    """The number after context x is n or more (with lo, hi: the line only shows lo..hi)."""
    if lo is not None and hi is not None:
        return x + group(at_least_within(n, lo, hi))
    return x + group(at_least(n, digits))


def rarity_options(ticked, existing, lines: Lines) -> list[tuple[str, bool]]:
    """Ways to search "the rarity is one of these": [(regex, excluded)]. existing: the
    rarities items of the kind can have ("Normal", "Magic", "Rare", maybe "Unique")."""
    ticked = [r for r in existing if r in ticked]
    rest = [r for r in existing if r not in ticked]
    if not ticked or not rest:
        return []
    out = []
    for negated, group_ in ((False, ticked), (True, rest)):
        regex = rarity_regex(group_, lines)
        if regex:
            out.append((regex, negated))
    return out


def rarity_regex(rarities, lines: Lines) -> str | None:
    own = [f"Rarity: {r}" for r in rarities]
    keys = {"rarity:" + r for r in rarities}
    letters = "".join(sorted(r[0].lower() for r in rarities))
    body = letters if len(letters) == 1 else f"[{letters}]"
    for ctx in (": ", "y: ", "ty: ", "ity: ", "rity: ", "^rarity: "):
        regex = ctx + body
        if finds_all(regex, own) and lines.clear_of(regex, keys):
            return regex
    regex = "^rarity: (" + "|".join(r.lower() for r in rarities) + ")"
    return regex if lines.clear_of(regex, keys) else None


def shortest_query(terms, excluded, choices) -> str:
    """The shortest search text: the fixed terms, the excluded regexes, and one option of
    each choice (an option is a list of (regex, excluded) parts)."""
    best = None
    for combo in product(*choices) if choices else [()]:
        q = Query()
        for t in terms:
            q.need(t)
        for parts in combo:
            for regex, negated in parts:
                if not negated:
                    q.need(regex)
        for e in excluded:
            q.avoid(e)
        for parts in combo:
            for regex, negated in parts:
                if negated:
                    q.avoid(regex)
        text = q.text()
        if best is None or len(text) < len(best):
            best = text
    return best or ""


def piece_of(text: str) -> str:
    """A plain text as a regex that finds it."""
    return escape(text.lower())


def strip_anchor(regex: str) -> str:
    return re.sub(r"^\^", "", regex)
