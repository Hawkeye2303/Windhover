"""The app's side of "Update regex data": Settings → Game data, and the Regex page and Find
upgrades while there is no data (docs/regex.md "The player's own regex data"). The update itself is
a quick stand-in here (tests/test_regex_update.py tests the real one)."""
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import tests

try:
    from PySide6.QtWidgets import QLabel
except ImportError:
    raise unittest.SkipTest("PySide6 is not installed") from None

from tests.test_first_setup import _wait_for
from tests.test_ui import UiTestCase
from tests.test_upgrade_panel import PanelBase
from windhover import regex_data as R
from windhover import regex_update
from windhover.pricing.names_update import UpdateCancelled, UpdateError
from windhover.ui.pages import settings as settings_page
from windhover.ui.update_everything import PARTS

NEWER = "Thu, 01 Jan 2037 10:00:00 GMT"


@tests.needs_regex_data
class ButtonCase(UiTestCase):
    def setUp(self):
        super().setUp()
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.real = R.DATA
        self.go, self.outcome = threading.Event(), None

    def use(self, *, shipped: bool) -> R.RegexData:
        """The app with the shipped data, or (the Flatpak) without any."""
        data = R.RegexData(self.real.shipped if shipped else self.folder / "none",
                           self.folder / "own")
        patch = mock.patch.object(R, "DATA", data)
        patch.start()
        self.addCleanup(patch.stop)
        self.data = data
        return data

    def new_set(self) -> R.RegexSet:
        made = self.data.own / "made"
        made.mkdir(parents=True)
        for name in R.FILES:
            text = (self.real.shipped / name).read_text(encoding="utf-8")
            if name == "source.json":
                text = json.dumps(json.loads(text) | {"repoe_last_modified": NEWER,
                                                      "repoe_version": "9.9"})
            (made / name).write_text(text, encoding="utf-8")
        return self.data.put_in_place(made, "aaaaaaaa", {n: R.digest(made / n) for n in R.FILES})

    def ready(self, *, shipped: bool):
        self.use(shipped=shipped)
        case = self

        class Update:
            building = False

            def __init__(self, data, transport, pace, **folders):
                case.assertIs(data, case.data)
                case.folders = folders

            def run(self, report, cancelled):
                report(0.5, "Building: 44%")
                while not case.go.wait(0.02):
                    if cancelled():
                        raise UpdateCancelled()
                if isinstance(case.outcome, Exception):
                    raise case.outcome
                return regex_update.Result(case.outcome and case.new_set())
        patch = mock.patch.object(regex_update, "RegexDataUpdate", Update)
        patch.start()
        self.addCleanup(patch.stop)
        app = self.make_app()
        app.open_main_window()
        self.window = app.main_window
        return app

    def page(self):
        self.window.show_page("Settings")
        page = self.window.settings_page
        page.show_section(settings_page.GAME_DATA)
        return page

    def finish(self, app, outcome) -> None:
        self.outcome = outcome
        self.go.set()
        _wait_for(lambda: not app.regex_data_task.running, 20)
        self.go.clear()


