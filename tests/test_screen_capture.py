"""The one screen read (CLAUDE.md section 1 "Screen", docs/remnant-ocr.md): only
screen/capture.py asks for the screen, only the Runeshape check calls it, nothing there talks
to the game, and Windows' text recognition reads a picture made here end to end.

Pictures from the game (the maintainer's samples) go under tests/fixtures/remnant/, cropped to
the panel and checked for anything private first, each with a JSON beside it listing the
rows expected; `SampleTests` runs every one (skipped while there are none). They only test
reading and finding the panel (the maintainer's decision, 2026-12-15): every reward kind is
covered by text in tests/test_runeshape.py."""
import json
import os
import re
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401  (adds src/ to sys.path)
from tests import system_fakes
from windhover.pricing.exchange_ids import ExchangeIds
from windhover.runeshape.panel import find_panel
from windhover.runeshape.rewards import Catalogue, Settings
from windhover.screen.capture import NOT_IN_FRONT, CaptureError, Frame, capture_game_left

ROOT = Path(tests.__file__).resolve().parents[1]
SRC = ROOT / "src" / "windhover"
SAMPLES = Path(__file__).parent / "fixtures" / "remnant"

SCREEN_CALLS = re.compile(r"\b(BitBlt|StretchBlt|PrintWindow|CreateDIBSection|GetDC|GetWindowDC|"
                          r"CopyFromScreen|grabWindow|ImageGrab|DesktopDuplication|"
                          r"IDXGIOutputDuplication|GraphicsCapture)\b")


SCREEN_FILES = [*(SRC / "screen").glob("*.py"), *(SRC / "system").glob("*/picture.py"),
                *(SRC / "system").glob("*/text_recognition.py")]


def sources():
    for path in SRC.rglob("*.py"):
        yield path, path.read_text(encoding="utf-8")


