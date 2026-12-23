"""The Runeshape check in the app (docs/remnant-ocr.md, 1.0.1.22): when it runs, what it
shows, when the labels close, the debug crops. A fake picture and a fake OCR: the real screen
is never captured here (tests/test_screen_capture.py tests the real capture and OCR)."""
import json
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401  (adds src/ to sys.path)

try:
    from PySide6.QtCore import QPoint, QPointF
    from PySide6.QtWidgets import QLabel
    from tests.test_ui import UiTestCase, item_text
except ImportError:   # no PySide6 in this interpreter
    UiTestCase = None

from tests.test_runeshape import CATALOGUE, SCREENSHOT, SETTINGS, lines, quote, table

if UiTestCase is None:
    raise unittest.SkipTest("PySide6 is not installed")

from windhover.runeshape.panel import find_panel
from windhover.runeshape.value import mark_best, priced, unpriced
from windhover.screen.capture import CaptureError, Frame
from windhover.screen.ocr import NOT_INSTALLED, OcrUnavailable
from windhover.ui import runeshape as ui_runeshape
from windhover.ui.runeshape import (NO_PANEL, Placement, RuneshapeCheck, RuneshapeLabels,
                                    place, save_crop)

WIDTH, HEIGHT = 600, 500


def frame() -> Frame:
    return Frame(WIDTH, HEIGHT, bytes([90, 120, 150, 255]) * (WIDTH * HEIGHT), 0, 0,
                 (0, 0, 1920, 1080))


def panel():
    return find_panel(lines(SCREENSHOT), CATALOGUE)


class FakeEye:
    """The capture and the OCR the check is given: counts both, never the real screen."""

    def __init__(self, rows=SCREENSHOT, fail=None, english=True):
        self.rows, self.fail, self.has_english = rows, fail, english
        self.captures = self.reads = 0

    def english(self):
        return self.has_english

    def capture(self):
        self.captures += 1
        if self.fail:
            raise CaptureError(self.fail)
        return frame()

    def recognise(self, data, width, height, scale):
        self.reads += 1
        return lines(self.rows)


def sync_jobs(app):
    """The app's worker jobs run at once on this thread (the order of events is the same:
    work, then progress and done or failed with the job's generation)."""
    def run(work, on_progress, on_done, on_failed):
        gen = app._price_generation
        try:
            result = work(lambda text: on_progress(gen, text))
        except Exception as exc:   # noqa: BLE001 (as PriceJob)
            on_failed(gen, exc)
        else:
            on_done(gen, result)
    app._run_job = run