class SettingsTests(ButtonCase):
    def test_it_isnt_part_of_update_everything_and_the_page_says_so(self):
        self.assertNotIn("regex_data_task", [task for _, task, *_ in PARTS])
        self.ready(shipped=True)
        texts = [label.text() for label in self.page().sections[
            settings_page.GAME_DATA].findChildren(QLabel)]
        self.assertIn(settings_page.NOT_REGEX, texts)
        self.assertIn("minutes", settings_page.NOT_REGEX)

    def test_a_run_from_click_to_ready(self):
        app = self.ready(shipped=True)
        page = self.page()
        self.assertIn("came with", page.regex_data_state.text())
        self.assertIsNone(self.data.used, "the page only tells about it")
        page.regex_data_update.button.click()
        self.assertTrue(app.regex_data_task.running)
        self.assertEqual(self.folders, {"trade_dir": app.trade_data_dir,
                                        "copies": app.samples_dir / "items"})
        _wait_for(lambda: app.regex_data_task.fraction == 0.5, 20)
        self.assertFalse(page.regex_data_update.button.isEnabled())
        self.assertFalse(page.regex_data_update.cancel.isHidden())
        self.assertEqual(page.regex_data_update.message.text(), "Building: 44%")
        self.finish(app, "new")
        self.assertEqual(page.regex_data_update.message.text(), "The new regex data is ready.")
        self.assertIn("version 9.9", page.regex_data_state.text())
        self.assertIn("made on this PC", page.regex_data_state.text())
        self.assertNotIn("Restart", page.regex_data_state.text())

    def test_a_restart_is_asked_for_when_the_old_data_was_read(self):
        app = self.ready(shipped=True)
        self.data.folder()      # the Regex page has read it
        page = self.page()
        app.start_regex_data_update()
        self.finish(app, "new")
        self.assertTrue(page.regex_data_state.text().startswith("Restart "))
        self.assertIn("came with", page.regex_data_state.text())
        self.assertEqual(self.data.folder(), self.real.shipped)

    def test_cancel_errors_and_nothing_newer(self):
        app = self.ready(shipped=True)
        page = self.page()
        shown = page.regex_data_update.message
        page.regex_data_update.button.click()
        page.regex_data_update.cancel.click()
        _wait_for(lambda: not app.regex_data_task.running, 20)
        self.assertEqual(shown.text(), "Cancelled. The regex data wasn't changed.")
        app.start_regex_data_update()
        self.finish(app, UpdateError("the download was cut off"))
        self.assertEqual(shown.text(), "The update failed: the download was cut off. The regex "
                                       "data wasn't changed.")
        app.start_regex_data_update()
        self.finish(app, None)
        self.assertEqual(shown.text(), "You already have the newest regex data.")
        self.assertIn("came with", page.regex_data_state.text())

    def test_one_download_at_a_time(self):
        app = self.ready(shipped=True)
        app.settings.trade_contact = "someone@example.com"
        app.start_regex_data_update()
        self.assertIn("already running", app.start_regex_data_update())
        for start in (app.start_names_update, app.start_item_data_update,
                      app.update_everything.start):
            self.assertIn("regex data is being downloaded", start())
        app._regex_data_update.building = True
        self.assertEqual(app.regex_download_reason(), "")
        self.finish(app, None)
        app.names_task.start(lambda report, cancelled: self.go.wait(20),
                             lambda job: (True, ""), "…")
        self.assertIn("Another update is running", app.start_regex_data_update())
        self.go.set()
        _wait_for(lambda: not app.names_task.running, 20)

    def test_quitting_ends_it(self):
        app = self.ready(shipped=True)
        app.start_regex_data_update()
        app.quit()
        self.app = None
        self.assertEqual(app.jobs_left_running, 0)
        self.assertIsNone(self.data.own_set())


class WithoutDataTests(ButtonCase):
    def test_the_regex_page_leads_to_the_button_and_works_once_there_is_data(self):
        app = self.ready(shipped=False)
        self.window.show_page("Regex")
        page = self.window.regex_page
        page.show_view("relic")
        builder = page.builders["relic"]
        builder.data_button.click()
        settings = self.window.settings_page
        self.assertIs(self.window.stack.currentWidget(), settings)
        self.assertEqual(settings.current_section(), settings_page.GAME_DATA)
        self.assertIn("There is no regex data yet", settings.regex_data_state.text())
        settings.regex_data_update.button.click()
        self.window.show_page("Regex")
        self.finish(app, "new")
        self.assertIsNot(page.builders["relic"], builder)
        self.assertEqual(page.builders["relic"].load_error, "")
        self.assertIs(page.views.currentWidget(), page.builders["relic"])
        self.assertNotIn("Restart", settings.regex_data_state.text())

    def test_a_cancel_without_any_data(self):
        app = self.ready(shipped=False)
        app.start_regex_data_update()
        app.regex_data_task.cancel()
        _wait_for(lambda: not app.regex_data_task.running, 20)
        self.assertEqual(app.regex_data_task.text, "Cancelled. There is still no regex data.")

    def test_a_saved_entry_isnt_lost_in_a_tab_without_data(self):
        app = self.ready(shipped=False)
        entry = app.regex_store().add("Mine", "", '"life"', kind="relic", builder={
            "tab": "relic", "state": {"options": {}, "match": "any", "mods": []}})
        self.window.show_page("Regex")
        page = self.window.regex_page
        page.select_entry(entry.id)
        self.assertFalse(page.open_in_builder())
        self.assertEqual(app.regex_store().get(entry.id).regex, '"life"')


