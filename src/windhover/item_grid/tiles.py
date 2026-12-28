"""The items of a grid on a picture: which squares are taken, by an item of what size, and
what the game draws over it (docs/ritual-prices.md "How the game draws an item").

- An empty square is almost black and colourless. A taken one has the item background (dark
  blue; dark red when the character can't use the item).
- Uniques have an ornament in their top left and bottom right corners, orange, or grey when
  the item is greyed out. Its place gives the item's size. Omens and currency have none and
  take one square; their stack number is in the top left corner.
- A deferred item has a round marker in its bottom right corner, and once it has come back in
  a later ritual also a silver frame just inside its edge. Each is looked for by itself.
- Sockets are drawn over the picture, up to three, at known places.

Everything drawn over the item is left out of the comparison (`Tile.keep`).
"""
import math
from dataclasses import dataclass, field, replace
from functools import lru_cache
from math import sumprod

from .fingerprints import (BACK_GREY, BACKGROUND, FULL, Library, Match, Tile, _alike, draw, grey,
                           in_rows, placed, points, shrink)
from .grid import Grid

AT_1080 = 52.65
"""A square at 1080p: the sizes below are in its pixels."""
LINE = 2.5
"""Along each square's edges: the grid's own lines."""
ORNAMENT = 18
NUMBER = (15.0, 18.0)
MARKER, FRAME = 23.0, 5.5
MARKER_DISC = (12.4, 12.6, 9.6)
"""The round marker in its drawing (data/item_marks.json, which ends at the item's corner): its
middle and radius."""
MARKER_FROM = 0.5
"""A corner this alike has the marker: 0.95 and more on full-size pictures, 0.78 on one made
smaller; at most 0.28 on every other item, real or drawn (docs/ritual-prices.md)."""
SOCKET_RADIUS = 20.0
SOCKETS = ((), ((0, 0),), ((-0.5, 0), (0.5, 0)), ((-0.5, -0.5), (0.5, -0.5), (0.5, 0.5)))
"""Their middles from the item's, in squares (seen: 1 on boots, gloves and a crossbow, 2 on
a helmet, boots and a shield, 3 on a body armour and a staff)."""
SOCKETS_THIN = ((), ((0, 0),), ((0, -0.5), (0, 0.5)), ((0, -1), (0, 0), (0, 1)))
"""Items one square wide (not seen: assumed in a column)."""


@dataclass
class Item:
    col: int
    row: int
    w: int
    h: int
    match: Match
    unique: bool
    greyed: bool = False
    deferred: bool = False
    stack: int | None = None
    """The number in its corner; None: it has none, or it wasn't read."""
    numbered: bool = False
    box: tuple[int, int, int, int] = (0, 0, 0, 0)
    """In the picture's pixels: x, y, width, height."""

    @property
    def names(self) -> list[str]:
        return self.match.best.names if self.match.best is not None else []


@dataclass
class Marks:
    """The game's own marks (data/item_marks.json): grey values at 1080p."""
    top_left: list[list[int]]
    bottom_right: list[list[int]]
    digits: dict[str, list[str]] = field(default_factory=dict)
    marker: list[list[int]] = field(default_factory=list)
    """The deferral marker, up to the item's bottom right corner."""
    _shapes: dict[float, list] = field(default_factory=dict)

    def shapes(self, scale: float) -> list[tuple[str, list[list[float]], float]]:
        """(digit, how white each pixel is, their squares' sum) at `scale` times 1080p."""
        scale = round(scale, 3)
        if scale not in self._shapes:
            out = []
            for name, samples in self.digits.items():
                for sample in samples:
                    shape = [[int(c, 16) / 15 for c in row] for row in sample.split("/")]
                    if scale != 1.0:
                        w, h = len(shape[0]) * scale, len(shape) * scale
                        shape = in_rows(draw(shape, round(w), round(h), 0, 0, w, h), round(w))
                    out.append((name, shape, sum(v * v for r in shape for v in r)))
            self._shapes[scale] = out
        return self._shapes[scale]

    @classmethod
    def load(cls, path) -> "Marks":
        import json
        from pathlib import Path
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        rows = lambda key: [[int(r[i:i + 2], 16) for i in range(0, len(r), 2)]   # noqa: E731
                            for r in data[key]]
        return cls(rows("top_left"), rows("bottom_right"), data["digits"], rows("marker"))


