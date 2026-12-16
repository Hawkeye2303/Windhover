r"""Number patterns for the search box: "n or more" and "one of these values".

Written from docs/regex-engine-spec.md (sections 1.7 and 3.6). No Qt, no network.

Every pattern here is placed right after text that can't be a digit (the context the
caller puts in front: "r " in "Tier 15", "\+" in "Pack Size: +20%"), so it is read from
the number's first digit onwards ("prefix reading"):

- "n or more" (`at_least`): each alternative is a run of digit classes; it matches a number
  when the number's first digits fit it. A number with more digits than an alternative is
  larger than every number the alternative stands for, so nothing is needed after the
  number: `[5-9]|\d\d` finds 5 to 9 and every number of two or more digits.
- a set of values (`in_set`, for tiers, revives and uses): within a small domain of the
  values that exist; values outside it may match or not. Either "exact" (followed by the
  character that ends the number, e.g. "\)") or, where the domain allows it, by the first
  digits only.

Only constructs the game is known to read are used: digits, classes like [5-9], `\d`,
groups and `|` (no `{n}`).
"""
from __future__ import annotations

from functools import lru_cache
from itertools import product, combinations

ALL = frozenset(range(10))


def class_text(digits) -> str:
    """A digit class: "\\d", "7", "[56]", "[4-9]", "[0-35-9]"."""
    digits = sorted(set(digits))
    if not digits:
        raise ValueError("empty class")
    if len(digits) == 10:
        return r"\d"
    if len(digits) == 1:
        return str(digits[0])
    runs, start = [], digits[0]
    for a, b in zip(digits, digits[1:] + [None]):
        if b != a + 1:
            runs.append((start, a))
            start = b
    body = "".join(str(a) if a == b else f"{a}{b}" if b == a + 1 else f"{a}-{b}"
                   for a, b in runs)
    return f"[{body}]"


def _alt_text(alt) -> str:
    return "".join(class_text(c) for c in alt)


def _group(text: str) -> str:
    from .common import top_level_alternation
    return f"({text})" if top_level_alternation(text) else text


@lru_cache(maxsize=4096)
def _best(alts: tuple, lead: bool = True) -> str:
    r"""The shortest text for a union of alternatives (each a tuple of digit sets):
    plain alternation, a shared last or first class taken out, or two alternatives that
    differ in one place merged into one class. lead: position 0 is a number's first digit
    (a number never starts with 0, so a class [1-9] there may be written \d)."""
    if lead:
        alts = tuple(((ALL,) + a[1:]) if len(a) > 1 and a[0] == frozenset(range(1, 10)) else a
                     for a in alts)
    alts = tuple(dict.fromkeys(alts))
    if len(alts) == 1:
        return _alt_text(alts[0])
    options = ["|".join(_alt_text(a) for a in alts)]
    for a, b in combinations(alts, 2):
        if len(a) != len(b):
            continue
        diff = [i for i in range(len(a)) if a[i] != b[i]]
        if len(diff) == 1:
            i = diff[0]
            merged = a[:i] + (a[i] | b[i],) + a[i + 1:]
            rest = tuple(x for x in alts if x not in (a, b)) + (merged,)
            options.append(_best(rest, lead))
    for end in (-1, 0):
        ends = {a[end] for a in alts if len(a) > 1}
        for c in ends:
            grp = tuple(a for a in alts if len(a) > 1 and a[end] == c)
            if len(grp) < 2:
                continue
            if end == -1:
                piece = _group(_best(tuple(a[:-1] for a in grp), lead)) + class_text(c)
            else:
                piece = class_text(c) + _group(_best(tuple(a[1:] for a in grp), False))
            rest = tuple(a for a in alts if a not in grp)
            options.append("|".join([piece] + ([_best(rest, lead)] if rest else [])))
    return min(options, key=lambda t: (len(t), t))


