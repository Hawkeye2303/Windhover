"""Reading an item grid (docs/ritual-prices.md): the grid finder, the matching and its "never a
guess". Every picture is made here; no game picture, no screenshot (the maintainer's samples are
checked by tools/ritual_check.py)."""
import random
import tempfile
import unittest
from pathlib import Path

import tests  # noqa: F401  (adds src/ to sys.path)

try:
    from PySide6.QtGui import QImage
except ImportError:
    raise unittest.SkipTest("PySide6 is not installed") from None

from windhover.item_grid import fingerprints as fp
from windhover.item_grid.grid import LINE_SHIFT, Grid, expected_square, find_grid
from windhover.item_grid.tiles import Marks, Reader

SQUARE = expected_square(1080)
NO_MARKS = Marks([[0, 90], [90, 0]] * 8, [[0, 90], [90, 0]] * 8, {})
BACK = tuple(int(b) for b in fp.BACKGROUND)


def art(seed: str, w: int = 1, h: int = 1, base: str = "", part: float = 1.0):
    """A made-up picture at the fingerprint's size: smooth coloured spots, red, green, blue.
    With `base`: that picture, with only `part` of the spots its own."""
    nx, ny = fp.points(w, h)
    planes = [[float(b)] * (nx * ny) for b in fp.BACKGROUND]
    count = 26 * w * h
    dice, own = random.Random(base or seed), random.Random(seed)
    for i in range(count):
        d = own if i >= count * (1 - part) else dice
        x, y, r = d.uniform(8, nx - 8), d.uniform(8, ny - 8), d.uniform(2, 5)
        colour = [d.uniform(20, 220) for _ in range(3)]
        for j in range(max(0, int(y - r)), min(ny, int(y + r) + 1)):
            for k in range(max(0, int(x - r)), min(nx, int(x + r) + 1)):
                if (k - x) ** 2 + (j - y) ** 2 < r * r:
                    for p, c in zip(planes, colour):
                        p[j * nx + k] = c
    return planes


def fingerprint(name: str, planes, w: int = 1, h: int = 1, kind: str = "exchange"):
    return fp.make(name, w, h, (w, h), [{"name": name, "kind": kind}], *planes)


class Screen:
    """A made-up window: a grid of thin lines, items drawn into it as the game does."""

    def __init__(self, x=40.3, y=30.8, cols=12, rows=10, size=(760, 640), square=SQUARE):
        self.x, self.y, self.square, (self.w, self.h) = x, y, square, size
        self.data = bytearray(bytes([8, 9, 10, 255]) * (self.w * self.h))
        for c in range(cols + 1):
            for i, part in self.line(x + c * square):
                for j in range(int(y), int(y + rows * square)):
                    self.dot(i, j, *(9 + 60 * part * k for k in (1, 0.8, 0.5)))
        for r in range(rows + 1):
            for j, part in self.line(y + r * square):
                for i in range(int(x), int(x + cols * square)):
                    self.dot(i, j, *(9 + 60 * part * k for k in (1, 0.8, 0.5)))

    @staticmethod
    def line(at: float):
        """A thin line's two pixels and their shares; the game's lie just before the edge."""
        at -= LINE_SHIFT * SQUARE + 0.5
        return (int(at), 1 - at % 1), (int(at) + 1, at % 1)

    def dot(self, i, j, r, g, b):
        at = (j * self.w + i) * 4
        self.data[at:at + 3] = bytes(max(0, min(255, round(v))) for v in (b, g, r))

    def draw(self, planes, col, row, w=1, h=1, grey=False):
        nx, _ = fp.points(w, h)
        x0, y0, pw, ph = fp.placed(self.x + col * self.square, self.y + row * self.square,
                                   self.square, w, h, (w, h))
        drawn = [fp.draw(fp.in_rows(p, nx), pw, ph, 0, 0, pw, ph) for p in planes]
        if grey:
            drawn = [[0.57 * v for v in fp.grey(*drawn)]] * 3
        for j in range(1, ph - 1):
            for i in range(1, pw - 1):
                self.dot(x0 + i, y0 + j, *(p[j * pw + i] for p in drawn))

    def image(self):
        return QImage(bytes(self.data), self.w, self.h, self.w * 4,
                      QImage.Format.Format_RGB32).copy()

    def reader(self, prints):
        grid = find_grid(self.image(), 12, 10, self.square)
        return Reader(bytes(self.data), self.w, self.h, grid, fp.Library(prints), NO_MARKS)


