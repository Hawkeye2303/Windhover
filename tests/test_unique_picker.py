"""The picker of an unidentified unique in the price window (1.0.1.7, feature/unid-uniques;
docs/price-checker.md "Unidentified uniques").

The app as in tests/test_ui.py's price tests: a fake trade transport that records every
request (the real request guards applied), the trade site's item list written as a small
items.json, picture paths in item_pictures.json and a fake icon loader (nothing is sent)."""
import json
import unittest

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

import tests
from tests.pricing_fakes import fixture, ok
from tests import test_ui
from tests.test_build_page import FakeIcons, _wait_for, png_bytes
from tests.test_pricing_base import REAL_FETCH, REAL_SEARCH
from tests.test_ui import RoutingTransport, UiTestCase
from tests.test_unidentified import DIAMOND_UNIQUES, UNID_UNIQUE_DIAMOND

ART = "Art/2DItems/Jewels/{}.dds"
PICTURES = {"Megalomaniac": ART.format("DeliriumJewel"),       # in the cache
            "From Nothing": ART.format("RitualJewel"),          # downloaded
            "The Adorned": ART.format("TrialmasterJewel")}      # its download fails
"""The other five Diamond uniques have no known picture: their tiles are names alone."""


class BodyTransport(RoutingTransport):
    """Also keeps each search's body, to check the exact query sent."""

    def __init__(self, *args, **kw):
        super().__init__(*args, **kw)
        self.bodies = []

    def send(self, method, url, headers, body):
        if body is not None and "/search/" in url:
            self.bodies.append(json.loads(body))
        return super().send(method, url, headers, body)


class FailingIcons(FakeIcons):
    """Downloads work except for `fails` (an IconError, as for a broken picture)."""

    def __init__(self, cached=None, fails=()):
        super().__init__(cached)
        self.fails = set(fails)

    def download(self, url, pictures=False):
        from windhover.pricing.icons import IconError
        if url in self.fails:
            self.downloads.append(url)
            raise IconError("HTTP 404")
        return super().download(url, pictures)


class GatedIcons(FakeIcons):
    """Each download waits for `gate` first."""

    def __init__(self):
        import threading
        super().__init__()
        self.gate = threading.Event()

    def download(self, url, pictures=False):
        self.gate.wait(10)
        return super().download(url, pictures)


def picture(name):
    from windhover.pricing.names_update import picture_url
    return picture_url(PICTURES[name])


