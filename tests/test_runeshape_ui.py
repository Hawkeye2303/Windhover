"""The Runeshape check in the app (docs/remnant-ocr.md, 1.0.1.22): when it runs, what it
shows, when the labels close, the debug crops. A fake picture and a fake OCR: the real screen
is never captured here (tests/test_screen_capture.py tests the real capture and OCR)."""
import ast
import ctypes
import json
import sys
import threading
import types
import unittest
from ctypes import wintypes
from pathlib import Path
from unittest import mock

import tests  # noqa: F401  (adds src/ to sys.path)

try:
    from PySide6.QtCore import QPoint, QPointF, QRectF
    from PySide6.QtWidgets import QApplication, QLabel
    from tests.test_ui import UiTestCase, item_text
except ImportError:   # no PySide6 in this interpreter
    UiTestCase = None

from tests import system_fakes
from tests.real_screen import on_a_normal_screen
from tests.test_runeshape import CATALOGUE, SCREENSHOT, SETTINGS, lines, quote, table

if UiTestCase is None:
    raise unittest.SkipTest("PySide6 is not installed")

from windhover.runeshape.panel import find_panel
from windhover.runeshape.value import mark_best, priced, unpriced
from windhover.screen.capture import CaptureError, Frame
from windhover.screen.ocr import NOT_INSTALLED, OcrUnavailable
if sys.platform == "win32":
    from windhover.system.windows import mouse, presses
