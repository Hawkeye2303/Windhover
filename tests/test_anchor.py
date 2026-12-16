"""Pricing when Divine Orbs barely trade (v0.25.1, Part D of 2026-12-07): an hour's prices
are measured in Divine Orb when it traded enough, else Exalted Orb, else Chaos Orb; values
are shown only in currencies with a reliable rate, and hours with different anchors are
combined only through a rate in the data. Synthetic digests; pure, no network."""
import json
import unittest
from datetime import datetime, timezone

import tests  # noqa: F401  (adds src/ to sys.path)
from windhover.pricing import money
from windhover.pricing.exchange_rates import ExchangeBook, describe
from windhover.pricing.prices import PriceResult, PricingConfig, parse_currency_exchange
from windhover.ui.price_view import ExchangeView, fill_exchange
from windhover.ui.result_view import converter, estimate_text, result_rows
from tests.test_exchange_rates import HOUR, NOW, market
from tests.test_money import listing

CONFIG = PricingConfig.from_file()
CX = "Metadata/Items/Currency/"
DIV, CHAOS, EX = CX + "CurrencyModValues", CX + "CurrencyRerollRare", CX + "CurrencyAddModToRare"
ALCH, ANNUL = CX + "CurrencyUpgradeToRare", CX + "CurrencyRemoveMod"
NAMES = {DIV: "Divine Orb", CHAOS: "Chaos Orb", EX: "Exalted Orb", ALCH: "Orb of Alchemy",
         ANNUL: "Orb of Annulment"}


def table(markets, hour=HOUR, anchors=CONFIG.cx_anchors):
    t = parse_currency_exchange({"markets": markets}, "Standard", DIV, NAMES, 5, anchors)
    t.etag, t.fetched_at = str(hour), hour + 3600
    return t


NORMAL = [market(DIV, EX, 50, 20_000), market(CHAOS, DIV, 1_000, 80), market(ALCH, EX, 300, 600)]
THIN_DIVINE = [market(DIV, EX, 2, 300), market(CHAOS, EX, 1_000, 4_000),
               market(ALCH, EX, 300, 600)]
NO_DIVINE = [market(CHAOS, EX, 1_000, 4_000), market(ALCH, EX, 300, 600),
             market(ANNUL, CHAOS, 50, 100)]
ONLY_EXALTED_DIVINE = [market(DIV, EX, 50, 20_000), market(CHAOS, EX, 1_000, 4_000)]
CHAOS_ONLY = [market(ALCH, CHAOS, 300, 150), market(ANNUL, CHAOS, 40, 400)]


class AnchorChoiceTests(unittest.TestCase):
    def test_the_problem_without_anchors(self):
        """Before v0.25.1 (Divine Orb only): an hour without a Divine Orb market priced
        nothing, so nothing could be shown or converted."""
        t = table(NO_DIVINE, anchors=())
        self.assertEqual((t.primary, list(t.prices)), ("Divine Orb", ["divine orb"]))  # itself
        self.assertIsNone(money.to_primary(5, "Exalted Orb", t))

    def test_normal_hour_stays_on_divine(self):
        t = table(NORMAL)
        self.assertEqual((t.primary, t.anchor_id), ("Divine Orb", DIV))
        self.assertEqual(money.anchor_note(t, CONFIG), "")
        self.assertEqual(money.show(1.5, t, CONFIG), "1.5 div")

    def test_no_divine_market_anchors_on_exalted(self):
        t = table(NO_DIVINE)
        self.assertEqual((t.primary, t.anchor_id), ("Exalted Orb", EX))
        self.assertEqual(t.rates["Chaos Orb"], 0.25)          # 4 ex per chaos
        self.assertAlmostEqual(t.get("Orb of Annulment").value, 8.0)   # one hop via chaos
        self.assertNotIn("Divine Orb", t.rates)               # never invented
        self.assertEqual(money.show(2, t, CONFIG), "2 ex")
        self.assertEqual(money.show(400, t, CONFIG), "100 c")  # never in divine
        self.assertEqual(money.anchor_note(t, CONFIG),
                         "No reliable Divine rate yet: shown in chaos and exalted")

    def test_a_thin_divine_market_is_not_an_anchor_nor_a_display_currency(self):
        t = table(THIN_DIVINE)
        self.assertEqual(t.primary, "Exalted Orb")
        self.assertIn("Divine Orb", t.rates)                  # the 2 trades are kept as data
        self.assertFalse(t.usable("Divine Orb"))              # but never used to show values
        self.assertEqual(money.show(600, t, CONFIG), "150 c")
        self.assertIn("No reliable Divine rate yet", money.anchor_note(t, CONFIG))

    def test_divine_traded_only_against_exalted_is_enough(self):
        t = table(ONLY_EXALTED_DIVINE)
        self.assertEqual(t.primary, "Divine Orb")
        self.assertAlmostEqual(t.rates["Chaos Orb"], 100.0)   # 400 ex per div, 4 ex per chaos
        self.assertEqual(money.anchor_note(t, CONFIG), "")

    def test_chaos_when_neither_divine_nor_exalted_trades(self):
        t = table(CHAOS_ONLY)
        self.assertEqual(t.primary, "Chaos Orb")
        self.assertEqual(money.show(10, t, CONFIG), "10 c")
        self.assertEqual(money.anchor_note(t, CONFIG), "No reliable Divine rate yet: shown in chaos")

    def test_an_empty_hour(self):
        t = table([])
        self.assertEqual((t.primary, list(t.prices)), ("Divine Orb", ["divine orb"]))

    @tests.needs_item_names
    def test_the_real_digest_keeps_divine_as_its_anchor(self):
        """With a normal economy the anchor is Divine Orb and no note is shown. (Until
        1.0.0.40 this compared every price with Divine Orb alone as the anchor; since
        1.0.0.42 the anchors are also the base currencies the markets are converted with,
        so prices depend on them: tests/test_exchange_median.py.)"""
        data = json.loads((tests.FIXTURES / "pricing" / "cx_digest_real.json")
                          .read_text(encoding="utf-8"))
        for league in sorted({m["league"] for m in data["markets"]}):
            new = parse_currency_exchange(data, league, CONFIG.cx_reference, CONFIG.cx_names,
                                          CONFIG.low_volume_units, CONFIG.cx_anchors)
            self.assertEqual((new.primary, new.anchor_id), ("Divine Orb", CONFIG.cx_reference),
                             league)
            self.assertEqual(money.anchor_note(new, CONFIG), "")


