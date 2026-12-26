"""Listings that reach the search's numbers only with their own runes (1.0.15.36,
ui/rune_listings.py): left out of the estimate. Made-up listings; the numbers follow the game's
calculation, round((base + flat) x (1 + increased) x (1 + quality)). The window's part:
tests/test_ui.py PriceResultsTests."""
import unittest
from datetime import datetime, timezone

import tests  # noqa: F401  (adds src/ to sys.path)
from tests.test_money import CONFIG, RATES
from tests.test_pseudo_totals import LIFE, STATS, price_view
from tests.test_without_runes import GAUNTLETS, MACE, gloves
from windhover.pricing.trade import parse_listing
from windhover.ui.result_view import converter, estimate_text, result_rows
from windhover.ui.rune_listings import Limit, limits, only_with_runes

NOW = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)
INCREASED = "20% increased [Armour|Armour], [Evasion|Evasion] and [EnergyShield|Energy Shield]"
ARMOUR = Limit("def:ar", "Armour", 229, None)


def entry(id_, price, properties, mods=(), runes=(), base="Massive Mitts", kind="Gloves",
          quality=20, **item):
    """One listing as the trade site sends it (a fetch answer's entry)."""
    props = [{"name": kind, "values": [], "displayMode": 0, "type": 109}]
    if quality:
        props.append({"name": "[Quality]", "values": [[f"+{quality}%", 1]], "displayMode": 0,
                      "type": 6})
    props += [{"name": name, "values": [[value, code]], "displayMode": 0}
              for name, value, code in properties]
    return {"id": id_, "listing": {"indexed": "2026-12-26T10:00:00Z", "fee": 1,
                                   "account": {"name": "ExampleSeller#0001"},
                                   "price": {"type": "~b/o", "amount": price,
                                             "currency": "chaos"}},
            "item": {"name": "Test Coil", "typeLine": base, "baseType": base, "rarity": "Rare",
                     "frameType": 2, "ilvl": 80, "identified": True, "properties": props,
                     "explicitMods": [{"description": m, "domain": "explicit",
                                       "mods": [{"name": "Test", "tier": "P1"}]} for m in mods],
                     "runeMods": [{"description": r, "domain": "rune"} for r in runes], **item}}


def mitts(id_, price, armour, runes=(), **item):
    return entry(id_, price, [("[Armour]", str(armour), 1)], ["70% increased [Armour]"], runes,
                 **item)


def strong(id_, price):   # 125 x 1.7 x 1.2, with the rune x 1.9 x 1.2
    return mitts(id_, price, 285, [INCREASED])


def weak(id_, price):     # 110 x 1.9 x 1.2 = 251; without its rune x 1.7 x 1.2 = 224
    return mitts(id_, price, 251, [INCREASED])


def plain(id_, price):
    return mitts(id_, price, 255)


def rows(entries, wanted):
    return result_rows([parse_listing(e) for e in entries], NOW, converter(RATES, CONFIG, {}),
                       lambda listing: only_with_runes(listing.item, wanted, STATS))


class LimitTests(unittest.TestCase):
    def test_the_ticked_rows_only_while_the_switch_is_shown_and_off(self):
        view = price_view(GAUNTLETS, runes=False)
        self.assertEqual(limits(view), (ARMOUR,))
        view.set_runes(True)
        self.assertEqual(limits(view), ())
        self.assertEqual(limits(price_view(gloves(["Armour: 255 (augmented)"],
                                                  "70(68-79)% increased Armour"),
                                           runes=False)), ())
        self.assertEqual(limits(price_view(GAUNTLETS)), ())   # a new check: runes counted
        self.assertEqual(limits(None), ())
        view = price_view(MACE, runes=False)   # Total DPS is ticked, Physical DPS isn't
        self.assertEqual([(limit.key, limit.min) for limit in limits(view)], [("dps:dps", 35.8)])
        next(r for r in view.rows if r.key == "dps:dps").enabled = False
        self.assertEqual(limits(view), ())