class GridTests(unittest.TestCase):
    def test_found_where_it_is(self):
        for x, y in ((40.3, 30.8), (77.0, 50.5)):
            with self.subTest(x=x):
                grid = find_grid(Screen(x, y).image(), 12, 10, SQUARE)
                self.assertIsNotNone(grid)
                self.assertAlmostEqual(grid.x, x, delta=0.12)
                self.assertAlmostEqual(grid.y, y, delta=0.12)
                self.assertAlmostEqual(grid.square, SQUARE, delta=0.05)

    def test_no_grid_and_a_larger_one_are_refused(self):
        self.assertIsNone(find_grid(Screen(cols=0, rows=0).image(), 12, 10, SQUARE))
        larger = Screen(cols=12, rows=12, size=(760, 720))
        self.assertIsNone(find_grid(larger.image(), 12, 10, SQUARE))
        self.assertIsNotNone(find_grid(larger.image(), 12, 12, SQUARE))   # any size works


MARKS = Path(__file__).resolve().parents[1] / "data" / "item_marks.json"


@unittest.skipUnless(MARKS.is_file(), "the marks aren't in this copy")
class NumberTests(unittest.TestCase):
    """The game's own digit shapes, drawn over made-up pictures."""

    def read(self, number, planes, height=1080, grey=False):
        square = expected_square(height)
        s = square / SQUARE
        screen = Screen(40.3, 30.8, 1, 1, (int(100 * s), int(90 * s)), square)
        screen.draw(planes, 0, 0, grey=grey)
        marks, x, white = Marks.load(MARKS), 5.0, 150 if grey else 250
        for c in str(number) if number else "":
            shape = [[int(v, 16) / 15 for v in r] for r in marks.digits[c][0].split("/")]
            light = fp.draw(shape, screen.w, screen.h, round(40.3 + x * s), round(30.8 + 5 * s),
                            len(shape[0]) * s, len(shape) * s)
            for i, v in enumerate(light):
                for k in range(3 if v > 0 else 0):
                    screen.data[i * 4 + k] = round(screen.data[i * 4 + k] * (1 - v) + white * v)
            x += len(shape[0])
        reader = Reader(bytes(screen.data), screen.w, screen.h, Grid(40.3, 30.8, square, 1, 1),
                        fp.Library([]), marks)
        return reader.number(0, 0)

    def test_1_to_40_never_a_wrong_one(self):
        for height, grey in ((1080, False), (1080, True), (1440, False)):
            planes, right = art("numbers"), 0
            for number in range(1, 41):
                reach, value = self.read(number, planes, height, grey)
                with self.subTest(number=number, height=height, grey=grey):
                    self.assertIn(value, (number, None))       # not sure: None, "each"
                    self.assertGreater(reach, 0)
                right += value == number
            self.assertGreaterEqual(right, 12, (height, grey))

    def test_none_on_a_smaller_screen(self):
        self.assertIsNone(self.read(14, art("numbers"), 900)[1])


class MatchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.arts = {n: art(n) for n in ("one", "two", "three", "four")}
        cls.prints = [fingerprint(n, a) for n, a in cls.arts.items()]

    def read(self, prints, planes, **how):
        screen = Screen()
        screen.draw(planes, 3, 2, **how)
        items = screen.reader(prints).items()
        self.assertEqual([(i.col, i.row) for i in items], [(3, 2)])
        return items[0]

    def test_in_colour_and_greyed_out(self):
        for name, planes in self.arts.items():
            for grey in (False, True):
                with self.subTest(name=name, grey=grey):
                    item = self.read(self.prints, planes, grey=grey)
                    self.assertEqual(item.names, [name], item.match)
                    self.assertEqual(item.match.colour is None, grey)

    def test_an_unknown_item_is_never_another(self):
        for name, planes in self.arts.items():
            others = [p for p in self.prints if p.key != name]
            with self.subTest(name):
                item = self.read(others, planes)
                self.assertEqual(item.names, [])
                self.assertTrue(item.match.why)

    def test_a_family_that_differs_in_small_parts(self):
        """Told apart when both are known; with the right one missing: unknown."""
        relative = art("relative", base="one", part=0.12)
        both = [*self.prints, fingerprint("relative", relative)]
        self.assertEqual(self.read(both, relative, grey=True).names, ["relative"])
        self.assertEqual(self.read(both, self.arts["one"], grey=True).names, ["one"])
        self.assertEqual(self.read(self.prints, relative, grey=True).names, [])

    def test_the_same_shapes_in_two_colours(self):
        """Only colours can say which; greyed out nothing can."""
        red, green, blue = self.arts["one"]
        swapped = [green, red, blue]
        scale = [(0.299 * r + 0.587 * g) / max(1.0, 0.299 * g + 0.587 * r)
                 for r, g in zip(red, green)]      # as light as the first at every point
        swapped = [[v * s for v, s in zip(p, scale)] for p in swapped[:2]] + [blue]
        both = [*self.prints, fingerprint("swapped", swapped)]
        self.assertEqual(self.read(both, self.arts["one"]).names, ["one"])
        greyed = self.read(both, self.arts["one"], grey=True)
        self.assertEqual(greyed.names, [])
        self.assertIn("too close to", greyed.match.why)

    def test_a_dark_unique_with_a_few_shining_points(self):
        """Apron of Emiran (a real picture, 2026-12-27) was "?" at 0.842: its fingerprint is cut
        off at its brightest 2 %, the screen's side wasn't."""
        planes = [[b + 0.25 * (v - b) for v in p] for p, b in zip(art("dark", 2, 3),
                                                                 fp.BACKGROUND)]
        dice = random.Random(3)
        nx, ny = fp.points(2, 3)
        for _ in range(7):
            x, y = dice.randrange(6, nx - 6), dice.randrange(6, ny - 6)
            for at in ((y + j) * nx + x + i for j in range(3) for i in range(3)):
                for p in planes:
                    p[at] = 250.0
        print_ = fingerprint("dark", planes, 2, 3, "unique")
        screen = Screen()
        screen.draw(planes, 2, 2, 2, 3)
        match = screen.reader([print_]).read(2, 2, 2, 3, True).match
        self.assertIs(match.best, print_, match)

    def test_only_items_of_the_same_size_are_compared(self):
        tall = fingerprint("tall", art("tall", 1, 2), 1, 2)
        item = self.read([tall], self.arts["one"])
        self.assertEqual(item.match.why, "no known item has this size")

    def test_other_sizes_of_the_game(self):
        for height in (900, 1440):
            square = expected_square(height)
            screen = Screen(size=(int(13.5 * square), int(11.5 * square)), square=square)
            screen.draw(self.arts["two"], 5, 5)
            with self.subTest(height):
                item = screen.reader(self.prints).items()[0]
                self.assertIn(item.names, (["two"], []))      # right or "?", never another
                self.assertIs(item.match.first, self.prints[1])


