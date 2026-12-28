"""Reads every known item back from a picture drawn the way the game draws it (measured on the
samples: docs/ritual-prices.md "How the game draws an item"):

    .venv\\Scripts\\python tools\\ritual_synthetic.py <window height> <colour|grey> <part/parts>
                             [omen|unique|exchange|all] [half|full|mixed|area (`drawn`)]
                             [marker,frame,socket: what the game draws over it, any of them]

For each: is it recognised, and what happens when its own fingerprint is taken out? Prints only
what isn't as it should be, then the counts. Needs the pictures of tools/ritual_download.py;
no network.
"""
import math
import random
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tools")]

from PySide6.QtGui import QImage                                     # noqa: E402

from ritual_download import RAW                                      # noqa: E402
from windhover.item_grid import fingerprints as fp                   # noqa: E402
from windhover.item_grid.grid import Grid, expected_square           # noqa: E402
from windhover.item_grid.pictures import LINEAR, _shown as shown      # noqa: E402
from windhover.item_grid.tiles import AT_1080, MARKER_DISC, Marks, Reader   # noqa: E402

GREY = 0.57
"""How bright an item that can't be afforded is left (samples)."""


def smooth(rows: list, nx: int, ny: int, left, top, width, height) -> list[float]:
    """Between the four nearest pixels only, as a graphics card does without a smaller copy
    (`fp.draw` averages first when the picture is much larger)."""
    w, h = len(rows[0]), len(rows)

    def places(n, start, size, length):
        out = []
        for i in range(n):
            p = (i + 0.5 - start) * length / size
            if 0 <= p <= length:
                a = math.floor(p - 0.5)
                out.append((i, min(max(a, 0), length - 1), min(a + 1, length - 1), p - 0.5 - a))
        return out
    out, xs = [0.0] * (nx * ny), places(nx, left, width, w)
    for j, a, b, f in places(ny, top, height, h):
        row = [p * (1 - f) + q * f for p, q in zip(rows[a], rows[b])]
        for i, c, d, g in xs:
            out[j * nx + i] = row[c] * (1 - g) + row[d] * g
    return out


def drawn(path: Path, sampling: str, width: int, tall: int, rect) -> list[list[float]]:
    """Red, green, blue and alpha as drawn on the screen. How the game makes a picture smaller
    is only known at 1080p (its half-size copy fits best); above it, it could be:
    half: the half-size copy at every size; full: the full picture; mixed: the two mixed by
    how much smaller it is drawn; area: the full picture, every pixel averaged."""
    def at(full):
        return [smooth(rows, width, tall, *rect) for rows in half(path, full)]
    if sampling == "area":
        return [fp.draw(rows, width, tall, *rect) for rows in half(path, True)]
    if sampling in ("half", "full"):
        return at(sampling == "full")
    small = QImage(str(path)).width() / rect[2]
    part = min(1.0, max(0.0, math.log2(small)))       # 0: the full picture, 1: the half
    return [[a * (1 - part) + b * part for a, b in zip(p, q)]
            for p, q in zip(at(True), at(False))]


def half(path: Path, full: bool = False):
    """The picture at half size, as the game keeps it (or `full`): red, green, blue (linear,
    times alpha) and alpha rows."""
    im = QImage(str(path)).convertToFormat(QImage.Format.Format_ARGB32)
    w, h, step, data = im.width(), im.height(), im.bytesPerLine(), bytes(im.constBits())
    alpha = [[a / 255 for a in data[j * step + 3:j * step + w * 4 + 3:4]] for j in range(h)]
    planes = [[[LINEAR[v] * a for v, a in zip(data[j * step + k:j * step + w * 4 + k:4],
                                             alpha[j])] for j in range(h)] for k in (2, 1, 0)]
    if w < 100 or full:     # a few are 80 px: too small for the half size
        return [*planes, alpha]
    nx, ny = w // 2, h // 2
    return [fp.in_rows(fp.shrink(p, nx, ny), nx) for p in (*planes, alpha)]


def draw_over(planes: list, width: int, x: float, y: float, print_, square: float, marks: Marks,
              over, light: float) -> None:
    """The deferral marker and frame as the samples have them, and one socket in the middle, on
    the red, green and blue planes. `light`: how bright (1: as on a greyed item)."""
    s = square / AT_1080
    x0, y0 = math.floor(x + .5), math.floor(y + .5)
    x1, y1 = math.floor(x + print_.w * square + .5), math.floor(y + print_.h * square + .5)

    def put(i, j, value):
        for plane in planes:
            plane[j * width + i] = min(255.0, value * light)
    if "socket" in over:
        mx, my = x + print_.w * square / 2, y + print_.h * square / 2
        for j in range(y0, y1):
            for i in range(x0, x1):
                far = math.hypot(i + .5 - mx, j + .5 - my) / s
                if far < 19:
                    put(i, j, 95 if far > 15 else 12 + 3 * far)
    if "frame" in over:
        for j in range(y0, y1):
            for i in range(x0, x1):
                inside = min(i + .5 - x0, j + .5 - y0, x1 - i - .5, y1 - j - .5) / s
                if 1 < inside < 5.5:
                    put(i, j, 65 if inside < 2.5 else 19 if inside < 3.5 else
                        110 if inside < 4.5 else 15)
    if "marker" in over:
        size, (a, b, radius) = len(marks.marker), MARKER_DISC
        n = round(size * s)
        rows = fp.in_rows(fp.draw(marks.marker, n, n, 0, 0, size * s, size * s), n)
        for j in range(n):
            for i in range(n):
                if math.hypot((i + .5) / s - a - .5, (j + .5) / s - b - .5) <= radius:
                    put(x1 - n + i, y1 - n + j, rows[j][i])