class RuleTests(unittest.TestCase):
    def test_only_the_picture_part_touches_the_screen_and_only_capture_py_asks_it(self):
        found = sorted(p.relative_to(SRC).as_posix() for p, text in sources()
                       if SCREEN_CALLS.search(text))
        self.assertEqual(found, ["system/windows/picture.py"])
        users = sorted(p.relative_to(SRC).as_posix() for p, text in sources()
                       if re.search(r"system\.picture\.(?!missing\b)", text))
        self.assertEqual(users, ["screen/capture.py"])
        text = (SRC / "screen" / "capture.py").read_text(encoding="utf-8")
        self.assertEqual(text.count("system.picture.pixels("), 1)

    def test_the_rules_are_kept_whatever_the_system_part_does(self):
        """A part made up here: one picture of the window in front, only when it is the game,
        and only of its content."""
        class Picture:
            front, area, asked = (7, "Path of Exile 2", "game"), (100, 50, 1000, 800), []

            def window_in_front(self):
                return self.front

            def client_area(self, window):
                return self.area

        part = Picture()
        system_fakes.use(self, picture=part)

        def is_game(window):
            return window == ("Path of Exile 2", "game")

        def pixels(window, x, y, w, h):
            part.asked.append((window, x, y, w, h))
            return bytes([90, 90, 90, 255]) * (w * h)

        with mock.patch("windhover.screen.capture._copy_screen", pixels):
            got = capture_game_left(is_game, 0.45, 0.8)
            self.assertEqual(part.asked, [(7, 100, 50, 450, 640)])
            self.assertEqual((got.left, got.top, got.window), (100, 50, part.area))
            capture_game_left(is_game, 0.45, 0.8, lambda w, h: 5000)   # never past the window
            self.assertEqual(part.asked[1:], [(7, 100, 50, 1000, 640)])
            for part.front in ((8, "Something else", "game"), None):
                with self.assertRaises(CaptureError) as caught:
                    capture_game_left(is_game, 0.45, 0.8)
                self.assertEqual(str(caught.exception), NOT_IN_FRONT)
            self.assertEqual(len(part.asked), 2)

    def test_a_system_without_the_part_takes_no_picture(self):
        system_fakes.use(self, "picture")
        with self.assertRaises(CaptureError):
            capture_game_left(lambda window: True, 0.45, 0.8)

    def test_print_window_is_never_used(self):
        """PrintWindow would ask the game's window to draw itself: a message to the game."""
        text = (SRC / "system" / "windows" / "picture.py").read_text(encoding="utf-8")
        code = text.split('"""', 2)[2]   # the docstring may name it
        self.assertNotIn("PrintWindow(", code)
        self.assertNotIn("_user32.PrintWindow", code)

    def test_only_the_runeshape_check_captures(self):
        users = sorted(str(p.relative_to(SRC)) for p, text in sources()
                       if "capture_game_left" in text and p.name != "capture.py")
        self.assertEqual(users, [str(Path("ui") / "runeshape.py")])

    def test_only_the_check_and_the_build_check_recognise_text(self):
        users = sorted(str(p.relative_to(SRC)) for p, text in sources()
                       if re.search(r"\bocr\.recognize\(", text))
        self.assertEqual(users, ["ocr_check.py", str(Path("ui") / "runeshape.py")])

    def test_the_screen_package_never_sends_input_or_reads_the_clipboard(self):
        for path in SCREEN_FILES:
            text = path.read_text(encoding="utf-8")
            with self.subTest(path.name):
                self.assertNotRegex(text, r"\bimport\b.*\bhotkeys\b|from \.\.hotkeys")
                self.assertNotRegex(text, r"SendInput|keybd_event|mouse_event|PostMessage|"
                                          r"SendMessage|OpenClipboard|GetClipboardData")

    def test_the_screen_package_has_no_network(self):
        for path in SCREEN_FILES:
            text = path.read_text(encoding="utf-8")
            with self.subTest(path.name):
                self.assertNotRegex(text, r"\b(socket|urllib|http\.client|requests|pricing\.http)\b")

    def test_the_picture_is_never_written_by_the_screen_package(self):
        for path in SCREEN_FILES:
            text = path.read_text(encoding="utf-8")
            with self.subTest(path.name):
                self.assertNotRegex(text, r"\.save\(|write_bytes|open\([^)]*['\"]w")


class FrameTests(unittest.TestCase):
    def test_black(self):
        self.assertTrue(Frame(10, 10, bytes(400)).is_black())
        self.assertTrue(Frame(0, 0, b"").is_black())
        picture = bytearray(400)
        picture[0:3] = b"\x80\x90\xa0"
        self.assertFalse(Frame(10, 10, bytes(picture)).is_black())

    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_nothing_is_captured_when_the_game_isnt_in_front(self):
        seen = []

        def is_game(window):
            seen.append(window)
            return False

        with self.assertRaises(CaptureError) as caught:
            capture_game_left(is_game, 0.45, 0.8)
        self.assertEqual(str(caught.exception), NOT_IN_FRONT)
        self.assertLessEqual(len(seen), 1)


def _ocr_ready() -> bool:
    if sys.platform != "win32":
        return False
    from windhover.screen import ocr
    return ocr.english_available()


def catalogue() -> Catalogue:
    groups = json.loads((Path(__file__).parent / "fixtures" / "runeshape" / "exchange_names.json")
                        .read_text(encoding="utf-8"))["groups"]
    names = [n for g in groups.values() for n in g] + list(ExchangeIds.from_file().by_name)
    return Catalogue.build(names, Settings.load())


CATALOGUE = catalogue()