from windhover.hotkeys.clipboard import NOTHING_COPIED
from windhover.ui import press_watch
from windhover.ui import runeshape as ui_runeshape
from windhover.ui.runeshape import (NO_PANEL, NO_PANEL_OR_RITUAL, NO_RITUAL, Placement,
                                    RuneshapeCheck, RuneshapeLabels, place, readers_off, save_crop)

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
        app.settings.runeshape_read, app.settings.ritual_read = on, False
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

    def test_on_in_a_new_install_but_never_the_saved_pictures(self):
        """1.0.16.26 (the maintainer); older settings: tests/test_game_data.py."""
        from windhover.config.settings import Settings
        self.assertTrue(Settings().runeshape_read)
        self.assertFalse(Settings().runeshape_save_crops)

    def test_off_a_press_that_copied_nothing_shows_no_item_and_takes_no_picture(self):
        app = self.ready(on=False)
        self.press(app)
        self.assertEqual(self.eye.captures, 0)
        self.assertEqual(app.price_window.title.text(), "No item")
        self.assertEqual(app.price_window.subtitle.text(), f"{NOTHING_COPIED}.\n"
                         "Ritual and Runeshape prices are off: Settings → Hotkeys.")

    def said(self, app, **settings):
        for name, value in settings.items():
            setattr(app.settings, name, value)
        with mock.patch.object(app.price_window_widget(), "show_problem") as show:
            self.press(app)
        self.now += 2.0
        return show.call_args[0][0].split("\n")

    def test_the_message_says_what_was_looked_for_and_what_is_off(self):
        """Ritual off and its window open: it said only "No Runeshape panel was found"."""
        app, copied = self.ready(eye=FakeEye(rows=[])), f"{NOTHING_COPIED}."
        self.assertEqual(self.said(app, runeshape_read=True, ritual_read=False), [
            copied, NO_PANEL, "Ritual prices are off: Settings → Hotkeys."])
        reads = self.eye.reads
        with mock.patch("windhover.ui.ritual.read_ritual", return_value=None) as looked:
            self.assertEqual(self.said(app, runeshape_read=False, ritual_read=True), [
                copied, NO_RITUAL, "Runeshape prices are off: Settings → Hotkeys."])
            self.assertEqual(self.eye.reads, reads)           # off: its text isn't read
            self.assertEqual(self.said(app, runeshape_read=True, ritual_read=True), [
                copied, NO_PANEL_OR_RITUAL])
            self.assertEqual((looked.call_count, self.eye.captures), (2, 3))
            self.said(app, runeshape_read=True, ritual_read=False)
            self.assertEqual(looked.call_count, 2)            # off: not looked for
            self.eye.has_english = False                      # Windows can't read text
            self.assertEqual(self.said(app, runeshape_read=True, ritual_read=True), [
                copied, NO_RITUAL, NOT_INSTALLED])
            before = self.eye.captures
            self.assertEqual(self.said(app, runeshape_read=True, ritual_read=False), [
                NOT_INSTALLED, "Ritual prices are off: Settings → Hotkeys."])
            self.assertEqual(self.eye.captures, before)       # nothing it could read

    def test_a_system_that_has_only_the_picture(self):
        system_fakes.use(self, "text_recognition")
        app = self.ready()
        self.assertEqual(readers_off(app.settings), (
            "Ritual prices are off: Settings → Hotkeys.\n"
            "Runeshape prices aren't available on this system yet."))

    def test_a_system_without_a_picture_of_the_game_says_no_item(self):
        """macOS so far: no picture, also with settings that have it on, and a short message
        with the system's own hint, if it has one."""
        system_fakes.use(self, "picture", "text_recognition")
        app = self.ready()
        app.settings.ritual_read = True
        never = "\nRitual and Runeshape prices aren't available on this system yet."
        for said in ("No item under the mouse." + never,
                     "No item under the mouse. Look there." + never):
            self.press(app)
            self.assertEqual((self.eye.captures, self.backend.reads), (0, 0))
            self.assertFalse(app.price_window.isHidden())
            self.assertIn(said, [w.text() for w in app.price_window.findChildren(QLabel)])
            self.backend.nothing_copied_hint = lambda: "Look there."
            self.now += 2.0

    @tests.needs_item_names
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
        check._prices_done(app._price_generation, (table(), quotes, {}))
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
        check._prices_done(gen, (table(), {1: [quote(2.0)]}, {}))
        self.assertFalse(any(v.best for v in check.labels.values))

    def test_failed_prices_leave_grey_labels_with_the_reason(self):
        app = self.ready()
        self.press(app)
        check = app._runeshape
        check._prices_failed(app._price_generation, OSError("no connection"))
        self.assertIn("No exchange prices", check.labels.note)
        self.assertFalse(any(v.best for v in check.labels.values))

    def enters(self, area_id, seed):
        """The game's log line for entering an area, and the app's next look at the log."""
        from datetime import datetime
        with self.log.open("ab") as fh:
            fh.write(f"{datetime.now():%Y/%m/%d %H:%M:%S} 3 a [DEBUG Client 1] Generating level "
                     f"80 area \"{area_id}\" with seed {seed}\r\n".encode())
        self.app.refresh()

    def test_an_area_change_in_the_log_closes_them(self):
        """1.0.15.41: they stayed over the next area for up to a minute."""
        app = self.ready()
        app.refresh()
        self.press(app)
        labels = app._runeshape.labels
        app.refresh()
        self.assertTrue(labels.isVisible())               # the same area
        sent = list(self.backend.sent)
        self.enters("HideoutCanal", 1)
        self.assertFalse(labels.isVisible())
        self.assertEqual(labels.closed_by, "area")
        self.assertEqual(self.backend.sent, sent)         # nothing goes to the game
        self.assertEqual(self.eye.captures, 1)            # and no second look at the screen
        app._runeshape._prices_done(app._price_generation, (table(), {1: [quote(2.0)]}, {}))
        self.assertFalse(labels.isVisible())              # late prices don't bring them back

    def test_an_area_change_while_the_picture_is_read_shows_nothing(self):
        app = self.ready()
        app.refresh()
        read = self.eye.recognise

        def slow(*args):
            self.enters("HideoutCanal", 1)
            return read(*args)
        app._runeshape._recognise = slow
        self.press(app)
        self.assertTrue(app._runeshape.labels is None or not app._runeshape.labels.isVisible())

    def test_the_price_key_again_reads_the_panel_anew(self):
        """1.0.15.41: while prices show, the price key takes one new picture; a panel that is
        there gets fresh prices."""
        app = self.ready()
        self.press(app)
        self.now += 2
        self.press(app)
        self.assertEqual(self.eye.captures, 2)            # one per press
        self.assertEqual(len(self.prices), 2)
        self.assertTrue(app._runeshape.labels.isVisible())

    def test_the_price_key_again_without_a_panel_just_closes_them(self):
        """1.0.15.41: the panel is gone: the prices go, and no window says "Nothing was
        copied"; the next such press, with no prices shown, says it as always."""
        app = self.ready()
        self.press(app)
        self.eye.rows = []
        self.now += 2
        self.press(app)
        self.assertEqual(self.eye.captures, 2)
        self.assertFalse(app._runeshape.labels.isVisible())
        self.assertTrue(app.price_window is None or not app.price_window.isVisible())
        self.now += 2
        self.press(app)
        self.assertTrue(app.price_window.isVisible())
        self.assertEqual(app.price_window.title.text(), "No item")

    def test_the_time_limit_is_the_setting_and_starts_with_the_prices(self):
        """1.0.15.41: 20 s unless Settings says otherwise (60 s before), counted from the
        moment the prices are in: loading them can take longer than that."""
        from windhover.config.settings import Settings
        self.assertEqual(Settings().runeshape_close_seconds, 20)
        for seconds in (20, 45):
            with self.subTest(seconds):
                app = self.app or self.ready()
                app.set_runeshape_close_seconds(seconds)
                self.now += 2
                self.press(app)
                labels, t = app._runeshape.labels, [0.0]
                labels.clock = lambda: t[0]
                labels.close_labels("again")
                labels.show_rows(labels.placement, labels.values, "Getting…", waiting=True)
                t[0] = 50.0
                labels.tick()
                self.assertTrue(labels.isVisible())       # still loading
                app._runeshape._prices_done(app._price_generation, (table(), {}, {}))
                t[0] = 50.0 + seconds - 0.5
                labels.tick()
                self.assertTrue(labels.isVisible())
                t[0] = 50.0 + seconds
                labels.tick()
                self.assertEqual(labels.closed_by, "timeout")
        self.assertEqual(self.saved().runeshape_close_seconds, 45)

    def test_the_time_limits_field_in_settings(self):
        app = self.ready(on=False)
        app.open_main_window()
        app.main_window.show_page("Settings")
        field = app.main_window.settings_page.runeshape_close
        self.assertEqual(field.value(), 20)
        field.setValue(35)
        self.assertEqual(self.saved().runeshape_close_seconds, 35)
        field.setValue(999)
        self.assertEqual(self.saved().runeshape_close_seconds, 120)

    def test_this_tools_other_hotkeys_leave_them(self):
        """1.0.15.49: only the price key closes them (and reads the panel anew)."""
        app = self.ready()
        self.press(app)
        labels = app._runeshape.labels
        for _ in range(2):
            app._hotkey_action_done("toggle_overlay", None)
            self.assertTrue(labels.isVisible())
        app._runeshape.hotkey_pressed("price_check")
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
        app.settings.save(app.settings_path)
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
        said = f"{NOT_INSTALLED}\nRitual prices are off: Settings → Hotkeys."
        self.assertIn(said, shown)
        self.assertFalse(any("Runeshape" in t and t != said for t in shown))

    def test_recogniser_gone_since_the_check_the_same_line(self):
        app = self.ready()

        def gone(*args):
            raise OcrUnavailable(NOT_INSTALLED)
        app._runeshape._recognise = gone
        self.press(app)
        shown = [w.text() for w in app.price_window.findChildren(QLabel)
                 if w.isVisibleTo(app.price_window)]
        self.assertIn(f"{NOT_INSTALLED}\nRitual prices are off: Settings → Hotkeys.", shown)

    def test_the_settings_page_notes_a_missing_recogniser_when_on(self):
        app = self.ready(on=True)
        with mock.patch("windhover.screen.ocr.english_available", return_value=False):
            app.open_main_window()
            app.main_window.show_page("Settings")
        page = app.main_window.settings_page
        self.assertEqual(page.runeshape_problem.text(), NOT_INSTALLED)
        self.assertTrue(page.runeshape_read.isChecked())     # the setting itself is kept


