"""pricing/exchange_rates.py: rates between two Currency Exchange items for the exchange
window (CLAUDE.md section 4f), and the PriceCache parts it uses (never downloading)."""
import itertools
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

import tests  # noqa: F401  (adds src/ to sys.path)
from windhover.pricing.exchange_rates import ExchangeBook, amount, describe, hour_text
from windhover.pricing.prices import (CX_TABLE, PriceCache, PricingConfig,
                                         parse_currency_exchange)
from tests.pricing_fakes import UA, FakeTransport, fixture, ok

CX = "Metadata/Items/Currency/"
DIV, CHAOS, EX = CX + "CurrencyModValues", CX + "CurrencyRerollRare", CX + "CurrencyAddModToRare"
ANNUL, OMEN, RUNE = CX + "CurrencyRemoveMod", CX + "OmenTest", CX + "RuneTest"
OLD, ANCIENT, NONAME = CX + "OldOrb", CX + "AncientOrb", CX + "NoName"
NAMES = {DIV: "Divine Orb", CHAOS: "Chaos Orb", EX: "Exalted Orb", ANNUL: "Orb of Annulment",
         OMEN: "Omen of Testing", RUNE: "Test Rune", OLD: "Old Orb", ANCIENT: "Ancient Orb"}
HOUR = 1_796_558_400        # start of the latest complete hour in these tests
NOW = HOUR + 3600 + 600     # ten minutes after it ended


def market(a, b, va, vb, low=None, high=None, league="Standard"):
    """va of a traded for vb of b; low/high = (a, b) amounts of the extreme trade ratios."""
    low, high = low or (va, vb), high or (va, vb)
    return {"league": league, "market_pair": [a, b], "volume_traded": {a: va, b: vb},
            "lowest_ratio": {a: low[0], b: low[1]}, "highest_ratio": {a: high[0], b: high[1]}}


def table(markets, hour=HOUR, names=NAMES):
    t = parse_currency_exchange({"markets": markets}, "Standard", DIV, names, 5)
    t.etag, t.fetched_at = str(hour), hour + 3600
    return t


def latest():
    return table([
        market(CHAOS, DIV, 100, 10, low=(12, 1), high=(9, 1)),   # 1 div = 10 c (9-12)
        market(EX, DIV, 4000, 10, low=(420, 1), high=(380, 1)),  # 1 div = 400 ex
        market(ANNUL, CHAOS, 30, 120),                           # 1 annul = 4 c
        market(OMEN, CHAOS, 2, 60),                              # 1 omen = 30 c, thin
        market(OMEN, DIV, 1, 1),                                 # a second, smaller bridge
        market(RUNE, EX, 50, 500),                               # 1 rune = 10 ex
        market(EX, CHAOS, 4000, 100),                            # 1 c = 40 ex
        market(NONAME, DIV, 10, 1),                              # no name: never shown
    ])


def book(*extra, now=NOW):
    return ExchangeBook([latest(), *extra], NAMES, 5, now=now, reference=DIV)


class RateTests(unittest.TestCase):
    def test_direct_market(self):
        r = book().rate(DIV, EX)
        self.assertEqual((r.kind, r.via, r.hour), ("direct", None, HOUR))
        self.assertAlmostEqual(r.typical, 400)
        self.assertEqual((round(r.low), round(r.high)), (380, 420))
        self.assertEqual((r.legs[0].have_units, r.legs[0].want_units), (10, 4000))
        self.assertFalse(r.thin)

    def test_implied_through_the_common_currency(self):
        r = book().rate(ANNUL, EX)       # no annul/ex market; both traded against chaos
        self.assertEqual((r.kind, r.via), ("implied", CHAOS))
        self.assertAlmostEqual(r.typical, 4 * 40)
        self.assertEqual(len(r.legs), 2)

    def test_the_busiest_bridge_is_used(self):
        r = book().rate(OMEN, EX)        # chaos (6 div traded on the smaller leg) beats div (1)
        self.assertEqual(r.via, CHAOS)
        self.assertTrue(r.thin)          # only 2 omens traded

    def test_implied_from_values_without_any_common_market(self):
        r = book().rate(RUNE, ANNUL)     # rune only against ex, annul only against chaos
        self.assertEqual(r.kind, "values")
        self.assertAlmostEqual(r.typical, (10 / 400) / (4 / 10))

    def test_same_or_unknown_items(self):
        b = book()
        self.assertIsNone(b.rate(DIV, DIV))
        self.assertIsNone(b.rate(DIV, NONAME))   # no name: not offered
        self.assertNotIn(NONAME, b.items)

    def test_newest_hour_wins_and_older_hours_fill_in(self):
        older = table([market(EX, DIV, 3000, 10), market(OLD, DIV, 20, 2)], hour=HOUR - 3 * 3600)
        b = book(older)
        self.assertAlmostEqual(b.rate(DIV, EX).typical, 400)    # the latest hour's market
        r = b.rate(OLD, DIV)
        self.assertEqual((r.kind, r.hour), ("direct", HOUR - 3 * 3600))
        self.assertEqual(b.items[OLD].hour, HOUR - 3 * 3600)

    def test_items_without_a_price_in_the_last_24_hours_are_skipped(self):
        ancient = table([market(ANCIENT, DIV, 20, 2)], hour=HOUR - 30 * 3600)
        b = book(ancient)
        self.assertNotIn(ANCIENT, b.items)
        self.assertIsNone(b.find("Ancient Orb"))


