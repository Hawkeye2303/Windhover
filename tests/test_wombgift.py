"""1.0.6.4: Wombgifts are priced by a trade search, never on the Currency Exchange (the
maintainer's report of 2026-12-18: "Waiting for the exchange host" for a Lavish Wombgift).

Wombgifts have an item level and are listed on the trade site as items, though the trade
site's own exchange catalogue (/data/static, group "Breach") and our names file list all five
types: that data can't tell which of its items really trade on the exchange, so the rule is
data/pricing.json `trade_search_names` (pricing/exchange_ids.py). The Wombgift copy is
`tests/fixtures/items/from_tooltip/ornate_wombgift.txt`, **rebuilt from a screenshot, not a
real copy** (its Item Class and Rarity lines are assumed). An Exalted Orb still goes to the
exchange. One press is one lookup: never the exchange first and a trade search after, or
the other way round."""
import json
import unittest

import tests
from tests import test_ui as ui   # the module, so its test classes don't run here again
from tests.test_ui import RoutingTransport, UiTestCase, item_text
from windhover.items import parse_item
from windhover.pricing.exchange_ids import (PRICING_FILE, ExchangeCatalogue, ExchangeIds,
                                            trade_search_patterns)
from windhover.pricing.query_builder import build_query
from windhover.pricing.stat_match import TradeStats
from windhover.pricing.trade import TradeConfig
from windhover.ui.price_view import build_price_view

STATS = TradeStats.from_file(tests.FIXTURES / "pricing" / "trade_stats_subset.json")
IDS = ExchangeIds.from_file()
CONFIG = TradeConfig.from_file()
WOMBGIFTS = ("Wombgift", "Ornate Wombgift", "Banded Wombgift", "Revelatory Wombgift",
             "Lavish Wombgift", "Signet Wombgift")
WOMBGIFT_FILE = tests.FIXTURES / "items" / "from_tooltip" / "ornate_wombgift.txt"
CATALOGUE = {"result": [   # the shape of /data/static; the Breach group as downloaded
    {"id": "Currency", "entries": [{"id": "exalted", "text": "Exalted Orb"}]},
    {"id": "Breach", "entries": [{"id": "breach-splinter", "text": "Breach Splinter"}]
     + [{"id": n.lower().replace(" ", "-"), "text": n} for n in WOMBGIFTS[1:]]},
    {"id": "Waystones", "entries": [{"id": "waystone-15", "text": "Waystone (Tier 15)"}]},
]}


def wombgift():
    return parse_item(WOMBGIFT_FILE.read_text(encoding="utf-8"))


def exalted_text():
    """The real Chaos Orb copy with the Exalted Orb's name (the routing goes by the name)."""
    return item_text("chaos").replace("Chaos Orb", "Exalted Orb")


