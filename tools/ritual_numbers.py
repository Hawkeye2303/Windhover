"""Stack numbers 1 to 40 drawn over real item pictures and read back (docs/ritual-prices.md
"Stack numbers"), and the numbers in the maintainer's screenshots' inventories:

    .venv\\Scripts\\python tools\\ritual_numbers.py drawn <window height> <colour|grey> [pictures]
    .venv\\Scripts\\python tools\\ritual_numbers.py real

The drawn digits are the game's own shapes from the counters (data/item_marks.json), so
"drawn" tests the pictures behind them and the sizes, "real" the shapes. No network.
"""
import random
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tools")]

from PySide6.QtGui import QImage                                     # noqa: E402

import ritual_check                                                  # noqa: E402
import ritual_synthetic as synthetic                                 # noqa: E402
from windhover.item_grid import fingerprints as fp                   # noqa: E402
from windhover.item_grid.grid import expected_square, find_grid      # noqa: E402
from windhover.item_grid.tiles import AT_1080, Marks, Reader         # noqa: E402


def drawn(height: int, grey: bool, pictures: int) -> None:
    library = fp.Library.load(ROOT / "data/item_fingerprints.json")
    marks = Marks.load(ROOT / "data/item_marks.json")
    small = [p for p in library.prints if fp.small(p.w, p.h, p.items)]
    dice, count, wrong = random.Random(f"{height} {grey}"), Counter(), Counter()
    s = expected_square(height) / AT_1080
    # behind the number each time: an item's own picture (its "1" isn't drawn)
    for p in dice.sample(small, pictures):
        data, w, h, grid = synthetic.scene(p, height, grey, dice, "half", number=False)
        for number in range(1, 41):
            shot = bytearray(data)
            x = 5.0
            for c in str(number):
                sample = dice.choice(marks.digits[c])
                shape = [[int(v, 16) / 15 for v in r] for r in sample.split("/")]
                rect = (round((grid.x + x * s)), round(grid.y + 5 * s), len(shape[0]) * s,
                        len(shape) * s)
                light = fp.draw(shape, w, h, *rect)
                white = 150 if grey else 250
                for i, v in enumerate(light):
                    if v > 0:
                        for k in range(3):
                            shot[i * 4 + k] = round(shot[i * 4 + k] * (1 - v) + white * v)
                x += len(shape[0]) + dice.choice((0, 0, 1))
            r = Reader(bytes(shot), w, h, grid, library, marks)
            value = r.number(0, 0)[1]
            word = "right" if value == number else "unread" if value is None else "WRONG"
            count[word] += 1
            if word != "right":
                wrong[(word, number, value)] += 1
    print("COUNTS", height, "grey" if grey else "colour", dict(count),
          "most often:", [f"{w} {n} as {v}: {c}" for (w, n, v), c in sorted(
              wrong.items(), key=lambda i: (i[0][0] != "WRONG", -i[1]))[:6]])


def real() -> None:
    library = fp.Library.load(ROOT / "data/item_fingerprints.json")
    marks = Marks.load(ROOT / "data/item_marks.json")
    for n in range(1, 8):
        image = QImage(str(ritual_check.SAMPLES / f"Ritual_{n}.png")).convertToFormat(
            QImage.Format.Format_RGB32)
        x = image.width() // 2
        image = image.copy(x, 0, image.width() - x, image.height())
        grid = find_grid(image, 12, 5, expected_square(image.height()))
        r = Reader(bytes(image.constBits()), image.width(), image.height(), grid, library, marks)
        print(f"Ritual_{n} inventory:", ", ".join(
            f"({i.col + 1},{i.row + 1}) {i.names[0] if i.names else '?'} = {i.stack}"
            for i in r.items() if i.numbered))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    if sys.argv[1] == "real":
        real()
    else:
        drawn(int(sys.argv[2]), sys.argv[3] == "grey",
              int(sys.argv[4]) if len(sys.argv) > 4 else 40)