class ListTests(unittest.TestCase):
    def test_most_traded_leaves_out_divine_and_pins(self):
        b = book()
        names = [i.name for i in b.most_traded()]
        self.assertNotIn("Divine Orb", names)
        self.assertEqual(names[:2], ["Chaos Orb", "Exalted Orb"])   # 38 div, 21 div traded
        self.assertNotIn("Chaos Orb", [i.name for i in b.most_traded(skip=[CHAOS])])
        self.assertEqual(len(b.most_traded(2)), 2)

    def test_most_traded_is_by_value_not_by_count(self):
        """The heading says "Most traded by value" (v0.38.2): far more Exalted Orbs
        change hands than Chaos Orbs, but the Chaos Orbs are worth more."""
        items = {i.name: i for i in book().most_traded()}
        chaos, ex = items["Chaos Orb"], items["Exalted Orb"]
        self.assertGreater(ex.price.volume_units, chaos.price.volume_units)
        self.assertGreater(chaos.traded_value, ex.traded_value)
        self.assertEqual([i.name for i in book().most_traded()][:2], ["Chaos Orb", "Exalted Orb"])

    def test_suggestions_need_every_word_and_put_prefixes_first(self):
        b = book()
        self.assertEqual([i.name for i in b.suggest("of ann")], ["Orb of Annulment"])
        names = [i.name for i in b.suggest("orb")]
        self.assertEqual(set(names), {"Orb of Annulment", "Chaos Orb", "Exalted Orb",
                                      "Divine Orb"})
        self.assertEqual(names[0], "Orb of Annulment")   # starts with the text
        self.assertEqual(b.suggest("   "), [])
        self.assertEqual(b.find(" chaos orb "), b.items[CHAOS])


class TextTests(unittest.TestCase):
    def test_direct_text_labels_completed_trades_and_sides(self):
        b = book()
        t = describe(b.rate(DIV, CHAOS), b, NOW)
        self.assertEqual(t.headline, "1 Divine Orb = 10 Chaos Orb")
        self.assertEqual(t.inverse, "1 Chaos Orb = 0.1 Divine Orb")
        self.assertIn("not live offers", t.range_title)
        self.assertEqual(t.range_lines, (
            "low end 9 Chaos Orb per Divine Orb · best for sellers of Chaos Orb",
            "high end 12 Chaos Orb per Divine Orb · best for buyers of Chaos Orb (your side)"))
        self.assertEqual(t.source, "Direct market")
        self.assertEqual(t.volume, "Traded: 10 Divine Orb for 100 Chaos Orb")
        self.assertTrue(t.age.startswith("From the hour "))
        self.assertTrue(t.age.endswith("10 min ago"))

    def test_the_other_direction_keeps_numbers_above_one(self):
        b = book()
        t = describe(b.rate(CHAOS, DIV), b, NOW)
        self.assertEqual(t.headline, "10 Chaos Orb = 1 Divine Orb")
        self.assertEqual(t.range_lines, (
            "low end 9 Chaos Orb per Divine Orb · best for buyers of Divine Orb (your side)",
            "high end 12 Chaos Orb per Divine Orb · best for sellers of Divine Orb"))

    def test_implied_rates_say_so(self):
        b = book()
        t = describe(b.rate(ANNUL, EX), b, NOW)
        self.assertTrue(t.source.startswith("IMPLIED via Chaos Orb"))
        self.assertTrue(t.range_title.startswith("Implied range"))
        self.assertIn("Chaos Orb", t.volume)
        t = describe(b.rate(RUNE, ANNUL), b, NOW)
        self.assertTrue(t.source.startswith("IMPLIED from each item's Divine Orb value"))
        t = describe(b.rate(OMEN, CHAOS), b, NOW)
        self.assertTrue(t.volume.endswith("thin market"))

    def test_amounts(self):
        self.assertEqual([amount(v) for v in (162105, 432.4, 40.8, 10.0, 3.25, 1.0, 0.0026,
                                              0.25, 9.66e-06)],
                         ["162,105", "432", "40.8", "10", "3.25", "1", "0.0026", "0.25",
                          "0.0000097"])
        self.assertTrue(hour_text(HOUR, HOUR + 4 * 3600).endswith("3 h ago"))


