"""The currency exchange window (Ctrl+Alt+E, CLAUDE.md section 4f): opens without focus,
picks items, pins, the list; the app downloads the latest hour only on the press and only
if it isn't saved. Fake data; no real network, no real input."""
import unittest

import tests  # noqa: F401  (adds src/ to sys.path)
from tests.test_exchange_rates import (ANNUL, CHAOS, DIV, EX, HOUR, NAMES, NOW, OLD, book,
                                       market)
from tests.test_ui import QApplication, RoutingTransport, UiTestCase

if QApplication is not None:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QLabel


def texts(widget):
    QApplication.processEvents()
    return [label.text() for label in widget.findChildren(QLabel) if label.isVisible()]


@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class ExchangeWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        from windhover.ui.exchange_window import ExchangeWindow
        self.w = ExchangeWindow()
        self.addCleanup(self.w.close_window)
        self.pairs, self.favs = [], []
        self.w.pair_changed.connect(lambda a, b: self.pairs.append((a, b)))
        self.w.favourites_changed.connect(self.favs.append)

    def opened(self, have=None, want=None, favourites=()):
        self.w.open_window("Standard")
        self.w.set_book(book(), lambda v: f"{v:.2f} div", NOW, have, want, list(favourites))
        return self.w

    def test_opens_without_focus(self):
        w = self.opened()
        self.assertTrue(w.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus)
        self.assertTrue(w.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating))
        self.assertTrue(w.isVisible())
        self.assertFalse(w.typing)
        self.assertEqual(w.window_title.text(), "Currency exchange · Standard")

    def test_defaults_divine_and_the_most_traded_item(self):
        w = self.opened()
        self.assertEqual((w.have_field.text(), w.want_field.text()), ("Divine Orb", "Chaos Orb"))
        shown = texts(w)
        self.assertEqual(w.headline_text(), "1 Divine Orb = 10 Chaos Orb")
        self.assertIn("Direct market", shown)
        self.assertIn("Completed trades that hour", shown)
        self.assertIn("Most traded by value", shown)
        self.assertIn("last full hour", w.list_head.toolTip())
        self.assertIn("not by the number of items", w.list_head.toolTip())
        self.assertNotIn("PINNED", shown)             # favourites are pairs, in their own tab

    def test_remembered_pair_and_an_implied_rate(self):
        w = self.opened(ANNUL, EX)
        shown = texts(w)
        self.assertEqual(w.headline_text(), "1 Orb of Annulment = 160 Exalted Orb")
        self.assertTrue(any(t.startswith("IMPLIED via Chaos Orb") for t in shown))

    def test_typing_suggests_and_enter_picks(self):
        w = self.opened()
        w.have_field.setText("annul")
        w.suggest(w.have_field, "annul")
        self.assertEqual([r.item.name for r in w.suggestion_rows], ["Orb of Annulment"])
        self.assertTrue(w.suggestions.isVisible())
        w.pick_current(w.have_field)
        self.assertEqual(w.have.id, ANNUL)
        self.assertFalse(w.suggestions.isVisible())
        self.assertEqual(self.pairs, [(ANNUL, CHAOS)])
        w.suggest(w.want_field, "nothing like this")
        self.assertIn("No exchange item with a price in the last 24 h matches “nothing like "
                      "this”.", texts(w))

    def test_arrow_keys_move_through_suggestions(self):
        w = self.opened()
        w.suggest(w.want_field, "orb")
        second = w.suggestion_rows[1].item
        w.move_suggestion(1)
        w.pick_current(w.want_field)
        self.assertEqual(w.want.id, second.id)

    def test_picking_the_other_sides_item_swaps(self):
        w = self.opened()
        w.pick(w.want_field, w.book.items[DIV])
        self.assertEqual((w.have.id, w.want.id), (CHAOS, DIV))
        w.swap()
        self.assertEqual((w.have.id, w.want.id), (DIV, CHAOS))
        self.assertEqual(self.pairs, [(CHAOS, DIV), (DIV, CHAOS)])

    def test_list_row_click_and_the_star_saves_a_pair(self):
        from windhover.ui.exchange_window import ItemRow
        w = self.opened()
        rows = [r for r in w.list_body.findChildren(ItemRow) if r.isVisible()]
        exalted = next(r for r in rows if r.item.id == EX)
        exalted.pin.click()                             # the row's star: ("I have", this item)
        self.assertEqual(self.favs, [[[DIV, EX]]])
        self.assertEqual(w.favourites, [(DIV, EX)])
        rows = [r for r in w.list_body.findChildren(ItemRow) if r.isVisible()]
        self.assertEqual([r.item.id for r in rows].count(EX), 1)
        from PySide6.QtTest import QTest
        QTest.mouseClick(next(r for r in rows if r.item.id == EX), Qt.MouseButton.LeftButton)
        self.assertEqual(w.want.id, EX)
        self.assertEqual(w.pin_want.text(), "★")        # this pair is a favourite
        w.pin_want.click()                              # remove it from the rate header
        self.assertEqual(self.favs[-1], [])
        self.assertEqual(w.pin_want.text(), "☆")

    def test_favourites_are_pairs_with_their_own_tab_and_current_rates(self):
        from windhover.ui.exchange_window import FavouriteRow
        w = self.opened(favourites=[(DIV, CHAOS), (ANNUL, EX), (CHAOS, EX)])
        self.assertEqual(w.tab_buttons["favourites"].text(), "Favourites (3)")
        self.assertTrue(w.main_page.isVisible())
        self.assertFalse(w.fav_page.isVisible())
        w.tab_buttons["favourites"].click()
        self.assertTrue(w.fav_page.isVisible())
        self.assertFalse(w.main_page.isVisible())       # one tab at a time
        rows = w.fav_body.findChildren(FavouriteRow)
        self.assertEqual([r.pair for r in rows], [(DIV, CHAOS), (ANNUL, EX), (CHAOS, EX)])
        shown = texts(w)
        self.assertIn("Divine Orb  →  Chaos Orb", shown)
        self.assertIn("1 Divine Orb = 10 Chaos Orb", shown)               # the cached rate
        self.assertIn("Orb of Annulment  →  Exalted Orb", shown)
        implied = rows[1].detail.text()
        self.assertTrue(implied.startswith("Implied via "), implied)     # labelled as such
        self.assertIn("traded", rows[0].detail.text())                   # volume and age
        self.assertIn("ago", rows[0].age_label.text())

    def test_a_favourite_opens_in_the_exchange_tab_where_it_can_be_swapped(self):
        from PySide6.QtTest import QTest
        from windhover.ui.exchange_window import FavouriteRow
        w = self.opened(favourites=[(ANNUL, EX)])
        w.tab_buttons["favourites"].click()
        row = w.fav_body.findChildren(FavouriteRow)[0]
        QTest.mouseClick(row, Qt.MouseButton.LeftButton)
        self.assertEqual((w.have.id, w.want.id), (ANNUL, EX))
        self.assertEqual(self.pairs[-1], (ANNUL, EX))
        self.assertTrue(w.main_page.isVisible())
        self.assertEqual(w.headline_text(), "1 Orb of Annulment = 160 Exalted Orb")
        self.assertEqual(w.pin_want.text(), "★")
        w.swap()
        self.assertEqual((w.have.id, w.want.id), (EX, ANNUL))
        self.assertEqual(w.pin_want.text(), "☆")        # the swapped pair is a different one
        self.assertEqual(w.favourites, [(ANNUL, EX)])

    def test_unfavouriting_in_the_tab_and_the_empty_state(self):
        from windhover.ui.exchange_window import FavouriteRow
        w = self.opened(favourites=[(DIV, CHAOS)])
        w.tab_buttons["favourites"].click()
        w.fav_body.findChildren(FavouriteRow)[0].star.click()
        self.assertEqual(self.favs[-1], [])
        self.assertEqual(w.tab_buttons["favourites"].text(), "Favourites")
        self.assertTrue(any("No favourites yet" in t for t in texts(w)))
        self.assertEqual([r for r in w.fav_body.findChildren(FavouriteRow) if r.isVisible()], [])

    def test_a_pair_with_no_price_is_kept_and_says_so(self):
        from windhover.ui.exchange_window import FavouriteRow
        w = self.opened(favourites=[(DIV, OLD)])
        w.tab_buttons["favourites"].click()
        row = w.fav_body.findChildren(FavouriteRow)[0]
        self.assertEqual(row.rate_label.text(), "No price in the last 24 h")
        self.assertEqual(w.favourites, [(DIV, OLD)])    # not dropped
        QTest = __import__("PySide6.QtTest", fromlist=["QTest"]).QTest
        QTest.mouseClick(row, Qt.MouseButton.LeftButton)  # only switches tab; no crash
        self.assertTrue(w.main_page.isVisible())
        self.assertEqual(self.pairs, [])

    def test_the_list_shows_values_in_the_display_currency(self):
        w = self.opened()
        self.assertIn("0.10 div", texts(w))             # Chaos Orb through value_text

    def test_a_field_click_takes_the_keyboard_and_a_pick_gives_it_back(self):
        from PySide6.QtTest import QTest
        w = self.opened()
        QTest.mouseClick(w.have_field, Qt.MouseButton.LeftButton)
        self.assertTrue(w.typing)
        w.pick(w.have_field, w.book.items[EX])
        self.assertFalse(w.typing)

    def test_left_click_outside_closes(self):
        import ctypes
        from ctypes import wintypes
        from windhover.ui import outside_click
        from tests.test_outside_click import FakeClicks
        outside_click._open.clear()
        self.addCleanup(outside_click._open.clear)
        w = self.opened()
        closed = []
        w.closed.connect(lambda: closed.append(True))
        w.outside_clicks = FakeClicks(cursor=(500, 500), rect=(0, 0, 100, 100))
        w.outside_clicks.start(1)
        msg = wintypes.MSG()
        msg.message = outside_click.WM_INPUT
        w.nativeEvent(b"windows_generic_MSG", ctypes.addressof(msg))
        _ = [QApplication.processEvents() for _ in range(3)]
        self.assertEqual(closed, [True])
        self.assertFalse(w.isVisible())
        self.assertFalse(w.outside_clicks.active)

    def test_every_theme_and_a_switch_while_open_keep_the_contents(self):
        """Layout 2 in the in-game theme: a switch while open keeps the pair, the tab, the
        favourites and what is being typed, and the new theme's colours are used."""
        from windhover.ui import themes
        from tests.layout_check import squeezed
        from tests.test_ui import overlapping_widgets
        w = self.opened(ANNUL, EX, favourites=[(DIV, CHAOS), (ANNUL, EX), (DIV, OLD)])
        for tab in ("exchange", "favourites"):
            w.show_tab(tab)
            before = sorted(texts(w))
            for key in ("gold", "blue", "violet", "gold"):
                with self.subTest(tab=tab, theme=key):
                    w.set_theme(key)
                    _ = [QApplication.processEvents() for _ in range(3)]
                    t = themes.get(key)
                    self.assertIs(w.window_theme, t)
                    self.assertEqual(w.tab, tab)
                    self.assertEqual(sorted(texts(w)), before)
                    self.assertEqual((w.have.id, w.want.id), (ANNUL, EX))
                    self.assertIn(t.accent_hi, w.styleSheet())
                    self.assertEqual(overlapping_widgets(w), [])
                    self.assertEqual(squeezed(w), [])
        w.show_tab("exchange")
        w.have_field.setText("orb")
        w.suggest(w.have_field, "orb")
        rows = [r.item.id for r in w.suggestion_rows]
        w.set_theme("violet")
        self.assertEqual(w.have_field.text(), "orb")            # typing goes on
        self.assertEqual([r.item.id for r in w.suggestion_rows], rows)

    def test_every_theme_state_and_scale_with_the_windows_fonts(self):
        """Every in-game theme, every state (direct, implied, thin, under 1, suggestions, no
        data, favourites with a pair without a price, no favourites) at 100, 125 and 150 %
        (a subprocess: tests/exchange_fit.py): nothing overlaps or is cut, and at 100 % the
        tallest state fits a 1920 x 1080 screen with a 48 px taskbar."""
        import json
        import os
        import subprocess
        import sys
        import tempfile
        from pathlib import Path
        script = Path(__file__).resolve().parent / "exchange_fit.py"
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "screen.json").write_text(json.dumps({"screens": [{
                "name": "s", "x": 0, "y": 0, "width": 1920, "height": 1080,
                "logicalDpi": 96, "physicalDpi": 96}]}), encoding="utf-8")
            for factor in ("1", "1.25", "1.5"):
                env = dict(os.environ, QT_QPA_PLATFORM="offscreen:configfile=screen.json",
                           QT_SCALE_FACTOR=factor, QT_QPA_FONTDIR="C:/Windows/Fonts")
                done = subprocess.run([sys.executable, str(script)], capture_output=True,
                                      text=True, env=env, timeout=120, cwd=d)
                self.assertEqual(done.returncode, 0, done.stderr[-2000:])
                result = json.loads(done.stdout.strip().splitlines()[-1])
                screen = result.pop("screen")
                self.assertEqual(len(result), 24)
                for case, found in result.items():
                    with self.subTest(factor=factor, case=case):
                        self.assertEqual(found["overlap"], [])
                        self.assertEqual(found["squeezed"], [])
                        self.assertGreaterEqual(found["height"], found["needed"])
                        self.assertEqual(found["first"], found["height"])   # no empty space
                        if factor == "1":
                            self.assertLessEqual(found["height"], 1080 - 48 - 40)
                        else:
                            self.assertLessEqual(found["height"], screen)