@lru_cache(maxsize=4096)
def at_least(n: int, digits: int = 3) -> str:
    """A pattern for every whole number >= n with at most `digits` digits (numbers with more
    digits may match too), read from the number's first digit. n <= 0: any number."""
    if n <= 0:
        return r"\d"
    s = str(n)
    size = len(s)
    alts = [tuple(frozenset({int(c)}) for c in s[:-1]) + (frozenset(range(int(s[-1]), 10)),)]
    for i in range(size - 2, -1, -1):
        d = int(s[i])
        if d < 9:
            alts.append(tuple(frozenset({int(c)}) for c in s[:i])
                        + (frozenset(range(d + 1, 10)),) + (ALL,) * (size - 1 - i))
    # longer numbers: their first `size` digits already reach n unless n > 10…0
    if digits > size and n > 10 ** (size - 1):
        alts.append((ALL,) * (size + 1))
    return _best(tuple(alts))


@lru_cache(maxsize=4096)
def at_least_within(n: int, lo: int, hi: int) -> str:
    """A pattern for "n or more" where the line can only show whole numbers lo..hi (others
    don't exist and may match or not), read from the first digit. Never longer than
    at_least(n, digits of hi)."""
    plain = at_least(n, max(len(str(hi)), len(str(n))))
    lo = max(0, lo)
    if n <= lo or n > hi:
        return plain
    found = _prefix_cover(n, lo, hi)
    return found if found is not None and len(found) < len(plain) else plain


def _prefix_cover(n: int, lo: int, hi: int) -> str | None:
    """The shortest pattern (of the ones tried) whose alternatives each fit the first digits
    of some numbers n..hi and of none of lo..n-1."""
    good = [str(v) for v in range(n, hi + 1)]
    bad = [str(v) for v in range(lo, n)]
    bad_prefixes = {b[:k] for b in bad for k in range(1, len(b) + 1)}
    by_size: dict[int, list[tuple]] = {}
    for p in bad_prefixes:
        by_size.setdefault(len(p), []).append(tuple(int(c) for c in p))

    bad_set = {tuple(int(c) for c in p) for p in bad_prefixes}
    seen: dict[tuple, bool] = {}

    def fits(alt) -> bool:       # no number below n starts with what the alternative takes
        alt = tuple(alt)
        if alt not in seen:
            size = 1
            for c in alt:
                size *= len(c)
            olds = by_size.get(len(alt), ())
            if size <= len(olds):
                seen[alt] = not any(t in bad_set for t in product(*alt))
            else:
                seen[alt] = not any(all(d in c for d, c in zip(b, alt)) for b in olds)
        return seen[alt]

    # each wanted number's shortest first digits no smaller number starts with
    alts = []
    for g in good:
        for k in range(1, len(g) + 1):
            if g[:k] not in bad_prefixes:
                alts.append(tuple(frozenset({int(c)}) for c in g[:k]))
                break
        else:
            return None
    alts = list(dict.fromkeys(alts))
    heads: dict[tuple, frozenset] = {}     # the same first places: one class for the last
    for a in alts:
        heads[a[:-1]] = heads.get(a[:-1], frozenset()) | a[-1]
    alts = [head + (last,) for head, last in heads.items()]
    # widen each place to the widest class that still fits (a number that doesn't exist
    # may be taken too), from the right, from the left, or not at all
    best = None
    for order in ("right", "left", "none"):
        cur = []
        for alt in alts:
            alt = list(alt)
            places = (range(len(alt) - 1, -1, -1) if order == "right" else
                      range(len(alt)) if order == "left" else ())
            for i in places:
                options = sorted((frozenset(c) for c in _classes_over(alt[i])),
                                 key=lambda c: (-len(c), len(class_text(c))))
                for c in options:
                    trial = alt[:i] + [c] + alt[i + 1:]
                    if fits(trial):
                        alt = trial
                        break
            cur.append(tuple(alt))
        # drop alternatives another one already covers (a shorter one covers longer ones)
        merged: dict[tuple, frozenset] = {}
        for a in cur:      # the same first places: one class for the last place
            merged[a[:-1]] = merged.get(a[:-1], frozenset()) | a[-1]
        cur = list(dict.fromkeys(head + (last,) for head, last in merged.items()))
        kept = [a for a in cur
                if not any(b != a and len(b) <= len(a)
                           and all(a[i] <= b[i] for i in range(len(b))) for b in cur)]
        if len(kept) > 6:       # _best grows fast with more
            text = "|".join(_alt_text(a) for a in kept)
        else:
            text = _best(tuple(kept))
        if best is None or len(text) < len(best):
            best = text
    return best


