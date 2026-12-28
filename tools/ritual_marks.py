"""Makes data/item_marks.json: the game's own marks over items, from the maintainer's own
screenshots (samples/ritual, git-ignored): the uniques' corner ornaments, the deferral marker and
the digits of its number font. Run by hand. The digits come from the gold, life and shield counters, never
from a stack number, so the stack numbers in the samples stay a test of them."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from PySide6.QtGui import QImage                                    # noqa: E402

from windhover.item_grid import fingerprints as fp, tiles           # noqa: E402

SAMPLES = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "samples" / "ritual"
OUT = ROOT / "data" / "item_marks.json"
CORNERS = {4: [(0, 0, 2, 2), (0, 2, 2, 2), (2, 4, 2, 2), (0, 7, 2, 2)],
           1: [(0, 4, 2, 2), (0, 6, 2, 2), (2, 4, 2, 4)],
           6: [(2, 0, 2, 2), (2, 2, 2, 3), (0, 4, 2, 4), (2, 5, 2, 3)]}
"""Uniques in colour, read off by eye: column, row, width, height."""
COUNTERS = [(2, (1311, 871, 60, 20), "5075167"), (6, (1306, 871, 64, 20), "5218127"),
            (6, (112, 818, 95, 18), "34653465"), (6, (112, 839, 95, 18), "23952395")]
MARKER = "live/ritual-20261228-135336-915407.png", 35, 34, 24
"""A just deferred item (no frame around the marker): x, y, size; it ends at the item's corner."""


def part(image, x, y, w, h):
    im = image.copy(x, y, w, h).convertToFormat(QImage.Format.Format_RGB32)
    data, step = bytes(im.constBits()), im.bytesPerLine()
    return [[data[j * step + k:j * step + w * 4 + k:4] for j in range(h)] for k in (2, 1, 0)]


LIFE = 0.85
"""The gold counter's digits (the stack numbers' size) against the life counter's."""


def light_shapes(low: list, cut: float) -> list[tuple[int, int, list]]:
    """Connected parts at least `cut` light, from left to right: (x0, x1, their rows)."""
    height, width = len(low), len(low[0])
    seen, out = set(), []
    for x in range(width):
        for y in range(height):
            if (x, y) in seen or low[y][x] < cut:
                continue
            todo, shape = [(x, y)], []
            seen.add((x, y))
            while todo:
                a, b = todo.pop()
                shape.append((a, b))
                for c in (a - 1, a, a + 1):
                    for d in (b - 1, b, b + 1):
                        if (0 <= c < width and 0 <= d < height and (c, d) not in seen
                                and low[d][c] >= cut):
                            seen.add((c, d))
                            todo.append((c, d))
            x0, x1 = min(a for a, _ in shape), max(a for a, _ in shape) + 1
            y0, y1 = min(b for _, b in shape), max(b for _, b in shape) + 1
            inside = set(shape)
            out.append((x0, x1, [[low[d][c] if (c, d) in inside else 0 for c in range(x0, x1)]
                                 for d in range(y0, y1)]))
    return out


def digit_shape(rows, x0: int, x1: int) -> list[list[float]]:
    """The digit whose bright core is in columns x0 to x1, with its soft edges, without its
    neighbours."""
    near = {(x, y) for y, r in enumerate(rows) for x in range(x0, x1) if r[x] >= 0.5}
    near |= {(x + i, y + j) for x, y in near for i in (-1, 0, 1) for j in (-1, 0, 1)}
    height, width = len(rows), len(rows[0])
    part = [[rows[y][x] if (x, y) in near and rows[y][x] >= 0.1 else 0.0
             for x in range(max(0, x0 - 1), min(width, x1 + 1))] for y in range(height)]
    while not any(part[0]):
        part.pop(0)
    while not any(part[-1]):
        part.pop()
    while not any(r[0] for r in part):
        part = [r[1:] for r in part]
    while not any(r[-1] for r in part):
        part = [r[:-1] for r in part]
    return part


def main() -> None:
    n = tiles.ORNAMENT
    corners = {"top_left": [], "bottom_right": []}
    for number, boxes in CORNERS.items():
        image = QImage(str(SAMPLES / f"Ritual_{number}.png"))
        for c, r, w, h in boxes:
            left, top, right, bottom = (int(o + k * tiles.AT_1080 + 0.5) for o, k in (
                (307, c), (267, r), (307, c + w), (267, r + h)))
            for key, x, y in (("top_left", left, top), ("bottom_right", right - n, bottom - n)):
                corners[key].append([fp.grey(*rows) for rows in zip(*part(image, x, y, n, n))])
    marks = {k: ["".join(f"{round(sorted(s[j][i] for s in v)[len(v) // 2]):02x}"
                         for i in range(n)) for j in range(n)] for k, v in corners.items()}
    name, x, y, n = MARKER
    marks["marker"] = ["".join(f"{round(v):02x}" for v in fp.grey(*rows))
                       for rows in zip(*part(QImage(str(SAMPLES / name)), x, y, n, n))]
    digits: dict[str, list[str]] = {}
    for number, box, text in COUNTERS:
        image = QImage(str(SAMPLES / f"Ritual_{number}.png"))
        rows = [list(map(min, zip(*r))) for r in zip(*part(image, *box))]
        peak = max(map(max, rows))
        found = [g for g in light_shapes(rows, peak * 0.5) if len(g[2]) >= 8]
        shown = [len(g[2]) for g in found]
        found = [g for g in found if len(g[2]) <= 14]
        print(number, text, len(found), shown, [(g[0], g[1] - g[0], len(g[2])) for g in found])
        if len(found) != len(text):
            print("  skipped: the digits don't line up")
            continue
        ground = sorted(v for r in rows for v in r)[len(rows) * len(rows[0]) // 3]
        for digit, (x0, x1, _) in zip(text, found):
            seen = digit_shape([[max(0.0, (v - ground) / (peak - ground)) for v in r]
                                for r in rows], x0, x1)
            if box[3] == 18:        # the life counter's digits are larger than the stacks'
                seen = fp.in_rows(fp.shrink(seen, max(3, round(LIFE * len(seen[0]))),
                                            round(LIFE * len(seen))),
                                  max(3, round(LIFE * len(seen[0]))))
                top = max(map(max, seen))
                seen = [[v / top for v in r] for r in seen]
            cells = "/".join("".join(f"{round(min(1, v) * 15):x}" for v in r) for r in seen)
            if cells not in digits.setdefault(digit, []):
                digits[digit].append(cells)
    data = {"_comment": "The game's marks over items at 1080p (docs/ritual-prices.md): the "
                        "uniques' corner ornaments and the deferral marker (grey, two hex digits "
                        "a pixel) and the digits of its number font (how white each pixel is, 0-f, row by row). "
                        "Made by tools/ritual_marks.py.",
            **marks, "digits": dict(sorted(digits.items()))}
    OUT.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(OUT.stat().st_size, "bytes; digits", {d: len(v) for d, v in digits.items()})


if __name__ == "__main__":
    main()