class ExchangeAppTests(UiTestCase):
    def digest(self):
        return {"next_change_id": 0, "markets": [
            market(CHAOS, DIV, 100, 10), market(EX, DIV, 4000, 10)]}

    def wait_jobs(self, app):
        for _ in range(50):
            for job in list(app._jobs):
                self.assertTrue(job.wait(10_000))
            self.qt.processEvents()
            if not app._jobs:
                return
        self.fail("jobs didn't finish")

    def app_with(self, transport):
        from tests.pricing_fakes import ok  # noqa: F401
        app = self.make_app()
        app._http = transport
        return app

    @tests.needs_item_names
    def test_hotkey_opens_downloads_once_and_closes(self):
        from tests.pricing_fakes import ok
        transport = RoutingTransport(digest=ok(self.digest()))
        app = self.app_with(transport)
        self.assertEqual(app.hotkey_bindings()["exchange"], "Ctrl+Alt+E")
        self.assertIsNone(app.exchange_window)            # built on the first press
        app._hotkey_action_done("exchange", True)
        w = app.exchange_window
        self.assertTrue(w.isVisible())
        self.wait_jobs(app)
        self.assertEqual(transport.count("/api/currency-exchange/"), 1)
        self.assertEqual(transport.count("/api/trade2/"), 0)
        self.assertEqual(w.headline_text(), "1 Divine Orb = 10 Chaos Orb")
        app._hotkey_action_done("exchange", True)         # second press closes
        self.assertFalse(w.isVisible())
        app._hotkey_action_done("exchange", True)         # opens again: the saved hour
        self.wait_jobs(app)
        self.assertEqual(len(transport.requests), 1)
        self.assertTrue(w.isVisible())

    @tests.needs_item_names
    def test_the_in_game_theme_reaches_the_window_also_while_open(self):
        from tests.pricing_fakes import ok
        from windhover.ui import themes
        app = self.app_with(RoutingTransport(digest=ok(self.digest())))
        app.settings.theme_ingame = "blue"
        app._hotkey_action_done("exchange", True)
        self.wait_jobs(app)
        w = app.exchange_window
        self.assertIs(w.window_theme, themes.get("blue"))
        app.set_theme("ingame", "violet")
        self.assertIs(w.window_theme, themes.get("violet"))
        self.assertTrue(w.isVisible())
        self.assertEqual(w.headline_text(), "1 Divine Orb = 10 Chaos Orb")

    @tests.needs_item_names
    def test_pair_and_pins_are_remembered(self):
        from tests.pricing_fakes import ok
        app = self.app_with(RoutingTransport(digest=ok(self.digest())))
        app._hotkey_action_done("exchange", True)
        self.wait_jobs(app)
        w = app.exchange_window
        w.pick(w.want_field, w.book.items[EX])
        w.toggle_current_favourite()
        saved = self.saved()
        self.assertEqual((saved.exchange_have, saved.exchange_want), (DIV, EX))
        self.assertEqual(saved.exchange_favourites, [[DIV, EX]])

    @tests.needs_item_names
    def test_old_pins_become_pairs_against_the_remembered_have_item(self):
        from tests.pricing_fakes import ok
        from windhover.ui.exchange_window import FavouriteRow
        from windhover.config.settings import Settings
        s = Settings.load(self.settings_path)
        s.exchange_have, s.exchange_pins = ANNUL, [EX, ANNUL, CHAOS]   # ANNUL = the "I have" item
        s.save(self.settings_path)
        app = self.app_with(RoutingTransport(digest=ok(self.digest())))
        app._hotkey_action_done("exchange", True)
        self.wait_jobs(app)
        w = app.exchange_window
        self.assertEqual(w.favourites, [(ANNUL, EX), (ANNUL, CHAOS)])   # itself can't pair
        saved = self.saved()
        self.assertEqual((saved.exchange_pins, saved.exchange_favourites),
                         ([], [[ANNUL, EX], [ANNUL, CHAOS]]))
        self.assertIn("2 pinned items are now favourite pairs against “Orb of Annulment”",
                      " ".join(texts(w)))
        w.tab_buttons["favourites"].click()
        self.assertEqual(len(w.fav_body.findChildren(FavouriteRow)), 2)
        app._hotkey_action_done("exchange", True)                        # close
        app._hotkey_action_done("exchange", True)                        # open again
        self.wait_jobs(app)
        self.assertEqual(self.saved().exchange_favourites, [[ANNUL, EX], [ANNUL, CHAOS]])  # once

    def test_the_favourites_tab_downloads_nothing(self):
        from tests.pricing_fakes import ok
        transport = RoutingTransport(digest=ok(self.digest()))
        app = self.app_with(transport)
        app.settings.exchange_favourites = [[DIV, CHAOS], [DIV, EX]]
        app._hotkey_action_done("exchange", True)
        self.wait_jobs(app)
        before = len(transport.requests)
        w = app.exchange_window
        w.tab_buttons["favourites"].click()
        w.open_pair(DIV, EX)
        w.tab_buttons["favourites"].click()
        self.assertEqual(len(transport.requests), before)               # rates from the cache

    def test_no_contact_no_request(self):
        app = self.app_with(RoutingTransport())           # any request fails the test
        app.settings.trade_contact = ""
        app._hotkey_action_done("exchange", True)
        self.wait_jobs(app)
        shown = " ".join(texts(app.exchange_window))
        self.assertIn("No exchange data: Set a contact in Settings first", shown)


class ExchangeCodeTests(unittest.TestCase):
    """The window and its logic never touch the clipboard, game input or HTTP themselves
    (the app's PriceCache is the only way to the exchange host)."""

    def test_no_clipboard_input_or_http(self):
        import ast
        from pathlib import Path
        src = Path(tests.__file__).resolve().parent.parent / "src" / "windhover"
        for path in (src / "ui" / "exchange_window.py", src / "pricing" / "exchange_rates.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            names = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom):
                    names.add(node.module or "")
                    names.update(a.name for a in node.names)
                elif isinstance(node, ast.Import):
                    names.update(a.name for a in node.names)
            for bad in ("clipboard", "hotkeys", "http", "urllib", "ctypes", "QClipboard",
                        "socket", "QTimer"):
                self.assertFalse(any(bad in n for n in names if n != "QTimer"
                                     or path.name != "exchange_window.py"),
                                 (path.name, bad, sorted(names)))


if __name__ == "__main__":
    unittest.main()
