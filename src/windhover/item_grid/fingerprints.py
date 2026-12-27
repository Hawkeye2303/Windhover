"""Which item a tile of the grid shows, from small fingerprints (`data/item_fingerprints.json`,
made by tools/ritual_fingerprints.py; docs/ritual-prices.md "Never a guess").

A fingerprint is no picture: it is only where the item's picture is lighter or darker than
its own surroundings a few pixels around, in 15 steps, plus a very coarse map of its colours.
It keeps 54 points per square for one-square items (all the detail the game draws at 1080p)
and 26.5 for larger ones. The light/dark part is the same whether the item is in colour or
greyed out, so it alone decides; the colours can only refuse a match.

How a tile is compared:
- the game makes an item's picture as large as fits its squares, in the middle, and rounds
  its corners to whole pixels (a one-square item is 52 or 53 px wide at 1080p; measured: the
  best fits land there every time). So the fingerprint is drawn into that very rectangle
  first (`placed`): no shift is left;
- both are then compared as a correlation (1 = the same pattern, 0 = nothing in common), only
  over the part that belongs to the item: not the grid's lines, corner ornaments, stack
  number, deferral frame and marker, or sockets;
- a quick look at every third point picks the likely ones; the full comparison ranks them.

Never a guess (`Rules`): the best must be close enough, every other close one must lose
clearly on just the points where the two differ (`side`: +1 = all this one, -1 = all the
other), and a tile in colour must have its colours.
Anything else is unknown.
"""
import base64
import json
import math
import zlib
from array import array
from dataclasses import dataclass, field
from math import sumprod
from operator import itemgetter, mul
from pathlib import Path

BACKGROUND = (3.0, 3.0, 29.0)
"""An item square's own background, red, green, blue."""
BACK_GREY = 0.299 * BACKGROUND[0] + 0.587 * BACKGROUND[1] + 0.114 * BACKGROUND[2]
FINE, COARSE = 54, 26.5
"""Points per square: one-square items, larger ones."""
RADIUS = 4
"""The surroundings a point is compared with: this many points on each side."""
STEPS = 7
FULL = 127
COVERED = 0.15
"""A point with more of its surroundings under a number, a marker or the like is left out."""
CELLS = 6
"""The colour map's cells per square."""


def points(w: int, h: int) -> tuple[int, int]:
    """The points of a picture of w × h squares."""
    if w * h == 1:
        return FINE, FINE
    return round(COARSE * w), round(COARSE * h)


def placed(x: float, y: float, square: float, w: int, h: int,
           picture: tuple[int, int]) -> tuple[int, int, int, int]:
    """Where the game draws a picture (its size in squares) of an item of w × h squares that
    starts at (x, y): left, top, width, height in whole pixels. A picture has 104 px a square
    and an edge of 2 px."""
    pw, ph = picture[0] * 104 + 4, picture[1] * 104 + 4
    size = min(w * square / pw, h * square / ph)
    left, top = x + (w * square - pw * size) / 2, y + (h * square - ph * size) / 2
    x0, y0 = math.floor(left + 0.5), math.floor(top + 0.5)
    return (x0, y0, math.floor(left + pw * size + 0.5) - x0,
            math.floor(top + ph * size + 0.5) - y0)


# ---- small picture arithmetic on lists of numbers (row by row) ----

def spans(start: float, size: float, n: int, length: int) -> list[tuple[int, int, list[float]]]:
    """For n equal parts of [start, start + size): the pixels of a row under each, weighted by
    how much of each is under it."""
    out, step = [], size / n
    for i in range(n):
        a, b = start + i * step, start + (i + 1) * step
        lo = min(max(0, math.floor(a + 1e-9)), length - 1)
        hi = max(lo + 1, min(length, math.ceil(b - 1e-9)))
        w = [max(1e-9, min(b, p + 1) - max(a, p)) for p in range(lo, hi)]
        total = sum(w)
        out.append((lo, hi, [x / total for x in w]))
    return out


