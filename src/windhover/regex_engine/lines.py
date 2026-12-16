"""Every line an item of one kind can show (and the other text a search box meets), and
the shortest pieces of a line that no other line has.

Written from docs/regex-engine-spec.md (sections 2 and 3.7). No Qt, no network.

A `Lines` holds lines with their key (`common.line_key`, or a name for fixed lines); a
mod line is added as a template and shown at its low, middle and high rolls, in the
ranged form the search sees ("13(7-13)") and plain ("13"), and a line without numbers
also with " — Unscalable Value". A candidate pattern is checked against all lines of
other keys at once (one text, line by line: none of the patterns made here can cross a
line break).
"""
from __future__ import annotations

import json
import re
import threading
from functools import lru_cache

from ..config.paths import DATA_DIR

from .common import UNSCALABLE, Template, data, facts, line_key, loose_key

SPECIAL = set("\\.^$*+?{}[]()|")
PIECE_CHARS = re.compile(r"[a-z ,'%:\-]")


def escape(text: str) -> str:
    return "".join("\\" + c if c in SPECIAL else c for c in text)


def value_rows(t: Template) -> list[list[str]]:
    """Value lists to show a template at: every slot low, middle, high."""
    samples = [s.samples() for s in t.slots]
    return [[ss[min(i, len(ss) - 1)] for ss in samples] for i in range(3)]


class Lines:
    """The lines of one kind (or item class) with their keys, and the other text a search
    box meets ("outside"); searched as one text per set of left-out keys."""

    def __init__(self):
        self.key_of: dict[str, str] = {}
        self.out_key_of: dict[str, str] = {}
        self.templates: dict[str, list[Template]] = {}
        self._others: dict[tuple, tuple[str, str, list[str]]] = {}

    def outside_loose(self) -> dict:
        """The keys only outside lines have (not a line of the kind's own), by their
        singular-or-plural key (common.loose_key)."""
        size = (len(self.key_of), len(self.out_key_of))
        if getattr(self, "_outside_loose", (None,))[0] != size:
            own = set(self.key_of.values())
            index: dict[str, set] = {}
            for k in set(self.out_key_of.values()) - own:
                index.setdefault(loose_key(k), set()).add(k)
            self._outside_loose = (size, index)
        return self._outside_loose[1]

    def add(self, line: str, key: str | None = None, outside: bool = False) -> None:
        store = self.out_key_of if outside else self.key_of
        if line and line not in store:
            store[line] = key if key is not None else line_key(line)
            self._others.clear()

    def add_template(self, text: str, key: str | None = None, plain: bool = True,
                     outside: bool = False) -> Template:
        t = Template(text)
        k = key if key is not None else t.key
        if not outside:
            known = self.templates.setdefault(k, [])
            if all(x.text != text for x in known):
                known.append(t)
        rows = value_rows(t) if t.slots else [[]]
        if outside:     # checks of other text never depend on the rolled numbers
            rows = rows[1:2] or rows[:1]
        for row in rows:
            self.add(t.render(row, True), k, outside)
            if plain:
                self.add(t.render(row, False), k, outside)
        if not t.slots:
            self.add(text + UNSCALABLE, k, outside)
        return t

    def lines_of(self, keys) -> list[str]:
        keys = set(keys)
        return [line for line, k in self.key_of.items() if k in keys]

    def others(self, keys, outside: bool = True) -> tuple[str, str, list[str]]:
        """(text, lower-case text, lines) of every line whose key isn't one of these."""
        cache = (frozenset(keys), outside)
        if cache not in self._others:
            keys = cache[0]
            lines = [line for line, k in self.key_of.items() if k not in keys]
            if outside:
                lines += [line for line, k in self.out_key_of.items()
                          if k not in keys and line not in self.key_of]
            text = "\n".join(lines)
            self._others[cache] = (text, text.lower(), lines)
        return self._others[cache]

    def every_line(self) -> list[tuple[str, str]]:
        """(lower-case line, key) of every line, own and other text (see holding)."""
        self.holding("")
        return self.every

    def holding(self, piece: str) -> set[int]:
        """Which lines (index into `every`) hold this plain lower-case text: kept while
        mods are shortened (spec 3.7), then dropped with forget()."""
        if not hasattr(self, "_holding"):
            self._holding = {}
            self.every = [(line.lower(), k) for line, k in self.key_of.items()]
            self.every += [(line.lower(), k) for line, k in self.out_key_of.items()
                           if line not in self.key_of]
            chars: dict[str, set] = {}
            for i, (low, _k) in enumerate(self.every):
                for c in set(low):
                    chars.setdefault(c, set()).add(i)
            self._holding.update(chars)
            self._holding[""] = set(range(len(self.every)))
        found = self._holding.get(piece)
        if found is None:
            if len(piece) > 1:      # the lines holding it all hold its first characters
                every = self.every
                found = {i for i in self.holding(piece[:-1]) if piece in every[i][0]}
            else:
                found = {i for i, (low, _k) in enumerate(self.every) if piece in low}
            self._holding[piece] = found
        return found

    def forget(self) -> None:
        """Drop the longer pieces' lines when many are kept (the index itself stays)."""
        held = getattr(self, "_holding", None)
        if held is not None and len(held) > 20000:
            for piece in [p for p in held if len(p) > 1]:
                del held[piece]

    def clear_of(self, regex: str, keys, outside: bool = True) -> bool:
        """The regex finds no line outside these keys (own lines' keys count as own)."""
        text, low, _lines = self.others(keys, outside)
        return clear_in(regex, text, low)