class RealDigestTests(unittest.TestCase):
    def test_the_real_digest_gives_markets_and_rates(self):
        raw = fixture("cx_digest_real.json")
        league = raw["markets"][0]["league"]
        names = {m["market_pair"][0]: f"Item {i}" for i, m in enumerate(raw["markets"])}
        names.update({m["market_pair"][1]: f"Other {i}" for i, m in enumerate(raw["markets"])})
        names[DIV] = "Divine Orb"
        t = parse_currency_exchange(raw, league, DIV, names, 5)
        t.etag = str(HOUR)
        self.assertTrue(t.markets)
        a = raw["markets"][0]["market_pair"]
        if raw["markets"][0]["league"] == league and all(raw["markets"][0]["volume_traded"].values()):
            vx, vy, low, high = t.markets[a[0]][a[1]]
            self.assertEqual(vx, raw["markets"][0]["volume_traded"][a[0]])
            self.assertLessEqual(low, high)


class CacheTests(unittest.TestCase):
    """The exchange window uses only what's saved besides the latest hour: never downloads."""

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.dir = Path(self._dir.name)
        self.config = PricingConfig.from_file()

    def cache(self, transport, now=NOW):
        ticks = itertools.count(0, 10)   # the limiter's clock moves on (one download / 2 s)
        return PriceCache(self.config, transport, lambda: UA, cache_dir=self.dir,
                          clock=lambda: now, sleep=lambda s: None,
                          monotonic=lambda: float(next(ticks)))

    def test_saved_copies_are_read_without_requests(self):
        digest = {"next_change_id": 0, "markets": [market(CHAOS, DIV, 100, 10)]}
        first = self.cache(FakeTransport(ok(digest), ok(digest)))
        first.table("Standard", CX_TABLE)
        first.config = replace(self.config, lookback_hours=2)
        first.exchange_price(CX + "NotTraded", "Standard")   # looks back: saves one past hour
        offline = self.cache(FakeTransport())                # any request would fail the test
        self.assertIsNotNone(offline.cached_table("Standard"))
        hours = offline.saved_hours("Standard")   # the latest hour is kept too (v0.25.2)
        self.assertEqual([h.etag for h in hours], [str(HOUR), str(HOUR - 3600)])
        self.assertIn(CHAOS, hours[1].markets)
        self.assertIsNone(offline.cached_table("Hardcore"))
        self.assertEqual(offline.saved_hours("Hardcore"), [])

    def test_old_saved_hours_are_left_out(self):
        digest = {"next_change_id": 0, "markets": [market(CHAOS, DIV, 100, 10)]}
        first = self.cache(FakeTransport(ok(digest), ok(digest)))
        first.table("Standard", CX_TABLE)
        first.config = replace(self.config, lookback_hours=2)
        first.exchange_price(CX + "NotTraded", "Standard")
        later = self.cache(FakeTransport(), now=NOW + 30 * 3600)
        self.assertEqual(later.saved_hours("Standard"), [])
        self.assertIsNone(later.cached_table("Standard"))


if __name__ == "__main__":
    unittest.main()
