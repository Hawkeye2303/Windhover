"""The first-start setup (v0.79.20, the first-install test; replaces the first-start notice of
v0.74.0): first_setup.py (character names from the log) and ui/first_setup.py (the window).
"""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401  (adds src/ to sys.path)
from windhover.first_setup import characters_in_log, merge_names

try:
    from PySide6.QtWidgets import QApplication
except ImportError:  # pragma: no cover
    QApplication = None

if QApplication is not None:
    from tests.test_ui import UiTestCase, _wait_for
else:  # pragma: no cover
    UiTestCase = unittest.TestCase

P = "2026/12/14 20:00:00 1 a [INFO Client 1234] "


def log_text(*lines: str) -> str:
    return "".join(P + line + "\r\n" for line in lines)


class CharactersInLogTests(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.log = Path(self._dir.name) / "Client.txt"

    def test_the_most_levelled_first_with_their_highest_level(self):
        self.log.write_text(log_text(
            ": TestHero (Huntress) is now level 85",
            ": Other_Player (Gemling Legionnaire) is now level 25",
            ": TestHero (Huntress) is now level 86",
            "@From Somebody: TestHero (Huntress) is now level 99",   # chat: never an event
            ": TestHero (Huntress) is now level 87",
            ": Alt_Char (Witch) is now level 12",
            ": Alt_Char (Witch) is now level 13"), encoding="utf-8")
        found = characters_in_log(self.log)
        self.assertEqual([(c.name, c.char_class, c.level, c.level_ups) for c in found],
                         [("TestHero", "Huntress", 87, 3), ("Alt_Char", "Witch", 13, 2),
                          ("Other_Player", "Gemling Legionnaire", 25, 1)])

    def test_only_the_tail_is_read_and_the_list_is_short(self):
        lines = [f": Player_{n:02d} (Witch) is now level {n}" for n in range(1, 21)]
        self.log.write_text("x" * 5000 + "\r\n" + log_text(*lines), encoding="utf-8")
        self.assertEqual(len(characters_in_log(self.log, limit=8)), 8)
        tail = characters_in_log(self.log, tail_bytes=200)
        self.assertLess(len(tail), 5)
        self.assertIn("Player_20", [c.name for c in tail])

    def test_no_log_no_suggestions(self):
        self.assertEqual(characters_in_log(None), [])
        self.assertEqual(characters_in_log(self.log), [])   # not there yet
        self.log.write_bytes(b"")
        self.assertEqual(characters_in_log(self.log), [])

    def test_merge_keeps_each_name_once(self):
        self.assertEqual(merge_names(["TestHero"], ["testhero", "Alt_Char"],
                                     " Third , ,alt_char,Fourth "),
                         ["TestHero", "Alt_Char", "Third", "Fourth"])
        self.assertEqual(merge_names([], [], ""), [])


@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class SetupWindowTests(UiTestCase):
    def setUp(self):
        super().setUp()
        from windhover.config.settings import Settings
        d = Path(self._dir.name)
        # a brand-new user: no Client.txt yet, no Path of Building, nothing chosen
        self.missing_log = d / "game" / "Client.txt"
        self.missing_pob = d / "no PoB"
        Settings(client_txt=str(self.missing_log), pob_folder=str(self.missing_pob),
                 pob_builds_folder=str(self.builds_dir)).save(self.settings_path)

    def open(self):
        from windhover.ui import first_setup
        app = self.make_app(overlay=False)
        window = app.first_setup = first_setup.show(app)   # as main() does
        self.assertIsNotNone(window)
        self.addCleanup(window.deleteLater)
        return app, window

    def setups_shown(self):
        from windhover.ui.first_setup import SetupWindow
        return [w for w in QApplication.topLevelWidgets()
                if isinstance(w, SetupWindow) and w.isVisible()]

    def test_with_the_game_in_front_no_window_opens_but_a_notification(self):
        """1.0.0.1 (a first-time user: no setup at the first start, started while in the game).
        The cause: show() opened the setup window whatever was in front; with PoE2 in front
        Windows keeps another program's new window behind the game (only its taskbar button
        flashes), so it was never seen, and quitting then closed it unseen and counted it as
        shown. Now nothing opens over the game: one Windows notification instead."""
        from tests.test_hotkeys import GAME
        from windhover.ui import first_setup
        app = self.make_app(overlay=False)
        self.backend.window = GAME                      # PoE2 in front at the start
        window = app.first_setup = first_setup.show(app)
        self.assertEqual(self.setups_shown(), [])       # nothing over the game
        self.assertIsNone(window)
        self.assertEqual([s[0] for s in app.tray.sent], ["setup"])
        kind, title, text = app.tray.sent[0]
        self.assertEqual((title, text), (first_setup.READY_TITLE, first_setup.READY_TEXT))
        self.assertFalse(self.saved().first_notice_shown)   # still to show
        app.quit()                                      # quitting before it was seen ...
        self.assertFalse(self.saved().first_notice_shown)   # ... keeps it for the next start

    def test_without_the_game_in_front_it_opens_at_once_in_front(self):
        from tests.test_hotkeys import OTHER
        from windhover.ui import first_setup
        app = self.make_app(overlay=False)
        self.backend.window = OTHER                     # the desktop, the installer's page
        window = app.first_setup = first_setup.show(app)
        self.addCleanup(window.deleteLater)
        self.assertEqual(self.setups_shown(), [window])
        self.assertTrue(window.front_asked)             # raised and activated
        self.assertEqual(app.tray.sent, [])             # no notification needed

    def test_the_notification_click_opens_it_in_front(self):
        from tests.test_hotkeys import GAME
        from windhover.ui import first_setup
        app = self.make_app(overlay=False)
        self.backend.window = GAME
        app.first_setup = first_setup.show(app)
        app.tray.message_clicked.emit("setup")          # the user clicks the notification
        window = app.first_setup
        self.addCleanup(window.deleteLater)
        self.assertEqual(self.setups_shown(), [window])
        self.assertTrue(window.front_asked)
        app.tray.message_clicked.emit("setup")          # a second click: the same window
        self.assertIs(app.first_setup, window)

    def test_opening_the_main_window_opens_it_in_front_of_it(self):
        from tests.test_hotkeys import GAME
        from windhover.ui import first_setup
        app = self.make_app(overlay=False)
        self.backend.window = GAME
        app.first_setup = first_setup.show(app)
        app.open_main_window()                          # the tray icon, later
        window = app.first_setup
        self.addCleanup(window.deleteLater)
        self.assertEqual(self.setups_shown(), [window])
        self.assertTrue(window.front_asked)
        window.close()
        app.open_main_window()                          # once seen, never again by itself
        self.assertEqual(self.setups_shown(), [])

    def texts(self, widget):
        from PySide6.QtWidgets import QLabel
        return " ".join(label.text() for label in widget.findChildren(QLabel))

    def test_shown_once_and_any_close_counts_as_shown(self):
        from windhover.ui import first_setup
        app, window = self.open()
        self.assertTrue(window.isVisible())
        self.assertFalse(self.saved().first_notice_shown)
        window.close()                                  # the title bar, Esc's way, quitting
        self.assertTrue(self.saved().first_notice_shown)
        self.assertIsNone(first_setup.show(app))         # never again at a start
        again = first_setup.show(app, force=True)        # Settings → Run the setup again
        self.addCleanup(again.deleteLater)
        self.assertTrue(again.isVisible())

    def test_the_welcome_says_what_it_is_and_the_rules_in_two_sentences(self):
        from windhover import APP_NAME
        from windhover.ui import first_setup
        _app, window = self.open()
        self.assertEqual(window.stack.currentIndex(), first_setup.WELCOME)
        self.assertEqual(len(first_setup.RULES.split(". ")), 2)
        self.assertIn(first_setup.READS_PAGE, first_setup.RULES)
        words = self.texts(window.stack.currentWidget())
        self.assertIn(f"Welcome to {APP_NAME}.", words)
        self.assertIn("never reads the game's memory", words)
        self.assertEqual(window.step_label.text(), "Step 1 of 9")
        self.assertFalse(window.back.isEnabled())

    def test_one_main_button_skip_next_finish_and_set_up_later(self):
        """v0.79.23 (the maintainer's retest): bottom left "Set up later", bottom right Back and one
        main button: Skip until the step is done, Next once it is, Finish at the end; no
        other skip button."""
        from PySide6.QtWidgets import QPushButton
        from windhover.ui import first_setup
        _app, window = self.open()
        texts = {b.text() for b in window.findChildren(QPushButton) if b.isVisibleTo(window)}
        self.assertNotIn("Skip setup", texts)
        self.assertNotIn("Skip this step", texts)
        self.assertEqual(window.later.text(), "Set up later")
        self.assertEqual(window.later.property("role"), "link")
        self.assertIn("Run the setup again", window.later.toolTip())
        self.assertEqual(window.next.text(), "Next")            # Welcome: nothing to fill in
        window.go(first_setup.GAME_DATA)
        self.assertEqual(window.next.text(), "Skip")            # nothing downloaded yet
        window.go(first_setup.CLIENT_TXT)
        self.assertEqual(window.next.text(), "Skip")            # not found
        window.go(first_setup.CHARACTERS)
        self.assertEqual(window.next.text(), "Skip")
        window.typed.setText("TestHero")
        self.assertEqual(window.next.text(), "Next")
        window.typed.setText("  ")
        self.assertEqual(window.next.text(), "Skip")
        window.go(first_setup.POB)
        self.assertEqual(window.next.text(), "Skip")            # not found
        window.go(first_setup.TOOLS)
        self.assertEqual(window.next.text(), "Next")
        window.go(first_setup.DONE)
        self.assertEqual(window.next.text(), "Finish")
        self.assertFalse(window.later.isVisibleTo(window))
        for index in range(len(first_setup.STEPS)):
            window.go(index)
            texts = [b.text() for b in window.findChildren(QPushButton)
                     if b.isVisibleTo(window) and b.text().startswith("Skip")]
            self.assertLessEqual(texts, ["Skip"], first_setup.STEPS[index])

    def test_skipping_every_step_changes_nothing(self):
        from windhover.ui import first_setup
        app, window = self.open()
        before = self.saved()
        window.next.click()                                     # Welcome: Next
        window.typed.setText("")
        for index in range(first_setup.GAME_DATA, first_setup.DONE):
            self.assertEqual(window.stack.currentIndex(), index)
            if index == first_setup.LEAGUE:
                window.league.clear()                           # nothing to pick: Skip
                window.update_main_button()
            if index not in (first_setup.SCREEN, first_setup.TOOLS):
                self.assertEqual(window.next.text(), "Skip", first_setup.STEPS[index])
            window.next.click()
        self.assertEqual(window.stack.currentIndex(), first_setup.DONE)
        after = self.saved()
        self.assertEqual((after.league, after.my_characters, after.pob_folder,
                          after.hotkeys_off),
                         (before.league, before.my_characters, before.pob_folder,
                          before.hotkeys_off))
        window.back.click()
        self.assertEqual(window.stack.currentIndex(), first_setup.TOOLS)
        window.next.click()
        window.next.click()                                     # Finish
        self.assertFalse(window.isVisible())
        self.assertTrue(self.saved().first_notice_shown)
        self.assertEqual(app.settings.league, before.league)

    def test_set_up_later_closes_from_any_step(self):
        from windhover.ui import first_setup
        _app, window = self.open()
        window.go(first_setup.CHARACTERS)
        window.later.click()
        self.assertFalse(window.isVisible())
        self.assertTrue(self.saved().first_notice_shown)

    def test_a_brand_new_user_goes_through_every_step(self):
        from windhover.ui import first_setup
        app, window = self.open()
        for index in range(first_setup.DONE):
            window.next.click()
        self.assertEqual(window.stack.currentIndex(), first_setup.DONE)
        window.go(first_setup.CHARACTERS)
        self.assertIn("wasn't found yet", window.suggestion_note.text())
        self.assertEqual(window._suggested, [])
        window.go(first_setup.POB)
        self.assertEqual(window.pob_state.text(), "Not found in its usual place.")
        window.go(first_setup.DONE)
        summary = window.summary.text()
        self.assertIn("Game's log: not found", summary)
        self.assertIn("Characters: none yet", summary)
        self.assertIn("Path of Building: not set", summary)
        self.assertIn("every hotkey on", summary)
        self.assertFalse(app.window.isVisible())         # the overlay stays hidden

    # ---- the download (v0.79.24: owned by the app, the setup only shows it) ----

    def download_app(self, gate_seconds: float = 10.0):
        """The app with the trade site's five lists behind a gate: the first request waits
        until the test opens it (at most `gate_seconds`); the item names are a quick
        stand-in (the real update paces itself; test_ui tests it). Returns (app, window,
        gate, names): `names` records each start of the names update."""
        import threading
        from windhover.pricing.ratelimit import RateLimiter
        from windhover.ui import first_setup
        from tests.pricing_fakes import FakeTransport, ok
        from tests.test_trade_data_tool import FILTERS, ITEMS, LEAGUES, STATIC, STATS
        app, window = self.open()
        inner = FakeTransport(ok(FILTERS), ok(STATS), ok(ITEMS), ok(STATIC),
                              ok(LEAGUES))
        gate = threading.Event()

        class Gated:
            requests = inner.requests

            def send(self, *args):
                if not inner.requests:
                    gate.wait(gate_seconds)
                return inner.send(*args)

        app._http = Gated()
        app.trade_client().limiter = RateLimiter({})     # no waits in the test
        names = []

        def start_names():
            names.append(app.trade_data_task.running)
            app.names_task.start(lambda report, cancelled: None,
                                 lambda job: (True, "Item names updated."), "Starting…")

        def start_items():
            names.append("items")
            app.item_data_task.start(lambda report, cancelled: None,
                                     lambda job: (True, "1 new omen."), "Starting…")

        for name, start in (("start_names_update", start_names),
                            ("start_item_data_update", start_items)):
            patch = mock.patch.object(app, name, start)
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(gate.set)
        window.go(first_setup.GAME_DATA)
        return app, window, gate, names

    def finish(self, app):
        _wait_for(lambda: not app.update_everything.running, 20)
        QApplication.processEvents()
        self.assertFalse(app.update_everything.running)

    def test_nothing_downloads_without_the_click_and_the_click_downloads_all(self):
        from windhover.ui import first_setup
        app, window, gate, names = self.download_app()
        self.assertEqual(window.download.text(), first_setup.DOWNLOAD)
        self.assertFalse(app.update_everything.running)
        self.assertEqual(app._http.requests, [])
        self.assertTrue(window.download_progress.isHidden())
        self.assertEqual(window.next.text(), "Skip")
        window.download.click()
        self.assertTrue(app.trade_data_task.running)
        self.assertFalse(window.download.isEnabled())
        self.assertFalse(window.download_progress.isHidden())
        self.assertEqual(window.next.text(), "Next")             # started: the step is done
        gate.set()
        self.finish(app)
        self.assertTrue(app.trade_data_task.ok, app.trade_data_task.text)
        self.assertEqual(names, [False, "items"])                 # once, one after the other
        self.assertTrue(app.names_task.ok)
        self.assertEqual(len(app._http.requests), 5)
        self.assertTrue(window.download.isEnabled())
        self.assertTrue(window.download_progress.isHidden())
        self.assertEqual(window.download_status.text(), "Everything is up to date.")
        self.assertEqual(window.download_status.property("role"), "ok")
        window.go(first_setup.LEAGUE)
        leagues = [window.league.itemText(i) for i in range(window.league.count())]
        self.assertIsNotNone(app.site_leagues())
        self.assertEqual(leagues, app.league_choices())          # (ended leagues left out)
        self.assertIn("From the trade site's list", window.league_note.text())

    def test_next_while_downloading_the_league_waits_and_the_other_steps_work(self):
        from windhover.ui import first_setup
        app, window, gate, names = self.download_app()
        window.download.click()
        window.next.click()                                       # on, while it runs
        self.assertEqual(window.stack.currentIndex(), first_setup.SCREEN)
        window.next.click()
        self.assertEqual(window.stack.currentIndex(), first_setup.LEAGUE)
        self.assertTrue(app.trade_data_task.running)
        self.assertEqual(window.league_note.text(), first_setup.WAITING)
        self.assertEqual(window.league.count(), 0)
        self.assertFalse(window.league.isEnabled())
        self.assertEqual(window.next.text(), "Skip")
        window.next.click()                                       # Skip: nothing applied
        self.assertEqual(window.stack.currentIndex(), first_setup.CLIENT_TXT)
        window.next.click()                                       # the test's log: found
        self.assertEqual(window.stack.currentIndex(), first_setup.CHARACTERS)
        window.typed.setText("TestHero")
        window.next.click()                                       # applied meanwhile
        self.assertEqual(self.saved().my_characters, ["TestHero"])
        window.next.click()                                       # PoB: Skip
        window.tool_pills["exchange"].click()
        window.next.click()                                       # Your tools: applied
        self.assertEqual(self.saved().hotkeys_off, ["exchange"])
        self.assertTrue(app.trade_data_task.running)              # still waiting at the gate
        window.go(first_setup.LEAGUE)
        self.assertEqual(window.league_note.text(), first_setup.WAITING)
        gate.set()
        _wait_for(lambda: not app.trade_data_task.running, 20)
        QApplication.processEvents()
        self.assertNotEqual(window.league_note.text(), first_setup.WAITING)  # filled
        self.assertTrue(window.league.isEnabled())
        leagues = [window.league.itemText(i) for i in range(window.league.count())]
        self.assertEqual(leagues, app.league_choices())
        self.assertEqual(window.next.text(), "Next")
        window.league.setCurrentIndex(window.league.findText("Standard"))
        window.next.click()
        self.assertEqual(self.saved().league, "Standard")
        self.finish(app)
        self.assertEqual(names, [False, "items"])

    def test_back_shows_the_progress_again(self):
        from windhover.ui import first_setup
        app, window, gate, _names = self.download_app()
        window.download.click()
        window.go(first_setup.TOOLS)
        for _ in range(first_setup.TOOLS - first_setup.GAME_DATA):
            window.back.click()
        self.assertEqual(window.stack.currentIndex(), first_setup.GAME_DATA)
        self.assertFalse(window.download_progress.isHidden())
        self.assertFalse(window.download_cancel.isHidden())
        self.assertTrue(window.download_status.text().startswith("1 of 3, trade data:"))
        gate.set()
        self.finish(app)
        self.assertTrue(window.download_progress.isHidden())
        self.assertEqual(window.download_status.text(), "Everything is up to date.")

    def close_while_downloading(self, close: str):
        from windhover.ui import first_setup
        app, window, gate, names = self.download_app()
        window.download.click()
        if close == "later":
            window.later.click()
        else:
            window.go(first_setup.DONE)
            self.assertEqual(window.next.text(), "Finish")
            window.next.click()
        self.assertFalse(window.isVisible())
        self.assertTrue(app.trade_data_task.running)          # goes on by itself
        gate.set()
        self.finish(app)
        self.assertTrue(app.trade_data_task.ok, app.trade_data_task.text)
        self.assertEqual(names, [False, "items"])             # the others followed
        self.assertTrue(app.names_task.ok)
        self.assertTrue((self.settings_path.parent / "trade_data" / "leagues.json").is_file())

    def test_set_up_later_lets_the_download_finish_quietly(self):
        self.close_while_downloading("later")

    def test_finish_lets_the_download_finish_quietly(self):
        self.close_while_downloading("finish")

    def test_quitting_mid_download_cancels_it_and_leaves_only_whole_files(self):
        import json
        app, window, gate, names = self.download_app(gate_seconds=0.5)
        window.download.click()
        job = app.trade_data_task.job
        self.assertIsNotNone(job)
        app.quit()                                                # cancels and waits
        self.assertTrue(job.isFinished())
        self.assertTrue(job.cancelled)
        self.assertEqual(names, [])                               # nothing followed
        folder = self.settings_path.parent / "trade_data"
        self.assertEqual(list(folder.glob("*.tmp")) if folder.is_dir() else [], [])
        for path in folder.glob("*.json") if folder.is_dir() else ():
            json.loads(path.read_text(encoding="utf-8"))          # every file whole

    def test_cancel_stops_it_and_the_names_dont_follow(self):
        app, window, gate, names = self.download_app(gate_seconds=0.5)
        window.download.click()
        window.download_cancel.click()
        self.finish(app)
        self.assertEqual(names, [])
        self.assertIn("Cancelled", window.download_status.text())
        self.assertTrue(window.download.isEnabled())

    def test_step_2_says_it_in_one_line_with_the_hosts_in_a_tooltip(self):
        from windhover.ui import first_setup
        app, window, _gate, _names = self.download_app()
        from PySide6.QtWidgets import QLabel
        minutes = 6 if app.names_missing() else 4
        line = next(w for w in window.findChildren(QLabel)
                    if w.text() == first_setup.DOWNLOAD_LINE.format(minutes=minutes))
        self.assertEqual(line.property("role"), "help")
        self.assertNotIn(".com", line.text())
        for host in ("www.pathofexile.com", "web.poecdn.com", "www.poe2wiki.net",
                     "repoe-fork.github.io"):
            self.assertIn(host, line.toolTip())

    def test_the_two_screen_settings(self):
        """1.0.16.26: on in a new install; the setup says so, with both boxes, and what a
        press does; unticking one and Next turns it off."""
        from windhover.screen import ocr
        from windhover.ui import first_setup
        app, window = self.open()
        self.assertTrue(app.settings.ritual_read and app.settings.runeshape_read)
        self.assertFalse(app.settings.runeshape_save_crops)
        window.go(first_setup.SCREEN)
        words = self.texts(window.stack.currentWidget())
        for part in ("Both are on.", "with no item under the mouse", "one picture of the game "
                     "window", "stays in memory and is never sent anywhere", "Save panel pictures",
                     "poe.ninja"):
            self.assertIn(part, words)
        self.assertTrue(window.ritual_read.isChecked() and window.runeshape_read.isChecked())
        window.runeshape_read.setChecked(False)
        window.later.click()                                      # closed: nothing changed
        self.assertTrue(app.settings.runeshape_read)
        window.go(first_setup.SCREEN)
        window.runeshape_read.setChecked(False)
        window.next.click()
        self.assertEqual((self.saved().ritual_read, self.saved().runeshape_read), (True, False))
        window.go(first_setup.SCREEN)
        self.assertNotIn("Both are on.", self.texts(window.stack.currentWidget()))
        with mock.patch("windhover.screen.ocr.english_available", return_value=False):
            window.go(first_setup.SCREEN)
            self.assertIn(ocr.NOT_INSTALLED, window.runeshape_problem.text())

    def test_a_download_that_cant_start_says_why(self):
        from dataclasses import replace
        from windhover.ui import first_setup
        app, window = self.open()
        app.settings = replace(app.settings, trade_contact="")
        window.go(first_setup.GAME_DATA)
        window.download.click()
        self.assertIn("Set a contact", window.download_status.text())
        self.assertFalse(app.update_everything.running)
        self.assertEqual(window.next.text(), "Skip")

    def test_the_league_is_applied_on_next(self):
        from windhover.ui import first_setup
        app, window = self.open()
        window.go(first_setup.LEAGUE)
        self.assertIn("leagues this tool knows", window.league_note.text())
        index = window.league.findText("Standard")
        self.assertGreaterEqual(index, 0)
        window.league.setCurrentIndex(index)
        window.next.click()
        self.assertEqual(self.saved().league, "Standard")
        self.assertEqual(app.current_league(), "Standard")
        self.assertEqual(window.stack.currentIndex(), first_setup.CLIENT_TXT)

    def test_characters_are_suggested_from_the_log_and_only_the_ticked_kept(self):
        from windhover.ui import first_setup
        self.missing_log.parent.mkdir()
        self.missing_log.write_text(log_text(
            ": TestHero (Huntress) is now level 86",
            ": TestHero (Huntress) is now level 87",
            ": Other_Player (Gemling Legionnaire) is now level 25"), encoding="utf-8")
        app, window = self.open()
        window.go(first_setup.CHARACTERS)
        boxes = {b.property("name"): b for b in window._suggested}
        self.assertEqual(list(boxes), ["TestHero", "Other_Player"])
        self.assertIn("Huntress, level 87", boxes["TestHero"].text())
        self.assertFalse(any(b.isChecked() for b in boxes.values()))
        self.assertIn("Seen levelling up", window.suggestion_note.text())
        boxes["TestHero"].setChecked(True)
        window.typed.setText("Alt_Char, testhero")
        window.next.click()
        self.assertEqual(self.saved().my_characters, ["TestHero", "Alt_Char"])
        self.assertNotIn("Other_Player", self.settings_path.read_text(encoding="utf-8"))
        # back again: the kept names are ticked or typed, so they can be taken out
        window.go(first_setup.CHARACTERS)
        boxes = {b.property("name"): b for b in window._suggested}
        self.assertTrue(boxes["TestHero"].isChecked())
        self.assertFalse(boxes["Other_Player"].isChecked())
        self.assertEqual(window.typed.text(), "Alt_Char")
        window.typed.setText("")
        window.next.click()
        self.assertEqual(self.saved().my_characters, ["TestHero"])

    def test_path_of_building_found_or_chosen(self):
        from PySide6.QtWidgets import QFileDialog
        from windhover.ui import first_setup
        app, window = self.open()
        window.go(first_setup.POB)
        self.assertEqual(window.pob_state.text(), "Not found in its usual place.")
        chosen = Path(self._dir.name) / "PathOfBuilding-PoE2"
        chosen.mkdir()
        with mock.patch.object(QFileDialog, "getExistingDirectory", return_value=str(chosen)):
            window.pob_choose.click()
        self.assertEqual(self.saved().pob_folder, str(chosen))
        self.assertEqual(window.pob_state.text(), f"Found: {chosen}")
        with mock.patch.object(QFileDialog, "getExistingDirectory", return_value=""):
            window.pob_choose.click()                    # cancelled: unchanged
        self.assertEqual(app.settings.pob_folder, str(chosen))

    def test_the_games_log_found_or_chosen(self):
        """1.0.0.1 (a player's Client.txt wasn't found): the step says where it is, or that
        it wasn't found, and "Choose file…" sets it (tracking starts from it)."""
        from PySide6.QtWidgets import QFileDialog
        from windhover.ui import first_setup
        app, window = self.open()
        window.go(first_setup.CLIENT_TXT)
        self.assertEqual(window.title.text(), "The game's log")
        self.assertTrue(window.client_txt_state.text().startswith("Not found"))
        self.assertEqual(window.next.text(), "Skip")
        chosen = Path(self._dir.name) / "游戏" / "logs" / "Client.txt"   # any script
        chosen.parent.mkdir(parents=True)
        chosen.write_text("", encoding="utf-8")
        with mock.patch.object(QFileDialog, "getOpenFileName", return_value=(str(chosen), "")):
            window.client_txt_choose.click()
        self.assertEqual(self.saved().client_txt, str(chosen))
        self.assertEqual(window.client_txt_state.text(), f"Found: {chosen}")
        self.assertEqual(window.next.text(), "Next")
        self.assertIsNotNone(app.live)                   # tracking started from it
        with mock.patch.object(QFileDialog, "getOpenFileName", return_value=("", "")):
            window.client_txt_choose.click()             # cancelled: unchanged
        self.assertEqual(app.settings.client_txt, str(chosen))
        window.go(first_setup.DONE)
        self.assertIn(f"Game's log: {chosen}", window.summary.text())

    def test_your_tools_lists_every_hotkey_and_its_switch(self):
        from windhover.hotkeys.manager import LOOT_KEY
        from windhover.ui import first_setup
        from windhover.ui.pages.settings import HOTKEY_ROWS
        app, window = self.open()
        self.assertEqual(set(first_setup.TOOL_LINES), set(HOTKEY_ROWS))
        window.go(first_setup.TOOLS)
        self.assertEqual(window.tool_keys["price_check"].text(), "Ctrl+D")
        self.assertTrue(window.price_key_warning.isHidden())   # no Alt (1.0.0.41)
        self.assertEqual(window.tool_keys["loot_copy"].text(), LOOT_KEY)
        self.assertTrue(all(p.isChecked() for p in window.tool_pills.values()))
        self.assertEqual(window.tool_pills["hideout"].text(), "Enabled")
        window.tool_pills["hideout"].click()
        window.tool_pills["loot_copy"].click()
        self.assertEqual(window.tool_pills["hideout"].text(), "Disabled")
        window.next.click()
        self.assertEqual(self.saved().hotkeys_off, ["hideout", "loot_copy"])
        self.assertNotIn("hideout", app.active_hotkey_bindings())
        self.assertIn("5 of 7 hotkeys on", window.summary.text())
        window.go(first_setup.TOOLS)                      # shown as saved
        self.assertFalse(window.tool_pills["hideout"].isChecked())
        window.tool_pills["hideout"].click()
        window.next.click()
        self.assertEqual(self.saved().hotkeys_off, ["loot_copy"])

    def test_your_tools_names_a_hotkey_this_system_cant_do(self):
        """1.0.19.3 (/hideout on Linux): the reason instead of the line, no key, no switch."""
        from PySide6.QtWidgets import QLabel
        from tests.test_hotkeys import FakeBackend
        from windhover.ui import first_setup
        why = "Not available here: a reason."
        patch = mock.patch.object(FakeBackend, "not_offered", {"hideout": why}, create=True)
        patch.start()
        self.addCleanup(patch.stop)
        app, window = self.open()
        window.go(first_setup.TOOLS)
        shown = [label.text() for label in window.findChildren(QLabel)]
        self.assertIn(why, shown)
        self.assertEqual(shown.count("Not available"), 1)
        self.assertNotIn(first_setup.TOOL_LINES["hideout"], shown)
        self.assertEqual(window.tool_keys["hideout"].text(), "")
        self.assertFalse(window.tool_pills["hideout"].isVisible())
        window.tool_pills["loot_copy"].click()
        window.next.click()
        saved = self.saved()
        self.assertEqual((saved.hotkey_hideout, saved.hotkeys_off), ("F5", ["loot_copy"]))
        self.assertIn("5 of 7 hotkeys on", window.summary.text())

    def test_your_tools_adds_what_this_system_says_about_a_hotkey(self):
        """1.0.19.4 (/hideout pasted on Linux)."""
        from PySide6.QtWidgets import QLabel
        from tests.test_hotkeys import FakeBackend
        from windhover.ui import first_setup
        patch = mock.patch.object(FakeBackend, "action_notes", {"hideout": "A note."}, create=True)
        patch.start()
        self.addCleanup(patch.stop)
        _app, window = self.open()
        window.go(first_setup.TOOLS)
        shown = [label.text() for label in window.findChildren(QLabel)]
        self.assertIn(first_setup.TOOL_LINES["hideout"] + " A note.", shown)
        self.assertIn(first_setup.TOOL_LINES["exchange"], shown)
        self.assertTrue(window.tool_pills["hideout"].isEnabled())

    def test_ctrl_alt_b_is_described_the_same_everywhere(self):
        """v0.79.22 (the maintainer's words): the setup, Settings → Hotkeys, the reads page and the
        README describe Ctrl+Alt+B with its clipboard fallback."""
        from windhover.ui import first_setup
        from windhover.ui.hotkey_lines import BUILD_COMPARE_LINE
        from windhover.ui.pages.reads import READS
        line = ("Compares an item with your Path of Building build: the item under the mouse, "
                "or, if nothing can be copied there, the item you last copied (for example "
                "from the trade site).")
        self.assertEqual(BUILD_COMPARE_LINE, line)
        self.assertEqual(first_setup.TOOL_LINES["build_compare"], line)
        app, _window = self.open()
        app.open_main_window()
        page = app.main_window.settings_page
        hints = {label.text(): hint.text() for label, _edit, hint in page.key_grid.rows}
        self.assertIn(line, hints["Build comparison"])
        entries = {what: text for _s, rows in READS for what, _v, _a, text in rows}
        self.assertIn(line, entries["Path of Building"])
        readme = (Path(tests.__file__).parents[1] / "README.md").read_text(encoding="utf-8")
        self.assertIn(line[0].lower() + line[1:], readme)
        for text in (readme, *entries.values(), *hints.values()):
            self.assertNotIn("Ctrl+Alt+V", text)

    def test_an_open_settings_page_shows_what_a_step_changed(self):
        from windhover.ui import first_setup
        app, window = self.open()
        app.open_main_window()
        page = app.main_window.settings_page
        app.main_window.show_page("Settings")
        window.go(first_setup.TOOLS)
        window.tool_pills["exchange"].click()
        window.next.click()
        self.assertFalse(page.key_pills["exchange"].isChecked())

    def test_run_the_setup_again_from_settings(self):
        app = self.make_app(overlay=False)
        app.settings.first_notice_shown = True
        app.open_main_window()
        page = app.main_window.settings_page
        page.setup_button.click()
        window = app.first_setup
        self.addCleanup(window.deleteLater)
        self.assertTrue(window.isVisible())
        window.go(3)
        page.setup_button.click()                         # the open one, to the front
        self.assertIs(app.first_setup, window)
        self.assertEqual(window.stack.currentIndex(), 3)

    def test_it_never_blocks_a_quit(self):
        app, window = self.open()
        app.quit()
        self.assertFalse(window.isVisible())
        self.app = None   # quit already

    def test_every_step_fits_in_every_theme_and_keeps_the_window_size(self):
        """The v0.44.2 layout rule: no step is cut or overlapping at the smallest size, the
        usual size and a large one, in every theme, and the window keeps its size."""
        from tests.layout_check import settle, squeezed
        from windhover.ui import first_setup, themes
        app, _window = self.open()
        _window.close()
        for key in themes.THEMES:
            app.settings.theme_main = key
            window = first_setup.SetupWindow(app)
            self.addCleanup(window.deleteLater)
            self.assertFalse(window.hasHeightForWidth())
            window.show()
            for size in (first_setup.MIN_SIZE, first_setup.SIZE, (1100, 820)):
                window.resize(*size)
                settle()
                for index, name in enumerate(first_setup.STEPS):
                    window.go(index)
                    settle()
                    self.assertEqual((window.width(), window.height()), size,
                                     f"{key} {size} {name}")
                    page = window.stack.currentWidget().widget()
                    self.assertEqual(squeezed(window), [], f"{key} {size} {name}")
                    self.assertLessEqual(page.width(),
                                         window.stack.currentWidget().viewport().width(),
                                         f"{key} {size} {name}")
            window.hide()


if __name__ == "__main__":
    unittest.main()