def clear_in(regex: str, text: str, low: str) -> bool:
    """The regex finds no line of this text (low: the text in lower case)."""
    if _literal(regex):
        return _unescape(regex).lower() not in low
    frag = _longest_literal(regex)
    if len(frag) >= 2:
        pattern = re.compile(regex, re.I)
        i = low.find(frag)
        seen = 0
        while i >= 0:
            a = low.rfind("\n", 0, i) + 1
            b = low.find("\n", i)
            b = len(low) if b < 0 else b
            if pattern.search(text[a:b]):
                return False
            seen += 1
            if seen > 4000:
                break
            i = low.find(frag, b)
        if i < 0:
            return True
    return re.search(regex, text, re.I | re.M) is None


def _longest_literal(regex: str) -> str:
    """The longest run of plain text the regex must contain (lower case)."""
    best, cur, i, depth = "", [], 0, 0
    while i < len(regex):
        c = regex[i]
        if c == "\\" and i + 1 < len(regex):
            nxt = regex[i + 1]
            if nxt in SPECIAL and depth == 0:
                cur.append(nxt)
            else:
                best = max(best, "".join(cur), key=len)
                cur = []
            i += 2
            continue
        if c in "([":
            depth += 1
        if c in ")]":
            depth -= 1
            best = max(best, "".join(cur), key=len)
            cur = []
            i += 1
            continue
        if depth or c in SPECIAL:
            if c in "?*" and cur:
                cur.pop()
            best = max(best, "".join(cur), key=len)
            cur = []
        else:
            cur.append(c)
        i += 1
    if "|" in regex:
        return ""
    return max(best, "".join(cur), key=len).lower()


def _literal(regex: str) -> bool:
    """Plain text with escaped special characters only (searched with `in`)."""
    i = 0
    while i < len(regex):
        c = regex[i]
        if c == "\\":
            if i + 1 >= len(regex) or regex[i + 1] not in SPECIAL:
                return False
            i += 2
            continue
        if c in SPECIAL:
            return False
        i += 1
    return True


def _unescape(regex: str) -> str:
    return re.sub(r"\\(.)", r"\1", regex)


def finds_all(regex: str, lines) -> bool:
    if _literal(regex):
        text = _unescape(regex).lower()
        return all(text in line.lower() for line in lines)
    p = re.compile(regex, re.I)
    return all(p.search(line) for line in lines)


# ---- the text a search meets beyond one kind ---------------------------------------------------

@lru_cache(maxsize=1)
def outside_templates() -> tuple[tuple[str, ...], tuple[str, ...]]:
    """(line templates, single lines) of the other text a stash search meets that we have on
    disk: every line and name RePoE lists for these item kinds (data/regex_own/lines.json),
    the property, class, rarity and header lines of data/regex_check.json and the trade
    site's stat texts and names (trade_texts), and the lines of real item copies."""
    lines = data("regex_own/lines.json")
    check = data("regex_check.json")
    templates = list(lines["lines"])
    templates += [t.replace("#", "(10-12)") for t in check.get("property_lines", [])]
    singles = list(lines["names"])
    singles += [f"Rarity: {r}" for r in check.get("rarities", [])]
    singles += [f"Item Class: {c}" for c in check.get("item_classes", [])]
    trade = trade_texts()
    templates += [t.replace("#", "(10-12)") for t in trade.get("stats", [])]
    singles += list(trade.get("names", []))
    singles += copied_lines()
    return tuple(templates), tuple(singles)


def copied_lines() -> list[str]:
    """Every line of the real item copies beside the tests (spec section 2: text a search
    meets, such as header lines with their tags, "{ … (Tier: 5) — Attack, Critical }");
    none where they aren't on disk."""
    folder = DATA_DIR.parent / "tests" / "fixtures" / "items"
    found = []
    for path in sorted(folder.rglob("*.txt")) if folder.is_dir() else ():
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        found += [line.strip() for line in text.splitlines() if line.strip()]
    return list(dict.fromkeys(found))


