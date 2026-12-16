"""Prices in one display currency (pricing/money.py), trade results converted with exchange
rates (ui/result_view.py), the exchange layout (ui/price_view.fill_exchange) and the
exchange catalogue (pricing/exchange_ids.ExchangeCatalogue). Pure, no network."""
import unittest
from datetime import datetime, timezone

import tests  # noqa: F401  (adds src/ to sys.path)
from windhover.pricing import money
from windhover.pricing.exchange_ids import ExchangeCatalogue
from windhover.pricing.prices import ItemPrice, PriceResult, PriceTable, PricingConfig
from windhover.pricing.trade import Listing
from windhover.ui.price_view import ExchangeView, fill_exchange
from windhover.ui.result_view import converter, estimate_text, result_rows

CONFIG = PricingConfig.from_file()
HOUR = 1_796_425_200
# 1 div = 10 chaos = 400 ex (rates: units per 1 Divine Orb)
RATES = PriceTable("currency-exchange", "L", "CurrencyExchange", "Divine Orb",
                   {"Chaos Orb": 10.0, "Exalted Orb": 400.0}, {}, 0.0, etag=str(HOUR))


def listing(amount, currency, price_type="~b/o"):
    return Listing(f"id{amount}{currency}", amount, currency, price_type,
                   datetime(2026, 12, 5, 11, 0, tzinfo=timezone.utc), True, False, True,
                   "", "Ruby Ring", 80, None, False)


class DisplayCurrencyTests(unittest.TestCase):
    """Under 1 chaos -> exalted; 1 chaos up to 1 divine -> chaos; from 1 divine -> divine,
    one decimal (decided by the maintainer 2026-12-05)."""

    def test_units_by_value(self):
        self.assertEqual(money.show(0.05, RATES, CONFIG), "20 ex")     # 0.5 chaos
        self.assertEqual(money.show(0.0003, RATES, CONFIG), "0.12 ex")
        self.assertEqual(money.show(0.35, RATES, CONFIG), "3.5 c")
        self.assertEqual(money.show(0.1, RATES, CONFIG), "1 c")
        self.assertEqual(money.show(1.0, RATES, CONFIG), "1.0 div")
        self.assertEqual(money.show(1.53, RATES, CONFIG), "1.5 div")
        self.assertEqual(money.show(99.4, RATES, CONFIG), "99.4 div")
        # v0.38.1: from 100 up no decimals, thousands separated ("11337.0 div" before)
        self.assertEqual(money.show(120, RATES, CONFIG), "120 div")
        self.assertEqual(money.show(99.96, RATES, CONFIG), "100 div")
        self.assertEqual(money.show(11337.0, RATES, CONFIG), "11,337 div")
        self.assertEqual(money.show(0.125, RATES, CONFIG), "1.2 c")
        self.assertEqual(money.show(1 / 400 * 23810.4, RATES, CONFIG), "59.5 div")

    def test_conversion_and_trade_currency_names(self):
        self.assertAlmostEqual(money.to_primary(200, "Exalted Orb", RATES), 0.5)
        self.assertEqual(money.to_primary(3, "Divine Orb", RATES), 3)
        self.assertIsNone(money.to_primary(1, "Mirror of Kalandra", RATES))   # no rate
        self.assertEqual(money.trade_currency_name("exalted", {}, CONFIG), "Exalted Orb")
        self.assertEqual(money.trade_currency_name("greater-exalted-orb",
                                                   {"greater-exalted-orb": "Greater Exalted Orb"},
                                                   CONFIG), "Greater Exalted Orb")