class ListingTests(unittest.TestCase):
    def check(self, raw, *wanted):
        return only_with_runes(parse_listing(raw).item, wanted or (ARMOUR,), STATS)

    def test_with_and_without_its_rune(self):
        self.assertEqual(self.check(strong("a", 1)), "")
        self.assertEqual(self.check(plain("a", 1)), "")
        self.assertEqual(self.check(weak("a", 1)),
                         "Armour: 224 without runes, 251 with them (min 229)")
        self.assertEqual(self.check(weak("a", 1), Limit("def:ar", "Armour", 220, None)), "")

    def test_compared_at_the_maximum_quality(self):
        raw = mitts("a", 1, 209, [INCREASED], quality=0)   # 110 x 1.9; x 1.7 = 187
        self.assertEqual(self.check(raw),
                         "Armour: 224 at Q20 without runes, 251 at Q20 with them (min 229)")

    def test_a_maximum_kept_only_with_its_rune(self):
        lowering = "20% reduced [Armour|Armour], [Evasion|Evasion] and [EnergyShield|Energy Shield]"
        raw = mitts("a", 1, 252, [lowering])   # 140 x 1.5 x 1.2; without it x 1.7 = 286
        self.assertEqual(self.check(raw, Limit("def:ar", "Armour", None, 260)),
                         "Armour: 286 without runes, 252 with them (max 260)")

    def test_a_defence_only_the_rune_gives(self):
        raw = entry("a", 1, [("[Armour]", "255", 1), ("[Evasion|Evasion Rating]", "36", 1)],
                    ["70% increased [Armour]"], ["+30 to [Evasion|Evasion Rating]"])
        self.assertEqual(self.check(raw, Limit("def:ev", "Evasion Rating", 20, None)),
                         "Evasion Rating: 0 without runes, 36 with them (min 20)")

    def test_damage(self):
        raw = entry("a", 1, [("[Physical] Damage", "10-14", 0), ("[Fire] Damage", "11-17", 4),
                             ("Attacks per Second", "1.45", 0)], (),
                    ["Adds 11 to 17 [Fire] Damage"], base="Wooden Club", kind="One Hand Mace")
        self.assertEqual(self.check(raw, Limit("dps:dps", "Total DPS", 35.8, None)),
                         "Total DPS: 17.4 without runes, 37.7 with them (min 35.8)")
        self.assertEqual(self.check(raw, Limit("dps:pdps", "Physical DPS", 35.8, None)), "")

    def test_a_total_with_a_strength_rune(self):
        raw = entry("a", 1, [("[Armour]", "120", 0)], ["+68 to maximum Life"],
                    ["+12 to [Strength|Strength]"])
        self.assertEqual(self.check(raw, Limit(f"pseudo:{LIFE}", "total maximum Life", 80, None)),
                         "total maximum Life: 68 without runes, 92 with them (min 80)")

    def test_what_isnt_certain_is_a_normal_listing(self):
        odd = [mitts("a", 1, 7, [INCREASED, "+50 to [Armour]"]),        # doesn't fit its lines
               dict(weak("a", 1), item=dict(weak("a", 1)["item"], extended={"ar": 400})),
               dict(weak("a", 1), item=dict(weak("a", 1)["item"], identified=False)),
               dict(weak("a", 1), item={"runeMods": [{"description": INCREASED}]})]
        for raw in odd:
            self.assertEqual(self.check(raw), "", raw["item"])
        self.assertEqual(only_with_runes(None, (ARMOUR,), STATS), "")
        self.assertEqual(only_with_runes(weak("a", 1)["item"], (ARMOUR,), None), "")

    def test_the_sites_own_figure_says_how_it_compares(self):
        raw = mitts("a", 1, 236, [INCREASED], quality=0, corrupted=True, extended={"ar": 236})
        self.assertEqual(self.check(raw),   # as shown, not at 20 %: 124 x 1.9, x 1.7 = 211
                         "Armour: 211 without runes, 236 with them (min 229)")


class EstimateTests(unittest.TestCase):
    def test_they_are_left_out_and_counted(self):
        listings = [weak("w1", 1), weak("w2", 2), weak("w3", 2)] + [
            strong(f"s{i}", 5 + i) for i in range(4)] + [plain(f"p{i}", 6 + i) for i in range(3)]
        shown = rows(listings, (ARMOUR,))
        self.assertEqual([bool(r.with_rune) for r in shown], [True] * 3 + [False] * 7)
        self.assertEqual(estimate_text(shown, RATES, CONFIG),
                         "Estimate 5–8 c · median 7 c · 7 of 10 listings, 3 only with their rune")
        self.assertEqual(estimate_text(rows(listings, ()), RATES, CONFIG),
                         "Estimate 1–8 c · median 6 c · 10 listings")

    def test_few_left_and_none_left(self):
        self.assertEqual(estimate_text(rows([weak("w", 1), plain("p", 5), plain("q", 6)],
                                            (ARMOUR,)), RATES, CONFIG),
                         "Estimate 5–6 c · median 5.5 c · 2 of 3 listings, 1 only with its rune "
                         "· few listings")
        self.assertEqual(estimate_text(rows([weak("v", 1), weak("w", 1)], (ARMOUR,)), RATES,
                                       CONFIG),
                         "No estimate: 0 of 2 listings, 2 only with their rune · few listings")


if __name__ == "__main__":
    unittest.main()
