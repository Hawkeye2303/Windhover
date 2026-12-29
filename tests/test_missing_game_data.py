"""An app that came without the item names or the regex data (the Linux Flatpak, a source copy;
1.0.20.8): the setup's step, the line in the main window and in the price window, and the regex data
update taking its turn after the others. Made-up data only, so it runs in the public copy too."""
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401  (adds src/ to sys.path)

try:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QLabel
except ImportError:
    raise unittest.SkipTest("PySide6 is not installed") from None

from tests.pricing_fakes import UA, Clock
from tests.test_currency_names_tool import CX_URL, NamesRouter
from tests.test_first_setup import _wait_for
from tests.test_regex_data_choice import NEW, write_set
from tests.test_ui import UiTestCase
from windhover import regex_data as R
from windhover import regex_update
from windhover.pricing import names_update as nu
from windhover.pricing.exchange_ids import ExchangeIds
from windhover.pricing.http import HttpError
from windhover.ui import first_setup, game_data_line
from windhover.ui.app import OverlayApp
from windhover.ui.pages import settings as settings_page
from windhover.ui.update_everything import CANCELLED, PARTS

NAMES = {"updated": "2026-12-06", "names": {"Metadata/Items/Currency/OmenTest": "Omen of Testing"}}
OMEN = "Item Class: Omen\nRarity: Currency\nOmen of Testing\n--------\nStack Size: 1/10"
DOWN = HttpError("network error: down")


class Case(UiTestCase):
    def setUp(self):
        super().setUp()
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.go = threading.Event()
        self.addCleanup(self.go.set)
        self.ran, self.parts = [], {}

    def start(self, *, names: bool, regex: bool, setup_over: bool = True):
        """The app as it comes with or without each of the two."""
        shipped = self.root / "shipped"
        shipped.mkdir()
        if names:
            (shipped / "currency_names.json").write_text(json.dumps(NAMES), encoding="utf-8")
        if regex:
            write_set(shipped / "regex_own", NEW)
        self.data = R.RegexData(shipped / "regex_own", self.root / "own")
        for patch in (mock.patch.object(R, "DATA", self.data),
                      mock.patch.object(OverlayApp, "shipped_names_path",
                                        shipped / "currency_names.json")):
            patch.start()
            self.addCleanup(patch.stop)
        app = self.make_app()
        app.settings.trade_contact = "someone@example.com"
        app.settings.first_notice_shown = setup_over
        return app

    def quick(self, app):
        """The updates replaced: Update everything's parts wait for `go`; the regex data runs
        until `go` too and then makes a set."""
        case = self

        def starter(name, task):
            def start():
                case.ran.append(name)

                def work(report, cancelled):
                    while not case.go.wait(0.01) and not cancelled():
                        pass
                    return cancelled()
                getattr(app, task).start(
                    work, lambda job: (not job.result, "Cancelled." if job.result else "done"), "…")
            return start
        for name, task, start, _share in PARTS:
            patch = mock.patch.object(app, start, starter(name, task))
            patch.start()
            self.addCleanup(patch.stop)
            self.parts[name] = patch

        class Update:
            building = False

            def __init__(self, data, transport, pace, **folders):
                self.data = data

            def run(self, report, cancelled):
                case.ran.append("Regex data")
                while not case.go.wait(0.01):
                    if cancelled():
                        raise nu.UpdateCancelled()
                made = self.data.own / "made"
                files = write_set(made, "Thu, 01 Jan 2037 10:00:00 GMT")
                return regex_update.Result(self.data.put_in_place(made, "aaaaaaaa", files))
        patch = mock.patch.object(regex_update, "RegexDataUpdate", Update)
        patch.start()
        self.addCleanup(patch.stop)
        return app.update_everything, app.regex_data_task

    def wait(self, *things):
        _wait_for(lambda: not any(t.running for t in things), 20)
        self.assertFalse(any(t.running for t in things))


