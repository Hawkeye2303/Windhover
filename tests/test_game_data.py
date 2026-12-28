"""Settings → Game data's "Update everything" (ui/update_everything.py), and the one-time note to
players from before the two screen settings were on by default (ui/screen_note.py)."""
import json
import sys
import unittest
from unittest import mock

import tests

try:
    from PySide6.QtWidgets import QApplication
except ImportError:
    raise unittest.SkipTest("PySide6 is not installed") from None

from tests.test_first_setup import _wait_for
from tests.test_ui import UiTestCase
from windhover.config.settings import Settings, full_copy_path
from windhover.ui import screen_note
from windhover.ui.update_everything import CANCELLED, PARTS


class UpdateEverythingTests(UiTestCase):
    """The three updates replaced by quick ones on the real worker threads."""

    def ready(self, **results):
        app = self.make_app()
        app.settings.trade_contact = "someone@example.com"
        self.ran = []

        def starter(name, task):
            def start():
                result = results.get(name, (True, f"{name} done"))
                if isinstance(result, str):
                    return result                          # can't start
                self.ran.append(name)
                getattr(app, task).start(lambda report, cancelled: None, lambda job: result, "…")
            return start
        for name, task, start, _share in PARTS:
            patch = mock.patch.object(app, start, starter(name, task))
            patch.start()
            self.addCleanup(patch.stop)
        return app, app.update_everything

    def wait(self, run):
        _wait_for(lambda: not run.running, 20)

    def test_all_three_one_after_the_other(self):
        app, run = self.ready()
        texts, bars = [], []
        run.changed.connect(lambda: (texts.append(run.text), bars.append(run.fraction)))
        self.assertIsNone(run.start())
        self.assertIn("already running", run.start())
        self.wait(run)
        self.assertEqual(self.ran, [name for name, *_ in PARTS])
        self.assertEqual((run.ok, run.text), (True, "Everything is up to date."))
        self.assertTrue(texts[0].startswith("1 of 3, trade data: "))
        self.assertEqual(bars, sorted(bars))
        self.assertEqual(run.fraction, 1.0)

    def test_one_that_fails_doesnt_stop_the_others(self):
        app, run = self.ready(**{"Item names": (False, "The update failed: offline"),
                                 "Item data": "The item data update is running."})
        run.start()
        self.wait(run)
        self.assertEqual(self.ran, ["Trade data", "Item names"])
        self.assertFalse(run.ok)
        self.assertEqual(run.text, "1 of 3 updates worked. Item names: The update failed: "
                                   "offline Item data: The item data update is running.")

    def test_cancel_stops_the_rest(self):
        app, run = self.ready(**{"Trade data": (False, "Cancelled. The lists …")})
        run.start()
        run.cancel()
        self.wait(run)
        self.assertEqual(self.ran, ["Trade data"])
        self.assertEqual((run.ok, run.text), (False, CANCELLED))
        run.start()                                      # and the part's own Cancel does too
        self.wait(run)
        self.assertEqual(self.ran, ["Trade data"] * 2)

    def test_quitting_ends_it(self):
        app, run = self.ready()
        run.start()
        app.quit()
        QApplication.processEvents()
        self.assertEqual(self.ran, ["Trade data"])

    def test_it_needs_a_contact_and_no_other_trade_job(self):
        app, run = self.ready()
        app.settings.trade_contact = ""
        self.assertIn("contact", run.start())
        self.assertFalse(run.running)

    def test_the_page(self):
        app, run = self.ready()
        app.open_main_window()
        app.main_window.show_page("Settings")
        page = app.main_window.settings_page
        rows = (page.trade_data_update, page.names_update, page.item_data_update)
        page.everything_update.button.click()
        self.assertTrue(run.running)
        self.assertFalse(page.everything_update.cancel.isHidden())
        self.assertFalse(any(r.button.isEnabled() for r in rows))        # they wait for it
        self.wait(run)
        self.assertTrue(all(r.button.isEnabled() for r in rows))
        self.assertTrue(page.everything_update.cancel.isHidden())
        self.assertEqual(page.everything_update.message.text(), "Everything is up to date.")

    def test_the_list_just_downloaded_isnt_asked_for_twice(self):
        app = self.make_app()
        app.settings.trade_contact = "someone@example.com"
        app.trade_data_dir.mkdir(parents=True, exist_ok=True)
        (app.trade_data_dir / "static.json").write_text('{"result": []}', encoding="utf-8")
        asked = []
        client = mock.Mock(download_data=lambda what, by="": asked.append((what, by)) or
                           {"result": []})
        app._item_data_transport = mock.Mock()                           # never reached
        run = app.update_everything
        with mock.patch.object(app, "trade_client", return_value=client):
            for results in ([("Trade data", True, "")], [("Trade data", False, "")]):
                run.at, run.results = 2, results
                self.assertIsNone(app.start_item_data_update())
                _wait_for(lambda: not app.item_data_task.running, 20)
                run.at = None
        self.assertEqual(asked, [("static", "Update item data")])        # only the second time