class UniquePickerTests(UiTestCase):
    # the price tests' helpers (referenced through the module: a TestCase class imported
    # by name would run its tests here again)
    app_with = test_ui.PriceResultsTests.app_with
    wait_jobs = test_ui.PriceResultsTests.wait_jobs
    digest = test_ui.PriceResultsTests.digest
    market = test_ui.PriceResultsTests.market
    CX, REF = test_ui.PriceResultsTests.CX, test_ui.PriceResultsTests.REF

    def setUp(self):
        super().setUp()
        folder = self.settings_path.parent
        (folder / "trade_data").mkdir(exist_ok=True)
        entries = [{"type": "Diamond"}, {"type": "Time-Lost Diamond"}]
        entries += [{"name": n, "type": "Diamond", "flags": {"unique": True}}
                    for n in DIAMOND_UNIQUES]
        entries.append({"name": "Against the Darkness", "type": "Time-Lost Diamond",
                        "flags": {"unique": True}})
        (folder / "trade_data" / "items.json").write_text(json.dumps(
            {"result": [{"id": "jewel", "label": "Jewels", "entries": entries}]}),
            encoding="utf-8")
        (folder / "item_pictures.json").write_text(json.dumps(
            {"unique": PICTURES, "base": {}}), encoding="utf-8")

    def open_picker(self, transport=None, icons=None):
        transport = transport or BodyTransport(ok(fixture("trade_search.json"), REAL_SEARCH),
                                               ok(fixture("trade_fetch.json"), REAL_FETCH),
                                               ok(self.digest()))
        app = self.app_with(transport)
        app._icons = icons or FailingIcons({picture("Megalomaniac"): png_bytes()},
                                           fails={picture("The Adorned")})
        self.assertTrue(app.show_price_check(UNID_UNIQUE_DIAMOND))
        self.qt.processEvents()
        return app, transport, app._icons

    def tiles(self, app):
        picker = app.price_window.unique_picker
        self.assertIsNotNone(picker)
        return picker.tiles

    def test_several_candidates_show_the_picker_and_send_nothing(self):
        app, transport, icons = self.open_picker()
        w = app.price_window
        tiles = self.tiles(app)
        self.assertEqual(tuple(tiles), DIAMOND_UNIQUES)
        self.assertIs(w.scroll.widget(), w.unique_picker)
        self.assertTrue(w.unique_picker.isVisibleTo(w))
        # picture and name only: no price, no other text on a tile
        from PySide6.QtWidgets import QLabel
        for name, tile in tiles.items():
            self.assertEqual([l.text() for l in tile.findChildren(QLabel)], [name])
        # no search before a click: no Search, no Trade, no request of any kind to GGG
        self.assertFalse(w.search_button.isVisibleTo(w))
        self.assertFalse(w.trade_button.isVisibleTo(w))
        self.assertIsNone(app.trade_url())
        app.run_search()
        self.wait_jobs(app)
        self.assertEqual(transport.requests, [])
        self.assertEqual(w.title.text(), "Diamond")
        self.assertIn("one of 8 uniques on this base", w.notes.text())

    def test_pictures_cached_downloaded_failed_or_unknown(self):
        app, transport, icons = self.open_picker()
        tiles = self.tiles(app)
        self.assertTrue(tiles["Megalomaniac"].has_picture)      # from the cache, at once
        _wait_for(lambda: len(icons.downloads) == 2 and app._icon_job is None, 10)
        self.qt.processEvents()
        self.assertEqual(sorted(icons.downloads),
                         sorted([picture("From Nothing"), picture("The Adorned")]))
        self.assertTrue(tiles["From Nothing"].has_picture)
        self.assertFalse(tiles["The Adorned"].has_picture)      # failed: the name alone
        self.assertTrue(tiles["The Adorned"].label.isVisibleTo(tiles["The Adorned"]))
        for name in set(DIAMOND_UNIQUES) - set(PICTURES):        # no link: never asked
            self.assertFalse(tiles[name].has_picture)
        self.assertEqual(transport.requests, [])                # pictures aren't trade requests

    def test_a_click_during_a_block_sends_nothing(self):
        """1.0.2.4: a tile's click while the trade site's block lasts shows the picked
        unique, sends nothing, and Search waits, disabled, for the block's end."""
        app, transport, _ = self.open_picker()
        w = app.price_window
        limiter, _ = app.trade_limiter()
        limiter.update("search", 429, {"retry-after": "600"})
        QTest.mouseClick(self.tiles(app)["Megalomaniac"], Qt.MouseButton.LeftButton)
        self.wait_jobs(app)
        self.assertEqual(transport.requests, [])
        self.assertEqual(w.title.text(), "Megalomaniac")
        self.assertFalse(w.search_button.isEnabled())
        self.assertIn("will wait 10 minutes", w.budget.text())
        self.assertFalse(app._pick_search)

    def test_a_click_makes_one_name_search_and_shows_the_normal_result(self):
        app, transport, _ = self.open_picker()
        w = app.price_window
        QTest.mouseClick(self.tiles(app)["Megalomaniac"], Qt.MouseButton.LeftButton)
        self.wait_jobs(app)
        # one search and its one fetch; no second page though the limit had room
        self.assertEqual((transport.count("/search/"), transport.count("/fetch/")), (1, 1))
        log = (self.settings_path.parent / "trade_rate_limits.log").read_text(encoding="utf-8")
        self.assertEqual(log.count('"by":"price check: picker"'), 2)   # 1.0.2.5
        self.assertEqual(transport.bodies[0]["query"], {
            "status": {"option": "securable"},
            "name": "Megalomaniac", "type": "Diamond",
            "stats": [{"type": "and", "filters": []}],
            "filters": {"trade_filters": {"filters": {"collapse": {"option": "true"}}},
                        "misc_filters": {"filters": {"corrupted": {"option": "false"},
                                                     "identified": {"option": "false"}}}},
        })
        self.assertIsNone(w.unique_picker)                     # the normal price view
        self.assertEqual((w.title.text(), w.subtitle.text()), ("Megalomaniac", "Diamond"))
        self.assertTrue(w.results.has_results)
        self.assertEqual(w.results.matched.text(), "Matched: 37")
        self.assertTrue(w.search_button.isVisibleTo(w))
        self.assertTrue(w.other_unique_button.isVisibleTo(w))
        self.assertFalse(w.typing)                              # no keyboard taken

    def test_a_pick_never_deletes_the_clicked_tile_inside_its_own_click(self):
        """1.0.5 (the release's full run: an access violation now and then on a tile's
        click): the pick replaces the price window's body from inside the tile's mouse
        event, so the old body (and the tile) must live until Qt's next pass."""
        import shiboken6
        from PySide6.QtCore import QCoreApplication, QEvent
        app, _transport, _ = self.open_picker()
        tile = self.tiles(app)["Megalomaniac"]
        old_body = app.price_window.scroll.widget()
        app.pick_unique("Megalomaniac")                  # as the tile's click calls it
        self.assertTrue(shiboken6.isValid(tile))          # still there after the swap
        self.assertTrue(shiboken6.isValid(old_body))
        self.assertFalse(old_body.isVisible())
        self.assertIsNot(app.price_window.scroll.widget(), old_body)
        self.assertIs(old_body.parent(), app.price_window)   # under the window, not top-level
        self.wait_jobs(app)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.assertFalse(shiboken6.isValid(tile))          # gone on Qt's next pass

    def test_choose_another_sends_nothing_and_the_next_click_is_one_more_search(self):
        app, transport, _ = self.open_picker()
        w = app.price_window
        QTest.mouseClick(self.tiles(app)["Megalomaniac"], Qt.MouseButton.LeftButton)
        self.wait_jobs(app)
        before = len(transport.requests)
        w.other_unique_button.click()
        self.wait_jobs(app)
        self.assertEqual(len(transport.requests), before)
        self.assertEqual(tuple(self.tiles(app)), DIAMOND_UNIQUES)
        self.assertEqual(w.title.text(), "Diamond")
        QTest.mouseClick(self.tiles(app)["The Adorned"], Qt.MouseButton.LeftButton)
        self.wait_jobs(app)
        self.assertEqual(transport.count("/search/"), 2)
        self.assertEqual(transport.bodies[1]["query"]["name"], "The Adorned")

    def _picked_and_another(self):
        """The app while Megalomaniac's search runs, "Choose another" already clicked."""
        app, transport, _icons = self.open_picker()
        w = app.price_window
        self._tile(app, "Megalomaniac")
        self.assertIsNotNone(app._search_job)
        w.other_unique_button.click()
        return app, w, transport

    def _tile(self, app, name):
        QTest.mouseClick(self.tiles(app)[name], Qt.MouseButton.LeftButton)

    def _searched_both(self, app, w, transport):
        self.wait_jobs(app)
        self.assertEqual([b["query"]["name"] for b in transport.bodies],
                         ["Megalomaniac", "The Adorned"])
        self.assertTrue(w.results.row_widgets())
        self.assertEqual(w.results.notice.text(), "")

    def test_another_pick_while_the_first_search_runs_never_shows_its_listings(self):
        """Review finding PC-2: the first unique's listings came up under the second's
        name, and nothing said that the second pick hadn't searched."""
        app, w, transport = self._picked_and_another()
        self._tile(app, "The Adorned")
        self.assertIn("previous search is still running", w.results.notice.text())
        self.wait_jobs(app)
        self.assertFalse(w.results.has_results)
        self.assertEqual(w.results.row_widgets(), [])
        self.assertIsNone(app._price_check)
        self.assertTrue(w.search_button.isEnabled())
        w.search_button.click()
        self._searched_both(app, w, transport)

    def test_the_open_picker_never_gets_the_first_picks_listings(self):
        app, w, transport = self._picked_and_another()
        self.wait_jobs(app)
        self.assertFalse(w.results.has_results)
        self.assertTrue(w.view.picking)
        self._tile(app, "The Adorned")                 # searched at once
        self._searched_both(app, w, transport)

    def test_one_candidate_skips_the_picker(self):
        app, transport, _ = self.open_picker()
        app.show_price_check(UNID_UNIQUE_DIAMOND.replace("\nDiamond\n", "\nTime-Lost Diamond\n"))
        w = app.price_window
        self.assertIsNone(w.unique_picker)
        self.assertEqual(w.title.text(), "Against the Darkness")
        self.assertIn("Only unique on this base", w.notes.text())
        self.assertFalse(w.other_unique_button.isVisibleTo(w))
        self.assertEqual(transport.requests, [])               # still only on Search
        w.search_button.click()
        self.wait_jobs(app)
        self.assertEqual(transport.bodies[0]["query"]["name"], "Against the Darkness")

    def test_nothing_is_remembered_between_checks(self):
        app, transport, _ = self.open_picker()
        QTest.mouseClick(self.tiles(app)["Megalomaniac"], Qt.MouseButton.LeftButton)
        self.wait_jobs(app)
        app.show_price_check(UNID_UNIQUE_DIAMOND)               # the same item again
        self.assertTrue(app.price_window.view.picking)
        self.assertEqual(tuple(self.tiles(app)), DIAMOND_UNIQUES)

    def test_a_replaced_picker_gets_no_more_pictures(self):
        icons = GatedIcons()   # the first download waits until the picker is replaced
        app, transport, _ = self.open_picker(icons=icons)
        pictures = app.price_window.unique_picker.pictures
        app.show_price_check(UNID_UNIQUE_DIAMOND.replace("Rarity: Unique", "Rarity: Rare"))
        self.assertFalse(pictures.wants(picture("From Nothing")))
        icons.gate.set()
        _wait_for(lambda: app._icon_job is None, 10)
        self.qt.processEvents()
        self.assertEqual(len(icons.downloads), 1)   # only the one already running

    def test_click_only_and_never_takes_the_keyboard(self):
        app, _, _ = self.open_picker()
        w = app.price_window
        self.assertTrue(w.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus)
        for tile in self.tiles(app).values():
            self.assertEqual(tile.focusPolicy(), Qt.FocusPolicy.NoFocus)
        self.assertEqual(w.other_unique_button.focusPolicy(), Qt.FocusPolicy.NoFocus)
        QTest.mouseClick(self.tiles(app)["From Nothing"], Qt.MouseButton.RightButton)
        self.assertTrue(app.price_window.view.picking)          # only a left click picks
        self.assertFalse(w.typing)

    def test_the_picker_in_every_theme_fits_and_scrolls(self):
        from windhover.ui import themes
        app, _, _ = self.open_picker()
        w = app.price_window
        for key in themes.THEMES:
            with self.subTest(key):
                w.set_theme(key)
                self.qt.processEvents()
                self.assertIn("#uniqueTile", w.styleSheet())
                tile = self.tiles(app)["Megalomaniac"]
                self.assertEqual(tile.label.font().family(),
                                 themes.get(key).font("body").family())
                self.assertLessEqual(w.unique_picker.width(), w.scroll.viewport().width())
        # many tiles on a short screen: the picker scrolls, the window stays on the screen
        screen = w.screen().availableGeometry().height()
        self.assertLessEqual(w.height(), screen)
        self.assertGreaterEqual(w.scroll.height(), 1)


    # ---- 1.0.1.12: placeholder, the picked unique's picture, no empty lines ----

    def test_a_tile_without_its_picture_shows_a_faint_placeholder_in_every_theme(self):
        from PySide6.QtGui import QColor, QPalette
        from windhover.ui import themes
        app, _, _ = self.open_picker()
        w = app.price_window
        tiles = self.tiles(app)
        for key in themes.THEMES:
            with self.subTest(key):
                w.set_theme(key)
                self.qt.processEvents()
                muted = themes.get(key).muted.lower()
                self.assertFalse(tiles["Megalomaniac"].picture.shows_placeholder)
                box = tiles["Heart of the Well"].picture          # no picture known
                self.assertTrue(box.shows_placeholder)
                self.assertEqual(box.palette().color(QPalette.ColorRole.WindowText).name(),
                                 muted)                           # the theme's muted text
                image = box.grab().toImage()
                alphas = [image.pixelColor(x, y).alpha()
                          for x in range(image.width()) for y in range(image.height())]
                drawn = [a for a in alphas if a]
                self.assertGreater(len(drawn), len(alphas) // 3)  # a shape fills the spot
                self.assertLessEqual(max(drawn), 0.36 * 255)      # and stays faint
                ink = [image.pixelColor(x, y) for x in range(image.width())
                       for y in range(image.height()) if image.pixelColor(x, y).alpha() > 70]
                self.assertTrue(ink)
                want = QColor(muted)                              # in the theme's colour
                for colour in ink[:20]:   # (unpremultiplied: within rounding)
                    for got, exp in ((colour.red(), want.red()), (colour.green(), want.green()),
                                     (colour.blue(), want.blue())):
                        self.assertLessEqual(abs(got - exp), 6)

    def test_after_a_pick_the_header_shows_the_picked_uniques_picture(self):
        app, _, _ = self.open_picker()
        w = app.price_window
        self.assertFalse(w.title_picture.isVisibleTo(w))         # the picker: no picture
        QTest.mouseClick(self.tiles(app)["Megalomaniac"], Qt.MouseButton.LeftButton)
        self.wait_jobs(app)
        self.assertTrue(w.title_picture.isVisibleTo(w))
        self.assertIsNotNone(w.title_picture.pixmap)
        self.assertEqual(w.title_picture_name, "Megalomaniac")
        self.assertEqual(w.title.text(), "Megalomaniac")
        self.assertIs(w.title_picture.parentWidget(), w.title.parentWidget())  # one row
        # Choose another: the picker again, no picture beside its base
        w.other_unique_button.click()
        self.assertFalse(w.title_picture.isVisibleTo(w))
        # a unique whose picture isn't known: its name alone, no empty frame
        QTest.mouseClick(self.tiles(app)["Heart of the Well"], Qt.MouseButton.LeftButton)
        self.wait_jobs(app)
        self.assertFalse(w.title_picture.isVisibleTo(w))
        self.assertEqual(w.title.text(), "Heart of the Well")

    def test_a_picked_unidentified_unique_has_no_empty_stat_lines(self):
        from PySide6.QtWidgets import QLabel
        app, _, _ = self.open_picker()
        w = app.price_window
        QTest.mouseClick(self.tiles(app)["Megalomaniac"], Qt.MouseButton.LeftButton)
        self.wait_jobs(app)
        self.assertEqual(w.counter.text(), "")                    # no "0 of 0 stats"
        texts = [l.text() for l in w.scroll.widget().findChildren(QLabel)]
        self.assertNotIn("Nothing to filter on this item besides its name and base.", texts)
        self.assertIn("You picked Megalomaniac", w.notes.text())  # its own note stays
        self.assertFalse(w.counter.isVisibleTo(w))                # no empty rows left
        self.assertFalse(w.scroll.isVisibleTo(w))
        self.assertLess(w.search_button.mapTo(w, w.search_button.rect().topLeft()).y()
                        - w.notes.mapTo(w, w.notes.rect().bottomLeft()).y(), 24)
        # an identified unique without stats still says so
        app.show_price_check(UNID_UNIQUE_DIAMOND.replace("Diamond\n", "Megalomaniac\nDiamond\n", 1)
                             .replace("\n--------\nUnidentified\n", "\n"))
        texts = [l.text() for l in w.scroll.widget().findChildren(QLabel)]
        self.assertIn("Nothing to filter on this item besides its name and base.", texts)
        self.assertEqual(w.counter.text(), "0 of 0 stats")
        self.assertTrue(w.counter.isVisibleTo(w))
        self.assertTrue(w.scroll.isVisibleTo(w))
        self.assertFalse(w.title_picture.isVisibleTo(w))

    def test_the_only_unique_shows_its_cached_picture_and_downloads_nothing(self):
        from windhover.pricing.names_update import picture_url
        folder = self.settings_path.parent
        art = ART.format("AgainstTheDarkness")
        (folder / "item_pictures.json").write_text(json.dumps(
            {"unique": dict(PICTURES, **{"Against the Darkness": art}), "base": {}}),
            encoding="utf-8")
        icons = FailingIcons({picture_url(art): png_bytes()})
        app, transport, _ = self.open_picker(icons=icons)
        _wait_for(lambda: app._icon_job is None, 10)
        before = list(icons.downloads)                            # the Diamond picker's
        app.show_price_check(UNID_UNIQUE_DIAMOND.replace("\nDiamond\n", "\nTime-Lost Diamond\n"))
        w = app.price_window
        self.assertEqual(w.title.text(), "Against the Darkness")
        self.assertTrue(w.title_picture.isVisibleTo(w))           # from the cache
        self.assertEqual(w.counter.text(), "")
        _wait_for(lambda: app._icon_job is None, 10)
        self.assertEqual(icons.downloads, before)                 # a lookup, never a download
        self.assertEqual(transport.requests, [])
        # not in the cache: no picture, and still nothing downloaded
        icons.store.clear()
        app.show_price_check(UNID_UNIQUE_DIAMOND.replace("\nDiamond\n", "\nTime-Lost Diamond\n"))
        self.assertFalse(w.title_picture.isVisibleTo(w))
        self.assertEqual(icons.downloads, before)


class PrefixedBaseTests(UiTestCase):
    """1.0.10.2 (the user's report of 2026-12-21): an unidentified unique on a "Superior"
    or "Exceptional" base shows the picker in the real price check, sending nothing."""
    app_with = test_ui.PriceResultsTests.app_with
    wait_jobs = test_ui.PriceResultsTests.wait_jobs

    def test_the_picker_for_each_prefix_and_the_plain_base(self):
        from tests.test_unidentified import unid_copy
        names = ("Gold Unique One", "Gold Unique Two", "Gold Unique Three")
        folder = self.settings_path.parent
        (folder / "trade_data").mkdir(exist_ok=True)
        (folder / "trade_data" / "items.json").write_text(json.dumps({"result": [{
            "id": "accessory", "entries": [{"type": "Gold Ring"}] + [
                {"name": n, "type": "Gold Ring", "flags": {"unique": True}} for n in names]}]}),
            encoding="utf-8")
        transport = RoutingTransport()
        app = self.app_with(transport)
        app._icons = FakeIcons()
        for line in ("Superior Gold Ring", "Exceptional Gold Ring", "Gold Ring"):
            with self.subTest(line):
                self.assertTrue(app.show_price_check(unid_copy("Rings", line)))
                self.qt.processEvents()
                w = app.price_window
                self.assertIsNotNone(w.unique_picker)
                self.assertEqual(tuple(w.unique_picker.tiles), tuple(sorted(names)))
                self.assertIs(w.scroll.widget(), w.unique_picker)
                self.assertEqual(w.title.text(), "Gold Ring")
                self.assertIn("one of 3 uniques on this base", w.notes.text())
                self.assertNotIn("isn't on the trade site's list", w.notes.text())
        self.wait_jobs(app)
        self.assertEqual(transport.requests, [])


class ManyCandidatesTests(UiTestCase):
    app_with = test_ui.PriceResultsTests.app_with

    def test_many_tiles_scroll_inside_a_window_that_stays_on_the_screen(self):
        names = [f"Unique Number {i:02d}" for i in range(30)]
        folder = self.settings_path.parent
        (folder / "trade_data").mkdir(exist_ok=True)
        (folder / "trade_data" / "items.json").write_text(json.dumps({"result": [{
            "id": "jewel", "entries": [{"type": "Diamond"}] + [
                {"name": n, "type": "Diamond", "flags": {"unique": True}} for n in names]}]}),
            encoding="utf-8")
        app = self.app_with(RoutingTransport())
        app._icons = FakeIcons()
        app.show_price_check(UNID_UNIQUE_DIAMOND)
        self.qt.processEvents()
        w = app.price_window
        self.assertEqual(len(w.unique_picker.tiles), 30)
        area = w.screen().availableGeometry()
        self.assertLessEqual(w.height(), area.height())
        bar = w.scroll.verticalScrollBar()
        self.assertGreater(bar.maximum(), 0)                    # the tiles scroll
        self.assertLessEqual(w.unique_picker.width(), w.scroll.viewport().width())


if __name__ == "__main__":
    unittest.main()