class TradeResultsTests(unittest.TestCase):
    def rows(self, t, *listings):
        return result_rows(listings, datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc),
                           converter(t, CONFIG, {}))

    def test_estimate_in_the_best_available_currency(self):
        t = table(NO_DIVINE)
        rows = self.rows(t, listing(200, "exalted"), listing(8, "chaos"), listing(12, "exalted"),
                         listing(1, "divine"))
        self.assertEqual([r.value for r in rows], ["50 c", "8 c", "3 c", ""])
        self.assertTrue(rows[3].no_rate)                       # no Divine rate at all
        text = estimate_text(rows, t, CONFIG)
        self.assertEqual(text, "Estimate 3–50 c · median 8 c · 3 listings "
                               "(1 without an exchange rate left out) · "
                               "few listings · No reliable Divine rate yet: shown in chaos and exalted")

    def test_a_listing_in_the_anchor_always_counts(self):
        for markets, currency in ((NO_DIVINE, "exalted"), (CHAOS_ONLY, "chaos"),
                                  (NORMAL, "divine")):
            t = table(markets)
            rows = self.rows(t, listing(3, currency))
            self.assertEqual(rows[0].primary, 3, currency)
            self.assertIn("1 listing", estimate_text(rows, t, CONFIG))


class MixedAnchorTests(unittest.TestCase):
    """An earlier hour measured in Divine Orb and the latest in Exalted Orb."""

    def test_exchange_price_from_an_earlier_hour_goes_through_a_real_rate(self):
        old = table(NORMAL + [market(ANNUL, DIV, 40, 2)], hour=HOUR - 3600)   # 0.05 div each
        latest = table(THIN_DIVINE)                    # Exalted anchor, thin divine 150 ex
        price = old.by_id[ANNUL]
        ex = ExchangeView(ANNUL, (10, 10))
        fill_exchange(ex, PriceResult(price, old, 3600, False), latest, CONFIG, NOW)
        # 0.05 div through the latest hour's own (thin) divine rate: 7.5 ex, shown in chaos
        self.assertEqual(ex.unit_price, "1.9 c")
        self.assertIn("No reliable Divine rate yet", ex.detail)

    def test_without_a_rate_the_earlier_hour_is_shown_on_its_own(self):
        old = table([market(ANNUL, DIV, 40, 20)], hour=HOUR - 3600)     # Divine anchor only
        latest = table(CHAOS_ONLY)                                      # Chaos, no divine/ex
        self.assertIsNone(money.rebase(1.0, old, latest))
        ex = ExchangeView(ANNUL, (1, 10))
        fill_exchange(ex, PriceResult(old.by_id[ANNUL], old, 3600, False), latest, CONFIG, NOW)
        self.assertEqual(ex.unit_price, "0.5 div")                     # in its own hour

    def test_the_book_rebases_or_leaves_hours_out(self):
        old = table(NORMAL + [market(ANNUL, DIV, 40, 2)], hour=HOUR - 3600)
        book = ExchangeBook([table(THIN_DIVINE), old], NAMES, 5, now=NOW)
        self.assertEqual(book.anchor_name, "Exalted Orb")
        self.assertEqual(book.left_out_hours, 0)
        self.assertAlmostEqual(book.items[ANNUL].price.value, 0.05 * 150)   # in exalted now
        self.assertNotIn(EX, [i.id for i in book.most_traded()])            # the anchor
        rate = book.rate(ANNUL, ALCH)        # no common market: from both values, labelled
        self.assertEqual(rate.kind, "values")
        self.assertIn("Exalted Orb value", describe(rate, book, NOW).source)
        unlinked = table([market(ANNUL, DIV, 40, 20)], hour=HOUR - 3600)
        book = ExchangeBook([table(CHAOS_ONLY), unlinked], NAMES, 5, now=NOW)
        self.assertEqual(book.left_out_hours, 1)
        self.assertAlmostEqual(book.items[ANNUL].price.value, 10.0)   # the latest hour's own


if __name__ == "__main__":
    unittest.main()