class ScreenSettingsTests(UiTestCase):
    """On by default in a new install; an update never turns them on."""

    def write(self, **data):
        self.settings_path.parent.mkdir(parents=True, exist_ok=True)
        full_copy_path(self.settings_path).unlink(missing_ok=True)
        self.settings_path.write_text(json.dumps(data), encoding="utf-8")
        return Settings.load(self.settings_path)

    def three(self, s):
        return s.runeshape_read, s.ritual_read, s.screen_note_shown

    def test_a_new_install_and_older_settings(self):
        path = self.settings_path.with_name("none.json")
        self.assertEqual(self.three(Settings.load(path)), (True, True, True))
        self.assertEqual(self.three(self.write(league="Standard")), (False, False, False))
        self.assertEqual(self.three(self.write(runeshape_read=True)), (True, False, False))
        self.assertEqual(self.three(self.write(runeshape_read=False, ritual_read=True,
                                               screen_note_shown=True)), (False, True, True))
        self.assertFalse(self.write(league="Standard").runeshape_save_crops)

    def test_settings_that_cant_be_read_never_turn_them_on(self):
        full_copy_path(self.settings_path).unlink(missing_ok=True)
        self.settings_path.parent.mkdir(parents=True, exist_ok=True)
        self.settings_path.write_text("{broken", encoding="utf-8")
        s = Settings.load(self.settings_path)
        self.assertEqual((s.runeshape_read, s.ritual_read), (False, False))
        self.assertFalse(self.settings_path.exists())       # moved aside, nothing saved since
        s = Settings.load(self.settings_path)               # the next start: still no new install
        self.assertEqual((s.runeshape_read, s.ritual_read), (False, False))
        s = self.write(ritual_read="yes", runeshape_read=1)          # odd values
        self.assertEqual((s.runeshape_read, s.ritual_read), (False, False))

    def note(self, app, runeshape=False, ritual=False):
        s = app.settings
        s.runeshape_read, s.ritual_read, s.screen_note_shown = runeshape, ritual, False
        app.open_main_window()
        return app.main_window.screen_note

    def test_the_note_once_with_a_button_for_both(self):
        app = self.make_app()
        note = self.note(app)
        self.assertFalse(note.isHidden())
        self.assertEqual(note.turn_on.text(), "Turn both on")
        self.assertIn("with no item under the mouse", note.words.text())
        self.assertTrue(self.saved().screen_note_shown)                  # once
        self.assertEqual((self.saved().ritual_read, self.saved().runeshape_read), (False, False))
        with mock.patch("windhover.screen.ocr.english_available", return_value=True):
            note.turn_on.click()
        self.assertEqual((self.saved().ritual_read, self.saved().runeshape_read), (True, True))
        self.assertTrue(note.isHidden())
        self.assertFalse(app.settings.runeshape_save_crops)

    def test_on_macos_no_note_and_nothing_to_tick(self):
        from windhover.screen import capture
        app = self.make_app()
        with mock.patch.object(capture, "SUPPORTED", False):
            self.assertTrue(self.note(app, runeshape=True).isHidden())
            page = app.main_window.settings_page
            page.sync_immediate()
            for box in (page.runeshape_read, page.ritual_read, page.runeshape_crops):
                self.assertFalse(box.isEnabled() or box.isChecked())
            self.assertIn("macOS" if sys.platform == "darwin" else "Windows",
                          page.runeshape_problem.text())
        self.assertTrue(app.settings.runeshape_read)                     # kept as it was

    def test_not_now_and_the_next_start(self):
        app = self.make_app()
        note = self.note(app)
        note.later.click()
        self.assertTrue(note.isHidden())
        self.assertEqual((app.settings.ritual_read, app.settings.runeshape_read), (False, False))
        app.main_window.hide()
        app.open_main_window()
        self.assertTrue(note.isHidden())
        self.assertEqual(app.screen_note_wanted(), "")

    def test_only_what_is_off_and_nothing_for_a_new_install(self):
        app = self.make_app()
        self.assertEqual(app.screen_note_wanted(), "")                   # a new install
        note = self.note(app, runeshape=True)
        self.assertEqual((note.title.text(), note.turn_on.text()),
                         (screen_note.TITLES["ritual"], "Turn it on"))
        note.turn_on.click()
        self.assertTrue(app.settings.ritual_read and app.settings.runeshape_read)

    def test_without_english_text_recognition(self):
        from windhover.screen.ocr import NOT_INSTALLED
        app = self.make_app()
        note = self.note(app)
        with mock.patch("windhover.screen.ocr.english_available", return_value=False):
            note.turn_on.click()
        self.assertTrue(app.settings.ritual_read)
        self.assertFalse(app.settings.runeshape_read)
        self.assertFalse(note.isHidden())
        self.assertIn(NOT_INSTALLED, note.problem.text())
        note.later.click()
        self.assertTrue(note.isHidden())


assert tests   # src/ is on the path
if __name__ == "__main__":
    unittest.main()