class RuneshapeAppTests(UiTestCase):
    def setUp(self):
        super().setUp()
        self.now = 1000.0

    def ready(self, on=True, eye=None, hovered=None):
        from tests.test_hotkeys import GAME
        app = self.make_app()
        app.settings.runeshape_read = on
        waiter = app.copy_waiter()
        waiter._clock = lambda: self.now
        app.hotkeys.manager._clock = lambda: self.now
        self.backend.window = GAME
        self.backend.hovered = hovered
        app.hotkeys.manager.update_focus()
        self.eye = eye or FakeEye()
        app._runeshape = RuneshapeCheck(app, capture=self.eye.capture,
                                        recognise=self.eye.recognise,
                                        english=self.eye.english)
        self.prices = []
        app._runeshape._start_prices = self.prices.append   # no exchange download here
        sync_jobs(app)
        return app

    def press(self, app):
        from tests.test_ui import PriceCheckTests
        result = PriceCheckTests.press(self, app)
        for _ in range(3):
            app.copy_waiter().check()
        self.now += 0.8   # past the copy's wait
        app.copy_waiter().check()
        return result

    def test_off_by_default(self):
        from windhover.config.settings import Settings
        self.assertFalse(Settings().runeshape_read)
        self.assertFalse(Settings().runeshape_save_crops)

    def test_off_a_press_that_copied_nothing_shows_no_item_and_takes_no_picture(self):
        app = self.ready(on=False)
        self.press(app)
        self.assertEqual(self.eye.captures, 0)
        self.assertEqual(app.price_window.title.text(), "No item")

    def test_on_one_picture_for_a_press_that_read_nothing(self):
        app = self.ready()
        self.press(app)
        self.assertEqual(self.backend.reads, 0)           # the clipboard wasn't read
        self.assertEqual(self.eye.captures, 1)            # one picture
        self.assertEqual(self.eye.reads, 1)               # read once (normal-sized text)
        for _ in range(3):
            app.copy_waiter().check()
        self.assertEqual(self.eye.captures, 1)            # never a second for the press
        labels = app._runeshape.labels
        self.assertTrue(labels.isVisible())
        self.assertEqual(len(labels.values), 7)
        self.assertEqual(labels.note, "Getting exchange prices…")
        self.assertEqual(len(self.prices), 1)             # the rows' prices asked once
        self.assertTrue(app.price_window is None or not app.price_window.isVisible())

    def test_a_copied_item_takes_no_picture(self):
        app = self.ready(hovered=item_text("rare_ring"))
        self.press(app)
        self.assertEqual(self.backend.reads, 1)
        self.assertEqual(self.eye.captures, 0)
        self.assertEqual(app.price_window.title.text(), "Plague Whorl")

    def test_text_that_is_no_item_takes_no_picture(self):
        """The clipboard was read: one read per press, so no picture as well."""
        app = self.ready(hovered="just some text\nmore")
        self.press(app)
        self.assertEqual(self.backend.reads, 1)
        self.assertEqual(self.eye.captures, 0)

    def test_only_nothing_copied_with_nothing_read_qualifies(self):
        from windhover.hotkeys.clipboard import NOTHING_COPIED
        app = self.ready()
        app.copy_waiter().last_reads = 0
        self.assertTrue(app.runeshape_wanted(NOTHING_COPIED))
        self.assertFalse(app.runeshape_wanted("another program is using the clipboard"))
        app.copy_waiter().last_reads = 1
        self.assertFalse(app.runeshape_wanted(NOTHING_COPIED))
        app.copy_waiter().last_reads = 0
        app.settings.runeshape_read = False
        self.assertFalse(app.runeshape_wanted(NOTHING_COPIED))

    # ---- the merge's conditions (1.0.1.32, the maintainer's list) ----

    def copies_sent(self):
        return [e for batch in self.backend.sent for e in batch if e.vk == ord("C")]

    def test_one_press_one_copy_one_picture_no_other_input(self):
        """Setting on, PoE2 in front, nothing copied: exactly the press's one copy (C down
        and up) and one picture; the read sends nothing more, ever."""
        app = self.ready()
        self.press(app)
        self.assertEqual(len(self.copies_sent()), 2)
        sent = list(self.backend.sent)
        self.assertEqual(self.eye.captures, 1)
        for _ in range(5):
            app.copy_waiter().check()
        self.assertEqual(self.backend.sent, sent)          # no second copy or key press
        self.assertEqual(self.eye.captures, 1)

    def test_the_game_not_in_front_takes_no_picture(self):
        """PoE2 lost focus during the copy's wait: no picture, the usual message."""
        app = self.ready()
        from tests.test_ui import PriceCheckTests
        PriceCheckTests.press(self, app)
        self.backend.window = ("Notepad", "Notepad")
        app.hotkeys.manager.update_focus()
        self.now += 0.8
        app.copy_waiter().check()
        self.assertEqual(self.eye.captures, 0)
        self.assertEqual(app.price_window.title.text(), "No item")

    def test_off_shows_the_usual_message_with_the_price_key_note(self):
        from windhover.config.settings import PRICE_KEY_NOTE
        app = self.ready(on=False)
        app.settings.price_key_moved = "note"
        self.press(app)
        self.assertEqual(self.eye.captures, 0)
        w = app.price_window
        self.assertEqual(w.title.text(), "No item")
        self.assertEqual(w.notes.text(), PRICE_KEY_NOTE)

    def test_no_panel_shows_the_usual_message_with_the_price_key_note(self):
        from windhover.config.settings import PRICE_KEY_NOTE
        from windhover.hotkeys.clipboard import NOTHING_COPIED
        app = self.ready(eye=FakeEye(rows=[]))
        app.settings.price_key_moved = "note"
        self.press(app)
        self.assertEqual(self.eye.captures, 1)
        w = app.price_window
        self.assertEqual(w.title.text(), "No item")
        self.assertIn(NOTHING_COPIED.split(" (")[0], w.subtitle.text())
        self.assertEqual(w.notes.text(), PRICE_KEY_NOTE)
        self.assertEqual(app.settings.price_key_moved, "done")   # once

    def test_english_missing_shows_the_language_message(self):
        app = self.ready(eye=FakeEye(english=False))
        self.press(app)
        self.assertEqual(self.eye.captures, 0)
        self.assertIn(NOT_INSTALLED, app.price_window.subtitle.text())

    def test_the_fallback_follows_the_price_key_the_user_set(self):
        """The read hangs on the price-check action, not on a key: a user's own key works."""
        app = self.ready()
        app.settings.hotkey_price_check = "Ctrl+F6"
        app.start_hotkeys()
        app.hotkeys.manager._clock = lambda: self.now
        app.hotkeys.manager.update_focus()
        self.assertEqual(app.hotkey_bindings()["price_check"], "Ctrl+F6")
        import ctypes
        from ctypes import wintypes
        from PySide6.QtCore import QByteArray
        from tests.test_ui import hotkey_id
        msg = wintypes.MSG(hWnd=None, message=0x0312, wParam=hotkey_id(app, "price_check"),
                           lParam=(0x75 << 16) | 0x2)   # WM_HOTKEY for Ctrl+F6
        app.hotkeys.nativeEventFilter(QByteArray(b"windows_dispatcher_MSG"),
                                      ctypes.addressof(msg))
        for _ in range(3):
            app.copy_waiter().check()
        self.now += 0.8
        app.copy_waiter().check()
        self.assertEqual(len(self.copies_sent()), 2)           # its one copy
        self.assertEqual(self.eye.captures, 1)
        self.assertTrue(app._runeshape.labels.isVisible())

    def test_no_panel_says_so_in_the_price_window(self):
        app = self.ready(eye=FakeEye(rows=[("Some chat line here", 40, 600, 140, 14)]))
        self.press(app)
        self.assertEqual(self.eye.captures, 1)
        w = app.price_window
        self.assertTrue(w.isVisible())
        self.assertEqual(w.title.text(), "No item")
        self.assertIsNone(app._runeshape.labels)

    def test_no_panel_text(self):
        app = self.ready(eye=FakeEye(rows=[]))
        with mock.patch.object(app.price_window_widget(), "show_problem") as show:
            self.press(app)
        text = show.call_args[0][0]
        self.assertIn("Nothing", text)
        self.assertIn(NO_PANEL, text)

    def test_a_failed_capture_says_why(self):
        app = self.ready(eye=FakeEye(fail="Couldn't read the game's picture"))
        with mock.patch.object(app.price_window_widget(), "show_problem") as show:
            self.press(app)
        self.assertIn("Couldn't read the game's picture", show.call_args[0][0])
        self.assertEqual(self.eye.reads, 0)

    def test_prices_label_the_rows_and_the_best_is_marked(self):
        app = self.ready()
        self.press(app)
        check = app._runeshape
        quotes = {0: [quote(0.5)], 1: [quote(2.0)], 3: [quote(0.02)]}
        check._prices_done(app._price_generation, (table(), quotes))
        values = check.labels.values
        self.assertEqual([v.best for v in values].count(True), 1)
        self.assertTrue(values[1].best)
        self.assertEqual(check.labels.note, "")

    def test_an_older_press_never_changes_the_labels(self):
        app = self.ready()
        self.press(app)
        check = app._runeshape
        gen = app._price_generation
        app._price_generation += 1          # a newer press
        check._prices_done(gen, (table(), {1: [quote(2.0)]}))
        self.assertFalse(any(v.best for v in check.labels.values))

    def test_failed_prices_leave_grey_labels_with_the_reason(self):
        app = self.ready()
        self.press(app)
        check = app._runeshape
        check._prices_failed(app._price_generation, OSError("no connection"))
        self.assertIn("No exchange prices", check.labels.note)
        self.assertFalse(any(v.best for v in check.labels.values))

    def test_any_hotkey_closes_the_labels(self):
        app = self.ready()
        self.press(app)
        labels = app._runeshape.labels
        app._hotkey_action_done("toggle_overlay", None)
        self.assertFalse(labels.isVisible())
        self.assertEqual(labels.closed_by, "hotkey")

    def test_turning_the_setting_off_closes_them(self):
        app = self.ready()
        self.press(app)
        app.set_runeshape_read(False)
        self.assertFalse(app._runeshape.labels.isVisible())
        self.assertFalse(self.saved().runeshape_read)

    def test_quit_closes_them(self):
        app = self.ready()
        self.press(app)
        labels = app._runeshape.labels
        app.quit()
        self.app = None
        self.assertFalse(labels.isVisible())

    def test_no_crop_is_saved_unless_asked(self):
        app = self.ready()
        folder = self.settings_path.parent / "ocr_debug"
        self.press(app)
        self.assertFalse(folder.exists())
        app.settings.runeshape_save_crops = True
        self.now += 2
        self.press(app)
        self.assertEqual(len(list(folder.glob("runeshape-*.png"))), 1)

    def test_the_options_sit_under_the_price_key(self):
        """1.0.1.53 (the maintainer's request): the Runeshape options are under the price key in
        Settings → Hotkeys, no longer in League and price checks."""
        from windhover.ui.pages import settings as page_module
        app = self.ready(on=False)
        app.open_main_window()
        app.main_window.show_page("Settings")
        page = app.main_window.settings_page
        hotkeys = page.sections[page_module.HOTKEYS]
        league = page.sections[page_module.LEAGUE]
        for box in (page.runeshape_read, page.runeshape_crops, page.runeshape_problem):
            self.assertTrue(hotkeys.isAncestorOf(box))
            self.assertFalse(league.isAncestorOf(box))

    @unittest.skipUnless(Path("C:/Windows/Fonts").is_dir(), "needs the Windows fonts")
    def test_the_hotkeys_section_fits_with_the_windows_fonts(self):
        """Every Enabled pill whole at 1280x860 and 1024x640 in every theme, with the options
        under the price key (a subprocess: tests/hotkeys_fit.py; without the Windows fonts the
        fallback font is wider and the page never fitted)."""
        import os
        import subprocess
        import sys
        import tempfile
        script = Path(__file__).resolve().parent / "hotkeys_fit.py"
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "screen.json").write_text(json.dumps({"screens": [{
                "name": "s", "x": 0, "y": 0, "width": 1920, "height": 1080,
                "logicalDpi": 96, "physicalDpi": 96}]}), encoding="utf-8")
            env = dict(os.environ, QT_QPA_PLATFORM="offscreen:configfile=screen.json",
                       QT_QPA_FONTDIR="C:/Windows/Fonts")
            done = subprocess.run([sys.executable, str(script)], capture_output=True,
                                  text=True, env=env, timeout=180, cwd=d)
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])
        result = json.loads(done.stdout.strip().splitlines()[-1])
        self.assertEqual(result["themes"], 5)
        self.assertEqual(result["cut"], {})

    def test_the_settings_page(self):
        app = self.ready(on=False)
        app.open_main_window()
        app.main_window.show_page("Settings")
        page = app.main_window.settings_page
        self.assertFalse(page.runeshape_read.isChecked())
        with mock.patch("windhover.screen.ocr.english_available", return_value=False):
            page.runeshape_read.setChecked(True)
        self.assertFalse(page.runeshape_read.isChecked())        # refused
        self.assertEqual(page.runeshape_problem.text(), NOT_INSTALLED)
        self.assertFalse(self.saved().runeshape_read)
        with mock.patch("windhover.screen.ocr.english_available", return_value=True):
            page.runeshape_read.setChecked(True)
        self.assertTrue(self.saved().runeshape_read)
        self.assertEqual(page.runeshape_problem.text(), "")
        page.runeshape_crops.setChecked(True)
        self.assertTrue(self.saved().runeshape_save_crops)


    # Windows without the English recogniser (1.0.1.31): one clear line, never a picture

    def test_no_english_recogniser_one_line_and_no_picture(self):
        app = self.ready(eye=FakeEye(english=False))
        self.press(app)
        self.assertEqual(self.eye.captures, 0)            # nothing it couldn't read
        self.assertEqual(self.eye.reads, 0)
        self.assertEqual(app._runeshape.captures, 0)
        self.assertTrue(app.price_window.isVisible())
        shown = [w.text() for w in app.price_window.findChildren(QLabel)
                 if w.isVisibleTo(app.price_window)]
        self.assertIn(NOT_INSTALLED, shown)
        self.assertFalse(any("Runeshape" in t and t != NOT_INSTALLED for t in shown))

    def test_recogniser_gone_since_the_check_the_same_line(self):
        app = self.ready()

        def gone(*args):
            raise OcrUnavailable(NOT_INSTALLED)
        app._runeshape._recognise = gone
        self.press(app)
        shown = [w.text() for w in app.price_window.findChildren(QLabel)
                 if w.isVisibleTo(app.price_window)]
        self.assertIn(NOT_INSTALLED, shown)

    def test_the_settings_page_notes_a_missing_recogniser_when_on(self):
        app = self.ready(on=True)
        with mock.patch("windhover.screen.ocr.english_available", return_value=False):
            app.open_main_window()
            app.main_window.show_page("Settings")
        page = app.main_window.settings_page
        self.assertEqual(page.runeshape_problem.text(), NOT_INSTALLED)
        self.assertTrue(page.runeshape_read.isChecked())     # the setting itself is kept