def trade_texts() -> dict:
    """The trade site's stat texts and names (spec section 7: the snapshot beside the tests,
    tests/fixtures/regex/trade_texts.json); empty where it isn't on disk."""
    path = DATA_DIR.parent / "tests" / "fixtures" / "regex" / "trade_texts.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def add_outside(lines: Lines) -> None:
    """The other text a search meets, added to a kind's lines as other text. Worked out
    once per run and shared by every kind (v0.71.5: it took 0.32 s for each of them);
    the same lines and keys, in the same order, as adding them one by one."""
    store = lines.out_key_of
    for line, key in _outside_items():
        if line not in store:
            store[line] = key
    lines._others.clear()


def _outside_items() -> tuple[tuple[str, str], ...]:
    with _OUTSIDE_LOCK:     # the Regex page's worker and a tab opened meanwhile: once
        return _outside_items_once()


_OUTSIDE_LOCK = threading.Lock()


@lru_cache(maxsize=1)
def _outside_items_once() -> tuple[tuple[str, str], ...]:
    """(line, key) of the other text, in the order add_outside always added them; kept
    between runs like the snippets (cache.py, 1.0.0.40: it was most of every builder tab's
    first open, 0.2 to 0.4 s, whichever tab came first)."""
    from . import cache
    stored = cache.pieces("outside", _outside_pieces)
    lines, keys = stored.get("lines"), stored.get("keys")
    try:        # a foreign file: lists of text of the same length, else worked out again
        if type(lines) is list and type(keys) is list and len(lines) == len(keys):
            "".join(lines), "".join(keys)
            return tuple(zip(lines, keys))
    except TypeError:
        pass
    return _work_out_outside()


def _outside_pieces() -> dict:
    items = _work_out_outside()
    return {"lines": [line for line, _k in items], "keys": [k for _l, k in items]}


def _work_out_outside() -> tuple[tuple[str, str], ...]:
    alone = Lines()
    templates, singles = outside_templates()
    for t in templates:
        alone.add_template(t, key=line_key(t), plain=True, outside=True)
    for s in singles:
        alone.add(s, key=line_key(s), outside=True)
    return tuple(alone.out_key_of.items())


class NameGuard:
    """Whether a plain piece could be on a magic item's name line "[prefix ]base[ suffix]"
    made of any name words we have (data/regex_own/lines.json "names": affix names, bases,
    uniques of every kind). Which affix names a tablet or relic can have isn't in our data,
    so a name line is taken as any run of those words: a piece may be on one when its
    first part ends a word, its middle parts are whole words and its last part starts a
    word (or, without a space, it is inside a word)."""

    def __init__(self, names):
        words = {w for n in names for w in n.lower().split()}
        self.words = words
        self.inside = "\n".join(sorted(words))
        self.starts = {w[:i] for w in words for i in range(1, len(w) + 1)}
        self.ends = {w[i:] for w in words for i in range(len(w))}

    def may_hit(self, piece: str, at_start: bool = False, at_end: bool = False) -> bool:
        parts = piece.split(" ")
        if len(parts) == 1:
            if at_start and at_end:
                return piece in self.words
            if at_start:
                return piece in self.starts
            if at_end:
                return piece in self.ends
            return piece in self.inside
        first, *middle, last = parts
        if at_start and first not in self.words:        # a line never starts with a space
            return False
        if first and first not in self.ends:
            return False
        if any(w not in self.words for w in middle):
            return False
        if at_end and last not in self.words:
            return False
        if last and last not in self.starts:
            return False
        return True


@lru_cache(maxsize=1)
def name_guard() -> NameGuard:
    return NameGuard(data("regex_own/lines.json")["names"])


@lru_cache(maxsize=1)
def outside_lines() -> Lines:
    """The other text a search meets (add_outside), alone."""
    lines = Lines()
    add_outside(lines)
    return lines


def own_keys_of(keys, own_lines, lines=None) -> set[str]:
    """The given keys and the line keys of the own lines (an outside line that reads the
    same is the same line); with `lines`, also the keys of its outside lines that read like
    an own line but for singular and plural (spec section 3.1: either answer is right
    there; "Map contains an additional Azmeri Spirit" for "# additional Azmeri Spirits")."""
    own = set(keys) | {line_key(line) for line in own_lines}
    if lines is not None:
        loose = lines.outside_loose()
        for line in own_lines:
            own |= loose.get(loose_key(line), set())
    return own


def add_headers(lines: Lines, prefixes, suffixes) -> None:
    """The advanced copy's header lines, with every affix name (spec section 1.8)."""
    lines.add("{ Implicit Modifier }", "header")
    for kind, names in (("Prefix", prefixes), ("Suffix", suffixes)):
        for name in names:
            for tier in (1, 4, 12):
                lines.add(f'{{ {kind} Modifier "{name}" (Tier: {tier}) }}', "header")
            lines.add(f'{{ {kind} Modifier "{name}" }}', "header")