def shrink(rows: list, nx: int, ny: int) -> list[float]:
    """The average over nx × ny equal parts."""
    wx = spans(0, len(rows[0]), nx, len(rows[0]))
    wy = spans(0, len(rows), ny, len(rows))
    part = [[sumprod(row[a:b], w) for a, b, w in wx] for row in rows]
    out = []
    for a, b, w in wy:
        out.extend(sumprod(c, w) for c in zip(*part[a:b]))
    return out


def draw(rows: list, nx: int, ny: int, left: float, top: float, width: float,
         height: float) -> list[float]:
    """The pattern on nx × ny points, drawn into the rectangle given in them, as the game does
    it (between the four nearest); 0 beside it."""
    w, h = len(rows[0]), len(rows)
    if w > 1.2 * width or h > 1.2 * height:   # much smaller: averaged first
        sx, sy = max(1, round(width)), max(1, round(height))
        rows, w, h = in_rows(shrink(rows, sx, sy), sx), sx, sy

    def places(n, start, size, length):
        out = []
        for i in range(n):
            p = (i + 0.5 - start) * length / size
            if 0 <= p <= length:
                a = math.floor(p - 0.5)
                out.append((i, min(max(a, 0), length - 1), min(max(a + 1, 0), length - 1),
                            p - 0.5 - a))
        return out
    xs, out = places(nx, left, width, w), [0.0] * (nx * ny)
    if not xs:
        return out
    first, last = xs[0][0], xs[-1][0] + 1
    steps = [(a, b, f, 1 - f) for _, a, b, f in xs]
    for j, a, b, f in places(ny, top, height, h):
        g = 1 - f
        row = [p * g + q * f for p, q in zip(rows[a], rows[b])]
        out[j * nx + first:j * nx + last] = [row[a] * g + row[b] * f for a, b, f, g in steps]
    return out


def axis(n: int, pixels: int, start: float, size: float,
         length: int) -> list[tuple[int, int, list[float]]]:
    """One direction of `draw_averaged`: (point, first source, weights), the source being drawn over
    [start, start + size) of the screen's `pixels`, and those averaged to n points."""
    out = []
    for i, (lo, _, weights) in enumerate(spans(0, pixels, n, pixels)):
        parts: dict[int, float] = {}
        for p, w in enumerate(weights, lo):
            at = (p + 0.5 - start) * length / size
            if 0 <= at <= length:
                a = math.floor(at - 0.5)
                f = at - 0.5 - a
                for k, v in ((a, 1 - f), (a + 1, f)):
                    k = min(max(k, 0), length - 1)
                    parts[k] = parts.get(k, 0.0) + w * v
        if parts:
            k0, k1 = min(parts), max(parts) + 1
            out.append((i, k0, [parts.get(k, 0.0) for k in range(k0, k1)]))
    return out


def draw_averaged(rows: list, nx: int, ny: int, pixels: tuple[int, int],
                  rect: tuple[float, float, float, float]) -> list[float]:
    """The pattern drawn at the screen's own size (`rect`, in points) and averaged to nx × ny
    points, exactly as a tile larger than its points is (`Reader.tile`): both are blurred
    alike, whatever the game's resolution."""
    px, py = pixels
    left, top, width, height = rect
    xs = axis(nx, px, left * px / nx, width * px / nx, len(rows[0]))
    ys = axis(ny, py, top * py / ny, height * py / ny, len(rows))
    out = [0.0] * (nx * ny)
    if not xs or not ys:
        return out
    # every source row across first, all points of one offset at a time
    taps = max(len(w) for *_, w in xs)
    last = len(rows[0]) - 1
    picks = [([min(k + d, last) for _, k, _ in xs],
              [w[d] if d < len(w) else 0.0 for *_, w in xs]) for d in range(taps)]
    pick = [(itemgetter(*at), weights) for at, weights in picks]
    across = [[sum(parts) for parts in zip(*(map(mul, get(row), weights)
                                             for get, weights in pick))] for row in rows]
    first, end = xs[0][0], xs[-1][0] + 1
    for j, k, weights in ys:
        out[j * nx + first:j * nx + end] = [sumprod(column, weights) for column in
                                            zip(*across[k:k + len(weights)])]
    return out