class EnglishCheckTests(unittest.TestCase):
    """screen.ocr.english_available with Windows' recogniser faked as missing (no OCR runs,
    nothing is installed)."""

    def fake(self, tags, engine=object()):
        engine_cls = types.SimpleNamespace(
            available_recognizer_languages=[types.SimpleNamespace(language_tag=t)
                                            for t in tags],
            try_create_from_language=lambda lang: engine)
        return {"winrt.windows.media.ocr": types.SimpleNamespace(OcrEngine=engine_cls),
                "winrt.windows.globalization": types.SimpleNamespace(Language=lambda t: t)}

    def check(self, tags, engine=object()):
        from windhover.screen import ocr
        with mock.patch.dict(sys.modules, self.fake(tags, engine)), \
                mock.patch.object(ocr, "_engine", None):
            return ocr.english_available()

    def test_missing(self):
        self.assertFalse(self.check(["bg-BG"]))
        self.assertFalse(self.check([]))

    def test_listed_but_not_created(self):
        self.assertFalse(self.check(["en-US"], engine=None))   # TryCreateFromLanguage: None

    def test_present(self):
        self.assertTrue(self.check(["bg-BG", "en-GB"]))

    def test_the_engine_says_the_same_line(self):
        from windhover.screen import ocr
        with mock.patch.dict(sys.modules, self.fake(["bg-BG"])), \
                mock.patch.object(ocr, "_engine", None):
            with self.assertRaises(ocr.OcrUnavailable) as caught:
                ocr._get_engine()
        self.assertEqual(str(caught.exception), NOT_INSTALLED)