class EnglishCheckTests(unittest.TestCase):
    """Windows' text recognition with its recogniser faked as missing (no OCR runs, nothing is
    installed)."""

    def fake(self, tags, engine=object()):
        engine_cls = types.SimpleNamespace(
            available_recognizer_languages=[types.SimpleNamespace(language_tag=t)
                                            for t in tags],
            try_create_from_language=lambda lang: engine)
        return {"winrt.windows.media.ocr": types.SimpleNamespace(OcrEngine=engine_cls),
                "winrt.windows.globalization": types.SimpleNamespace(Language=lambda t: t)}

    def check(self, tags, engine=object()):
        from windhover.system.windows import text_recognition as ocr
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
        from windhover.system.windows import text_recognition as ocr
        with mock.patch.dict(sys.modules, self.fake(["bg-BG"])), \
                mock.patch.object(ocr, "_engine", None):
            with self.assertRaises(OcrUnavailable) as caught:
                ocr._get_engine()
        self.assertEqual(str(caught.exception), ocr.NOT_INSTALLED)


class PriceRowsTests(unittest.TestCase):
    """The rows' prices from the app's own PriceCache on a fake network (1.0.15.43, review
    finding PB-1): one failed download never takes the other rows' prices away."""
    LEAGUE = "Conquerors"

    def setUp(self):
        from tests.pricing_fakes import Clock
        from windhover.pricing.exchange_ids import ExchangeIds
        from windhover.pricing.prices import PriceCache, PricingConfig
        self.ids = ExchangeIds.from_file()
        self.clock = Clock()
        self.hour = int(self.clock.t // 3600) * 3600 - 3600       # the last full hour
        self.answers, self.asked = {}, []
        self.cache = PriceCache(PricingConfig.from_file(), self, lambda: "test/1 (contact: x)",
                                clock=self.clock, sleep=self.clock.sleep, monotonic=self.clock)
        self.panel = find_panel(lines([("1x Orb of Alchemy", 290, 160, 116, 15),
                                       ("2x Runic Alloy", 317, 196, 89, 15),
                                       ("1x Mind Rune", 321, 232, 85, 15)]), CATALOGUE)

    def send(self, method, url, headers, body):
        """The exchange: {hour: {name: price in exalted}}; an hour not given fails."""
        from tests.pricing_fakes import ok
        from windhover.pricing.http import HttpError
        hour = int(url.rsplit("/", 1)[1])
        self.asked.append(hour)
        if hour not in self.answers:
            raise HttpError("network error: timed out")
        cx = "Metadata/Items/Currency/"
        div, ex = cx + "CurrencyModValues", cx + "CurrencyAddModToRare"

        def market(a, b, va, vb):
            return {"league": self.LEAGUE, "market_pair": [a, b], "volume_traded": {a: va, b: vb},
                    "lowest_ratio": {a: va, b: vb}, "highest_ratio": {a: va, b: vb}}
        markets = [market(ex, div, 40_000, 100)]
        markets += [market(self.ids.match(name).id, ex, 100, 100 * price)
                    for name, price in self.answers[hour].items()]
        return ok({"next_change_id": 0, "markets": markets})

    def values(self):
        """What the labels show: (text, age) per row, through the check's own two steps."""
        shown = []
        labels = types.SimpleNamespace(set_values=lambda v, note="": shown.append((v, note)),
                                       set_note=lambda text: None)

        def run(work, on_progress, on_done, on_failed):
            try:
                result = work(lambda text: on_progress(0, text))
            except Exception as exc:   # noqa: BLE001 (as PriceJob)
                on_failed(0, exc)
            else:
                on_done(0, result)
        app = types.SimpleNamespace(_price_generation=0, league_problem=lambda: "",
                                    pricing_league=lambda: self.LEAGUE, _run_job=run,
                                    price_cache=lambda: self.cache, exchange_ids=lambda: self.ids)
        check = RuneshapeCheck(app)
        check.labels, check.panel = labels, self.panel
        check._start_prices(self.panel)
        self.note = shown[-1][1]
        return shown[-1][0]

    @tests.needs_item_names
    def test_a_failed_look_back_keeps_the_other_prices(self):
        """Mind Rune didn't trade in the last hour and the hour before can't be loaded: all
        three rows said "no price"."""
        self.answers = {self.hour: {"Orb of Alchemy": 2, "Runic Alloy": 3}}
        alchemy, alloy, rune = self.values()
        self.assertIsNotNone(alchemy.low)
        self.assertIsNotNone(alloy.low)
        self.assertTrue(alloy.best)
        self.assertEqual((rune.text, rune.low), ("no price", None))
        self.assertIn("timed out", rune.reasons[0])
        self.assertTrue(self.note)

    @tests.needs_item_names
    def test_after_a_failed_download_the_press_asks_for_no_more(self):
        self.answers = {self.hour: {"Runic Alloy": 3}}            # two rows need earlier hours
        self.values()
        self.assertEqual(self.asked, [self.hour, self.hour - 3600])   # one failure, no second

    @tests.needs_item_names
    def test_the_last_good_price_stays_with_its_age(self):
        """Mind Rune was found 3 hours back before; now the hours between can't be loaded."""
        old = self.hour - 4 * 3600
        self.answers = {old + 3600 * k: {"Runic Alloy": 3} for k in range(5)}
        self.answers[old] = {"Mind Rune": 5}
        self.assertIsNotNone(self.values()[2].low)
        self.clock.t += 2 * 3600
        now = self.hour + 2 * 3600
        self.answers = {now: {"Orb of Alchemy": 2}}               # the hour before it fails
        alchemy, alloy, rune = self.values()
        self.assertIsNotNone(alchemy.low)
        self.assertEqual(alchemy.age, "")
        self.assertIsNotNone(rune.low)
        self.assertEqual(rune.age, "6 h ago")
        self.assertIsNotNone(alloy.low)
        self.assertEqual(alloy.age, "2 h ago")

    @tests.needs_item_names
    def test_offline_the_saved_hour_prices_the_rows_with_its_age(self):
        """The newest hour can't be loaded: the one from before, its age shown, and one try
        only (every row asked again before)."""
        self.answers = {self.hour: {"Orb of Alchemy": 2, "Runic Alloy": 3, "Mind Rune": 5}}
        self.values()
        self.clock.t += 5 * 3600
        self.answers, self.asked = {}, []
        for value in self.values():
            self.assertIsNotNone(value.low)
            self.assertEqual(value.age, "5 h ago")
            self.assertNotEqual(value.colour, "good")
        self.assertEqual(len(self.asked), 1)

    def test_nothing_saved_and_nothing_loaded_says_so_on_every_row(self):
        for value in self.values():
            self.assertEqual(value.text, "no price")
        self.assertIn("No exchange prices", self.note)


ESC, SHIFT, CTRL, ALT, W, D, C, ONE = 0x1B, 0x10, 0x11, 0x12, 0x57, 0x44, 0x43, 0x31


class FakeWindows:
    """user32 as raw input needs it: who is registered for what, and records handed over in
    batches as Windows does. No real registration, no real input."""

    def __init__(self):
        self.registered, self.windows, self.queue = {}, set(), []

    def RegisterRawInputDevices(self, device, count, size):   # noqa: N802 (Windows)
        d = device._obj
        if d.dwFlags & presses.RIDEV_REMOVE:
            assert not d.hwndTarget                   # else Windows refuses
            self.registered.pop(d.usUsage, None)
        else:
            assert d.dwFlags == presses.RIDEV_INPUTSINK and d.hwndTarget
            self.registered[d.usUsage] = d.hwndTarget
        return True

    def GetRawInputBuffer(self, buffer, size, header):   # noqa: N802
        """Records lie one behind another, each as long as its kind, on 8 bytes."""
        batch, self.queue = self.queue, []
        data = b""
        for record in batch:
            end = (presses.RAWINPUT.data.offset
                   + ctypes.sizeof(record.data.mouse if record.header.dwType == 0
                                   else record.data.keyboard))
            record.header.dwSize = end
            data += bytes(record)[:end].ljust((end + 7) & ~7, b"\0")
        ctypes.memmove(buffer, data, len(data))
        return len(batch)

    def GetRawInputData(self, handle, command, data, size, header):   # noqa: N802
        """How the other windows read theirs: one record at a time."""
        ctypes.memmove(data, ctypes.byref(self.record), size._obj.value)
        return size._obj.value

    def CreateWindowExW(self, *args):   # noqa: N802
        self.windows.add(77)
        return 77

    def DestroyWindow(self, hwnd):   # noqa: N802
        self.windows.discard(hwnd)

    def PostMessageW(self, *args):   # noqa: N802
        return True

    def MsgWaitForMultipleObjects(self, *args):   # noqa: N802
        return 0

    def GetQueueStatus(self, flags):   # noqa: N802
        return 0

    def GetCursorPos(self, point):   # noqa: N802
        return True

    def GetWindowRect(self, hwnd, rect):   # noqa: N802
        return True

    # what the user does; `watch` gets it in one batch

    def key(self, vk, down=True, extra=0):
        record = presses.RAWINPUT()
        record.header.dwType = presses.RIM_TYPEKEYBOARD
        record.data.keyboard.VKey, record.data.keyboard.ExtraInformation = vk, extra
        record.data.keyboard.Flags = 0 if down else presses.RI_KEY_BREAK
        self.queue.append(record)

    def tap(self, vk, extra=0):
        self.key(vk, True, extra)
        self.key(vk, False, extra)

    def mouse(self, flags=0, move=(0, 0)):
        record = self.record = presses.RAWINPUT()
        record.data.mouse.usButtonFlags = flags
        record.data.mouse.lLastX, record.data.mouse.lLastY = move
        self.queue.append(record)


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class PressTests(UiTestCase):
    """The maintainer's rule of 2026-12-26: any new key press or mouse button press closes the
    prices, only when it starts after they appeared. Since 1.0.15.49 seen through raw input:
    the labels as the app builds them, the real watch and window procedure, Windows faked."""

    def setUp(self):
        super().setUp()
        from windhover.system.windows.keys import Win32Backend
        from windhover.ui import outside_click
        self.windows = FakeWindows()
        for module in (presses, mouse):
            patch = mock.patch.object(module, "_user32", self.windows)
            patch.start()
            self.addCleanup(patch.stop)
        outside_click._open.clear()
        self.addCleanup(outside_click._open.clear)
        self.waits = []
        # the window's thread runs, but the test reads the batches itself (`arrive`)
        patch = mock.patch.object(presses, "BATCH_S", None)
        patch.start()
        self.addCleanup(patch.stop)
        patch = mock.patch.object(press_watch, "QTimer", types.SimpleNamespace(
            singleShot=lambda ms, owner, call: self.waits.append((ms, call))))
        patch.start()
        self.addCleanup(patch.stop)
        backend = Win32Backend()
        self.manager = types.SimpleNamespace(
            on_own_press=None, game_focused=True,
            hook_keys=lambda: {"price_check": (2, D), "hideout": (0, 0x74)})
        app = types.SimpleNamespace(_backend=lambda: backend,
                                    hotkeys=types.SimpleNamespace(manager=self.manager),
                                    settings=types.SimpleNamespace(
                                        theme_ingame="gold", runeshape_close_seconds=20))
        self.check = RuneshapeCheck(app)
        self.addCleanup(self.check.close, "test")

    def show(self, at=5.0, waiting=False):
        """The labels, `at` seconds after the prices appeared."""
        p = panel()
        labels = self.check.labels_window()
        self.now = 100.0
        labels.presses._clock = lambda: self.now
        self.cursor = QPoint(300, 250)
        labels.cursor_pos = lambda: self.cursor
        labels.show_rows(place(p, SETTINGS.layout, 0, 0,
                               mapper=lambda x, y: (QPointF(x, y), 1.0)),
                         [unpriced(r) for r in p.rows], waiting=waiting)
        self.now += at
        return labels

    def arrive(self):
        """What the user did arrives, in one batch."""
        watch = self.check.labels.presses
        events = presses.read_presses((presses.RAWINPUT * 64)())
        if events and self.windows.registered.get(6):
            watch._came.emit(watch._session, events)

    def settle(self):
        """And the waits run out: at once, or SETTLE_MS later."""
        self.arrive()
        waits, self.waits = self.waits, []
        for _, call in waits:
            call()

    def stays(self, labels):
        self.settle()
        labels.tick()
        self.assertTrue(labels.isVisible(), labels.closed_by)

    def closes(self, labels):
        self.settle()
        self.assertEqual(labels.closed_by, "input")
        self.assertFalse(labels.isVisible())

    def test_a_short_tap_of_any_key_closes_them(self):
        for vk in (ESC, W, ONE, 0x20, 0x70, 0x26):   # Esc, W, 1, Space, F1, arrow up
            for at, wait in ((0.35, press_watch.SETTLE_MS), (5.0, 0)):
                with self.subTest(vk=hex(vk), at=at):
                    labels = self.show(at)
                    self.windows.tap(vk)
                    self.arrive()
                    self.assertEqual([ms for ms, _ in self.waits], [wait])
                    self.closes(labels)

    def test_a_click_of_any_mouse_button_closes_them(self):
        for flags in (0x0001, 0x0004, 0x0010, 0x0040, 0x0100):
            with self.subTest(flags=hex(flags)):
                labels = self.show()
                self.windows.mouse(flags)
                self.closes(labels)

    def test_releases_and_the_wheel_are_no_press(self):
        labels = self.show()
        for flags in (0x0002, 0x0008, 0x0020, 0x0080, 0x0200, 0x0400, 0x0800):
            self.windows.mouse(flags)
        self.stays(labels)

    def test_a_key_held_since_before_never_closes_them(self):
        """Windows doesn't say what is held already: its repeats show it, also when the first
        one comes only after the first 0.3 s. Let go and pressed again it is a press."""
        for first in (0.1, 0.8):
            with self.subTest(first=first):
                labels = self.show(first)
                for _ in range(5):            # a repeat every 33 ms, before any wait is over
                    self.windows.key(W)
                    self.arrive()
                    self.now += 0.033
                self.stays(labels)
                self.now += 5
                self.windows.key(W)
                self.windows.key(W, down=False)
                self.stays(labels)
                self.windows.tap(W)
                self.closes(labels)

    def test_a_key_pressed_and_held_closes_them(self):
        labels = self.show(0.5)
        self.windows.key(W)                  # its first repeat comes after 0.25 s or more
        self.closes(labels)

    def test_shift_ctrl_alt_and_the_windows_key_alone_never_close_them(self):
        labels = self.show()
        for vk in press_watch.MODIFIERS:
            self.windows.tap(vk)
        self.stays(labels)
        self.windows.key(SHIFT)
        self.windows.tap(ONE)                # Shift and another key is a press
        self.closes(labels)

    def test_letting_go_of_the_price_key_never_closes_them(self):
        labels = self.show(0.5)
        for vk in (D, CTRL, W):
            self.windows.key(vk, down=False)
        self.stays(labels)

    def test_this_tools_own_shortcuts_never_close_them(self):
        """Their key waits a moment for the shortcut; without one it was an ordinary press."""
        for vk in (D, 0x74):
            with self.subTest(vk=hex(vk)):
                labels = self.show()
                self.windows.key(CTRL)
                self.windows.tap(vk)
                self.arrive()
                self.assertEqual([ms for ms, _ in self.waits], [press_watch.SETTLE_MS])
                self.manager.on_own_press()
                self.stays(labels)
                self.windows.tap(vk)         # D alone
                self.closes(labels)

    def test_the_keys_this_tool_sends_never_close_them(self):
        from windhover.hotkeys.own_input import OWN_INPUT_MARKER
        labels = self.show()
        for vk in (CTRL, ALT, C):
            self.windows.tap(vk, extra=OWN_INPUT_MARKER)
        self.stays(labels)

    def test_presses_in_the_first_moment_are_ignored(self):
        labels = self.show(at=0.0)
        self.now += 0.29
        self.windows.tap(W)
        self.windows.mouse(0x0001)
        self.windows.key(ONE)                # and still held afterwards
        self.stays(labels)
        self.now += 1
        self.windows.key(ONE)
        self.windows.key(ONE, down=False)
        self.stays(labels)

    def test_presses_while_the_prices_load_are_ignored(self):
        """Only presses after the prices appeared count; until then nothing is registered."""
        labels = self.show(waiting=True)
        self.assertEqual((self.windows.registered, self.windows.windows), ({}, set()))
        labels.set_values(labels.values)     # the prices are in
        self.assertEqual(self.windows.registered, {6: 77, 2: 77})
        self.now += 5
        self.windows.tap(W)
        self.closes(labels)

    def test_moving_the_mouse_never_closes_them(self):
        labels = self.show()
        tab = labels._tabs[0].translated(QPointF(labels.geometry().topLeft()))
        for at in (QPoint(1800, 1000), QPoint(0, 0), tab.center().toPoint()):
            self.windows.mouse(0, (40, -12))
            self.cursor = at
            self.stays(labels)
        self.assertTrue(labels.tip.isVisible())   # over a price: its explanation

    def test_nothing_is_received_after_closing(self):
        """However they close: unregistered, the window and its thread gone, the held keys
        forgotten, and a press still on its way ignored."""
        for how in ("input", "area", "closed"):
            with self.subTest(how):
                labels = self.show()
                watch = labels.presses
                self.windows.key(W)
                self.arrive()
                thread, session = watch._window._thread, watch._session
                self.assertTrue(thread.is_alive())
                self.assertEqual(self.windows.registered, {6: 77, 2: 77})
                self.settle() if how == "input" else labels.close_labels(how)
                self.assertEqual(labels.closed_by, how)
                self.assertEqual((self.windows.registered, self.windows.windows), ({}, set()))
                self.assertEqual((watch._down, watch._waiting), (set(), {}))
                self.assertFalse(thread.is_alive() or labels.timer.isActive())
                self.waits.clear()
                watch._came.emit(session, [(ONE, True, 0)])
                self.assertEqual((watch._down, self.waits), (set(), []))

    def test_the_thread_waits_reads_and_ends(self):
        """The real loop: asleep until something comes, one read per batch, only presses sent
        on; closed, it ends."""
        waits = []

        class Windows(FakeWindows):
            def MsgWaitForMultipleObjects(self, *args):   # noqa: N802
                waits.append(args)
                if len(waits) == 1:
                    self.mouse(0, (5, 5))              # movement alone: nothing sent
                elif len(waits) == 2:
                    self.mouse(0, (5, 5))
                    self.key(W)
                    self.mouse(0x0001)
                else:
                    stop.set()
                return 0
        windows, sent = Windows(), []
        stop, ready = threading.Event(), threading.Event()
        with (mock.patch.object(presses, "_user32", windows),
              mock.patch.object(presses, "BATCH_S", 0.001)):
            presses.RawWindow(None, None)._run(sent.append, stop, ready)
        self.assertEqual(sent, [[(W, True, 0), None]])
        self.assertEqual(waits, [(0, None, False, presses.INFINITE, 0x0408)] * 3)
        self.assertTrue(ready.is_set())
        self.assertEqual(windows.windows, set())

    def test_the_buffer_is_cleared_after_each_read(self):
        """Neither movement nor a key code stays in memory."""
        self.windows.mouse(0, (40, -12))
        self.windows.key(W)
        self.windows.mouse(0x0400)
        buffer = (presses.RAWINPUT * 8)()
        self.assertEqual(presses.read_presses(buffer), [(W, True, 0)])
        self.assertEqual(bytes(buffer), bytes(ctypes.sizeof(buffer)))

    def test_the_mouse_is_shared_with_the_other_windows(self):
        """Windows has one raw mouse target per program: a window that closes on a click
        outside takes it and tells the prices of any press; closing, it gives it back."""
        from windhover.ui import outside_click
        labels = self.show()
        clicks = outside_click.OutsideClicks()
        clicks.start(5)
        self.assertEqual(self.windows.registered, {6: 77, 2: 5})
        clicks.stop()
        self.assertEqual(self.windows.registered, {6: 77, 2: 77})
        clicks.start(5)
        msg = wintypes.MSG(message=mouse.WM_INPUT, lParam=1)
        for flags in (0, 0x0004):            # movement, then a right click
            self.assertTrue(labels.isVisible())
            self.windows.mouse(flags)
            self.windows.queue.clear()       # they go to the other window
            self.assertFalse(clicks.is_outside_press(ctypes.addressof(msg)))
            self.settle()
        self.assertEqual(labels.closed_by, "input")
        self.assertEqual(self.windows.registered, {2: 5})   # the other window keeps the mouse
        clicks.stop()
        self.assertEqual(self.windows.registered, {})

    def test_nobody_learns_which_key(self):
        """The signal carries nothing, and nothing goes to the log."""
        labels = self.show()
        got = []
        labels.presses.pressed.connect(lambda *args: got.append(args))
        with self.assertNoLogs(level="DEBUG"):
            self.windows.tap(W)
            self.settle()
        self.assertEqual(got, [()])


class PressWatchRulesTests(unittest.TestCase):
    """CLAUDE.md section 1: raw input only, nothing asked, held back, sent or written."""
    decides = Path(press_watch.__file__)
    asks = decides.parents[1] / "system" / "windows" / "presses.py"

    def test_only_these_windows_calls(self):
        tree = ast.parse("\n".join(path.read_text(encoding="utf-8")
                                   for path in (self.decides, self.asks)))
        names = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
        calls = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)
                 and isinstance(n.value, ast.Name) and n.value.id == "_user32"}
        self.assertEqual(calls, {"RegisterRawInputDevices", "GetRawInputBuffer", "CreateWindowExW",
                                 "DestroyWindow", "PostMessageW", "GetQueueStatus",
                                 "MsgWaitForMultipleObjects"})
        self.assertFalse(names & {"lLastX", "lLastY", "MakeCode", "GetAsyncKeyState",
                                  "SetWindowsHookExW", "SendInput", "write"})

    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_the_press_check_asks_for_no_key_state(self):
        from windhover.system.windows import keys as win32
        text = Path(win32.__file__).read_text(encoding="utf-8")
        self.assertEqual(text.count("_user32.GetAsyncKeyState(_VK_"), 2)   # Ctrl, Alt: the copy
        self.assertEqual(text.count("_user32.GetAsyncKeyState("), 2)


