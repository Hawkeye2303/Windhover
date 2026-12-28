"""The maintainer's 8 screenshots as other resolutions would show them (docs/ritual-prices.md
"Other resolutions"): the window enlarged, and every item drawn anew from its own picture at
the new size, greyed out where it was, under its enlarged ornaments, number and marker.

    .venv\\Scripts\\python tools\\ritual_windows.py <window height> <half|full|mixed|area>
                                                 [width / height] [numbers]

Reads every window back and compares it with the .txt answers. Works from files only.
"""
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tools")]

from PySide6.QtCore import Qt                                        # noqa: E402
from PySide6.QtGui import QImage, QPainter                           # noqa: E402

import ritual_check                                                  # noqa: E402
import ritual_synthetic                                              # noqa: E402
from ritual_download import RAW                                      # noqa: E402
from windhover.item_grid.pictures import LINEAR, _shown as shown      # noqa: E402
from windhover.item_grid import fingerprints as fp                   # noqa: E402
from windhover.item_grid.grid import expected_square, find_grid      # noqa: E402
from windhover.item_grid.tiles import AT_1080, Marks, Reader, keep_mask   # noqa: E402

LEFT, TOP = 307.05, 267.0
"""The grid at 1080p."""


def window(number: int, height: int, wide: float, sampling: str, library) -> QImage:
    image = QImage(str(ritual_check.SAMPLES / f"Ritual_{number}.png")).scaledToHeight(
        height, Qt.TransformationMode.SmoothTransformation).convertToFormat(
        QImage.Format.Format_RGB32)
    scale, square = height / 1080, expected_square(height)
    data, width = bytearray(image.constBits()), image.width()
    unique = {n for p in library.prints for n in p.names
              if any(i["kind"] == "unique" for i in p.items)}
    for a in ritual_check.answers(number):
        (c, r), (w, h) = a["at"], a["size"]
        prints = [p for p in library.prints if a["name"] in p.names and (p.w, p.h) == (w, h)]
        if not prints:
            continue
        p = prints[0]
        x, y = LEFT * scale + c * square, TOP * scale + r * square
        x0, y0 = int(x + .5), int(y + .5)
        pw, ph = int(x + w * square + .5) - x0, int(y + h * square + .5) - y0
        rect = fp.placed(x, y, square, w, h, p.picture)
        *light, alpha = ritual_synthetic.drawn(
            RAW / "icons" / f"Art~2DItems~{p.key}.png", sampling, pw, ph,
            (rect[0] - x0, rect[1] - y0, *rect[2:]))
        planes = [[shown(v + LINEAR[int(b)] * (1 - k)) for v, k in zip(plane, alpha)]
                  for plane, b in zip(light, fp.BACKGROUND)]
        if a["greyed"]:
            level = [v * ritual_synthetic.GREY for v in fp.grey(
                *([shown(v) for v in plane] for plane in light))]
            planes = [[v + b * (1 - k) for v, k in zip(level, alpha)]    # its square stays blue
                      for b in fp.BACKGROUND]
        keep, _ = keep_mask(w, h, pw, ph, a["name"] in unique, "frame" in a["marks"], "marker" in a["marks"],
                            0.0 if a["name"] in unique else 15.0)
        for j in range(ph):
            at = ((y0 + j) * width + x0) * 4
            for i in range(pw):
                if keep[j * pw + i]:
                    data[at + i * 4:at + i * 4 + 3] = bytes(
                        max(0, min(255, round(planes[k][j * pw + i]))) for k in (2, 1, 0))
    image = QImage(bytes(data), width, height, width * 4, QImage.Format.Format_RGB32).copy()
    full = round(height * wide)
    if full <= width:
        return image
    out = QImage(full, height, QImage.Format.Format_RGB32)   # in the middle of what's left
    out.fill(0x202020)
    painter = QPainter(out)
    painter.drawImage((full - width) // 2, 0, image)
    painter.end()
    return out


def main() -> None:
    height, sampling = int(sys.argv[1]), sys.argv[2]
    wide = float(sys.argv[3]) if len(sys.argv) > 3 else 16 / 9
    library = fp.Library.load(ROOT / "data/item_fingerprints.json")
    marks = Marks.load(ROOT / "data/item_marks.json")
    count, times, low = {}, [], []
    for n in [int(v) for v in sys.argv[4:]] or range(1, 9):
        image = window(n, height, wide, sampling, library)
        part = image.copy(0, 0, image.width() - round(0.62 * height), int(0.8 * height))
        start = time.perf_counter()
        grid = find_grid(part, 12, 10, expected_square(height))
        if grid is None:
            print(f"Ritual_{n} NO GRID")
            continue
        items = Reader(bytes(part.constBits()), part.width(), part.height(), grid, library,
                       marks).items()
        times.append(time.perf_counter() - start)
        want = {a["at"]: a for a in ritual_check.answers(n)}
        for i in items:
            a = want.pop((i.col, i.row), None)
            word = ("right" if a and a["name"] in i.names else "WRONG" if i.names else "missed"
                    if a else "extra")
            kind = ("omen" if a and a["name"].startswith("Omen") else "unique") + (
                " greyed" if a and a["greyed"] else " normal")
            count[(kind, word)] = count.get((kind, word), 0) + 1
            low.append((i.match.score, a["name"] if a else "-"))
            off = [k for k, s, t in (("greyed", i.greyed, a and a["greyed"]),
                                     ("deferred", i.deferred, a and a["deferred"]),
                                     ("stack", i.stack, a and a["stack"])) if s != t]
            if word != "right" or off:
                print(f"  Ritual_{n} {word} {a and a['name']} {i.w}x{i.h} {i.names} "
                      f"{i.match.score:.3f} {i.match.why} {off}")
        for a in want.values():
            print(f"  Ritual_{n} not seen: {a['name']}")
            count[("-", "not seen")] = count.get(("-", "not seen"), 0) + 1
    print("COUNTS", height, sampling, f"{wide:.2f}", {" ".join(k): v for k, v in
                                                     sorted(count.items())},
          "lowest", [f"{s:.3f} {n}" for s, n in sorted(low)[:3]],
          f"| grid + items {min(times):.2f} to {max(times):.2f} s")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