def box_mean(values: list[float], nx: int, ny: int, radius: int) -> list[float]:
    """The average of each point's surroundings."""
    def run(line):
        n, out, total = len(line), [], sum(line[:radius])
        for i in range(n):
            if i + radius < n:
                total += line[i + radius]
            if i - radius - 1 >= 0:
                total -= line[i - radius - 1]
            out.append(total / (min(n, i + radius + 1) - max(0, i - radius)))
        return out
    rows = [run(values[j * nx:(j + 1) * nx]) for j in range(ny)]
    columns = [run(list(c)) for c in zip(*rows)]
    return [v for row in zip(*columns) for v in row]


def relief(values: list[float], nx: int, ny: int, radius: int = RADIUS) -> list[float]:
    """Each point minus the average of its surroundings: the light/dark pattern alone."""
    return [a - b for a, b in zip(values, box_mean(values, nx, ny, radius))]


def brightest(pattern: list[float]) -> float:
    """Where a unique's pattern is cut off: its few brightest points say little."""
    return sorted(map(abs, pattern))[int(len(pattern) * 0.98)]


def grey(red: list, green: list, blue: list) -> list[float]:
    return [0.299 * r + 0.587 * g + 0.114 * b for r, g, b in zip(red, green, blue)]


def in_rows(values: list, nx: int) -> list[list]:
    return [values[i:i + nx] for i in range(0, len(values), nx)]


# ---- the fingerprints ----

@dataclass
class Fingerprint:
    key: str
    w: int
    h: int
    """The item's size in squares."""
    picture: tuple[int, int]
    """Its picture's: a quarterstaff's is 1 × 4 in 2 × 4."""
    levels: int
    """The pattern's steps to each side of 0: STEPS, or FULL for full detail."""
    items: list[dict]
    """What has this picture: {"name", "kind": "unique" or "exchange"}; several when they
    share it."""
    pattern: bytes
    """The light/dark steps, -7 to 7, stored + 7."""
    colours: bytes
    """Red against green, then blue against both, per cell, stored + 128."""
    _rows: list | None = field(default=None, compare=False)
    _drawn: dict = field(default_factory=dict, compare=False)

    @property
    def names(self) -> list[str]:
        return [i["name"] for i in self.items]

    def values(self) -> list[int]:
        return [v - self.levels for v in self.pattern]

    def rows(self) -> list[list[int]]:
        rows = self._rows                # (another thread may forget it meanwhile)
        if rows is None:
            rows = self._rows = in_rows(self.values(), points(*self.picture)[0])
        return rows

    def drawn(self, tile: "Tile") -> array:
        """The pattern where the game drew it in this tile (the last few kept, as plain
        numbers: a list of them would take four times the memory)."""
        rect = tile.rects[self.picture]
        key = (tile.nx, tile.ny, rect)
        drawn = self._drawn.get(key)
        if drawn is None:
            if len(self._drawn) > 3:
                self._drawn.clear()
            px, py = tile.pixels or (tile.nx, tile.ny)
            drawn = self._drawn[key] = array("d", (
                draw_averaged(self.rows(), tile.nx, tile.ny, (px, py), rect)
                if self.w * self.h == 1 and (px > tile.nx or py > tile.ny)
                else draw(self.rows(), tile.nx, tile.ny, *rect)))
        return drawn

    def forget(self) -> None:
        """What was drawn for one picture isn't kept until the next."""
        self._rows = None
        self._drawn.clear()