class LabelsTests(UiTestCase):
    """The labels window alone: never focus, click-through, and its ways to close."""

    def labels(self):
        self.t = 0.0
        self.cursor = QPoint(300, 250)
        self.front = True
        labels = RuneshapeLabels("gold",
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
        labels.tick()
        self.assertEqual(labels.timer.interval(), 250)

    def test_there_is_no_close_button(self):
        """1.0.15.47: any press closes them, so the × is gone; every click goes to the game."""
        labels = self.labels()
        self.assertFalse(hasattr(labels, "close_button"))

    def test_closes_on_a_press(self):
        labels = self.labels()
        labels.press_seen()
        self.assertEqual(labels.closed_by, "input")
        self.assertFalse(labels.isVisible())

    def test_closes_when_the_game_loses_focus(self):
        labels = self.labels()
        self.front = False
        labels.tick()
        self.assertEqual(labels.closed_by, "focus")

    def test_the_mouse_never_closes_them(self):
        """1.0.15.40: 0.5 s with the mouse off the rows (just under the last one, or on the
        way to the character) closed them."""
        labels = self.labels()
        for x, y in ((300, 520), (1800, 1000), (0, 0)):
            self.cursor = QPoint(x, y)
            for _ in range(8):
                self.t += 0.25
                labels.tick()
            self.assertTrue(labels.isVisible(), (x, y, labels.closed_by))

    def priced(self, *rows):
        """[(quote, row text)] as a panel of one-line rows and its values, best marked."""
        from tests.test_runeshape import CONFIG, RULES
        p = find_panel(lines([(text, 406 - 7 * len(text), 308 + 36 * i, 7 * len(text), 14)
                              for i, (_, text) in enumerate(rows)]), CATALOGUE,
                       on_strip=lambda *a: True)
        values = [priced(row, [q], table(), CONFIG, RULES) if q is not None else unpriced(row)
                  for row, (q, _) in zip(p.rows, rows)]
        mark_best(values)
        return p, values

    def show(self, labels, p, values, scale=1.0, screen=None):
        placement = place(p, SETTINGS.layout, 0, 0,
                          mapper=lambda x, y: (QPointF(x * scale, y * scale), 1 / scale),
                          screen=screen)
        labels.show_rows(placement, values)
        return placement

    def mixed(self):
        """Six rewards: the best, several of one, an old, an unsure, no price, an unread one."""
        return self.priced((quote(5 / 400), "1x Ward Rune"),
                           (quote(2.2 / 400), "3x Greater Orb of Transmutation"),
                           (quote(3 / 400, hours=5), "1x Orb of Alchemy"),
                           (quote(100 / 400), "1x Uncut Skill Gem (Level 20)"),
                           (quote(4 / 400, volume=18), "2x Runic Alloy"),
                           (None, "1x Verisium Pile"))

    def test_the_tabs_start_right_of_the_paper_and_end_together(self):
        """1.0.15.48: all of one width; the best one is longer by its tip only. Never on the
        panel, never past the screen, never on each other: in every theme, with 1 to 6 rows,
        at the window sizes of the tests from 1280x720 to 3840x2160."""
        from windhover.ui.themes import THEMES
        labels = self.labels()
        p6, v6 = self.mixed()
        panels = [(p6, v6)] + [self.priced(*[(quote((k + 1) / 400, hours=5), "2x Runic Alloy")
                                             for k in range(n)]) for n in (1, 2, 3)]
        for key in THEMES:
            labels.set_theme(key)
            for w, h in ((1280, 720), (1366, 768), (1600, 900), (1920, 1080), (2560, 1440),
                         (3440, 1440), (3840, 2160)):
                for p, values in panels:
                    with self.subTest(theme=key, size=(w, h), rows=len(values)):
                        scale, screen = h / 819, QRectF(0, 0, w, h)   # the picture's size
                        self.show(labels, p, values, scale, screen)
                        at = QPointF(labels.geometry().topLeft())
                        tabs = [t.translated(at) for t in labels._tabs]
                        paper = (p.right + 0.5 * p.text_height) * scale
                        ends = {round(t.right(), 2) for t, v in zip(tabs, values) if not v.best}
                        self.assertEqual(len(ends), 1)
                        for t, v, row in zip(tabs, values, p.rows):
                            self.assertGreaterEqual(t.left(), paper)
                            self.assertTrue(screen.contains(t))
                            self.assertAlmostEqual(t.center().y(), row.line.middle * scale, 1)
                            if v.best:
                                longer = t.right() - min(ends)
                                self.assertTrue(0 < longer <= 20, longer)
                        for one, two in zip(tabs, tabs[1:]):
                            self.assertLess(one.bottom(), two.top())
                        self.assertEqual(labels._detail, 0)      # with everything on them
                        self.assertTrue(all(t.width() >= labels._need(v, 0) - 0.01
                                            for t, v in zip(tabs, values)))

    def test_without_room_the_small_text_goes_never_the_price(self):
        labels = self.labels()
        p, values = self.priced((quote(2.2 / 400), "3x Greater Orb of Transmutation"),
                                (quote(100 / 400), "1x Uncut Skill Gem (Level 20)"),
                                (quote(3 / 400, hours=5), "3x Orb of Alchemy"))
        self.show(labels, p, values)
        for detail in (0, 1, 2):
            with self.subTest(detail):
                room = max(labels._need(v, detail) for v in values) + labels.BEST_TIP + 3
                start = p.right + SETTINGS.layout["label_gap"] * p.text_height
                screen = QRectF(0, 0, start + room, 1080)
                self.show(labels, p, values, screen=screen)
                self.assertEqual(labels._detail, detail)
                at = QPointF(labels.geometry().topLeft())
                for tab in labels._tabs:
                    self.assertTrue(screen.contains(tab.translated(at)))
                    self.assertGreater(tab.translated(at).left(), p.right)
                labels.grab()

    def test_the_explanation_stays_on_the_screen(self):
        labels = self.labels()
        p, values = self.mixed()
        start = p.right + SETTINGS.layout["label_gap"] * p.text_height
        screen = QRectF(0, 0, start + 230, 560)
        self.show(labels, p, values, screen=screen)
        labels.tick()
        for tab in labels._tabs:
            self.cursor = (tab.center() + QPointF(labels.geometry().topLeft())).toPoint()
            labels.tick()
            self.assertTrue(labels.tip.isVisible())
            self.assertTrue(screen.contains(QRectF(labels.tip.geometry())),
                            labels.tip.geometry())
            self.assertGreater(labels.tip.geometry().left(), p.right)

    def test_every_price_is_green_yellow_or_red(self):
        """1.0.15.48: how sure a price is, the best one's too; the quiet colour without one."""
        labels = self.labels()
        t = labels.theme
        _, values = self.mixed()
        self.assertEqual([v.best for v in values], [False, False, False, True, False, False])
        self.assertEqual([labels.colour_of(v) for v in values],
                         [t.label_good, t.label_good, t.label_warn, t.label_good,
                          t.label_warn, t.muted])
        _, (red, best, old) = self.priced((quote(9, volume=5), "1x Ward Rune"),
                                          (quote(3, volume=18), "1x Runic Alloy"),
                                          (quote(8, hours=20), "1x Orb of Alchemy"))
        self.assertEqual([labels.colour_of(v) for v in (red, best, old)],
                         [t.label_bad, t.label_warn, t.label_bad])
        self.assertEqual([v.best for v in (red, best, old)], [False, True, False])

    def test_what_each_tab_says(self):
        labels = self.labels()
        _, values = self.mixed()
        self.assertEqual([labels._texts(v) for v in values],
                         [("5 ex", ""), ("6.6 ex", "2.2 each"), ("3 ex", "5 h ago"),
                          ("10 c", ""), ("8 ex", "4 each"), ("not on exchange", "")])
        self.assertEqual(values[1].hover_lines()[0], "2.2 ex each × 3 = 6.6 ex")
        # the price of one in another currency than the total names it
        _, (chaos,) = self.priced((quote(8 / 400), "3x Runic Alloy"))
        self.assertEqual(labels._texts(chaos), ("2.4 c", "8 ex each"))

    def test_the_best_price_is_a_little_larger(self):
        labels = self.labels()
        p, values = self.mixed()
        self.show(labels, p, values)
        best, other = (labels._price_font(values[k]).pixelSize() for k in (3, 0))
        self.assertTrue(1.1 < best / other < 1.5)
        self.assertGreater(labels._tabs[3].height(), labels._tabs[0].height())

    @on_a_normal_screen   # drawn with real letters, not boxes
    def test_the_tabs_paint_in_every_theme(self):
        """The best tab's end is filled with the accent, the others have none of it; each
        price is drawn in its colour."""
        from PySide6.QtGui import QColor
        from windhover.ui.themes import THEMES
        labels = self.labels()
        p, values = self.mixed()
        for key, theme in THEMES.items():
            with self.subTest(theme=key):
                labels.set_theme(key)
                self.show(labels, p, values)
                image = labels.grab().toImage()

                def near_end(tab):
                    c = image.pixelColor(int(tab.right() - 8), int(tab.center().y()))
                    a = QColor(theme.accent)
                    return max(abs(c.red() - a.red()), abs(c.green() - a.green()),
                               abs(c.blue() - a.blue()))
                self.assertLess(near_end(labels._tabs[3]), 4)
                self.assertGreater(near_end(labels._tabs[0]), 30)
                for tab, value in zip(labels._tabs, values):
                    want, area = QColor(labels.colour_of(value)), tab.toAlignedRect()
                    self.assertTrue(any(
                        abs(c.red() - want.red()) + abs(c.green() - want.green())
                        + abs(c.blue() - want.blue()) < 40
                        for px in range(area.left(), area.right() - 20)
                        for py in range(area.top() + 4, area.bottom() - 4)
                        for c in (image.pixelColor(px, py),)), value.text)


class ColourTests(unittest.TestCase):
    """The tabs' text is readable in every theme, over a dark, a parchment or a white game
    scene (at least 4.5:1)."""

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
                for base in filter(None, (theme.panel_fill, theme.stone_light)):
                    fill = self.blend(base, scene, RuneshapeLabels.FILL)
                    for token in ("label_good", "label_warn", "label_bad", "muted"):
                        with self.subTest(theme=key, scene=scene, token=token, base=base):
                            self.assertGreaterEqual(
                                self.contrast(getattr(theme, token), fill), 4.5)
            with self.subTest(theme=key, token="on_accent"):
                self.assertGreaterEqual(self.contrast(theme.on_accent, theme.accent), 4.5)

    def test_the_colours_are_plainly_green_yellow_and_red(self):
        """The maintainer's in-game test of 2026-12-16 (1.0.1.51): Yule's coral and amber read
        like the cream grey at game size. The prices' colours are saturated and of their own
        hue in every theme."""
        import colorsys
        from windhover.ui.themes import THEMES
        hues = {"label_good": (100, 160), "label_warn": (38, 60), "label_bad": (-12, 12)}
        for key, theme in THEMES.items():
            for token, (low, high) in hues.items():
                with self.subTest(theme=key, token=token):
                    colour = getattr(theme, token)
                    r, g, b = (int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5))
                    hue, sat, _ = colorsys.rgb_to_hsv(r, g, b)
                    hue = (hue * 360 + 180) % 360 - 180   # red sits on both sides of 0
                    self.assertTrue(low <= hue <= high, f"{colour}: hue {hue:.0f}")
                    self.assertGreaterEqual(sat, 0.55, f"{colour}: a pastel")

    def test_the_colours_stay_apart_also_for_colour_blind_eyes(self):
        """A CIELAB distance above 20 (as Yule's good and bad, tests/test_festive.py) between
        any two of the three, and between the red and Yule's red "Best"
        tip, with normal sight and three kinds of colour blindness."""
        from itertools import combinations
        from tests.test_festive import _distance
        from windhover.ui.themes import THEMES
        for key, t in THEMES.items():
            pairs = list(combinations((t.label_good, t.label_warn, t.label_bad), 2))
            if key == "yule":
                pairs.append((t.label_bad, t.accent))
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
