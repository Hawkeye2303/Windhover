"""Checks the Ritual reader against the maintainer's screenshots (samples/ritual, git-ignored):

    .venv\\Scripts\\python tools\\ritual_check.py read [numbers]      every item against its .txt
    .venv\\Scripts\\python tools\\ritual_check.py unknown [numbers]   the same with each item's own
                                                                 fingerprint taken out
    .venv\\Scripts\\python tools\\ritual_check.py around [numbers]    the whole window again each
                                                                 time: are the others still right?
    .venv\\Scripts\\python tools\\ritual_check.py live              what is read in samples/ritual/
                                                                 live: "Save panel pictures" of
                                                                 a real session, no answers known

The .txt files are read here only, after the reading, to compare. No network.
"""
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from PySide6.QtGui import QImage                                    # noqa: E402

from windhover.item_grid.fingerprints import Library                # noqa: E402
from windhover.item_grid.grid import expected_square, find_grid     # noqa: E402
from windhover.item_grid.tiles import Marks, Reader                 # noqa: E402

SAMPLES = next(p for p in (ROOT / "samples/ritual", ROOT.parent / "Windhover/samples/ritual")
               if p.exists())


def picture(number: int, width=0.5, height=0.8):
    im = QImage(str(SAMPLES / f"Ritual_{number}.png")).convertToFormat(
        QImage.Format.Format_RGB32)
    return im.height(), im.copy(0, 0, int(im.width() * width), int(im.height() * height))


def reader(number: int, library: Library, marks: Marks) -> Reader:
    full, im = picture(number)
    grid = find_grid(im, 12, 10, expected_square(full))
    return Reader(bytes(im.constBits()), im.width(), im.height(), grid, library, marks)


def answers(number: int) -> list[dict]:
    out = []
    for line in (SAMPLES / f"Ritual_{number}.txt").read_text(encoding="utf-8").splitlines():
        m = re.match(r"Column (\d+), row (\d+), size (\d)x(\d): (.+?)(?: \(|, )(.*)", line)
        if m:
            c, r, w, h = map(int, m.groups()[:4])
            rest = m.group(6)
            stack = re.search(r"stack of (\d+)", rest)
            out.append({"at": (c - 1, r - 1), "size": (w, h), "name": m.group(5),
                        "greyed": "GREYED OUT" in rest and "NOT greyed" not in rest,
                        "deferred": "DEFERRED" in rest,
                        "marks": [] if "DEFERRED" not in rest else ["marker"] if (
                            "NO silver frame" in rest) else ["marker", "frame"],
                        "stack": int(stack.group(1)) if stack else None})
    return out


def show(m) -> str:
    second = f"{m.second.names[0]} {m.second_score:.3f} side {m.side:+.2f}" if m.second else "-"
    colour = "none" if m.colour is None else f"{m.colour:.2f}"
    return f"{m.score:.3f} colour {colour} | next {second}"


def read(numbers, library, marks) -> None:
    for number in numbers:
        start = time.perf_counter()
        r = reader(number, library, marks)
        middle = time.perf_counter()
        items = r.items()
        end = time.perf_counter()
        want = {a["at"]: a for a in answers(number)}
        print(f"== Ritual_{number}: {len(items)} items read, {len(want)} expected; grid "
              f"{(middle - start) * 1000:.0f} ms, items {(end - middle) * 1000:.0f} ms")
        for item in items:
            a = want.pop((item.col, item.row), None)
            if a is None:
                print("EXTRA", item.col, item.row, item.names, show(item.match))
                continue
            word = ("RIGHT" if a["name"] in item.names else "WRONG" if item.names else "MISSED")
            state = [n for n, x, y in (("size", (item.w, item.h), a["size"]),
                                       ("greyed", item.greyed, a["greyed"]),
                                       ("deferred", item.deferred, a["deferred"]),
                                       ("stack", item.stack, a["stack"])) if x != y]
            print(word, a["name"], "(greyed)" if a["greyed"] else "", "|", show(item.match),
                  "|", item.match.why or ", ".join(item.names),
                  f"| STATE DIFFERS: {state} {item.stack}" if state else "")
        for a in want.values():
            print("NOT SEEN", a)


def unknown(numbers, library, marks) -> None:
    for number in numbers:
        r = reader(number, library, marks)
        for item in r.items():
            if item.match.best is None:
                print(f"{number} skipped: already unknown at {item.col},{item.row}")
                continue
            r.library = library.without(item.match.best.key)
            again = r.item(item.col, item.row, r.taken())
            r.library = library
            m = again.match
            word = "?" if m.best is None else "WRONG " + " / ".join(m.best.names)
            print(f"{number} without {item.names[0]}{' (greyed)' if item.greyed else ''}: {word}"
                  f" | closest {m.first.names[0] if m.first else '-'} {show(m)} | {m.why}")


def around(numbers, library: Library, marks: Marks) -> None:
    for number in numbers:
        r = reader(number, library, marks)
        whole = {(i.col, i.row): i.names for i in r.items()}
        lost = wrong = 0
        for at, names in whole.items():
            r.library = Library([p for p in library.prints if p.names != names], library.rules)
            again = {(i.col, i.row): i.names for i in r.items()}
            for other, expected in whole.items():
                if expected != names and again.get(other) != expected:
                    lost += 1
                    print(f"{number} without {names[0]}: {expected[0]} not found any more")
            for other, found in again.items():
                if found and found != whole.get(other):
                    wrong += 1
                    print(f"{number} without {names[0]}: WRONG {found} at {other}")
        print(f"COUNTS {number}: {len(whole)} taken out, {lost} others lost, {wrong} wrong")


def live(_numbers, library: Library, marks: Marks) -> None:
    for path in sorted((SAMPLES / "live").glob("ritual-*.png")):
        im = QImage(str(path)).convertToFormat(QImage.Format.Format_RGB32)
        grid = find_grid(im, 12, 10, im.width() / 12.2)
        print(f"== {path.name}{'' if grid else ': no grid found'}")
        if grid is None:
            continue
        r = Reader(bytes(im.constBits()), im.width(), im.height(), grid, library, marks)
        for i in sorted(r.items(), key=lambda i: (i.row, i.col)):
            state = "".join(f", {word}" for word, on in (
                ("greyed", i.greyed), ("deferred", i.deferred),
                (f"stack of {i.stack}", i.stack), ("number unread", i.numbered and not i.stack))
                if on)
            print(f"  column {i.col + 1:2}, row {i.row + 1:2}, {i.w}x{i.h}: "
                  f"{' / '.join(i.names) or '?'}{state}  [{show(i.match)}]")


if __name__ == "__main__":
    what, numbers = sys.argv[1], [int(n) for n in sys.argv[2:]] or list(range(1, 9))
    lib = Library.load(ROOT / "data/item_fingerprints.json")
    lib_marks = Marks.load(ROOT / "data/item_marks.json")
    sys.stdout.reconfigure(encoding="utf-8")
    {"read": read, "unknown": unknown, "around": around, "live": live}[what](numbers, lib, lib_marks)