def small(w: int, h: int, items: list[dict]) -> bool:
    """Omens and currency: one square, in families that differ only in small parts."""
    return (w, h) == (1, 1) and not any(i["kind"] == "unique" for i in items)


def make(key: str, w: int, h: int, picture: tuple[int, int], items: list[dict], red: list,
         green: list, blue: list) -> Fingerprint:
    """From the picture over the item background at `points(*picture)`; colours 0-255."""
    nx, ny = points(*picture)
    pattern = relief(grey(red, green, blue), nx, ny)
    levels = FULL if small(w, h, items) else STEPS
    top = sorted(map(abs, pattern))[-1] if levels == FULL else brightest(pattern)
    top = top or 1.0
    steps = bytes(max(-levels, min(levels, round(v * levels / top))) + levels for v in pattern)
    if picture != (w, h):   # the colours of the whole tile: the background around it
        fx, fy = points(w, h)
        rect = placed(0, 0, fx / w, w, h, picture)
        planes = []
        for plane, back in zip((red, green, blue), BACKGROUND):
            away = draw(in_rows([v - back for v in plane], nx), fx, fy, *rect)
            planes.append([v + back for v in away])
        red, green, blue = planes
        nx, ny = fx, fy
    return Fingerprint(key, w, h, picture, levels, items, steps, bytes(
        max(0, min(255, round(v) + 128)) for v in colour_map(red, green, blue, nx, ny, w, h)))