def drawn_panel(rows: list[str], scale: float = 1.0):
    """A picture made here: parchment, the rows right-aligned in dark ink like the game's
    panel (no game picture). Returns (QImage ARGB32, width, height). The text is drawn from
    Windows' Georgia file itself (QRawFont): the offscreen platform the UI tests use has no
    fonts of its own, and adding one to its list would change their measurements."""
    from PySide6.QtCore import QPointF, QRect
    from PySide6.QtGui import QColor, QFont, QGlyphRun, QImage, QPainter, QRawFont
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    w, h = int(660 * scale), int(860 * scale)
    image = QImage(w, h, QImage.Format.Format_ARGB32)
    image.fill(QColor("#2b2620"))
    p = QPainter(image)
    p.fillRect(QRect(int(40 * scale), int(80 * scale), int(400 * scale), int(600 * scale)),
               QColor("#d9caa6"))
    p.setPen(QColor("#2a1d10"))
    raw = QRawFont(str(Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / "georgia.ttf"),
                   int(17 * scale), QFont.HintingPreference.PreferNoHinting)
    right = int(412 * scale)
    for i, text in enumerate(rows):
        glyphs = raw.glyphIndexesForString(text)
        advances = raw.advancesForGlyphIndexes(glyphs)
        width = sum(a.x() for a in advances)
        x = right - width
        baseline = (150 + 46 * i + 13) * scale + (raw.ascent() - raw.descent()) / 2
        positions, at = [], x
        for a in advances:
            positions.append(QPointF(at, baseline))
            at += a.x()
        run = QGlyphRun()
        run.setRawFont(raw)
        run.setGlyphIndexes(glyphs)
        run.setPositions(positions)
        p.drawGlyphRun(QPointF(0, 0), run)
    p.end()
    return image, w, h


def in_window(panel_image):
    """The drawn panel at the top-left of a 1920x1080 picture, as in the game's window: the
    check mode reads only the window's left part, like the app."""
    from PySide6.QtGui import QColor, QImage, QPainter
    image = QImage(1920, 1080, QImage.Format.Format_ARGB32)
    image.fill(QColor("#2b2620"))
    p = QPainter(image)
    p.drawImage(0, 0, panel_image)
    p.end()
    return image


def pixels(image) -> bytes:
    return bytes(image.constBits())[: image.width() * image.height() * 4]