def _classes_over(need: frozenset) -> list[frozenset]:
    """Digit classes holding `need` that are written short: the class itself, every run
    [a-b] around it, and \\d."""
    lo, hi = min(need), max(need)
    out = [need, ALL]
    for a in range(0, lo + 1):
        for b in range(hi, 10):
            out.append(frozenset(range(a, b + 1)) | need)
    return out


# ---- a set of values in a small domain -------------------------------------------------------

def _class_options(need: set[int], may: set[int]) -> list[frozenset]:
    """Digit sets that hold `need` and stay within `may` (the shortest few)."""
    extra = sorted(may - need)
    out = {}
    if len(extra) <= 10:
        for r in range(len(extra) + 1):
            for add in combinations(extra, r):
                s = frozenset(need | set(add))
                if s:
                    out.setdefault(len(class_text(s)), s)
    return [out[k] for k in sorted(out)][:1] if out else []


def _matches(alts, value: str, exact: bool) -> bool:
    for a in alts:
        if len(a) > len(value) or (exact and len(a) != len(value)):
            continue
        if all(int(value[i]) in a[i] for i in range(len(a))):
            return True
    return False


@lru_cache(maxsize=1024)
def in_set(target: frozenset, domain: frozenset) -> list[tuple[str, bool]]:
    """Patterns for "the number is in target", for numbers in domain (values outside it
    don't exist): [(pattern, exact)], shortest first. exact=True: the caller must put the
    character that ends the number after the pattern; False: the first digits decide."""
    target = frozenset(v for v in target if v in domain)
    if not target:
        return []
    out = []
    for exact in (True, False):
        alts = _cover(target, domain, exact)
        if alts is None:
            continue
        if all(_matches(alts, str(v), exact) == (v in target) for v in domain):
            out.append((_best(tuple(alts)), exact))
    out.sort(key=lambda o: (len(o[0]) + (2 if o[1] else 0), o[0]))
    return out


def _cover(target, domain, exact):
    """Alternatives of one and two digits covering target and no other domain value."""
    strings = {str(v) for v in domain}
    if max(len(t) for t in strings) > 2:
        return None

    def free(t: str) -> bool:          # wanted, or a value that doesn't exist
        return t not in strings or int(t) in target
    alts = []
    ones_need = {v for v in target if v < 10}
    if exact:
        ones_may = {d for d in range(10) if free(str(d))}
    else:   # a first digit alone also takes every longer number starting with it
        ones_may = {d for d in range(10)
                    if all(int(t) in target for t in strings if t.startswith(str(d)))}
        if not ones_need <= ones_may:
            return None
    ones = _class_options(ones_need, ones_may)[0] if ones_need else frozenset()
    if ones:
        alts.append((ones,))
    left = [v for v in sorted(target) if v >= 10 and (exact or int(str(v)[0]) not in ones)]
    seconds: dict[int, set] = {}
    for v in left:
        seconds.setdefault(int(str(v)[0]), set()).add(int(str(v)[1]))
    by_class: dict[frozenset, set] = {}
    for first, need in seconds.items():
        may = {e for e in range(10) if free(f"{first}{e}")}
        by_class.setdefault(_class_options(need, may)[0], set()).add(first)
    for cls, firsts in by_class.items():
        may_first = set(firsts) | {f for f in range(1, 10)
                                   if all(free(f"{f}{e}") for e in cls)}
        alts.append((_class_options(set(firsts), may_first)[0], cls))
    return alts