class TradeResultTests(unittest.TestCase):
    def rows(self, *listings):
        return result_rows(listings, datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc),
                           converter(RATES, CONFIG, {}))

    def test_rows_keep_the_asking_price_next_to_the_converted_value(self):
        rows = self.rows(listing(200, "exalted"), listing(1, "divine"), listing(2, "mirror"))
        self.assertEqual([(r.value, r.price, r.no_rate) for r in rows],
                         [("5 c", "200 ex", False), ("1.0 div", "1 div", False),
                          ("", "2 mirror", True)])
        self.assertEqual(rows[0].age, "1 h")

    def test_the_asking_price_is_in_brackets_only_in_another_currency(self):
        """v0.38.1, the maintainer's request: '3 ex', not '3 ex (~3 ex)'; '1.6 c (60 ex)' stays."""
        rows = self.rows(listing(3, "exalted", "~price"), listing(60, "exalted"),
                         listing(1, "divine"), listing(1.55, "divine"),
                         listing(11337, "divine"), listing(2, "mirror"))
        self.assertEqual([r.shown for r in rows],
                         [("~3 ex", ""), ("1.5 c", "60 ex"), ("1 div", ""), ("1.55 div", ""),
                          ("11,337 div", ""), ("2 mirror", "")])
        self.assertEqual(rows[4].value, "11,337 div")

    def test_estimate_from_converted_prices_without_unknown_rates(self):
        rows = self.rows(listing(200, "exalted"), listing(8, "chaos"), listing(1, "divine"),
                         listing(2, "mirror"))
        self.assertEqual(estimate_text(rows, RATES, CONFIG),
                         "Estimate 5–10 c · median 8 c · 3 listings "
                         "(1 without an exchange rate left out) · few listings")

    def test_fewer_than_five_listings_are_few(self):
        """v0.38.1: "few listings" under 5 (was "low confidence" under 3)."""
        rows = self.rows(listing(200, "exalted"), listing(8, "chaos"), listing(2, "mirror"))
        self.assertEqual(estimate_text(rows, RATES, CONFIG),
                         "Estimate 5–8 c · median 6.5 c · 2 listings "
                         "(1 without an exchange rate left out) · few listings")
        four = [listing(200, "exalted"), listing(8, "chaos"), listing(1, "divine"),
                listing(6, "chaos")]
        self.assertIn("few listings", estimate_text(self.rows(*four), RATES, CONFIG))
        self.assertNotIn("few listings", estimate_text(
            self.rows(*four, listing(7, "chaos")), RATES, CONFIG))

    def test_far_listings_stay_out_of_the_range_and_are_counted(self):
        """v0.38.1, the maintainer's report: Bramble Mitts' results had one listing at 2 mirrors
        and the range read "3–9523080 ex". Far = over 20x the median or under 1/20."""
        mirror = PriceTable("currency-exchange", "L", "CurrencyExchange", "Divine Orb",
                            {"Chaos Orb": 10.0, "Exalted Orb": 400.0,
                             "Mirror of Kalandra": 1 / 11337.0}, {}, 0.0, etag=str(HOUR))
        prices = [(3, "exalted"), (5, "exalted"), (8, "exalted"), (12, "exalted"),
                  (1, "chaos"), (25, "exalted"), (2, "chaos"), (60, "exalted"),
                  (1, "divine"), (2, "mirror")]
        rows = result_rows([listing(a, c) for a, c in prices],
                           datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc),
                           converter(mirror, CONFIG, {}))
        self.assertEqual(rows[-1].value, "22,674 div")
        self.assertEqual(estimate_text(rows, mirror, CONFIG),
                         "Estimate 3–400 ex · median 32 ex · 10 listings · 1 far higher")
        kept, lower, higher = money.split_far([r.primary for r in rows])
        self.assertEqual((len(kept), lower, higher), (9, 0, 1))
        self.assertEqual(money.split_far([0.001, 1, 1.2, 1.5]), ([1, 1.2, 1.5], 1, 0))
        self.assertEqual(money.split_far([1, 100]), ([1, 100], 0, 0))   # two: never far

    def test_no_rates_no_estimate(self):
        rows = result_rows([listing(5, "exalted")], datetime.now(timezone.utc),
                           converter(None, CONFIG, {}))
        self.assertEqual((rows[0].value, rows[0].no_rate), ("", False))
        self.assertIn("not converted", estimate_text(rows, None, CONFIG))


class ExchangeLayoutTests(unittest.TestCase):
    def result(self, value, hours_ago=0, low=None, high=None, units=50.0, thin=False):
        hour = HOUR - hours_ago * 3600
        table = PriceTable("currency-exchange", "L", "CurrencyExchange", "Divine Orb", {}, {},
                           0.0, etag=str(hour))
        return PriceResult(ItemPrice("Omen of Light", value, units, thin, low, high), table,
                           0.0, False)

    def test_unit_price_stack_value_range_and_age(self):
        ex = ExchangeView("Metadata/Items/Currency/Omen", (20, 40))
        fill_exchange(ex, self.result(0.05, low=0.04, high=0.06), RATES, CONFIG,
                      now=HOUR + 3600 + 600)
        self.assertEqual((ex.unit_price, ex.stack_value), ("20 ex", "1.0 div"))   # 20 x 0.05
        self.assertEqual(ex.detail, "traded at 16 ex – 24 ex · 50 traded in that hour · "
                                    "price from the last full hour")

    def test_older_hour_thin_market(self):
        ex = ExchangeView("x", None)
        fill_exchange(ex, self.result(2.0, hours_ago=3, units=2, thin=True), RATES, CONFIG,
                      now=HOUR + 3600 + 600)
        self.assertEqual(ex.unit_price, "2.0 div")
        self.assertIn("thin market", ex.detail)
        self.assertIn("price from 3 h ago", ex.detail)

    def test_no_recent_price(self):
        ex = ExchangeView("x", None)
        fill_exchange(ex, None, RATES, CONFIG, now=HOUR)
        self.assertEqual(ex.unit_price, "—")
        self.assertIn("No recent exchange price (last 24 h)", ex.message)
        self.assertIn("Exchange ↗", ex.message)


class CatalogueTests(unittest.TestCase):
    DATA = {"result": [
        {"id": "Currency", "entries": [{"id": "exalted", "text": "Exalted Orb"},
                                       {"id": "sep", "text": ""}]},
        {"id": "Runes", "entries": [{"id": "lesser-desert-rune", "text": "Lesser Desert Rune"}]},
        {"id": "Waystones", "entries": [{"id": "waystone-15", "text": "Waystone (Tier 15)"}]},
    ]}

    def test_names_outside_excluded_groups_are_exchange_items(self):
        cat = ExchangeCatalogue.from_data(self.DATA, ["Waystones"])
        match = cat.match("Lesser Desert Rune")
        self.assertEqual((match.id, match.known), ("", False))
        self.assertIsNone(cat.match("Waystone (Tier 15)"))   # trade-searched
        self.assertIsNone(cat.match("Ruby Ring"))
        self.assertEqual(cat.currencies, {"exalted": "Exalted Orb"})

    def test_unknown_id_gets_the_exchange_layout_with_a_message(self):
        from windhover.items import parse_item
        from windhover.ui.price_view import build_price_view
        text = ("Item Class: Socketable\nRarity: Currency\nLesser Desert Rune\n--------\n"
                "Stack Size: 3/10\n--------\nItem Level: 1\n")
        cat = ExchangeCatalogue.from_data(self.DATA, ["Waystones"])
        item = parse_item(text)
        view = build_price_view(item, cat.match(item.base_type))
        self.assertIsNotNone(view.exchange)
        self.assertFalse(view.exchange.known)
        self.assertIn("No exchange price known yet", view.exchange.message)