def colour_map(red, green, blue, nx: int, ny: int, w: int, h: int, keep=None) -> list:
    """Red - green, then blue - their mean, averaged per cell (over the kept points only;
    a cell with none of them, wholly under the stack number: None)."""
    cx, cy = CELLS * w, CELLS * h
    totals = [[0.0, 0.0, 0] for _ in range(cx * cy)]
    where_x = [min(cx - 1, i * cx // nx) for i in range(nx)]
    for j in range(ny):
        base, row = min(cy - 1, j * cy // ny) * cx, j * nx
        for i in range(nx):
            p = row + i
            if keep is None or keep[p]:
                cell = totals[base + where_x[i]]
                r, g = red[p], green[p]
                cell[0] += r - g
                cell[1] += blue[p] - (r + g) / 2
                cell[2] += 1
    return [c[k] / c[2] if c[2] else None for k in (0, 1) for c in totals]


@dataclass(frozen=True)
class Rules:
    """When a match counts (docs/ritual-prices.md "Never a guess"; data file "rules")."""
    close: float = 0.86
    """At least this alike."""
    small: float = 0.935
    """Omens and currency (`small`): their families are up to 0.93 alike on the samples."""
    side: float = 0.5
    """Against every other close one, on the points where the two differ."""
    rival: float = 0.45
    """Others at least this alike are looked at that way."""
    twins: float = 0.985
    """Two fingerprints this alike: the light/dark pattern can't say which it is, only
    colours can."""
    colour: float = 0.8
    """A tile in colour: its colour map at least this alike."""
    in_colour: float = 9.0
    """A tile is in colour when its cells' red and green differ by this much somewhere."""


@dataclass
class Match:
    best: Fingerprint | None
    """The item, or None: unknown."""
    score: float = 0.0
    colour: float | None = None
    """None: the tile isn't in colour (greyed out, or a colourless item)."""
    first: Fingerprint | None = None
    """The closest one, also when it wasn't close enough."""
    second: Fingerprint | None = None
    second_score: float = 0.0
    side: float = 1.0
    why: str = ""
    """Why it is unknown."""


@dataclass
class Tile:
    """One item's rectangle from the screen, ready to compare."""
    w: int
    h: int
    nx: int
    ny: int
    red: list
    green: list
    blue: list
    keep: list[bool]
    """The points that belong to the item (not lines, ornaments, number, marker, sockets)."""
    covered: list[bool]
    """The points under something drawn over the item (the lines not counted)."""
    rects: dict[tuple[int, int], tuple[float, float, float, float]] = field(default_factory=dict)
    """A picture's size in squares -> where it is drawn, in points."""
    pixels: tuple[int, int] | None = None
    """Its size on the screen, when it was averaged to fewer points."""


class Library:
    def __init__(self, prints: list[Fingerprint], rules: Rules | None = None, meta=None):
        self.prints = prints
        self.rules = rules or Rules()
        self.meta = meta or {}
        self.by_size: dict[tuple[int, int], list[Fingerprint]] = {}
        for p in prints:
            self.by_size.setdefault((p.w, p.h), []).append(p)

    def without(self, key: str) -> "Library":
        return Library([p for p in self.prints if p.key != key], self.rules, self.meta)

    @classmethod
    def load(cls, path: Path) -> "Library":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        blob = zlib.decompress(base64.b85decode(data["patterns"]))
        prints, at = [], 0
        for e in data["items"]:
            w, h = e["size"]
            shape = tuple(e.get("picture", e["size"]))
            nx, ny = points(*shape)
            n, c = nx * ny, 2 * CELLS * CELLS * w * h
            levels = FULL if small(w, h, e["items"]) else STEPS
            if levels == FULL:
                steps = blob[at:at + n]
                at += n
            else:
                packed = blob[at:at + (n + 1) // 2]
                at += (n + 1) // 2
                steps = bytes(v for b in packed for v in (b >> 4, b & 15))[:n]
            prints.append(Fingerprint(e["key"], w, h, shape, levels, e["items"], steps,
                                      blob[at:at + c]))
            at += c
        return cls(prints, Rules(**data.get("rules", {})), data.get("meta"))

    def save(self, path: Path) -> int:
        """Writes the data file; its size in bytes."""
        blob = bytearray()
        for p in self.prints:
            s = p.pattern + b"\0" * (len(p.pattern) % 2)
            blob += (p.pattern if p.levels == FULL else
                     bytes(a << 4 | b for a, b in zip(s[::2], s[1::2]))) + p.colours
        data = {"_comment": self.meta.get("comment", ""),
                "meta": {k: v for k, v in self.meta.items() if k != "comment"},
                "rules": self.rules.__dict__,
                "items": [{"key": p.key, "size": [p.w, p.h], "items": p.items}
                          | ({"picture": list(p.picture)} if p.picture != (p.w, p.h) else {})
                          for p in self.prints],
                "patterns": base64.b85encode(zlib.compress(bytes(blob), 9)).decode("ascii")}
        text = json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n"
        Path(path).write_text(text, encoding="utf-8", newline="\n")
        return len(text.encode("utf-8"))

    # ---- comparing ----

    def match(self, tile: Tile, unique: bool | None = None, among=None) -> Match:
        """`unique`: True: only pictures of uniques, False: only of the others. `among`: only
        these fingerprints."""
        prints = among or [
            p for p in self.by_size.get((tile.w, tile.h), ())
            if unique is None or any((i["kind"] == "unique") == unique for i in p.items)]
        if not prints:
            return Match(None, why="no known item has this size")
        nx, ny, keep = tile.nx, tile.ny, tile.keep
        radius = max(1, round(RADIUS * nx / points(tile.w, tile.h)[0]))
        near = box_mean([float(c) for c in tile.covered], nx, ny, radius)
        apart_from = [k and c < COVERED for k, c in zip(keep, near)]
        plain = [v if k else BACK_GREY
                 for v, k in zip(grey(tile.red, tile.green, tile.blue), keep)]
        pattern = relief(plain, nx, ny, radius)
        seen = [v if k else 0.0 for v, k in zip(pattern, apart_from)]
        found = self._likely(prints, seen, tile)
        rules, ranked = self.rules, []
        size = math.sqrt(sumprod(seen, seen))
        if size == 0:
            return Match(None, why="nothing is drawn there")
        units = {FULL: [v / size for v in seen]}
        if any(p.levels != FULL for p in found):     # cut off as their fingerprints are
            top = brightest(pattern) or math.inf
            cut = [max(-top, min(top, v)) for v in seen]
            size = math.sqrt(sumprod(cut, cut))
            units[STEPS] = [v / size for v in cut]
        for p in found:
            v = [a if k else 0.0 for a, k in zip(p.drawn(tile), apart_from)]
            n = math.sqrt(sumprod(v, v)) or 1.0
            v = [a / n for a in v]
            ranked.append((sumprod(units[p.levels], v), p, v))
        ranked.sort(key=lambda r: -r[0])
        score, first, v = ranked[0]
        unit = units[first.levels]
        out = Match(None, score, first=first)
        if len(ranked) > 1:
            out.second_score, out.second = ranked[1][0], ranked[1][1]
        if score < (rules.small if first.levels == FULL else rules.close):
            out.why = "nothing known is close enough"
            return out
        colours = colour_map(tile.red, tile.green, tile.blue, nx, ny, tile.w, tile.h, keep)
        half = len(colours) // 2
        in_colour = max(abs(c or 0) for c in colours[:half]) >= rules.in_colour

        def fits(p: Fingerprint) -> float:
            seen = [(a, b - 128) for a, b in zip(colours, p.colours) if a is not None]
            return _alike(*map(list, zip(*seen)))
        if in_colour:
            out.colour = fits(first)
        for other_score, other, u in ranked[1:]:
            if other_score < rules.rival:
                break
            apart = [a - b for a, b in zip(v, u)]
            gap = sumprod(apart, apart) / 2        # 1 - how alike the two are
            side = 0.0 if gap < 1 - rules.twins else sumprod(unit, apart) / score / gap
            if side < rules.side and in_colour and (
                    out.colour >= rules.colour + 0.1 and fits(other) < rules.colour):
                continue   # the same shapes in other colours
            if side < out.side:
                out.side, out.second, out.second_score = side, other, other_score
        if out.side < rules.side:
            out.why = f"too close to {out.second.names[0]}"
        elif in_colour and out.colour < rules.colour:
            out.why = "its colours don't fit"
        else:
            out.best = first
        return out

    @staticmethod
    def _likely(prints, seen, tile: Tile, count: int = 8, most: int = 100) -> list[Fingerprint]:
        """The closest ones by every third point: `count`, more of a large family."""
        if len(prints) <= count:
            return prints
        nx, ny = tile.nx, tile.ny
        scores = []
        for shape in {p.picture for p in prints}:
            left, top, width, height = tile.rects[shape]
            fx, fy = points(*shape)
            columns = [(i, int((i + 0.5 - left) * fx / width)) for i in range(1, nx, 3)
                       if 0 <= i + 0.5 - left < width]
            at, from_ = [], []
            for j in range(1, ny, 3):
                v = j + 0.5 - top
                if 0 <= v < height:
                    source = int(v * fy / height) * fx
                    for i, a in columns:
                        if tile.keep[j * nx + i]:
                            at.append(seen[j * nx + i])
                            from_.append(source + a)
            pick = itemgetter(*from_)
            for p in prints:
                if p.picture == shape:
                    v = [a - p.levels for a in pick(p.pattern)]
                    scores.append((sumprod(at, v) / math.sqrt(sumprod(v, v) or 1), p))
        scores.sort(key=lambda s: -s[0])
        enough = (scores[0][0] - 0.05 * math.sqrt(sumprod(at, at))) if scores else 0.0
        return [p for i, (s, p) in enumerate(scores[:most]) if i < count or s > enough]


def _alike(a: list[float], b: list[float]) -> float:
    n = len(a)
    ma, mb = sum(a) / n, sum(b) / n
    top = sumprod(a, b) - n * ma * mb
    size = (sumprod(a, a) - n * ma * ma) * (sumprod(b, b) - n * mb * mb)
    return top / math.sqrt(size) if size > 0 else 0.0