class LabelsTests(UiTestCase):
    """The labels window alone: never focus, click-through, and its five ways to close."""

    def labels(self):
        self.t = 0.0
        self.cursor = QPoint(300, 250)
        self.esc = False
        self.front = True
        labels = RuneshapeLabels("gold", escape=lambda: self.esc,
                                 game_in_front=lambda: self.front,
                                 cursor=lambda: self.cursor, clock=lambda: self.t)
        self.addCleanup(labels.close_labels, "test")
        p = panel()
        placement = place(p, SETTINGS.layout, 0, 0, mapper=lambda x, y: (QPointF(x, y), 1.0))
        values = [unpriced(r) for r in p.rows]
        labels.show_rows(placement, values)
        return labels

    def test_never_focus_and_lets_clicks_through(self):
        from PySide6.QtCore import Qt
        labels = self.labels()
        for flag in (Qt.WindowType.WindowDoesNotAcceptFocus,
                     Qt.WindowType.WindowTransparentForInput,
                     Qt.WindowType.WindowStaysOnTopHint):
            self.assertTrue(labels.windowFlags() & flag, flag)
        self.assertTrue(labels.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating))
        self.assertTrue(labels.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents))
        self.assertTrue(labels.timer.isActive())
        self.assertEqual(labels.timer.interval(), 250)

    def test_closes_after_60_seconds(self):
        labels = self.labels()
        self.t = 59.0
        labels.tick()
        self.assertTrue(labels.isVisible())
        self.t = 60.0
        labels.tick()
        self.assertEqual(labels.closed_by, "timeout")
        self.assertFalse(labels.timer.isActive())         # no timer while hidden

    def test_closes_on_escape(self):
        labels = self.labels()
        self.esc = True
        labels.tick()
        self.assertEqual(labels.closed_by, "escape")

    def test_closes_when_the_game_loses_focus(self):
        labels = self.labels()
        self.front = False
        labels.tick()
        self.assertEqual(labels.closed_by, "focus")

    def test_closes_when_the_mouse_stays_away(self):
        labels = self.labels()
        self.cursor = QPoint(1800, 1000)
        labels.tick()
        self.assertTrue(labels.isVisible())               # a short slip is forgiven
        self.cursor = QPoint(300, 250)
        self.t = 0.4
        labels.tick()
        self.cursor = QPoint(1800, 1000)
        self.t = 1.0
        labels.tick()
        self.t = 1.4
        labels.tick()
        self.assertTrue(labels.isVisible())
        self.t = 1.6
        labels.tick()
        self.assertEqual(labels.closed_by, "mouse")

    def test_a_label_beside_each_row_right_of_the_panel(self):
        labels = self.labels()
        p = panel()
        left = labels.geometry().left()
        for pill in labels._pills:
            self.assertGreater(pill.left() + left, p.right)
        self.assertEqual(len(labels._pills), len(p.rows))

    def test_the_price_text_has_the_rows_colour(self):
        from windhover.runeshape.value import BAD, GOOD, NONE, WARN, RowValue
        labels = self.labels()
        t = labels.theme
        expected = {GOOD: t.label_good, WARN: t.label_warn, BAD: t.label_bad, NONE: t.muted}
        for colour, token in expected.items():
            self.assertEqual(labels.colour_of(RowValue(None, colour=colour)), token)
        # painted: the label's text pixels include the colour
        p = panel()
        from tests.test_runeshape import CONFIG, RULES
        values = [priced(r, [quote(0.5)], table(), CONFIG, RULES) for r in p.rows[:5]]
        values += [unpriced(r) for r in p.rows[5:]]
        labels.set_values(values)
        from PySide6.QtGui import QFontDatabase
        if not QFontDatabase.families():
            self.skipTest("no fonts on this test platform: text isn't drawn")
        image = labels.grab().toImage()
        for pill in labels._pills[:5]:   # right of the bar: the text itself is green
            green = sum(1 for x in range(int(pill.left() + labels.BAR + 3), int(pill.right()))
                        for y in range(int(pill.top()), int(pill.bottom()))
                        if image.pixelColor(x, y).name() == t.good)
            self.assertGreater(green, 10)

    def test_the_best_row_says_best(self):
        labels = self.labels()
        p = panel()
        from tests.test_runeshape import CONFIG, RULES
        values = [priced(r, [quote(i + 1.0)], table(), CONFIG, RULES)
                  if r.reading and r.reading.exchange_name else unpriced(r)
                  for i, r in enumerate(p.rows)]
        mark_best(values)
        labels.set_values(values)
        best = [labels._pill_text(v)[1] for v in values if v.best]
        self.assertEqual(len(best), 1)
        self.assertIn("Best", best[0])
        labels.grab()   # paints without error

    def test_a_quantity_says_for_n_and_fits_beside_best(self):
        """1.0.1.55 (the maintainer's request): "3.7 ex for 3", never "×3" (read as each); the
        hover starts with the price of one; the pill holds the text and "for 3  Best" in
        every in-game theme."""
        from PySide6.QtGui import QFontMetricsF
        from tests.test_runeshape import CONFIG, RULES
        from windhover.runeshape.value import finish
        from windhover.ui.themes import THEMES
        labels = self.labels()
        rows = find_panel(lines([("3x Greater Orb of Transmutation", 199, 308, 240, 14),
                                 ("1x Ward Rune", 289, 344, 150, 14)]), CATALOGUE).rows
        t = table()
        values = [priced(rows[0], [quote(1.23 / 400)], t, CONFIG, RULES),
                  priced(rows[1], [quote(0.4 / 400)], t, CONFIG, RULES)]
        finish(values, t, CONFIG)
        mark_best(values)
        three = values[0]
        self.assertEqual(labels._pill_text(three), ("3.7 ex", "for 3  Best"))
        self.assertEqual(labels._pill_text(values[1]), ("0.4 ex", ""))
        self.assertEqual(three.hover_lines()[0], "1.2 ex each × 3 = 3.7 ex")
        self.assertNotIn("×", "".join(labels._pill_text(three)))
        placement = place(find_panel(lines([("3x Greater Orb of Transmutation", 199, 308, 240,
                                             14), ("1x Ward Rune", 289, 344, 150, 14)]),
                                     CATALOGUE), SETTINGS.layout, 0, 0,
                          mapper=lambda x, y: (QPointF(x, y), 1.0))
        for key in THEMES:
            with self.subTest(theme=key):
                labels.set_theme(key)
                labels.show_rows(placement, values)
                figure, small = labels._fonts()
                text, extra = labels._pill_text(three)
                need = (labels.BAR + 3 * labels.PAD_X + QFontMetricsF(figure).horizontalAdvance(text)
                        + QFontMetricsF(small).horizontalAdvance(extra))
                self.assertGreaterEqual(labels._pills[0].width() + 0.01, need)
                labels.grab()


