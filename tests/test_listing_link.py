"""pricing/listing_link.py and its buttons (v0.46.0): one exact trade listing opened on the
official trade site. The address is built from the listing alone (the ?q= form), sends
nothing, and nothing in a listing can change its host or path; the seller's name stays in
memory, never stored, logged or shown. Seller names here are invented."""
import copy
import io
import json
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from urllib.parse import unquote, urlsplit

import tests  # noqa: F401  (adds src/ to sys.path)
from windhover.pricing.listing_link import (
    FALLBACK_STATS, certain_lines, listing_query, listing_url, official_base,
)
from windhover.pricing.trade import TradeConfig, parse_fetch, parse_listing
from tests.pricing_fakes import fixture

LEAGUE = "Forbidden Rites"
BASE = "https://www.pathofexile.com/trade2/search/poe2/Forbidden%20Rites?q="
SAMPLES = Path(__file__).resolve().parent.parent / "samples" / "trade_fetch"
SELLER = "Invented Seller#4242"


def with_seller(entry, name=SELLER):
    entry = copy.deepcopy(entry)
    entry.setdefault("listing", {})["account"] = {"name": name, "lastCharacterName": "Nobody"}
    return entry


def entries(data):
    return [e for e in (data.get("result") if isinstance(data, dict) else data) or () if e]


def decoded(url: str) -> dict:
    """The search in an address of the trade site's search page (any league)."""
    head, sep, q = url.partition("?q=")
    assert sep and head.startswith("https://www.pathofexile.com/trade2/search/poe2/"), url
    return json.loads(unquote(q))