@unittest.skipUnless(_ocr_ready(), "Windows' English text recognition isn't available here")
class RecognitionTests(unittest.TestCase):
    ROWS = ["1x Thaumaturgic Flux (Level 20)", "1x Uncut Skill Gem (Level 20)",
            "2x Greater Orb of Transmutation", "Uncut Support Gem", "Runic Alloy",
            "Unique Body Armour"]

    def test_a_drawn_panel_is_read_and_found(self):
        from windhover.screen import ocr
        for scale in (1.0, 1.5):
            with self.subTest(scale=scale):
                image, w, h = drawn_panel(self.ROWS, scale)
                lines = ocr.recognize(pixels(image), w, h)
                panel = find_panel(lines, catalogue())
                self.assertIsNotNone(panel, [l.text for l in lines])
                self.assertEqual([(r.reading.name, r.reading.quantity, r.reading.level)
                                  for r in panel.rows],
                                 [("Thaumaturgic Flux", 1, 20), ("Uncut Skill Gem", 1, 20),
                                  ("Greater Orb of Transmutation", 2, None),
                                  ("Uncut Support Gem", 1, None), ("Runic Alloy", 1, None),
                                  ("Unique Body Armour", 1, None)])

    def test_boxes_come_back_in_the_pictures_pixels(self):
        from windhover.screen import ocr
        image, w, h = drawn_panel(self.ROWS[:2])
        plain = ocr.recognize(pixels(image), w, h)
        from PySide6.QtCore import Qt
        big = image.scaled(w * 2, h * 2, Qt.AspectRatioMode.IgnoreAspectRatio,
                           Qt.TransformationMode.SmoothTransformation)
        doubled = ocr.recognize(pixels(big), w * 2, h * 2, scale=2.0)
        self.assertEqual(len(plain), len(doubled))
        for a, b in zip(plain, doubled):
            self.assertAlmostEqual(a.x + a.w, b.x + b.w, delta=3)
            self.assertAlmostEqual(a.y, b.y, delta=3)

    def test_it_runs_on_a_worker_thread(self):
        """The app reads on a worker thread (ui/runeshape.py)."""
        from windhover.screen import ocr
        image, w, h = drawn_panel(self.ROWS[:2])
        data = pixels(image)
        result = {}

        def work():
            try:
                result["lines"] = ocr.recognize(data, w, h)
            except Exception as exc:   # reported below
                result["error"] = exc

        thread = threading.Thread(target=work)
        thread.start()
        thread.join(30)
        self.assertNotIn("error", result)
        self.assertGreaterEqual(len(result["lines"]), 2)

    def test_the_check_mode_reads_a_picture_file(self):
        """`--ocr-check <png> --out <json>` (launcher.OCR_CHECK): a picture file, never the
        screen; exit 0 and the rows when the panel is there."""
        import tempfile
        from windhover import ocr_check
        image = in_window(drawn_panel(self.ROWS)[0])
        with tempfile.TemporaryDirectory() as d:
            picture, out = Path(d) / "panel.png", Path(d) / "out.json"
            image.save(str(picture), "PNG")
            self.assertEqual(ocr_check.main([str(picture), "--out", str(out)]), 0)
            report = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(report["result"], "panel")
        self.assertGreaterEqual(len(report["rows"]), 5)

    @unittest.skipUnless(os.environ.get("WINDHOVER_BUILT_EXE"),
                         "set WINDHOVER_BUILT_EXE to a built Windhover.exe to check the bundle")
    def test_the_built_exe_reads_a_picture(self):
        """The bundle carries pywinrt and the OCR works frozen (docs/remnant-ocr.md
        "Dependencies and the bundle"). The exe opens no window in this mode."""
        import subprocess
        import tempfile
        exe = os.environ["WINDHOVER_BUILT_EXE"]
        image = in_window(drawn_panel(self.ROWS)[0])
        with tempfile.TemporaryDirectory() as d:
            picture, out = Path(d) / "panel.png", Path(d) / "out.json"
            image.save(str(picture), "PNG")
            done = subprocess.run([exe, "--ocr-check", str(picture), "--out", str(out)],
                                  timeout=120)
            report = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(done.returncode, 0, report)
        self.assertTrue(report["frozen"])
        self.assertTrue(report["english"])
        self.assertEqual(report["result"], "panel")

    def test_the_size_is_checked(self):
        from windhover.screen import ocr
        with self.assertRaises(ValueError):
            ocr.recognize(b"\x00" * 12, 2, 2)