@tests.needs_regex_data
class SavedPicksTests(UiTestCase):
    """The picks of a saved regex are positions in the data; other data numbers the mods
    differently. The saved texts bring the right ones back."""

    def open(self, entry_builder, regex):
        app = self.make_app()
        app.open_main_window()
        app.main_window.show_page("Regex")
        page = app.main_window.regex_page
        entry = app.regex_store().add("Mine", "", regex, kind="Relic", builder=entry_builder)
        page.select_entry(entry.id)
        self.assertTrue(page.open_in_builder())
        return page.builders["relic"], app.regex_store().get(entry.id)

    def saved(self):
        """Two picks as the builder saves them, and its rows."""
        app = self.make_app()
        app.open_main_window()
        app.main_window.show_page("Regex")
        page = app.main_window.regex_page
        page.show_view("relic")
        builder = page.builders["relic"]
        keys = list(builder.mods.rows)
        builder.mods.set_state(keys[2], 1)
        builder.mods.set_state(keys[5], 1)
        texts = {k: builder.mods.rows[k].spec.text for k in keys}
        state, regex = builder.builder_state(), builder.regex()
        app.quit()
        self.app = None
        self.assertEqual(state["texts"], [texts[keys[2]], texts[keys[5]]])
        return state, regex, keys, texts

    def picked(self, builder):
        return [builder.mods.rows[k].spec.text for k in builder.mods.wanted()]

    def test_the_texts_win_over_the_numbers(self):
        state, regex, keys, _texts = self.saved()
        moved = json.loads(json.dumps(state))
        for pick, other in zip(moved["state"]["mods"], (keys[7], keys[8])):
            pick[0] = other                       # as if it was saved with other data
        builder, _entry = self.open(moved, regex)
        self.assertEqual(sorted(self.picked(builder)), sorted(state["texts"]))
        self.assertEqual(builder.regex(), regex)
        self.assertTrue(builder.message.isHidden())

    def test_a_mod_that_is_gone_is_left_out_and_said(self):
        state, regex, _keys, texts = self.saved()
        state["texts"][1] = "A mod the game no longer has"
        builder, entry = self.open(state, regex)
        self.assertEqual(self.picked(builder), state["texts"][:1])
        self.assertIn("1 pick is no longer in the regex data", builder.message.text())
        self.assertEqual(entry.regex, regex)

    def test_an_older_entry_without_texts(self):
        state, regex, keys, texts = self.saved()
        del state["texts"]
        builder, _entry = self.open(state, regex)
        self.assertTrue(builder.message.isHidden(), "the same regex: the same picks")
        self.app.quit()
        self.app = None
        state["state"]["mods"][0][0] = keys[9]
        builder, entry = self.open(state, regex + "x")
        self.assertIn("check the picks", builder.message.text())
        self.assertEqual(entry.regex, regex + "x")

    def test_one_backup_before_the_first_save_with_texts(self):
        from windhover.regex_store import RegexStore
        path = self.settings_path.parent / "saved" / "regex.json"
        store = RegexStore(path)
        store.add("Old", regex='"x"', builder={"tab": "relic", "state": {}})
        before = path.read_text(encoding="utf-8")
        store = RegexStore(path)
        store.add("New", regex='"y"', builder={"tab": "relic", "state": {}, "texts": []})
        store.add("Newer", regex='"z"', builder={"tab": "relic", "state": {}, "texts": []})
        copies = list((path.parent / "backups").iterdir())
        self.assertEqual([c.name.split("-20")[0] for c in copies], ["regex.before-v1.0.20.5"])
        self.assertEqual(copies[0].read_text(encoding="utf-8"), before)
        RegexStore(path).add("Another", regex='"q"')
        self.assertEqual(len(list((path.parent / "backups").iterdir())), 1)


@tests.needs_regex_data
class FindUpgradesWithoutDataTests(PanelBase):
    def test_it_leads_to_the_button_and_measures_once_there_is_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = R.RegexData(Path(tmp) / "none", Path(tmp) / "own")
            with mock.patch.object(R, "DATA", data):
                app, panel = self.open()
                self.assertIn("needs the regex data", panel.stats_status.text())
                self.assertFalse(panel.regex_data_button.isHidden())
                self.assertEqual(panel.stat_results, [])
                panel.regex_data_button.click()
                page = app.main_window.settings_page
                self.assertIs(app.main_window.stack.currentWidget(), page)
                self.assertEqual(page.current_section(), settings_page.GAME_DATA)
                app.main_window.show_page("Build")
                data.shipped = R.DATA_DIR / "regex_own"
                app.regex_data_task.changed.emit()   # the first data has arrived
                self.assertTrue(panel.regex_data_button.isHidden())
                self.ranked(app, panel)
                self.assertTrue(panel.stat_results)
        self.assertEqual(self.transport.requests, [])


if __name__ == "__main__":
    unittest.main()
