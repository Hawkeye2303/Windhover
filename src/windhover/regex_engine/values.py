r"""A mod's value number at or above a minimum (spec section 3.6).

Written from docs/regex-engine-spec.md (section 3.6). No Qt, no network.

The value number is the first number of a wording's text that rolls in at least one tier.
Its line is searched as: a context that pins the number (the text right before it, "^"
for a line that starts with it, sometimes a piece before it joined with ".*"), the number
pattern "n or more" (numbers.at_least_within: only the values lines of the kind with this
key can show, lowest to highest, count; read from the first digit), and when the context
alone doesn't tell the line apart, ".*" and a piece of the text after it. Example:
"+117(100-119) to maximum Life" >= 90 -> `^\+(9\d|\d\d\d).*m l`.

The pattern accepts every value the line can show, from any mod of the kind that has the
same line (a corruption implicit reading like a prefix may roll higher). Each context is
checked against every line of the kind (all mods, all tiers, fixed lines): with any number
in its place it finds only lines that read the same, and on those it can only meet the
value's own number, never an earlier or later one.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .common import Template, group, top_level_alternation
from .lines import Lines, PIECE_CHARS, escape
from .numbers import at_least, at_least_within


@dataclass(frozen=True)
class ValueLine:
    key: str            # the line's key (common.line_key)
    slot: int           # which of its numbers


def wordings_of(tiers: list[list[str]]) -> list[list[list[Template]]]:
    """A mod's tiers (each a list of lines with roll ranges) grouped by wording (the same
    line keys), as templates."""
    groups: dict[tuple, list] = {}
    for tier in tiers:
        temps = [Template(line) for line in tier]
        groups.setdefault(tuple(t.key for t in temps), []).append(temps)
    return list(groups.values())


def _value_pos(temps: list[list[Template]]):
    """(line, number) of a wording's value number: the first number that rolls in at
    least one of its tiers; None when there is none."""
    for j in range(len(temps[0])):
        count = len(temps[0][j].slots)
        for k in range(count):
            if any(len(t[j].slots) == count and t[j].slots[k].rolls for t in temps):
                return j, k
    return None


def value_lines(tiers: list[list[str]]) -> list[ValueLine] | None:
    """The value line of each wording of a mod, or None when the mod offers no minimum:
    a wording without a rolling number, a decimal roll, or a roll shown negative
    ("-5(10-3)%": its value reads below zero, so no minimum could be met)."""
    out = []
    for temps in wordings_of(tiers):
        pos = _value_pos(temps)
        if pos is None:
            return None
        j, k = pos
        for t in temps:
            if k >= len(t[j].slots) or t[j].slots[k].decimal or t[j].before(k).endswith("-"):
                return None
        vl = ValueLine(temps[0][j].key, k)
        if vl not in out:
            out.append(vl)
    return out


def value_range(tiers: list[list[str]]) -> tuple[int, int] | None:
    """(lowest, highest) of the value number over all tiers (a range written high to low
    read low to high), or None when the mod offers no minimum."""
    if value_lines(tiers) is None:
        return None
    lows, highs = [], []
    for temps in wordings_of(tiers):
        j, k = _value_pos(temps)
        for t in temps:
            lows.append(t[j].slots[k].low)
            highs.append(t[j].slots[k].high)
    return int(min(lows)), int(max(highs))


class Values:
    """Value searches for one kind (or item class): its lines, and the contexts found."""

    def __init__(self, lines: Lines):
        self.lines = lines
        self._context: dict[ValueLine, tuple[str, str] | None] = {}

    def bounds(self, vl: ValueLine) -> tuple[float, float]:
        """The lowest and highest value any line of the kind with this key shows there."""
        temps = [t for t in self.lines.templates.get(vl.key, []) if vl.slot < len(t.slots)]
        lows = [t.slots[vl.slot].low for t in temps] or [0]
        highs = [t.slots[vl.slot].high for t in temps] or [999]
        return min(lows), max(highs)

    def term(self, vl: ValueLine, minimum: int, hints=()) -> str | None:
        """The pattern for "this line with its value >= minimum" (None: no context found).
        hints: patterns known to find the line (the mod's own), tried as a context."""
        ctx = self.context(vl, tuple(hints))
        if ctx is None:
            return None
        x, r = ctx
        low, high = self.bounds(vl)
        return x + group(at_least_within(minimum, int(low), int(high))) + r

    def context(self, vl: ValueLine, hints=()) -> tuple[str, str] | None:
        if vl not in self._context:
            self._context[vl] = self._find(vl, hints)
        return self._context[vl]

    def _find(self, vl: ValueLine, hints=()):
        temps = [t for t in self.lines.templates.get(vl.key, []) if vl.slot < len(t.slots)]
        if not temps:
            return None
        rep = temps[0]
        k = vl.slot
        before = rep.before(k).lower()
        xs = [escape(before[i:]) for i in range(len(before) - 1, -1, -1)
              if not before[i:].isspace()]
        if k == 0:
            xs.append("^" + escape(before))
        xs = [x for x in dict.fromkeys(xs) if x]
        # pieces after the number (each literal part after it) and before it
        after_parts, before_parts, seen_slot = [], [], 0
        for p in rep.parts:
            if isinstance(p, str):
                (after_parts if seen_slot > k else before_parts).append(p.lower())
            else:
                seen_slot += 1
        before_parts = before_parts[:-1]      # the part right before is X's own text
        rs = [""]
        for i, part in enumerate(after_parts):
            for a in range(len(part)):
                for b in range(a + 1, min(len(part), a + 10) + 1):
                    if not PIECE_CHARS.fullmatch(part[b - 1]):
                        break
                    piece = part[a:b]
                    if piece.strip():
                        rs.append(".*" + escape(piece))
                        if i == len(after_parts) - 1 and b == len(part):
                            rs.append(".*" + escape(piece) + "$")
        ys = [""]
        for i, part in enumerate(before_parts + [before]):
            for a in range(len(part)):
                for b in range(a + 1, min(len(part), a + 8) + 1):
                    if not PIECE_CHARS.fullmatch(part[b - 1]):
                        break
                    piece = part[a:b]
                    if piece.strip():
                        ys.append(escape(piece) + ".*")
                        if i == 0 and a == 0:
                            ys.append("^" + escape(piece) + ".*")
        own = {vl.key}

        def first(cands):
            cands = sorted(set(cands), key=lambda c: (len(c[0]) + len(c[1]) + len(c[2]), c))
            for y, x, r in cands:
                xx = y + x
                if not self.lines.clear_of(xx + r"\d" + r, own, outside=False):
                    continue
                if all(self._pins(t, k, xx, r) for t in temps):
                    return xx, r
            return None

        # 1. the context, with one piece after it or before it
        cands = []
        for x in xs:
            cands += [("", x, r) for r in rs]
            if not x.startswith("^"):
                cands += [(y, x, "") for y in ys[1:]]
        found = first(cands)
        if found:
            return found
        # 2. the mod's own pattern after (or before) the number
        cands = []
        for h in hints:
            if top_level_alternation(h):
                continue
            for x in xs:
                if not h.startswith("^"):
                    cands.append(("", x, ".*" + h))
                if not h.endswith("$") and not x.startswith("^"):
                    cands.append((h + ".*", x, ""))
        found = first(cands)
        if found:
            return found
        # 3. two pieces after it
        shorts = [r[2:] for r in rs if r and len(r) <= 7 and not r.endswith("$")]
        ends = [r[2:] for r in rs if r and len(r) <= 8]
        cands = []
        for x in xs[:6]:
            for a in shorts:
                for b in ends:
                    cands.append(("", x, ".*" + a + ".*" + b))
        return first(cands)

    @staticmethod
    def _pins(t: Template, k: int, x: str, r: str) -> bool:
        """On a line that reads the same, the context meets the value's number only."""
        n = len(t.slots)
        s = t.slots[k]

        def line(v_k: str, v_rest: str) -> str:
            return t.render([v_k if i == k else v_rest for i in range(n)], True)

        if s.bracket:
            tests = [(line("1", "999"), 500, False), (line("999", "1"), 500, True),
                     (line("7", "1"), 7, True), (line("7", "999"), 8, False)]
        else:
            v = int(float(s.lo))
            tests = [(line(s.lo, "999"), v + 1, False), (line(s.lo, "1"), v, True)]
        for text, m, want in tests:
            pattern = re.compile(x + group(at_least(m, 3)) + r, re.I)
            if bool(pattern.search(text)) != want:
                return False
        return True