@unittest.skipUnless(_ocr_ready(), "Windows' English text recognition isn't available here")
@unittest.skipUnless(_ocr_ready(), "Windows' English text recognition isn't available here")
class SampleTests(unittest.TestCase):
    """The maintainer's pictures in tests/fixtures/remnant/ (2026-12-15: played at 1920x1080,
    received at 1456x819, cropped to the part the app reads), each with its JSON: {"rows":
    [[name, quantity, level, kind], ...]} or {"rows": null} for a picture without the
    panel. Read by the app's own `read_frame` with the real OCR, as received and scaled to
    the 1920x1080 the user plays at."""

    def samples(self):
        pictures = sorted(SAMPLES.glob("*.png")) if SAMPLES.is_dir() else []
        if not pictures:
            self.skipTest("no samples (the user's pictures go to tests/fixtures/remnant/)")
        return pictures

    def read(self, picture: Path, scale: float):
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QImage
        from PySide6.QtWidgets import QApplication
        from windhover.screen import ocr
        from windhover.screen.capture import Frame
        from windhover.ui.runeshape import read_frame
        QApplication.instance() or QApplication([])
        image = QImage(str(picture)).convertToFormat(QImage.Format.Format_ARGB32)
        if scale != 1.0:
            image = image.scaled(round(image.width() * scale), round(image.height() * scale),
                                 Qt.AspectRatioMode.IgnoreAspectRatio,
                                 Qt.TransformationMode.SmoothTransformation)
        frame = Frame(image.width(), image.height(), pixels(image))
        return read_frame(frame, CATALOGUE, Settings.load(), ocr.recognize)[1]

    def expected(self, picture: Path) -> dict:
        return json.loads(picture.with_suffix(".json").read_text(encoding="utf-8"))

    def test_every_sample_at_both_sizes(self):
        from windhover.runeshape.rewards import WEAK
        for picture in self.samples():
            meta = self.expected(picture)
            # as received and at the size played, or the scales the sample names
            scales = meta.get("scales") or sorted({1.0, meta["played_at"][0] / meta["window"][0]})
            for scale in scales:
                with self.subTest(picture.name, scale=round(scale, 2)):
                    panel = self.read(picture, scale)
                    if meta["rows"] is None:
                        self.assertIsNone(panel)
                        continue
                    self.assertIsNotNone(panel)
                    got = [[r.reading.name, r.reading.quantity, r.reading.level, r.reading.kind]
                           if r.reading else None for r in panel.rows]
                    self.assertEqual(got, meta["rows"])
                    weak = [r.line.text for r in panel.rows if r.reading.match == WEAK]
                    self.assertEqual(weak, [], "a red read")

    def test_their_labels(self):
        """What the user expects of each panel: random uniques grey and never best; the
        quantity multiplied; the gem without its level "level ?" and never best."""
        from windhover.runeshape.rewards import EXCHANGE
        from windhover.runeshape.value import BAD, NONE, mark_best, priced, unpriced
        from tests.test_runeshape import CONFIG, RULES, quote, table
        pictures = {p.stem: p for p in self.samples()}
        t = table()
        values = {}
        for stem in ("2-random-uniques", "3-orbs-gems-runes", "4-alloys-under-a-tooltip"):
            panel = self.read(pictures[stem], 1.0)
            rows = [priced(r, [quote(0.01)] * (1 if not r.reading.level_missing else 2), t,
                           CONFIG, RULES) if r.reading.kind == EXCHANGE else unpriced(r)
                    for r in panel.rows]
            mark_best(rows)
            values[stem] = rows
        uniques = values["2-random-uniques"]
        self.assertTrue(all(v.text == "not on exchange" and v.colour == NONE for v in uniques))
        self.assertFalse(any(v.best for v in uniques))
        orbs = values["3-orbs-gems-runes"]
        self.assertAlmostEqual(orbs[0].low, 0.03)           # 3 x 0.01
        self.assertTrue(orbs[0].best)                       # the only one worth 3 units
        self.assertEqual((orbs[4].text, orbs[4].colour, orbs[4].low), ("level ?", BAD, None))
        alloys = values["4-alloys-under-a-tooltip"]
        self.assertEqual(len(alloys), 7)
        self.assertAlmostEqual(alloys[6].low, 0.02)         # 2x Runic Alloy
        self.assertTrue(alloys[6].best)

    def test_the_gem_panel_labels_every_row(self):
        """The maintainer's panel of 2026-12-16 (1.0.1.50): rows 5-8 had no label. Every row
        now has one: the Verisium Pile and the seven gems grey "not on exchange", the hover
        text naming the gem's kind and its level; none is best."""
        from windhover.runeshape.value import NONE, mark_best, unpriced
        panel = self.read(self.samples_by_stem()["5-skill-and-support-gems"], 1.0)
        values = [unpriced(r) for r in panel.rows]
        self.assertEqual(len(values), 8)
        self.assertTrue(all((v.text, v.colour) == ("not on exchange", NONE) for v in values))
        self.assertEqual(mark_best(values), [])
        self.assertEqual(values[0].reasons[0], "Verisium Pile isn't traded on the Currency Exchange.")
        for v in values[1:3]:
            self.assertEqual(v.reasons[:2], ["Support gem: traded on the trade site, not the "
                                             "Currency Exchange.", "Support gems have no levels."])
        for v in values[3:]:
            self.assertEqual(v.reasons[0], "Skill gem: traded on the trade site, not the "
                                           "Currency Exchange.")
            self.assertTrue(v.reasons[1].startswith("Level not guaranteed"))

    def test_the_rune_panel(self):
        """The maintainer's second panel of 2026-12-16, which worked, kept as a regression
        sample with its prices and colours as shown: six Ancient Runes priced in exalted,
        "Unique Jewellery" not on the exchange, Best on the most valuable row that isn't red
        (Shattering, 3.2 ex, yellow: Discovery's 4.2 and Detonation's 4.0 were red)."""
        from windhover.runeshape.value import BAD, NONE, WARN, mark_best, priced, unpriced
        from tests.test_runeshape import CONFIG, RULES, quote, table
        panel = self.read(self.samples_by_stem()["6-ancient-runes"], 1.0)
        t = table()   # 1 divine = 400 exalted
        shown = [(1.7, 5), (4.2, 5), (3.2, 20), (2.0, 5), (3.0, 20), (4.0, 5)]   # ex, traded
        values = [priced(r, [quote(ex / 400, volume)], t, CONFIG, RULES)
                  for r, (ex, volume) in zip(panel.rows, shown)]
        values.append(unpriced(panel.rows[6]))
        mark_best(values)
        self.assertEqual([v.text for v in values],
                         ["1.7 ex", "4.2 ex", "3.2 ex", "2 ex", "3 ex", "4 ex",
                          "not on exchange"])
        self.assertEqual([v.colour for v in values], [BAD, BAD, WARN, BAD, WARN, BAD, NONE])
        self.assertEqual([v.best for v in values], [False, False, True] + [False] * 4)

    def rebuilt(self, stem: str, keep: tuple[int, ...], smudge: int | None = None):
        """A sample's panel with only the rows in `keep`, moved to the top; the rest covered
        with the panel's own empty paper. smudge: that row's text made unreadable."""
        from PySide6.QtCore import QRect
        from PySide6.QtGui import QColor, QImage, QPainter
        picture = self.samples_by_stem()[stem]
        middles = [r.line.middle for r in self.read(picture, 1.0).rows]
        left, right, step = {"3-orbs-gems-runes": (36, 414, 36),
                             "6-ancient-runes": (32, 531, 47.4)}[stem]
        source = QImage(str(picture)).convertToFormat(QImage.Format.Format_ARGB32)
        image, width, half = source.copy(), right - left, step / 2
        p = QPainter(image)
        for place, i in enumerate(keep):
            p.drawImage(QRect(left, round(middles[0] + place * step - half), width, round(step)),
                        source, QRect(left, round(middles[i] - half), width, round(step)))
        y, end = round(middles[0] + len(keep) * step - half), round(middles[-1] + half) + 2
        while y < end:
            h = min(60, end - y)
            p.drawImage(QRect(left, y, width, h), source, QRect(left, end + 4, width, h))
            y += h
        if smudge is not None:   # strokes over the letters, the paper round them untouched
            middle = round(middles[0] + smudge * step)
            for x in range(right - 150, right - 8, 7):
                p.fillRect(QRect(x, middle - 5, 4, 9), QColor("#5b4c39"))
        p.end()
        return image

    WINDOWS = {"3-orbs-gems-runes": 819, "6-ancient-runes": 1080}
    """The height of the game's window each sample was taken from: the panel scales with it."""

    def read_image(self, image, scale: float):
        from PySide6.QtCore import Qt
        from windhover.screen import ocr
        from windhover.ui.runeshape import read_frame
        image = image.scaled(round(image.width() * scale), round(image.height() * scale),
                             Qt.AspectRatioMode.IgnoreAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
        frame = Frame(image.width(), image.height(), pixels(image))
        return read_frame(frame, CATALOGUE, Settings.load(), ocr.recognize)[1]

    def test_panels_of_1_2_3_and_6_rows_at_common_window_sizes(self):
        """1.0.15.42: panels rebuilt from real ones (720p, 1080p, 1440p, 4K). One row was
        never found; with two, a quantity or both rows could get lost."""
        for stem, order in (("3-orbs-gems-runes", (0, 1, 3)), ("6-ancient-runes", (3, 0, 2, 1, 4, 5))):
            rows = self.expected(self.samples_by_stem()[stem])["rows"]
            for count in (1, 2, 3, 6):
                if count > len(order):
                    continue
                keep = order[:count]
                image = self.rebuilt(stem, keep)
                for height in (720, 1080, 1440, 2160):
                    with self.subTest(stem, rows=count, window=height):
                        panel = self.read_image(image, height / self.WINDOWS[stem])
                        self.assertIsNotNone(panel)
                        self.assertEqual([[r.reading.name, r.reading.quantity, r.reading.level,
                                           r.reading.kind] if r.reading else None
                                          for r in panel.rows], [rows[i] for i in keep])

    def test_one_unreadable_row_of_two_keeps_the_others_price(self):
        for bad in (0, 1):
            image = self.rebuilt("3-orbs-gems-runes", (1, 3), smudge=bad)
            for height in (1080, 1440):
                with self.subTest(bad=bad, window=height):
                    panel = self.read_image(image, height / 819)
                    self.assertIsNotNone(panel)
                    good = ("Mind Rune", "Uncut Skill Gem")[bad]
                    self.assertIn(good, [r.reading.name for r in panel.rows if r.reading])

    def test_a_loot_label_is_never_taken_for_a_panel_of_one_row(self):
        """One reward's name alone, as a label on the ground: light on dark, and dark on a
        light box as loot filters colour it, up to paper's own colour."""
        from PySide6.QtCore import QPointF, QRectF
        from PySide6.QtGui import QColor, QFont, QGlyphRun, QImage, QPainter, QRawFont
        from windhover.screen import ocr
        scene = QImage(str(self.samples_by_stem()["1-vaal-relic-no-panel"])).convertToFormat(
            QImage.Format.Format_ARGB32)
        raw = QRawFont(str(Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / "georgia.ttf"),
                       16, QFont.HintingPreference.PreferNoHinting)
        names = 0
        for box, ink in (("#1a1512", "#aa9e82"), ("#d9caa6", "#2a1d10"), ("#ffffff", "#b00000")):
            image = scene.copy()
            glyphs = raw.glyphIndexesForString("3x Exalted Orb")
            advances = [a.x() for a in raw.advancesForGlyphIndexes(glyphs)]
            p = QPainter(image)
            p.fillRect(QRectF(192, 296, sum(advances) + 16, 26), QColor(box))
            p.setPen(QColor(ink))
            run = QGlyphRun()
            run.setRawFont(raw)
            run.setGlyphIndexes(glyphs)
            run.setPositions([QPointF(200 + sum(advances[:i]), 315) for i in range(len(glyphs))])
            p.drawGlyphRun(QPointF(0, 0), run)
            p.end()
            for scale in (1.0, 1080 / 819):
                with self.subTest(box=box, scale=round(scale, 2)):
                    self.assertIsNone(self.read_image(image, scale))
            names += any(CATALOGUE.read(line.text) is not None for line in
                         ocr.recognize(pixels(image), image.width(), image.height()))
        self.assertGreater(names, 0)   # the name itself was readable

    def samples_by_stem(self) -> dict:
        return {p.stem: p for p in self.samples()}


if __name__ == "__main__":
    unittest.main()