def add_common(lines: Lines) -> None:
    c = facts()["common"]
    lines.add(c["separator"], "separator")
    for level in (1, 45, 80, 82):
        lines.add(c["item_level_line"].format(level=level), "item level")
    for r in c["rarities"]:
        lines.add(c["rarity_line"].format(rarity=r), "rarity:" + r)
    for name in c["rare_names"]:
        lines.add(name, "rare name")
    lines.add(c["corrupted_line"], "corrupted")


# ---- shortest pieces ------------------------------------------------------------------------

def _pieces(text: str, longest: int) -> list[tuple[str, int, int]]:
    """(piece, start, end) of a lower-case text: runs of plain characters."""
    low = text.lower()
    out = []
    for i in range(len(low)):
        for j in range(i + 1, min(len(low), i + longest) + 1):
            if not PIECE_CHARS.fullmatch(low[j - 1]):
                break
            out.append((low[i:j], i, j))
    return out


def candidates(text: str, longest: int = 12, joins: bool = True):
    """Patterns made of the text's own pieces, shortest first: a piece, "^piece",
    "piece$", and two pieces in order joined with ".*" (either may be anchored)."""
    low = text.lower()
    singles = _pieces(text, longest)
    seen = set()
    out = []
    for p, i, j in singles:
        forms = [p]
        if i == 0:
            forms.append("^" + p)
        if j == len(low):
            forms.append(p + "$")
        if i == 0 and j == len(low):
            forms.append("^" + p + "$")
        for f in forms:
            if f.strip("^$").strip() and f not in seen:
                seen.add(f)
                out.append(f)
    if joins:
        short = [(p, i, j) for p, i, j in singles if len(p) <= 6 and p.strip()]
        for a, ai, aj in short:
            for b, bi, bj in short:
                if bi < aj:
                    continue
                for pre in ("^",) if ai == 0 else ("",):
                    for post in (("", "$") if bj == len(low) else ("",)):
                        for lead in ({pre, ""}):
                            f = f"{lead}{a}.*{b}{post}"
                            if f not in seen:
                                seen.add(f)
                                out.append(f)
    out.sort(key=lambda f: (len(f), f.count(".*"), f.count("^") + f.count("$"), f))
    return out


def shortest_piece(sources, own_lines, lines: Lines, own_keys, longest: int = 12,
                   joins: bool = True, limit: int = 40, outside: bool = True) -> str | None:
    """The shortest pattern from the sources' text that finds every own line and no line of
    another key."""
    keys = own_keys_of(own_keys, own_lines, lines)
    cands = []
    for src in sources:
        cands += candidates(src, longest, joins)
    cands = sorted(set(cands), key=lambda f: (len(f) + (2 if " " in f else 0),
                                              f.count(".*"), f))
    own_low = [line.lower() for line in own_lines]
    for c in cands:
        if len(c) > limit:
            break
        pieces = c.strip("^$").split(".*")
        start, end = c.startswith("^"), c.endswith("$")
        if not all(_holds(pieces, start, end, line) for line in own_low):
            continue
        if outside:
            if _clear_indexed(lines, pieces, start, end, keys):
                return escape_pattern(c)
            continue
        regex = escape_pattern(c)
        if finds_all(regex, own_lines) and lines.clear_of(regex, keys, outside):
            return regex
    return None


def _holds(pieces, start: bool, end: bool, text: str) -> bool:
    """Whether "[^]a.*b[$]" (the pieces in order, plain text) finds the lower-case text."""
    pos = 0
    for k, p in enumerate(pieces):
        if k == len(pieces) - 1 and end:
            return text.endswith(p) and len(text) - len(p) >= pos and (
                not start or k > 0 or len(text) == len(p))
        if k == 0 and start:
            if not text.startswith(p):
                return False
            pos = len(p)
            continue
        i = text.find(p, pos)
        if i < 0:
            return False
        pos = i + len(p)
    return True


def _clear_indexed(lines: Lines, pieces, start: bool, end: bool, keys) -> bool:
    """clear_of for a candidate of candidates(), through the lines that hold its rarest
    piece."""
    every = lines.every_line()
    held = min((lines.holding(p) for p in pieces), key=len)
    return not any(every[i][1] not in keys and _holds(pieces, start, end, every[i][0])
                   for i in held)


def escape_pattern(candidate: str) -> str:
    """A candidate ("^piece.*piece$") as a regex: the pieces' special characters escaped."""
    out = []
    i = 0
    while i < len(candidate):
        if candidate.startswith(".*", i):
            out.append(".*")
            i += 2
            continue
        c = candidate[i]
        if (c == "^" and i == 0) or (c == "$" and i == len(candidate) - 1):
            out.append(c)
        else:
            out.append(escape(c))
        i += 1
    return "".join(out)