@unittest.skipUnless(MARKS.is_file(), "the marks aren't in this copy")
class DeferredTests(unittest.TestCase):
    """A deferred item: a round marker, a silver frame, or both, each found by itself. Before,
    the marker was only left out with a frame around it, and an item just deferred was "?"."""
    SIZES = ((1, 1), (1, 3), (2, 2), (2, 3), (2, 4))

    @classmethod
    def setUpClass(cls):
        cls.marks = Marks.load(MARKS)
        cls.arts = {(n, w, h): art(f"{n} {w}{h}", w, h) for w, h in cls.SIZES for n in "ab"}
        cls.prints = [fingerprint(f"{n} {w}{h}", planes, w, h,
                                  "exchange" if (w, h) == (1, 1) else "unique")
                      for (n, w, h), planes in cls.arts.items()]

    def put(self, screen, rows, x, y, inside=lambda i, j: True, light=1.0):
        for j, row in enumerate(rows):
            for i, v in enumerate(row):
                if inside(i, j):
                    screen.dot(x + i, y + j, *[v * light] * 3)

    def read(self, w, h, over, grey, name="a", prints=None):
        """One item at column 2, row 3, with its ornaments or its number, and what's `over` it."""
        screen, light = Screen(), 1.0 if grey else 1.7
        screen.draw(self.arts[name, w, h], 2, 3, w, h, grey=grey)
        x0, y0 = int(screen.x + 2 * SQUARE + .5), int(screen.y + 3 * SQUARE + .5)
        x1, y1 = int(screen.x + (2 + w) * SQUARE + .5), int(screen.y + (3 + h) * SQUARE + .5)
        if (w, h) == (1, 1):
            digit = [[int(v, 16) * 17 for v in r] for r in self.marks.digits["1"][0].split("/")]
            self.put(screen, digit, x0 + 5, y0 + 5, light=0.6 if grey else 1.0)
        else:
            corner = lambda i, j: i + j < 27                                       # noqa: E731
            self.put(screen, self.marks.top_left, x0, y0, corner, light)
            self.put(screen, self.marks.bottom_right, x1 - 18, y1 - 18,
                     lambda i, j: corner(17 - i, 17 - j), light)
        if "socket" in over:
            mx, my = (x0 + x1) / 2, (y0 + y1) / 2
            for j in range(int(my) - 19, int(my) + 19):
                for i in range(int(mx) - 19, int(mx) + 19):
                    far = ((i - mx) ** 2 + (j - my) ** 2) ** 0.5
                    if far < 18:
                        screen.dot(i, j, *[95 if far > 14 else 20] * 3)
        if "frame" in over:
            for j in range(y0, y1):
                for i in range(x0, x1):
                    v = {1: 62, 2: 18, 3: 105, 4: 11}.get(min(i - x0, j - y0, x1 - 1 - i, y1 - 1 - j))
                    if v:
                        screen.dot(i, j, *[v * light] * 3)
        if "marker" in over:
            self.put(screen, self.marks.marker, x1 - 24, y1 - 24, lambda i, j:
                     (i - 12.4) ** 2 + (j - 12.6) ** 2 <= 9.6 ** 2, light)
        reader = screen.reader(prints or self.prints)
        reader.marks = self.marks
        return reader.items()

    def test_marker_and_frame_alone_and_together(self):
        for w, h in self.SIZES:
            for grey in (True, False):
                for over in ((), ("marker",), ("frame",), ("marker", "frame")):
                    with self.subTest(size=(w, h), grey=grey, over=over):
                        [item] = self.read(w, h, over, grey)
                        self.assertEqual(((item.w, item.h), item.names), ((w, h), [f"a {w}{h}"]),
                                         item.match)
                        self.assertEqual(item.deferred, bool(over))
                        self.assertEqual(item.stack, 1 if (w, h) == (1, 1) else None)

    def test_with_a_socket(self):
        for w, h in ((2, 2), (2, 3), (2, 4)):
            for over in (("marker",), ("frame",), ("marker", "frame")):
                with self.subTest(size=(w, h), over=over):
                    [item] = self.read(w, h, (*over, "socket"), True)
                    self.assertEqual((item.names, item.deferred), ([f"a {w}{h}"], True), item.match)

    def test_an_unknown_deferred_item_is_never_another(self):
        for w, h in self.SIZES:
            others = [p for p in self.prints if p.key != f"b {w}{h}"]
            for over in (("marker",), ("marker", "frame")):
                with self.subTest(size=(w, h), over=over):
                    items = self.read(w, h, over, True, "b", others)
                    self.assertEqual([i.names for i in items], [[]] * len(items))

    def test_two_that_differ_only_under_the_marker(self):
        """What the marker hides can't be known: "?", not one of the two."""
        planes = [list(p) for p in self.arts["a", 1, 1]]
        nx, ny = fp.points(1, 1)
        for j in range(ny - 18, ny - 6):
            for i in range(nx - 18, nx - 6):
                for p in planes:
                    p[j * nx + i] = 220.0 if (i + j) % 7 < 3 else 20.0
        self.arts["twin", 1, 1] = planes
        self.addCleanup(self.arts.pop, ("twin", 1, 1))
        prints = [*self.prints, fingerprint("twin", planes)]
        for name in ("a", "twin"):
            [clear] = self.read(1, 1, (), True, name, prints)
            self.assertEqual(clear.names, ["twin" if name == "twin" else "a 11"])
            [hidden] = self.read(1, 1, ("marker",), True, name, prints)
            self.assertEqual(hidden.names, [])
            self.assertIn("too close to", hidden.match.why)


class FileTests(unittest.TestCase):
    def test_saved_and_loaded_the_same(self):
        prints = [fingerprint("one", art("one")),
                  fingerprint("sword", art("sword", 1, 3), 1, 3, "unique")]
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "prints.json"
            fp.Library(prints, fp.Rules(close=0.9), {"source": "made here"}).save(path)
            loaded = fp.Library.load(path)
        self.assertEqual(loaded.prints, prints)
        self.assertEqual((loaded.rules.close, loaded.meta["source"]), (0.9, "made here"))


if __name__ == "__main__":
    unittest.main()