class QueueTests(Case):
    """Both clicked: one after the other, the regex data last."""
    ORDER = [name for name, *_ in PARTS] + ["Regex data"]

    def test_the_regex_data_clicked_second_waits(self):
        app = self.start(names=False, regex=False)
        run, regex = self.quick(app)
        self.assertIsNone(run.start())
        self.assertIsNone(app.start_regex_data_update())
        self.assertTrue(regex.running and regex.waiting)
        self.assertEqual(regex.text, "Waiting until Update everything has ended…")
        self.assertEqual(self.ran, ["Trade data"])
        self.assertIn("already running", app.start_regex_data_update())
        self.go.set()
        self.wait(run, regex)
        self.assertEqual(self.ran, self.ORDER)
        self.assertTrue(run.ok and regex.ok, (run.text, regex.text))

    def test_the_regex_data_clicked_first_begins_again_afterwards(self):
        app = self.start(names=False, regex=False)
        run, regex = self.quick(app)
        app.start_regex_data_update()
        _wait_for(lambda: self.ran, 20)
        self.assertIsNone(run.start())
        self.assertTrue(run.running)
        self.assertIn("already running", run.start())
        _wait_for(lambda: "Trade data" in self.ran, 20)
        self.assertTrue(regex.waiting)
        self.go.set()
        self.wait(run, regex)
        self.assertEqual(self.ran, ["Regex data", *self.ORDER])
        self.assertTrue(run.ok and regex.ok)

    def test_it_waits_for_a_single_update_too(self):
        app = self.start(names=False, regex=False)
        _run, regex = self.quick(app)
        app.start_trade_data_update()
        app.start_regex_data_update()
        self.assertEqual(regex.text, "Waiting until the other update has ended…")
        self.go.set()
        self.wait(app.trade_data_task, regex)
        self.assertEqual(self.ran, ["Trade data", "Regex data"])

    def test_update_everything_cancelled(self):
        app = self.start(names=False, regex=False)
        run, regex = self.quick(app)
        run.start()
        app.start_regex_data_update()
        run.cancel()
        _wait_for(lambda: "Regex data" in self.ran, 20)
        self.assertEqual(self.ran, ["Trade data", "Regex data"])
        self.assertEqual((run.ok, run.text), (False, CANCELLED))
        self.go.set()
        self.wait(regex)
        self.assertTrue(regex.ok)

    def test_update_everything_cancelled_before_it_began(self):
        app = self.start(names=False, regex=False)
        run, regex = self.quick(app)
        app.start_regex_data_update()
        run.start()
        run.cancel()
        self.assertEqual((run.running, run.text), (False, CANCELLED))
        self.go.set()
        self.wait(regex)
        self.assertNotIn("Trade data", self.ran)
        self.assertTrue(regex.ok)

    def test_the_waiting_one_cancelled(self):
        app = self.start(names=False, regex=False)
        run, regex = self.quick(app)
        run.start()
        app.start_regex_data_update()
        regex.cancel()
        self.assertFalse(regex.running)
        self.assertEqual(regex.text, "Cancelled. There is still no regex data.")
        self.go.set()
        self.wait(run)
        self.assertEqual(self.ran, self.ORDER[:-1])
        self.assertTrue(run.ok)

    def test_quitting_while_one_waits(self):
        app = self.start(names=False, regex=False)
        run, regex = self.quick(app)
        run.start()
        app.start_regex_data_update()
        app.quit()
        QApplication.processEvents()
        self.app = None
        self.assertEqual(self.ran, ["Trade data"])
        self.assertFalse(regex.running)

    def test_repoe_fork_isnt_asked_right_after_the_others(self):
        app = self.start(names=False, regex=False)
        self.quick(app)
        app.start_trade_data_update()
        app.start_regex_data_update()
        self.go.set()
        self.wait(app.trade_data_task, app.regex_data_task)
        self.assertGreater(app._regex_data_pace.wait_time("repoe"), 0)

    def test_settings_show_it(self):
        app = self.start(names=False, regex=False)
        run, regex = self.quick(app)
        app.open_main_window()
        page = app.main_window.settings_page
        page.everything_update.button.click()
        self.assertTrue(page.regex_data_update.button.isEnabled())
        page.regex_data_update.button.click()
        self.assertFalse(page.regex_data_update.button.isEnabled())
        self.assertFalse(page.regex_data_update.cancel.isHidden())
        self.assertIn("Waiting until Update everything", page.regex_data_update.message.text())
        self.go.set()
        self.wait(run, regex)