class RoutingTests(unittest.TestCase):
    def test_no_wombgift_has_an_exchange_id(self):
        for name in WOMBGIFTS:
            with self.subTest(name):
                self.assertIsNone(IDS.match(name))
                self.assertNotIn(name, IDS.by_name)   # nor in loot mode's currency picker

    @tests.needs_item_names
    def test_an_exalted_orb_still_has_its_exchange_id(self):
        self.assertEqual(IDS.match("Exalted Orb").id,
                         "Metadata/Items/Currency/CurrencyAddModToRare")

    def test_the_catalogue_leaves_wombgifts_out_and_keeps_the_rest_of_breach(self):
        cx = json.loads(PRICING_FILE.read_text(encoding="utf-8"))["currency-exchange"]
        cat = ExchangeCatalogue.from_data(CATALOGUE, cx["catalogue_exclude_groups"],
                                          trade_search_patterns(cx))
        for name in WOMBGIFTS:
            with self.subTest(name):
                self.assertIsNone(cat.match(name))
        self.assertIsNotNone(cat.match("Breach Splinter"))
        self.assertIsNotNone(cat.match("Exalted Orb"))
        self.assertIsNone(cat.match("Waystone (Tier 15)"))

    def test_the_catalogue_file_reads_the_same_rule(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "static.json"
            path.write_text(json.dumps(CATALOGUE), encoding="utf-8")
            cat = ExchangeCatalogue.from_file(path)
        self.assertIsNone(cat.match("Lavish Wombgift"))
        self.assertIsNotNone(cat.match("Breach Splinter"))

    def test_a_name_merely_containing_the_word_is_not_caught(self):
        self.assertIsNone(IDS.match("Wombgifts of the Genesis Tree"))   # no such item:
        # the rule is a whole-name match, so it changes nothing else
        cat = ExchangeCatalogue.from_data(
            {"result": [{"id": "Breach", "entries": [{"id": "x", "text": "Breach Splinter"}]}]},
            (), IDS.trade_only)
        self.assertIsNotNone(cat.match("Breach Splinter"))


class WombgiftSearchTests(unittest.TestCase):
    def test_the_rebuilt_copy_parses(self):
        item = wombgift()
        self.assertEqual((item.rarity, item.base_type, item.item_level),
                         ("Currency", "Ornate Wombgift", 74))
        self.assertEqual(item.unrecognised, [])
        self.assertEqual(item.mods, [])

    def test_a_trade_search_by_type_with_the_item_level_chip(self):
        item = wombgift()
        view = build_price_view(item, IDS.match(item.base_type), STATS)
        self.assertIsNone(view.exchange)
        chip = view.chip("ilvl")
        self.assertEqual((chip.label, chip.value, chip.max_value, chip.enabled),
                         ("Item Level", 74, None, True))
        self.assertIsNotNone(chip.span)                # the range panel, as other items'
        self.assertFalse(any("Hiveblood" in r.label for r in view.rows))   # no filter for it
        query = build_query(item, view, STATS.rules)
        query.validate(CONFIG)
        sent = query.to_json()["query"]
        self.assertEqual(sent["type"], "Ornate Wombgift")
        self.assertNotIn("name", sent)
        self.assertEqual(sent["filters"]["type_filters"]["filters"]["ilvl"], {"min": 74})
        self.assertNotIn("rarity", sent["filters"]["type_filters"]["filters"])   # no guess
        self.assertEqual(sent.get("stats", [{"filters": []}])[0]["filters"], [])

    def test_the_item_level_chip_can_be_unticked_and_ranged(self):
        item = wombgift()
        view = build_price_view(item, None, STATS)
        chip = view.chip("ilvl")
        chip.value, chip.max_value = 70, 80
        sent = build_query(item, view, STATS.rules).to_json()["query"]
        self.assertEqual(sent["filters"]["type_filters"]["filters"]["ilvl"],
                         {"min": 70, "max": 80})
        chip.enabled = False
        sent = build_query(item, view, STATS.rules).to_json()["query"]
        self.assertNotIn("ilvl", sent["filters"].get("type_filters", {}).get("filters", {}))

    @tests.needs_item_names
    def test_an_exalted_orb_gets_the_exchange_layout(self):
        item = parse_item(exalted_text())
        view = build_price_view(item, IDS.match(item.base_type), STATS)
        self.assertIsNotNone(view.exchange)
        self.assertIsNone(build_query(item, view, STATS.rules))   # never a trade search


class OnePressTests(UiTestCase):
    """The app: one press of the price key is one lookup, the right one."""
    app_with = ui.PriceResultsTests.app_with
    wait_jobs = ui.PriceResultsTests.wait_jobs
    digest = ui.PriceResultsTests.digest
    market = ui.PriceResultsTests.market
    CX, REF = ui.PriceResultsTests.CX, ui.PriceResultsTests.REF

    def with_catalogue(self, transport):
        app = self.app_with(transport)
        (self.settings_path.parent / "trade_data" / "static.json").write_text(
            json.dumps(CATALOGUE), encoding="utf-8")
        return app

    def test_a_wombgift_never_asks_the_exchange(self):
        from tests.pricing_fakes import fixture, ok
        transport = RoutingTransport(ok(fixture("trade_search.json")),
                                     ok(fixture("trade_fetch.json")), ok(self.digest()))
        app = self.with_catalogue(transport)
        app.show_price_check(WOMBGIFT_FILE.read_text(encoding="utf-8"))
        self.wait_jobs(app)
        w = app.price_window
        self.assertIsNone(w.view.exchange)
        self.assertEqual(w.view.title, "Ornate Wombgift")
        self.assertEqual(transport.count("currency-exchange"), 0)   # no exchange lookup
        w.search_button.click()
        self.wait_jobs(app)
        self.assertEqual((transport.count("/search/"), transport.count("/fetch/")), (1, 1))
        # the one exchange download is the hour's rates to convert the listings' prices,
        # as for any searched item (test_ui's rare ring), never this item's exchange price
        self.assertLessEqual(transport.count("currency-exchange"), 1)

    @tests.needs_item_names
    def test_an_exalted_orb_asks_only_the_exchange(self):
        from tests.pricing_fakes import ok
        transport = RoutingTransport(digest=ok(self.digest()))
        app = self.with_catalogue(transport)
        app.show_price_check(exalted_text())
        self.wait_jobs(app)
        self.assertIsNotNone(app.price_window.view.exchange)
        self.assertEqual(transport.count("/api/currency-exchange/"), 1)
        self.assertEqual(transport.count("/api/trade2/"), 0)


if __name__ == "__main__":
    unittest.main()
