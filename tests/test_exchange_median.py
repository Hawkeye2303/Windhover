"""The exchange price from every market of the hour (1.0.0.42, the maintainer's rule): each market
converted with the hour's base rates, the median weighted by the units of the item traded,
far-off markets named, markets without a base rate not counted. Synthetic digests; pure,
no network."""
import unittest

import tests  # noqa: F401  (adds src/ to sys.path)
from windhover.pricing import money
from windhover.pricing.exchange_rates import ExchangeBook, pair_notes
from windhover.pricing.prices import (PriceResult, PricingConfig, parse_currency_exchange,
                                      weighted_median)
from windhover.ui.price_view import ExchangeView, fill_exchange
from tests.test_exchange_rates import HOUR, NOW, market

CONFIG = PricingConfig.from_file()
CX = "Metadata/Items/Currency/"
DIV, CHAOS, EX = CX + "CurrencyModValues", CX + "CurrencyRerollRare", CX + "CurrencyAddModToRare"
ITEM, OTHER = CX + "CurrencyUpgradeToRare", CX + "CurrencyRemoveMod"
NAMES = {DIV: "Divine Orb", CHAOS: "Chaos Orb", EX: "Exalted Orb", ITEM: "Orb of Alchemy",
         OTHER: "Orb of Annulment"}
LABELS = dict(CONFIG.display)
BASES = [market(EX, DIV, 40_000, 100)]            # 400 ex per div


def table(markets):
    t = parse_currency_exchange({"markets": markets}, "Standard", DIV, NAMES, 5,
                                CONFIG.cx_anchors)
    t.etag, t.fetched_at = str(HOUR), HOUR + 3600
    return t


def in_ex(t, item_id):
    return t.by_id[item_id].value * t.rates["Exalted Orb"]


class MedianTests(unittest.TestCase):
    def test_weighted_median(self):
        self.assertEqual(weighted_median([(1.0, 2), (5.0, 300)]), 5.0)
        self.assertEqual(weighted_median([(1.0, 10), (3.0, 10)]), 2.0)   # an even split
        self.assertEqual(weighted_median([(1.0, 1), (2.0, 1), (9.0, 1)]), 2.0)
        self.assertIsNone(weighted_median([]))

    def test_two_at_one_divine_against_three_hundred_at_one_exalted(self):
        """The maintainer's example: the price is about 1 ex, not 1 div (it was 1 div until
        1.0.0.40: the market against Divine Orb alone decided)."""
        t = table(BASES + [market(ITEM, DIV, 2, 2), market(ITEM, EX, 300, 300)])
        self.assertAlmostEqual(in_ex(t, ITEM), 1.0)
        price = t.by_id[ITEM]
        self.assertEqual(price.volume_units, 302)                # the volume: every market
        self.assertFalse(price.low_volume)
        notes = pair_notes(price, NAMES, LABELS)
        self.assertIn("2 traded at 1 div ignored", notes)
        self.assertIn("median of 2 markets", notes)

    def test_one_market_only(self):
        t = table(BASES + [market(ITEM, EX, 50, 150)])
        self.assertAlmostEqual(in_ex(t, ITEM), 3.0)
        self.assertEqual(pair_notes(t.by_id[ITEM], NAMES, LABELS), [])

    def test_an_even_split_takes_the_middle(self):
        # 10 at 2 ex and 10 at 0.01 div (4 ex): the middle of the two, 3 ex
        t = table(BASES + [market(ITEM, EX, 10, 20), market(ITEM, DIV, 10, 0.1)])
        self.assertAlmostEqual(in_ex(t, ITEM), 3.0)

    def test_a_missing_base_rate_skips_the_market_and_says_so(self):
        # Chaos traded only against the item: no Chaos rate that hour
        t = table(BASES + [market(ITEM, EX, 100, 200), market(ITEM, CHAOS, 40, 4)])
        self.assertNotIn(CHAOS, {k for k, v in t.by_id.items() if not v.via} - {ITEM})
        self.assertAlmostEqual(in_ex(t, ITEM), 2.0)
        self.assertEqual(t.by_id[ITEM].volume_units, 140)
        notes = pair_notes(t.by_id[ITEM], NAMES, LABELS)
        self.assertIn("40 traded for Chaos Orb not counted (no rate for it that hour)", notes)
        # a market against another item (no base) is not counted either
        t = table(BASES + [market(ITEM, EX, 100, 200), market(ITEM, OTHER, 30, 3),
                           market(ITEM, CHAOS, 5, 1)])
        self.assertAlmostEqual(in_ex(t, ITEM), 2.0)
        self.assertIn("2 markets against other items not counted (no rate for them that hour)",
                      pair_notes(t.by_id[ITEM], NAMES, LABELS))

    def test_an_item_that_trades_only_against_divines(self):
        t = table(BASES + [market(ITEM, DIV, 20, 1)])          # 0.05 div each
        self.assertAlmostEqual(t.by_id[ITEM].value, 0.05)
        self.assertAlmostEqual(in_ex(t, ITEM), 20.0)

    def test_base_rates_come_from_their_own_markets(self):
        # Exalted from its Divine market; Chaos from its Divine and Exalted markets
        t = table(BASES + [market(CHAOS, DIV, 1_000, 10), market(CHAOS, EX, 10, 40)])
        self.assertAlmostEqual(t.rates["Exalted Orb"], 400.0)
        self.assertAlmostEqual(t.rates["Chaos Orb"], 100.0)    # 1,000 of 1,010 at 0.01 div

    def test_no_market_against_a_base_goes_through_the_busiest_item(self):
        t = table(BASES + [market(OTHER, EX, 10, 100), market(ITEM, OTHER, 50, 5)])
        price = t.by_id[ITEM]
        self.assertEqual(price.via, OTHER)
        self.assertAlmostEqual(in_ex(t, ITEM), 1.0)            # 0.1 Annulment at 10 ex
        self.assertEqual(pair_notes(price, NAMES, LABELS),
                         ["priced through Orb of Annulment: no trade against a base "
                          "currency that hour"])

    def test_the_range_leaves_far_off_markets_out(self):
        t = table(BASES + [market(ITEM, DIV, 2, 2, low=(1, 1), high=(1, 1)),
                           market(ITEM, EX, 300, 300, low=(2, 1), high=(1, 2))])
        price = t.by_id[ITEM]
        ex = t.rates["Exalted Orb"]
        self.assertAlmostEqual(price.low * ex, 0.5)
        self.assertAlmostEqual(price.high * ex, 2.0)            # not 1 div


class ShownTests(unittest.TestCase):
    def test_the_price_window_says_how_the_price_was_found(self):
        t = table(BASES + [market(ITEM, DIV, 2, 2), market(ITEM, EX, 300, 300)])
        ex = ExchangeView(ITEM, (1, 10))
        fill_exchange(ex, PriceResult(t.by_id[ITEM], t, 600, False), t, CONFIG, NOW)
        self.assertEqual(ex.unit_price, "1 ex")
        self.assertIn("302 traded in that hour", ex.detail)
        self.assertIn("2 traded at 1 div ignored", ex.detail)

    def test_the_exchange_book_and_the_display_unit_use_the_new_price(self):
        t = table(BASES + [market(ITEM, DIV, 2, 2), market(ITEM, EX, 300, 300)])
        book = ExchangeBook([t], NAMES, 5, now=NOW, reference=DIV)
        self.assertAlmostEqual(book.items[ITEM].price.value * 400, 1.0)
        self.assertEqual(money.show(t.by_id[ITEM].value, t, CONFIG), "1 ex")


if __name__ == "__main__":
    unittest.main()