class SetupTests(Case):
    def step(self, **have):
        app = self.start(setup_over=False, **have)
        window = first_setup.SetupWindow(app)
        self.addCleanup(window.close)
        window.go(first_setup.GAME_DATA)
        texts = [label.text() for label in window.stack.currentWidget().findChildren(QLabel)]
        return app, window, texts

    def test_as_the_installer_brings_it(self):
        _app, window, texts = self.step(names=True, regex=True)
        self.assertIsNone(window.regex_update)
        self.assertNotIn(first_setup.REGEX_LINE, texts)
        self.assertIn(first_setup.DOWNLOAD_LINE.format(minutes=4), texts)

    def test_without_the_names(self):
        _app, window, texts = self.step(names=False, regex=True)
        self.assertIsNone(window.regex_update)
        self.assertIn(first_setup.DOWNLOAD_LINE.format(minutes=6), texts)

    def test_without_the_regex_data(self):
        app, window, texts = self.step(names=False, regex=False)
        run, regex = self.quick(app)
        self.assertIn(first_setup.REGEX_LINE, texts)
        self.assertEqual(window.next.text(), "Skip")
        self.assertFalse(run.running or regex.running)              # nothing without a click
        window.download.click()
        window.regex_update.button.click()
        self.assertIn("Waiting until", window.regex_update.message.text())
        self.assertEqual(window.next.text(), "Next")
        window.close()                                              # both go on
        self.go.set()
        self.wait(run, regex)
        self.assertEqual(self.ran, QueueTests.ORDER)
        self.assertFalse(R.missing())


class LineTests(Case):
    """The main window's line."""

    def line(self, app):
        app.open_main_window()
        return app.main_window.game_data_line

    def test_what_is_missing(self):
        for names, regex, missing in ((True, True, ()), (False, True, ("names",)),
                                      (True, False, ("regex",)), (False, False, ("names", "regex"))):
            with self.subTest(names=names, regex=regex):
                case = type(self)()
                case.setUp()
                try:
                    app = case.start(names=names, regex=regex)
                    line = case.line(app)
                    self.assertEqual(app.missing_game_data(), missing)
                    self.assertEqual(line.isHidden(), not missing)
                    if missing:
                        self.assertEqual(line.words.text(), game_data_line.TEXTS[missing])
                finally:
                    case.tearDown()
                    case.doCleanups()

    def test_not_before_the_setup_is_over(self):
        app = self.start(names=False, regex=False, setup_over=False)
        line = self.line(app)
        self.assertTrue(line.isHidden())
        window = first_setup.SetupWindow(app)
        window.close()                                              # Set up later counts too
        self.assertFalse(line.isHidden())

    def test_it_goes_when_the_data_is_there(self):
        app = self.start(names=False, regex=False)
        line = self.line(app)
        self.quick(app)
        app.start_regex_data_update()
        self.assertIn("An update is running", line.words.text())
        self.go.set()
        self.wait(app.regex_data_task)
        self.assertEqual((line.isHidden(), line.missing), (False, ("names",)))
        router = NamesRouter(repoe={"Metadata/Items/Currency/OmenTest": {
            "name": "Omen of Testing", "release_state": "released"}},
            wiki={"Metadata/Items/Currency/CurrencyRerollRare": "Chaos Orb"})
        self.parts["Item names"].stop()                             # the real one
        with mock.patch.object(nu, "PACE", "1000:1:0"), mock.patch.object(nu, "names_transport", return_value=router):
            self.assertIsNone(app.start_names_update())
            self.wait(app.names_task)
            self.assertTrue(app.names_task.ok, app.names_task.text)
            self.assertTrue(line.isHidden())
            self.assertEqual(app.missing_game_data(), ())

    def test_its_button(self):
        app = self.start(names=False, regex=False)
        self.line(app).button.click()
        page = app.main_window.settings_page
        self.assertIs(app.main_window.current_page(), page)
        self.assertEqual(page.current_section(), settings_page.GAME_DATA)
        self.assertFalse(app.names_task.running or app.regex_data_task.running)

    def test_it_never_opens_a_window(self):
        app = self.start(names=False, regex=False)
        app.refresh_game_data_line()
        self.assertIsNone(app.main_window)