class ListingAddressTests(unittest.TestCase):
    config = TradeConfig.from_file()

    def url(self, entry, ticked=(), league=LEAGUE):
        return listing_url(self.config, league, parse_listing(entry), ticked)

    def check_address(self, url, entry, ticked=()):
        """One listing's address: the trade site's search page, the seller, the base and
        item level, every sale type and offline sellers, no price; stats exact and the
        listing's own."""
        parts = urlsplit(url)
        self.assertEqual((parts.scheme, parts.netloc, parts.path, parts.fragment),
                         ("https", "www.pathofexile.com", "/trade2/search/poe2/Forbidden%20Rites",
                          ""))
        self.assertTrue(parts.query.startswith("q="))
        self.assertNotIn("&", parts.query)                 # one parameter only
        q = decoded(url)
        query, item = q["query"], entry["item"]
        self.assertEqual(query["status"], {"option": "any"})
        trade = query["filters"]["trade_filters"]["filters"]
        self.assertEqual(trade["account"], {"input": entry["listing"]["account"]["name"]})
        self.assertEqual(trade["sale_type"], {"option": "any"})
        self.assertNotIn("price", trade)
        self.assertNotIn("price", json.dumps(query["filters"]))
        if item.get("baseType"):
            self.assertEqual(query["type"], item["baseType"])
        if item.get("rarity") == "Unique" and item.get("name"):
            self.assertEqual(query["name"], item["name"])
        else:
            self.assertNotIn("name", query)
        if isinstance(item.get("ilvl"), int):
            self.assertEqual(query["filters"]["type_filters"]["filters"]["ilvl"],
                             {"min": item["ilvl"], "max": item["ilvl"]})
        own = dict(certain_lines(item))
        stats = [f for g in query["stats"] for f in g["filters"]]
        if not ticked:
            self.assertLessEqual(len(stats), FALLBACK_STATS)
        for f in stats:
            self.assertEqual(f["value"]["min"], f["value"]["max"])
            self.assertEqual(own[f["id"]], f["value"]["min"])   # the listing's own value
        return q

    def test_the_address_for_all_saved_listings(self):
        seen = 0
        for name in ("trade_fetch.json", "trade_fetch_poe2_rares.json",
                     "trade_fetch_wearable.json"):
            for i, entry in enumerate(entries(fixture(name))):
                entry = with_seller(entry, f"Seller{i}#{1000 + i}")
                if parse_listing(entry) is None:
                    continue
                self.check_address(self.url(entry), entry)
                seen += 1
        tips = json.loads((tests.FIXTURES / "tooltip" / "trade_items.json").read_text("utf-8"))
        for entry in entries(tips):
            self.check_address(self.url(with_seller(entry)), with_seller(entry))
            seen += 1
        self.assertGreaterEqual(seen, 20)

    @unittest.skipUnless(SAMPLES.is_dir(), "no saved trade fetches in samples/ (git-ignored)")
    def test_the_address_for_the_saved_real_fetches(self):
        """The maintainer's saved fetches (sellers removed when saved): each with an invented
        seller; at least two certain stats on most identified rares."""
        total = with_stats = 0
        for path in sorted(SAMPLES.glob("*.json")):
            for entry in entries(json.loads(path.read_text("utf-8"))):
                entry = with_seller(entry)
                q = self.check_address(self.url(entry), entry)
                total += 1
                stats = [f for g in q["query"]["stats"] for f in g["filters"]]
                with_stats += len(stats) >= 2
        self.assertGreater(total, 0)
        self.assertGreater(with_stats, total // 2)

    def test_ticked_stats_use_the_listings_exact_values(self):
        entry = with_seller(entries(fixture("trade_fetch_wearable.json"))[0])
        lines = certain_lines(entry["item"])
        self.assertGreaterEqual(len(lines), 2)
        (first, value), (second, _) = lines[0], lines[1]
        q = self.check_address(self.url(entry, ticked=(first,)), entry, ticked=(first,))
        self.assertEqual(q["query"]["stats"][0]["filters"],
                         [{"id": first, "disabled": False, "value": {"min": value, "max": value}}])
        # a ticked explicit stat finds the listing's fractured/desecrated line of that stat
        group, _, number = second.partition(".")
        other = ("fractured" if group == "explicit" else "explicit") + "." + number
        q = decoded(self.url(entry, ticked=(other,)))
        self.assertEqual([f["id"] for f in q["query"]["stats"][0]["filters"]], [second])
        # ticked stats the listing doesn't show certainly: its own certain lines instead
        q = decoded(self.url(entry, ticked=("explicit.stat_1", "pseudo.pseudo_total_life")))
        self.assertEqual(len(q["query"]["stats"][0]["filters"]), min(FALLBACK_STATS, len(lines)))

    def test_lines_that_arent_certain_are_left_out(self):
        item = {"baseType": "Gold Ring", "rarity": "Rare", "explicitMods": [
            {"description": "Adds 3 to 9 Physical Damage", "hash": "stat.explicit.stat_1"},
            {"description": "10% reduced Mana Cost", "hash": "stat.explicit.stat_2"},
            {"description": "5% less Damage", "hash": "stat.explicit.stat_3"},
            {"description": "+20 to Strength", "hash": "stat.explicit.stat_4"},
            {"description": "+10 to Strength", "hash": "stat.desecrated.stat_4"},
            {"description": "+30 to maximum Life"},                        # no id from the site
            {"description": "Two\nlines 5", "hash": "stat.explicit.stat_5"},
            {"description": "+7% to [Resistances|Fire Resistance]",
             "hash": "stat.explicit.stat_6"},
            "+12 to Intelligence",                                           # an old plain line
        ]}
        self.assertEqual(certain_lines(item), [("explicit.stat_4", 20),
                                               ("desecrated.stat_4", 10),
                                               # one stat over two lines (1.0.16.44; left out before)
                                               ("explicit.stat_5", 5),
                                               ("explicit.stat_6", 7)])
        item["explicitMods"].append({"description": "+9 to Strength",
                                     "hash": "stat.explicit.stat_4"})   # the same stat twice
        self.assertEqual(certain_lines(item), [("desecrated.stat_4", 10), ("explicit.stat_5", 5),
                                               ("explicit.stat_6", 7)])

    def test_items_with_no_certain_stats_and_uniques(self):
        bare = {"id": "x", "listing": {"account": {"name": SELLER}},
                "item": {"name": "", "typeLine": "Expert Leather Vest", "baseType":
                         "Expert Leather Vest", "rarity": "Rare", "ilvl": 79,
                         "identified": False, "corrupted": True}}
        q = self.check_address(self.url(bare), bare)
        self.assertEqual(q["query"]["stats"], [{"type": "and", "filters": []}])
        self.assertEqual(q["query"]["filters"]["misc_filters"]["filters"]["corrupted"],
                         {"option": "true"})
        unique = with_seller({"id": "u", "listing": {}, "item": {
            "name": "Ingenuity", "typeLine": "Utility Belt", "baseType": "Utility Belt",
            "rarity": "Unique", "ilvl": 80, "identified": True}})
        q = self.check_address(self.url(unique), unique)
        self.assertEqual((q["query"]["name"], q["query"]["type"]), ("Ingenuity", "Utility Belt"))
        self.assertNotIn("misc_filters", q["query"]["filters"])   # corrupted unknown: left out
        unidentified = copy.deepcopy(unique)
        unidentified["item"]["identified"] = False
        self.assertNotIn("name", decoded(self.url(unidentified))["query"])
        magic = with_seller({"id": "m", "listing": {}, "item": {
            "typeLine": "Bubbling Ultimate Life Flask of the Nomad", "rarity": "Magic"}})
        self.assertNotIn("type", decoded(self.url(magic))["query"])   # affixes in the line

    def test_special_characters_never_change_the_host_or_path(self):
        names = ["Ünïcødé#1234", "名前の人#0001", "Ромашка#77", "a&b?c=d#x/../evil.com",
                 "x%2F..%2F@evil.com", "quote\"back\\slash", "space name#1"]
        for name in names:
            entry = with_seller({"id": "s", "listing": {}, "item": {
                "name": "Héroïne #3 «Ω»", "typeLine": "Ring", "baseType": "Ring",
                "rarity": "Unique", "ilvl": 1, "identified": True}}, name)
            url = self.url(entry)
            self.assertTrue(url.isascii(), name)
            self.check_address(url, entry)
            q = decoded(url)
            self.assertEqual(q["query"]["filters"]["trade_filters"]["filters"]["account"]["input"],
                             name)
            self.assertEqual(q["query"]["name"], "Héroïne #3 «Ω»")
        # the league is encoded too
        entry = with_seller({"id": "l", "listing": {}, "item": {"baseType": "Ring"}})
        url = listing_url(self.config, "HC Odd/League?#", parse_listing(entry))
        self.assertEqual(urlsplit(url).path, "/trade2/search/poe2/HC%20Odd%2FLeague%3F%23")

    def test_no_seller_no_league_and_only_the_official_host(self):
        import dataclasses
        entry = entries(fixture("trade_fetch_wearable.json"))[0]   # sellers removed
        self.assertEqual(parse_listing(entry).seller, "")
        self.assertIsNone(self.url(entry))
        self.assertIsNone(self.url(with_seller(entry), league=""))
        self.assertIsNone(self.url(with_seller(entry, "x" * 65)))   # not a plain account name
        self.assertIsNone(self.url(with_seller(entry, "bad\nname")))
        for host in ("http://www.pathofexile.com", "https://evil.example",
                     "https://www.pathofexile.com.evil.example", "https://web.poecdn.com/x"):
            bad = dataclasses.replace(self.config, host=host)
            with self.assertRaises(ValueError, msg=host):
                listing_url(bad, LEAGUE, parse_listing(with_seller(entry)))
        self.assertEqual(official_base(self.config), "https://www.pathofexile.com")

    def test_the_seller_is_never_in_a_repr_or_an_error(self):
        listing = parse_listing(with_seller(entries(fixture("trade_fetch_wearable.json"))[0]))
        self.assertEqual(listing.seller, SELLER)
        self.assertNotIn("Invented", repr(listing))
        self.assertNotIn("Nobody", repr(vars(listing)))        # character names never kept
        query = listing_query(listing)
        self.assertNotIn("Invented", repr(dataclasses_safe(query)))


def dataclasses_safe(query):
    """The query without the trade filters (a repr of what could reach an error message)."""
    return {k: v for k, v in vars(query).items() if k != "filters"}


# ---- the buttons (Qt) ----

try:
    from tests import test_ui as ui   # a module: its test classes aren't collected here
    from tests.test_ui import QApplication, RoutingTransport, UiTestCase, item_text
except ImportError:   # pragma: no cover
    QApplication = None
    UiTestCase = unittest.TestCase


@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class OpenListingButtonTests(UiTestCase):
    """The result rows' "↗", the row menu's "Open on trade site" and the comparison
    window's "↗": one click opens the browser once; no request by us; nothing stored,
    logged or shown; the columns never move; all three themes."""
    if QApplication is not None:   # the price tests' helpers, without their tests
        CX, REF = ui.PriceResultsTests.CX, ui.PriceResultsTests.REF
        market, digest = ui.PriceResultsTests.market, ui.PriceResultsTests.digest
        app_with, wait_jobs = ui.PriceResultsTests.app_with, ui.PriceResultsTests.wait_jobs

    def fetch_with_sellers(self, sellers=True):
        data = fixture("trade_fetch_wearable.json")
        data["result"] = [with_seller(e, f"Seller{i}#{100 + i}") if sellers and i % 3 else e
                          for i, e in enumerate(data["result"])]
        return data

    def searched(self, theme="violet"):
        from unittest import mock
        from tests.pricing_fakes import ok
        transport = RoutingTransport(ok(fixture("trade_search.json")),
                                     ok(self.fetch_with_sellers()), ok(self.digest()))
        app = self.app_with(transport)
        app.set_theme("ingame", theme)
        app.show_price_check(item_text("rare_ring"))
        w = app.price_window
        w.search_button.click()
        self.wait_jobs(app)
        self.opened = []
        patcher = mock.patch("PySide6.QtGui.QDesktopServices.openUrl",
                             side_effect=lambda url: self.opened.append(
                                 bytes(url.toEncoded()).decode("ascii")) or True)
        patcher.start()
        self.addCleanup(patcher.stop)
        return app, w, transport

    def test_one_click_opens_the_browser_once_and_sends_nothing(self):
        app, w, transport = self.searched()
        before = list(transport.requests)
        rows = w.results.row_widgets()
        with_seller_rows = [r for r in rows if r.row.listing.seller]
        without = [r for r in rows if not r.row.listing.seller]
        self.assertTrue(with_seller_rows and without)
        for row in with_seller_rows:
            self.assertTrue(row.open_button.isVisible())
        for row in without:
            self.assertFalse(row.open_button.isVisible())     # no seller known: no button
        row = with_seller_rows[0]
        row.open_button.click()
        self.qt.processEvents()
        self.assertEqual(len(self.opened), 1)                 # once
        self.assertTrue(self.opened[0].startswith(
            "https://www.pathofexile.com/trade2/search/poe2/Standard?q="))
        self.assertEqual(decoded(self.opened[0])["query"]["filters"]["trade_filters"]["filters"]
                         ["account"]["input"], row.row.listing.seller)
        self.assertEqual(transport.requests, before)          # no request by us
        # a plain click on the row never opens the browser
        from PySide6.QtCore import QPoint, Qt
        from PySide6.QtTest import QTest
        QTest.mouseClick(row, Qt.MouseButton.LeftButton, pos=QPoint(10, 5))
        self.qt.processEvents()
        self.assertEqual(len(self.opened), 1)

    def test_the_row_menu_entry(self):
        app, w, transport = self.searched()
        rows = w.results.row_widgets()
        seller_row = next(r for r in rows if r.row.listing.seller)
        plain_row = next(r for r in rows if not r.row.listing.seller)
        w.results._open_menu(seller_row, seller_row.mapToGlobal(seller_row.rect().center()))
        menu = w.results.menu
        self.assertTrue(menu.entries["Open on trade site"].isVisibleTo(menu))
        menu.entries["Open on trade site"].click()
        self.qt.processEvents()
        self.assertEqual(len(self.opened), 1)
        w.results.can_compare = False
        menu.hide()
        w.results._open_menu(plain_row, plain_row.mapToGlobal(plain_row.rect().center()))
        self.assertFalse(menu.isVisible())                    # neither entry: no menu

    def test_the_columns_never_move(self):
        app, w, _t = self.searched()
        rows = w.results.row_widgets()
        for column in range(3):
            xs = {r.labels[column].mapTo(w, r.labels[column].rect().topRight()).x()
                  for r in rows}
            self.assertEqual(len(xs), 1, f"column {column} moves between rows")
        heads = w.results.heads
        listed = rows[0].labels[2]
        self.assertEqual(heads[1].mapTo(w, heads[1].rect().topRight()).x(),
                         listed.mapTo(w, listed.rect().topRight()).x())

    def test_nothing_stored_logged_or_shown(self):
        err = io.StringIO()
        with redirect_stderr(err):
            app, w, _t = self.searched()
            for row in w.results.row_widgets():
                if row.row.listing.seller:
                    row.open_button.click()
            app.settings.save(app.settings_path)
            self.qt.processEvents()
        self.assertNotIn("Seller", err.getvalue())
        folder = Path(app.settings_path).parent
        for path in folder.rglob("*"):
            if path.is_file():
                self.assertNotIn(b"Seller", path.read_bytes(), path.name)
        from PySide6.QtWidgets import QLabel
        texts = " ".join(l.text() + l.toolTip() for l in w.findChildren(QLabel))
        self.assertNotIn("Seller", texts)

    def test_the_comparison_window_offers_it_for_listings_only(self):
        app, w, _t = self.searched()
        listing = next(r.row.listing for r in w.results.row_widgets() if r.row.listing.seller)
        app.show_build_compare(item_text("rare_ring"), source="fallback")
        window = app.compare_window
        self.assertFalse(window.open_button.isVisible())      # the clipboard: seller unknown
        app.compare_pasted(item_text("rare_ring"))
        self.assertFalse(window.open_button.isVisible())
        app.compare_listing(listing)
        window = app.compare_window
        self.assertIs(window.listing, listing)
        self.assertTrue(window.open_button.isVisible())
        window.open_button.click()
        self.qt.processEvents()
        self.assertEqual(len(self.opened), 1)
        window.pin.click()                                    # the card keeps it
        self.qt.processEvents()
        self.assertTrue(window.card and window.open_button.isVisible())
        window.open_button.click()
        self.qt.processEvents()
        self.assertEqual(len(self.opened), 2)
        from PySide6.QtWidgets import QLabel
        texts = " ".join(l.text() for l in window.findChildren(QLabel))
        self.assertNotIn(listing.seller, texts)

    def test_all_three_themes(self):
        for theme in ("gold", "blue", "violet"):
            app, w, _t = self.searched(theme)
            row = next(r for r in w.results.row_widgets() if r.row.listing.seller)
            self.assertTrue(row.open_button.isVisible(), theme)
            self.assertEqual(row.open_button.property("role"), "link")
            self.assertEqual(ui.overlapping_widgets(row), [], theme)
            self.assertGreater(row.open_button.width(), 0)
            app.quit()
            self.app = None


if __name__ == "__main__":
    unittest.main()