class ColourTests(unittest.TestCase):
    """The price text has the row's colour (the maintainer's request of 2026-12-15), readable on
    the label in every theme, over a dark, a parchment or a white game scene."""

    @staticmethod
    def contrast(a: str, b: str) -> float:
        def lum(h):
            def f(c):
                return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
            r, g, b_ = (int(h[i:i + 2], 16) / 255 for i in (1, 3, 5))
            return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b_)
        hi, lo = sorted((lum(a), lum(b)), reverse=True)
        return (hi + 0.05) / (lo + 0.05)

    @staticmethod
    def blend(fg: str, bg: str, alpha: float) -> str:
        parts = lambda h: [int(h[i:i + 2], 16) for i in (1, 3, 5)]
        return "#" + "".join(f"{round(alpha * x + (1 - alpha) * y):02x}"
                             for x, y in zip(parts(fg), parts(bg)))

    def test_every_colour_is_readable_in_every_theme(self):
        from windhover.ui.themes import THEMES
        for key, theme in THEMES.items():
            for scene in ("#000000", "#d9caa6", "#ffffff"):
                fill = self.blend(theme.panel_fill, scene, 0.94)   # the pill's fill
                for token in ("label_good", "label_warn", "label_bad", "muted"):
                    with self.subTest(theme=key, scene=scene, token=token):
                        self.assertGreaterEqual(self.contrast(getattr(theme, token), fill), 4.5)

    def test_the_colours_are_plainly_green_yellow_and_red(self):
        """The maintainer's in-game test of 2026-12-16 (1.0.1.51): Yule's coral and amber read
        like the cream grey at game size. The labels' colours are saturated and of their own
        hue in every theme, so the price text itself tells the three apart."""
        import colorsys
        from windhover.ui.themes import THEMES
        hues = {"label_good": (100, 160), "label_warn": (38, 60), "label_bad": (-12, 12)}
        for key, theme in THEMES.items():
            for token, (low, high) in hues.items():
                with self.subTest(theme=key, token=token):
                    colour = getattr(theme, token)
                    r, g, b = (int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5))
                    hue, sat, _ = colorsys.rgb_to_hsv(r, g, b)
                    hue *= 360
                    if hue > 180:
                        hue -= 360   # red sits on both sides of 0
                    self.assertTrue(low <= hue <= high, f"{colour}: hue {hue:.0f}")
                    self.assertGreaterEqual(sat, 0.55, f"{colour}: a pastel")

    def test_the_colours_stay_apart_for_colour_blind_eyes(self):
        """As Yule's good and bad (tests/test_festive.py): a CIELAB distance above 20 between
        any two of the three after a Machado simulation of each kind of colour blindness."""
        from tests.test_festive import _distance
        from windhover.ui.themes import THEMES
        for key, t in THEMES.items():
            pairs = ((t.label_good, t.label_bad), (t.label_good, t.label_warn),
                     (t.label_warn, t.label_bad))
            for kind in (None, "protan", "deutan", "tritan"):
                for a, b in pairs:
                    with self.subTest(theme=key, vision=kind or "normal", pair=(a, b)):
                        self.assertGreater(_distance(a, b, kind), 20)