class PriceWindowTests(Case):
    def check(self, app, listed: bool):
        app.trade_data_dir.mkdir(parents=True, exist_ok=True)
        if listed:
            (app.trade_data_dir / "static.json").write_text(json.dumps({"result": [
                {"id": "Ritual", "entries": [{"id": "omen", "text": "Omen of Testing"}]}]}),
                encoding="utf-8")
        with mock.patch.object(app, "_start_exchange_price"):
            app.show_price_check(OMEN)
        return app.price_window

    def test_without_names(self):
        for listed in (False, True):
            with self.subTest(listed=listed):
                case = type(self)()
                case.setUp()
                try:
                    app = case.start(names=False, regex=True)
                    window = case.check(app, listed)
                    self.assertFalse(window.names_box.isHidden())
                    self.assertIn("isn't recognised by name", window.names_label.text())
                    self.assertNotIn("may be outdated", " ".join(
                        label.text() for label in window.findChildren(QLabel)))
                    self.assertEqual(window.names_button.focusPolicy(), Qt.FocusPolicy.NoFocus)
                    self.assertIsNone(app.main_window)
                    window.names_button.click()
                    self.assertEqual(app.main_window.settings_page.current_section(),
                                     settings_page.GAME_DATA)
                    app.names_task.changed.emit()
                    app.names_task.ok = True
                    app.names_task.changed.emit()
                    self.assertIn("Press the price-check key", window.names_label.text())
                    self.assertTrue(window.names_button.isHidden())
                finally:
                    case.tearDown()
                    case.doCleanups()

    def test_with_names(self):
        app = self.start(names=True, regex=False)
        self.assertTrue(self.check(app, True).names_box.isHidden())

    def test_equipment_doesnt_need_them(self):
        app = self.start(names=False, regex=False)
        app.show_price_check("Item Class: Rings\nRarity: Rare\nDoom Loop\nRuby Ring\n--------\n"
                             "Item Level: 80\n--------\n+30 to maximum Life")
        self.assertTrue(app.price_window.names_box.isHidden())


class NoAnswerTests(Case):
    def test_nothing_is_not_called_up_to_date(self):
        app = self.start(names=False, regex=True)
        with mock.patch.object(nu, "PACE", "1000:1:0"), mock.patch.object(
                nu, "names_transport", return_value=NamesRouter(wiki=DOWN, repoe=DOWN)):
            app.start_names_update()
            self.wait(app.names_task)
        self.assertFalse(app.names_task.ok)
        self.assertIn("still no item names", app.names_task.text)
        self.assertFalse(app.updated_names_path.exists())
        self.assertTrue(app.names_missing())


class NoNamesFileTests(unittest.TestCase):
    """Update item names without any names file to begin from."""

    def run_it(self, router, current=None):
        clock = Clock(1_796_432_400.0)
        with tempfile.TemporaryDirectory() as tmp:
            static = Path(tmp) / "static.json"
            static.write_text(json.dumps({"result": [{"id": "Currency", "entries": [
                {"id": "x", "text": "Catalogue Orb"}, {"id": "c", "text": "Chaos Orb"}]}]}),
                encoding="utf-8")
            return nu.NameUpdate(router, lambda: UA, cx_url=CX_URL, current=current or {},
                                 static_path=static, rules=ExchangeIds.from_file(), clock=clock,
                                 sleep=clock.sleep, monotonic=clock).run().data

    WIKI = {"Metadata/Items/Currency/CurrencyRerollRare": "Chaos Orb",
            "Metadata/Items/Currency/Old": "Never Asked For"}

    def test_every_traded_id_is_looked_up_and_the_list_filled(self):
        data = self.run_it(NamesRouter(wiki=self.WIKI))
        self.assertEqual(sorted(data["names"].values()), ["Catalogue Orb", "Chaos Orb"])
        self.assertEqual(data["static_without_id"], [])
        self.assertFalse(nu.names_lacking(data))

    def test_one_of_the_two_sources_is_enough(self):
        for router in (NamesRouter(wiki=DOWN), NamesRouter(wiki=self.WIKI, repoe=DOWN)):
            self.assertNotIn("incomplete", self.run_it(router))

    def test_neither_answers(self):
        data = self.run_it(NamesRouter(wiki=DOWN, repoe=DOWN))
        self.assertEqual(data["names"], {})
        self.assertTrue(nu.names_lacking(data))
        full = {"names": {"a": "A"}}                                # names there: they stay
        self.assertFalse(nu.names_lacking(self.run_it(NamesRouter(wiki=DOWN, repoe=DOWN), full)))
        begun = {"names": {"a": "A"}, "incomplete": True}           # until one answers
        self.assertTrue(nu.names_lacking(self.run_it(NamesRouter(wiki=DOWN, repoe=DOWN), begun)))
        self.assertFalse(nu.names_lacking(self.run_it(NamesRouter(wiki=DOWN), begun)))


if __name__ == "__main__":
    unittest.main()