class Reader:
    """Reads the items of one picture. `data`: its 32-bit BGRA rows."""

    def __init__(self, data: bytes, width: int, height: int, grid: Grid, library: Library,
                 marks: Marks):
        self.data, self.width, self.height = data, width, height
        self.grid, self.library, self.marks = grid, library, marks
        self.scale = grid.square / AT_1080
        self._markers: dict[tuple[int, int], float] = {}

    # ---- pixels ----

    def edges(self, col: int, row: int, w: int, h: int) -> tuple[int, int, int, int]:
        """An item's squares in whole pixels: x, y, width, height."""
        g = self.grid
        x0, x1 = (math.floor(g.x + c * g.square + 0.5) for c in (col, col + w))
        y0, y1 = (math.floor(g.y + r * g.square + 0.5) for r in (row, row + h))
        return x0, y0, x1 - x0, y1 - y0

    def channels(self, x: int, y: int, w: int, h: int) -> list[list]:
        """Red, green and blue rows of a part of the picture."""
        out = ([], [], [])
        for j in range(max(0, y), min(self.height, y + h)):
            at = (j * self.width + x) * 4
            row = self.data[at:at + w * 4]
            for k in range(3):
                out[k].append(row[2 - k::4])
        return out

    def tile(self, col: int, row: int, w: int, h: int, unique: bool, framed: bool,
             marked: bool, number: float = 0.0, sockets=()) -> Tile:
        x, y, pw, ph = self.edges(col, row, w, h)
        fx, fy = points(w, h)
        nx, ny = (pw if pw <= fx * 1.12 else fx), (ph if ph <= fy * 1.12 else fy)
        planes = self.channels(x, y, pw, ph)
        if (nx, ny) == (pw, ph):
            red, green, blue = ([v for r in p for v in r] for p in planes)
        else:
            red, green, blue = (shrink(p, nx, ny) for p in planes)
        rects, g = {}, self.grid
        for shape in {p.picture for p in self.library.by_size.get((w, h), ())}:
            left, top, width, height = placed(*g.box(col, row)[:2], g.square, w, h, shape)
            rects[shape] = ((left - x) * nx / pw, (top - y) * ny / ph, width * nx / pw,
                            height * ny / ph)
        return Tile(w, h, nx, ny, red, green, blue,
                    *keep_mask(w, h, nx, ny, unique, framed, marked, number, tuple(sockets)),
                    rects, (pw, ph))

    # ---- what is there ----

    def taken(self) -> set[tuple[int, int]]:
        out = set()
        margin = max(2, round(5 * self.scale))
        step = max(1, round(self.scale))      # as many points at every resolution
        for r in range(self.grid.rows):
            for c in range(self.grid.cols):
                x, y, w, h = self.edges(c, r, 1, 1)
                red, green, blue = self.channels(x + margin, y + margin, w - 2 * margin,
                                                 h - 2 * margin)
                n = bright = tint = 0
                for a, b, d in zip(red[::step], green[::step], blue[::step]):
                    for p, q, s in zip(*(v[::2 * step] for v in (a, b, d))):
                        n += 1
                        top = max(p, q, s)
                        bright += top > 34
                        tint += top - min(p, q, s) >= 12
                if n and (bright > 0.03 * n or tint > 0.25 * n):
                    out.add((c, r))
        return out

    def corner(self, x: int, y: int, pattern: list[list[int]]) -> float:
        """How alike the corner at (x, y) is to an ornament (1 = the same)."""
        size = len(pattern)
        n = max(4, round(size * self.scale))
        if x < 0 or y < 0 or x + n > self.width or y + n > self.height:
            return 0.0
        planes = self.channels(x, y, n, n)
        rows = [grey(*r) for r in zip(*planes)]
        seen = [v for r in rows for v in r] if n == size else shrink(rows, size, size)
        flat = [v for r in pattern for v in r]
        ms, mf = sum(seen) / len(seen), sum(flat) / len(flat)
        top = sum((a - ms) * (b - mf) for a, b in zip(seen, flat))
        size2 = sum((a - ms) ** 2 for a in seen) * sum((b - mf) ** 2 for b in flat)
        return top / math.sqrt(size2) if size2 > 0 else 0.0

    def marker(self, col: int, row: int, w: int, h: int) -> float:
        """How alike the item's bottom right corner is to the deferral marker (1 = the same),
        with or without a frame. The corner may be a pixel off."""
        x, y, pw, ph = self.edges(col, row, w, h)
        at = x + pw, y + ph
        if at not in self._markers:
            self._markers[at] = self._marker(*at)
        return self._markers[at]

    def _marker(self, right: int, bottom: int) -> float:
        size, s = len(self.marks.marker), self.scale
        n, end = round((size + 2) * s), round(s)       # one pixel more on every side
        x, y = right + end - n, bottom + end - n
        if not size or x < 0 or y < 0 or right + end > self.width or bottom + end > self.height:
            return 0.0
        rows = [grey(*r) for r in zip(*self.channels(x, y, n, n))]
        if n != size + 2:
            rows = in_rows(shrink(rows, size + 2, size + 2), size + 2)
        a, b, radius = MARKER_DISC
        disc = [(j, i) for j in range(size) for i in range(size)
                if (i - a) ** 2 + (j - b) ** 2 <= radius ** 2]
        want = [self.marks.marker[j][i] for j, i in disc]
        return max(_alike([rows[j + dy][i + dx] for j, i in disc], want)
                   for dy in range(3) for dx in range(3))

    def framed(self, col: int, row: int, w: int, h: int) -> bool:
        """The deferral frame: a light line about two pixels inside every edge. Each edge may
        be rounded to the pixel beside it, so it is looked at from those two as well."""
        x, y, pw, ph = self.edges(col, row, w, h)
        if x < 1 or y < 1 or x + pw + 1 > self.width or y + ph + 1 > self.height:
            return False
        rows = [grey(*r) for r in zip(*self.channels(x - 1, y - 1, pw + 2, ph + 2))]
        columns = list(zip(*rows))
        return all(any(self._even_line(lines[start:]) for start in (1, 0, 2))
                   for lines in (rows, rows[::-1], columns, columns[::-1]))

    def _even_line(self, lines: list) -> bool:
        reach = max(3, round(4 * self.scale))
        length = len(lines[0]) - 2
        span = range(1 + length // 8, 1 + length - length // 8)
        steady = [max(lines[d][i] for d in range(1, reach)) for i in span]
        hits = sum(line > 38 and line > 1.8 * min(lines[0][i], lines[1][i]) + 8
                   for i, line in zip(span, steady))
        steps = sorted(abs(a - b) for a, b in zip(steady, steady[1:]))
        return hits >= 0.85 * len(span) and steps[len(steps) // 2] <= 6   # else an item's own edge

    def items(self) -> list[Item]:
        taken, out, used = self.taken(), [], set()
        for row in range(self.grid.rows):
            for col in range(self.grid.cols):
                if (col, row) not in taken or (col, row) in used:
                    continue
                item = self.item(col, row, taken - used)
                used |= {(col + i, row + j) for i in range(item.w) for j in range(item.h)}
                out.append(item)
        return out

    def item(self, col: int, row: int, free: set[tuple[int, int]]) -> Item:
        """The item whose top left square this is. Of a unique the ornament at its other end
        (or a deferral marker over it) gives the size, but the picture may cover it, or it may
        be the next item's: the sizes are tried, the likeliest first, until one is a known item.
        An unknown one never reaches over another item's ornament, so that one is still read."""
        x, y, _, _ = self.edges(col, row, 1, 1)
        if self.corner(x, y, self.marks.top_left) < TOP_FROM:
            return self.read(col, row, 1, 1, False)
        n = max(4, round(len(self.marks.bottom_right) * self.scale))
        sizes = []
        for w, h in self.library.by_size:
            if all((col + i, row + j) in free for i in range(w) for j in range(h)):
                bx, by, bw, bh = self.edges(col, row, w, h)
                sizes.append((max(self.corner(bx + bw - n, by + bh - n, self.marks.bottom_right),
                                  self.marker(col, row, w, h)), w, h))
        sizes.sort(key=lambda s: -s[0])
        unknown = []
        for _, w, h in sizes:
            found = self.read(col, row, w, h, True)
            if found.match.best is not None:
                return found
            unknown.append(found)
        return next((i for i in unknown if not self.covers_another(i)),
                    unknown[0] if unknown else self.read(col, row, 1, 1, False))

    def covers_another(self, item: Item) -> bool:
        """Another item's ornament starts inside."""
        for i in range(item.w):
            for j in range(item.h):
                x, y, _, _ = self.edges(item.col + i, item.row + j, 1, 1)
                if (i or j) and self.corner(x, y, self.marks.top_left) >= TOP_FROM:
                    return True
        return False

    def read(self, col: int, row: int, w: int, h: int, unique: bool) -> Item:
        box = self.edges(col, row, w, h)
        framed = self.framed(col, row, w, h)
        marked = self.marker(col, row, w, h) >= MARKER_FROM
        number, digits = (0.0, None) if unique else self.number(col, row, framed)

        def look(sockets=(), among=None):
            return self.library.match(
                self.tile(col, row, w, h, unique, framed, marked, number, sockets), unique or None,
                among)
        match = look()
        unsure = match.best is None or match.score < (
            ROUNDED_RIGHT if match.first.levels == FULL else UNIQUE_RIGHT)
        if unsure and match.score > NEARLY:
            match = self.rounded(match, col, row, w, h, look)
        if unique and w * h > 2 and match.best is None and match.score > NEARLY:
            for sockets in (SOCKETS if w > 1 else SOCKETS_THIN)[1:]:
                if look(sockets, [match.first]).score > max(match.score, self.library.rules.close):
                    match = look(sockets)
                    break
        return Item(col, row, w, h, match, unique, self.greyed(box, unique, marked),
                    framed or marked, digits, number > 0, box)

    def rounded(self, match: Match, col: int, row: int, w: int, h: int, look) -> Match:
        """The same with the corners that are nearly half a pixel off rounded the other way:
        the grid's start is known to about a tenth of a pixel."""
        grid, tried = self.grid, {self.edges(col, row, w, h)}
        try:
            for dx, dy in ((0, 1), (0, -1), (1, 0), (-1, 0), (1, 1), (1, -1), (-1, 1), (-1, -1)):
                self.grid = replace(grid, x=grid.x + dx * ROUNDING, y=grid.y + dy * ROUNDING)
                edges = self.edges(col, row, w, h)
                if edges not in tried:
                    tried.add(edges)
                    other = look()
                    if other.score > match.score:
                        match = other
        finally:
            self.grid = grid
        return match

    def greyed(self, box: tuple[int, int, int, int], unique: bool, marked: bool = False) -> bool:
        """Can't be afforded: a unique's ornaments have lost their orange (one may be under the
        deferral marker), a number its white."""
        x, y, w, h = box
        if unique:
            n = max(4, round(14 * self.scale))
            for left, top in ((x, y), (x + w - n, y + h - n))[:1 if marked else 2]:
                red, _, blue = self.channels(left, top, n, n)
                if max(max(a - b for a, b in zip(r, s)) for r, s in zip(red, blue)) >= 40:
                    return False
            return True
        n, a, b = max(4, round(18 * self.scale)), round(5 * self.scale), round(5 * self.scale)
        return max(max(map(min, zip(*r))) for r in zip(*self.channels(x + a, y + b, n, n))) < 190

    # ---- the stack number ----

    def number(self, col: int, row: int, framed: bool = False) -> tuple[float, int | None]:
        """(how far right the number reaches, 1080p pixels; 0: there is none, its value or
        None when a digit isn't sure)."""
        x, y, w, _ = self.edges(col, row, 1, 1)
        s = self.scale
        left = top = round(3 * s)
        width, height = round(STRIP[0] * s), round(STRIP[1] * s)
        planes = self.channels(x + left, y + top, min(width, w - left), height)
        low = [[min(p) for p in zip(*rows)] for rows in zip(*planes)]   # white: all three high
        if not low or not low[0]:
            return 0.0, None
        if framed:                     # its silver frame isn't a number
            edge = round(2 * s)
            low = [[0] * len(v) if j < edge else [0] * edge + v[edge:]
                   for j, v in enumerate(low)]
        peak = max(max(r[:round(11 * s)]) for r in low)   # the first digit is always there
        if peak < 85:
            return 0.0, None
        if s < SMALLEST:
            return NUMBER[0], None
        half = 2 if s >= 1.7 else 1        # the largest screens: every two pixels as one
        if half == 2:
            nx, ny = len(low[0]) // 2, len(low) // 2
            low = in_rows(shrink([v[:nx * 2] for v in low[:ny * 2]], nx, ny), nx)
        value, end = read_number([[min(1.0, v / peak) for v in r] for r in low],
                                 self.marks.shapes(s / half), s / half)
        return max(NUMBER[0], 3 + end * half / s + 1.5), value


ROUNDING = 0.12
"""Pixels."""
ROUNDED_RIGHT = 0.96
"""A one-square item below this may be drawn a pixel wider or narrower than thought (drawn
items: 0.95 and more when it is right, 0.71 to 0.97 when not)."""
UNIQUE_RIGHT = 0.9
"""A unique below this: the same."""
TOP_FROM, NEARLY = 0.5, 0.5
"""A corner this alike is an ornament; an item this alike is looked at once more."""


@lru_cache(maxsize=64)
def keep_mask(w: int, h: int, nx: int, ny: int, unique: bool, framed: bool, marked: bool,
              number: float, sockets=()) -> tuple[list[bool], list[bool]]:
    """Which points of a tile belong to the item's picture, and which are under something
    drawn over it (the grid's lines and the frame belong to neither)."""
    s = AT_1080
    width, height = w * s, h * s
    us = [(i + 0.5) * width / nx for i in range(nx)]
    vs = [(j + 0.5) * height / ny for j in range(ny)]
    line = LINE if nx / w > 40 else LINE - 0.6     # coarse points: half a line is enough
    in_x = [min(u % s, s - u % s) > line for u in us]
    in_y = [min(v % s, s - v % s) > line for v in vs]
    rings = [(width / 2 + dx * s, height / 2 + dy * s) for dx, dy in sockets]
    out, covered = [], []
    for v, ok_y in zip(vs, in_y):
        for u, ok_x in zip(us, in_x):
            over = False
            if unique:
                a, b = u + v, width - u + height - v
                over = ((u < ORNAMENT and v < ORNAMENT and a < 27) or (a < 32 and min(u, v) < 6)
                        or (width - u < ORNAMENT and height - v < ORNAMENT and b < 27)
                        or (b < 32 and min(width - u, height - v) < 6))
            if number and u < number and v < NUMBER[1] + 1:
                over = True
            line = not (ok_x and ok_y)
            if marked:
                over = over or (width - u < MARKER and height - v < MARKER)
            if framed:
                line = line or min(u, v, width - u, height - v) < FRAME
            if any((u - a) ** 2 + (v - b) ** 2 < SOCKET_RADIUS ** 2 for a, b in rings):
                over = True
            out.append(not line and not over)
            covered.append(over and not line)
    return out, covered


# ---- digits: white, about 11 px high at 1080p, some reaching below the line ----

SMALLEST = 0.97
"""On screens smaller than 1080p two digits run into each other: no number is read there."""
STRIP = (32, 19)
"""Where a number is looked for, at 1080p."""
FIRST, TOPS = (1, 5), (0, 4)
"""Where the first digit starts and where digits may begin, in the strip."""
DIGIT_OFF, DIGIT_DARK = 0.3, 0.09
"""A digit may differ by this part of its own light (0.2 on the samples); and a picture behind
a white digit only adds light, so where more than the second part of a digit's light is
missing (0.07 on the samples) that digit isn't there."""
DIGIT_CLEAR = 4.0
"""Each digit must explain this much more white than any other that could be there, fitting
well or not (a digit's own light is 13 to 30)."""


def read_number(strip: list[list[float]], shapes: list,
                scale: float = 1.0) -> tuple[int | None, float]:
    """(the number at the left of the strip, None when it isn't sure; where it ends). The
    game's own digits are laid over the strip, pixel by pixel. Of all numbers that fit, the
    one that explains the most white counts, when each of its digits is clearly ahead of
    every other that could be there, and nothing after it may hide another one (docs/ritual-prices.md "Stack numbers")."""
    at: dict[int, list] = {}
    first_x, tops = (range(math.floor(a * scale), math.ceil(b * scale)) for a, b in (FIRST, TOPS))
    level, clear, before, after = max(1, round(scale)), DIGIT_CLEAR * scale ** 2, round(scale), (
        math.ceil(3 * scale))

    def digits(starts, top, first):
        for x in starts:
            if x not in at:
                at[x] = _digits(strip, shapes, x, tops)
            for d in at[x]:
                if (top is None or abs(d[3] - top) <= level) and not (first and d[0] == "0"):
                    yield d

    best = ("", 0.0, 0, None, ())      # text, white explained, end, top, each digit's (starts,
    line = [best]                      # white, top)
    for _ in range(3):
        longer: dict[tuple, tuple] = {}
        for text, gain, end, top, path in line:
            starts = range(end - before, end + after) if text else first_x
            for digit, more, off, y, stop in digits(starts, top, not text):
                key = text + digit, stop
                if off <= DIGIT_OFF and (key not in longer or gain + more > longer[key][1]):
                    longer[key] = (key[0], gain + more, stop, y if top is None else top,
                                   (*path, (starts, digit, more, top)))
        line = list(longer.values())
        best = max([best, *line], key=lambda n: n[1])
    text, _, end, top, path = best
    if not text:
        return None, NUMBER[0] * scale
    sure = not any(True for _ in digits(range(end - before, end + after), top, False)) and not any(
        other != digit and more > white - clear
        for i, (starts, digit, white, above) in enumerate(path)
        for other, more, *_ in digits(starts, above, i == 0))
    return (int(text), float(end)) if sure else (None, float(max(end, (NUMBER[0] - 3) * scale)))


def _digits(strip, shapes, x: int, tops: range) -> list[tuple[str, float, float, int, int]]:
    """The digits that could start at column x: (digit, how much white it explains, how much
    it differs from what is there as a part of its light, its top, where it ends)."""
    height, width = len(strip), len(strip[0])
    best: dict[tuple[str, int], tuple] = {}
    for name, shape, size in shapes:
        w, h = len(shape[0]), len(shape)
        if x + w > width:
            continue
        for y in tops:
            if y + h > height:
                break
            off = dark = light = 0.0
            for row, want in zip(strip[y:y + h], shape):
                seen = row[x:x + w]
                d = [a - b for a, b in zip(seen, want)]
                dark += sum(v * v for v in d if v < 0)
                if dark > DIGIT_DARK * size:
                    break
                off += sumprod(d, d)
                light += sumprod(seen, seen)
            else:
                if light - off > best.get((name, y), (0, 0.0))[1]:
                    best[name, y] = (name, light - off, off / size, y, x + w)
    return list(best.values())


__all__ = ["BACKGROUND", "BACK_GREY", "Item", "Marks", "Reader", "keep_mask"]