def scene(print_: fp.Fingerprint, height: int, grey: bool, dice: random.Random,
          sampling: str = "half", number: bool = True, over=(), marks: Marks | None = None):
    """(data, width, height, the grid as found: up to 0.08 px off)."""
    square = expected_square(height)
    x, y = 6 + dice.random(), 6 + dice.random()
    width, tall = int(print_.w * square + 14), int(print_.h * square + 14)
    planes = [[float(b)] * (width * tall) for b in fp.BACKGROUND]
    rect = fp.placed(x, y, square, print_.w, print_.h, print_.picture)
    *light, alpha = drawn(RAW / "icons" / f"Art~2DItems~{print_.key}.png", sampling, width,
                          tall, rect)
    for k in range(3):
        back = LINEAR[int(fp.BACKGROUND[k])]
        planes[k] = [shown(v + back * (1 - a)) for v, a in zip(light[k], alpha)]
    if grey:
        level = [v * GREY for v in fp.grey(*planes)]
        planes = [level, list(level), list(level)]
    if over:
        draw_over(planes, width, x, y, print_, square, marks, over, 1.0 if grey else 1 / GREY)
    data = bytearray(4 * width * tall)
    for k in range(3):
        data[2 - k::4] = bytes(max(0, min(255, round(v))) for v in planes[k])
    if number and not any(i["kind"] == "unique" for i in print_.items):     # a "1" in the corner
        s, white = square / 52.65, 140 if grey else 230
        for j in range(round(y + 5 * s), round(y + 15 * s)):
            for i in range(round(x + 6 * s), round(x + 8 * s)):
                data[(j * width + i) * 4:(j * width + i) * 4 + 3] = bytes([white] * 3)
    return bytes(data), width, tall, Grid(x + dice.uniform(-.08, .08), y + dice.uniform(-.08, .08),
                                          square, print_.w, print_.h, 1.0)


def main() -> None:
    height, grey = int(sys.argv[1]), sys.argv[2] == "grey"
    part, parts = map(int, sys.argv[3].split("/"))
    kind = sys.argv[4] if len(sys.argv) > 4 else ""
    sampling = sys.argv[5] if len(sys.argv) > 5 else "half"
    over = tuple(sys.argv[6].split(",")) if len(sys.argv) > 6 else ()
    library = fp.Library.load(ROOT / "data/item_fingerprints.json")
    marks = Marks.load(ROOT / "data/item_marks.json")
    prints = [p for p in library.prints if kind in ("", "all") or any(
        (n["name"].startswith("Omen of") if kind == "omen" else n["kind"] == kind)
        for n in p.items)]
    count, low = Counter(), (2.0, "")
    for p in prints[part - 1::parts]:
        dice = random.Random(f"{p.key} {height}")
        data, w, h, grid = scene(p, height, grey, dice, sampling, over=over, marks=marks)
        unique = any(i["kind"] == "unique" for i in p.items)
        item = Reader(data, w, h, grid, library, marks).read(0, 0, p.w, p.h, unique)
        m = item.match
        if item.deferred != bool({"marker", "frame"} & set(over)):
            count["DEFERRED NOT RIGHT"] += 1
        if item.greyed != grey:
            count["greyed not right"] += 1
        word = "right" if m.best is p else "wrong" if m.best else "missed"
        count[word] += 1
        low = min(low, (m.score, p.names[0]))
        if word != "right":
            print(word.upper(), height, "grey" if grey else "colour", "|", p.names[0], "| closest",
                  m.first.names[0] if m.first else "-", f"{m.score:.3f}", "side",
                  f"{m.side:+.2f}", "against", m.second.names[0] if m.second else "-", "colour",
                  m.colour and round(m.colour, 2), "|", m.why)
        m = Reader(data, w, h, grid, library.without(p.key), marks).read(0, 0, p.w, p.h,
                                                                       unique).match
        count["taken out: ?" if m.best is None else "taken out: WRONG"] += 1
        if m.best is not None:
            print("TAKEN OUT", height, "grey" if grey else "colour", "|", p.names[0], "| read as",
                  m.best.names[0], f"{m.score:.3f}", "colour", m.colour and round(m.colour, 2))
    print("COUNTS", height, "grey" if grey else "colour", kind, sampling, "+".join(over),
          dict(count),
          f"lowest {low[0]:.3f} {low[1]}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