class PlacementTests(UiTestCase):
    def test_physical_pixels_become_logical_ones(self):
        p = panel()
        half = place(p, SETTINGS.layout, 100, 50,
                     mapper=lambda x, y: (QPointF(x / 2, y / 2), 2.0))
        one = place(p, SETTINGS.layout, 100, 50, mapper=lambda x, y: (QPointF(x, y), 1.0))
        self.assertAlmostEqual(half.label_x * 2, one.label_x)
        self.assertAlmostEqual(half.text_height * 2, one.text_height)
        self.assertEqual(len(one.rows), len(p.rows))
        self.assertGreater(one.label_x, 100 + p.right)

    def test_to_logical_on_the_test_screen(self):
        point, scale = ui_runeshape.to_logical(10, 20)
        self.assertGreater(scale, 0)
        self.assertAlmostEqual(point.x(), 10 / scale)


class CropTests(unittest.TestCase):
    def test_only_the_panel_is_saved_and_the_last_20_kept(self):
        import tempfile
        try:
            from PySide6.QtGui import QImage
        except ImportError:
            self.skipTest("PySide6 is not installed")
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d) / "ocr_debug"
            for _ in range(23):
                path = save_crop(frame(), panel(), SETTINGS.layout, folder)
            files = sorted(folder.glob("runeshape-*.png"))
            self.assertEqual(len(files), 20)
            image = QImage(str(path))
            self.assertLess(image.width(), WIDTH)          # a crop, not the picture
            self.assertLess(image.height(), HEIGHT)


if __name__ == "__main__":
    unittest.main()
