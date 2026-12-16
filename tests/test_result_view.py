"""Results section content (ui/result_view.py, pure): result rows and the item tooltip,
from fake fetch data (tests/fixtures/pricing/trade_fetch.json) and real PoE2 fetches
(tests/fixtures/pricing/trade_fetch_poe2_rares.json, 2026-12-05)."""
import json
import unittest
from datetime import datetime, timezone

import tests
from windhover.pricing.trade import parse_fetch
from windhover.ui.result_view import clean_markup, result_rows, tooltip_view

NOW = datetime(2026, 12, 5, 0, 0, tzinfo=timezone.utc)


class ResultRowTests(unittest.TestCase):
    def test_rows_show_price_item_level_and_age_never_the_seller(self):
        data = json.loads((tests.FIXTURES / "pricing" / "trade_fetch.json").read_text(encoding="utf-8"))
        listings = parse_fetch(data)
        rows = result_rows(listings, NOW)
        self.assertEqual([(r.price, r.ilvl, r.age) for r in rows[:4]],
                         [("~2 ex", "79", "2 h"), ("3 ex", "81", "2 h"),
                          ("10 ex", "82", "1 d"), ("1 div", "80", "3 d")])
        self.assertEqual(rows[-1].price, "no price")
        for listing in listings:
            text = json.dumps(listing.item)
            self.assertNotIn("ExampleSeller", text)
            self.assertNotIn("ExampleChar", text)
            self.assertNotIn("league", listing.item)


class PriceOrderTests(unittest.TestCase):
    """v0.77.1: rows cheapest first by the app's converted price, ties in the site's order,
    prices without a rate (or no price) last."""

    def rows(self, *primaries):
        from windhover.pricing.trade import Listing
        from windhover.ui.result_view import ResultRow
        out = []
        for i, primary in enumerate(primaries):
            listing = Listing(f"l{i}", 1, "exalted", "~b/o", None, True, False, True, "",
                              "Ring", 80, None, False)
            out.append(ResultRow("1 ex", "80", "now", listing, primary=primary))
        return out

    def test_cheapest_first_ties_in_site_order_unknown_last(self):
        from windhover.ui.result_view import price_order, sort_order
        rows = self.rows(5.0, None, 2.0, 5.0, None, 1.0, 2.0)
        self.assertEqual(price_order(rows), [5, 2, 6, 0, 3, 1, 4])
        self.assertEqual(sort_order(rows, {}, "price"), [5, 2, 6, 0, 3, 1, 4])

    def test_the_sites_order_where_our_rates_differ(self):
        """The site sent 1 div before 300 ex (its own rates); with 1 div = 400 ex here the
        exalted listing is cheaper and comes first."""
        from windhover.ui.result_view import price_order
        rows = self.rows(400.0, 300.0)
        self.assertEqual(price_order(rows), [1, 0])

    def test_without_any_rate_the_site_order_stays(self):
        from windhover.ui.result_view import price_order
        self.assertEqual(price_order(self.rows(None, None, None)), [0, 1, 2])

    def test_the_build_sorts_keep_the_price_order_for_rows_without_a_value(self):
        from windhover.ui.result_view import BuildCell, sort_order
        rows = self.rows(3.0, 1.0, 2.0)
        cells = {"l0": BuildCell(dps=5.0)}
        self.assertEqual(sort_order(rows, cells, "dps"), [0, 1, 2])

    def test_the_tooltip_names_the_app(self):
        from windhover import APP_NAME
        from windhover.ui.result_view import PRICE_SORT_TIP
        self.assertEqual(PRICE_SORT_TIP.format(app=APP_NAME),
                         f"Sorted by {APP_NAME}'s exchange rates; the trade site may order "
                         "them differently.")


class TooltipTests(unittest.TestCase):
    def test_markup_is_cleaned(self):
        self.assertEqual(clean_markup("Legacy of [LegacyOfBasalt|Basalt]"), "Legacy of Basalt")
        self.assertEqual(clean_markup("Has 3 [Charm] Slots"), "Has 3 Charm Slots")

    def test_tooltip_parts(self):
        item = {
            "name": "Doom Visor", "typeLine": "Corsair Cap", "frameType": 2, "ilvl": 81,
            "properties": [{"name": "Helmet", "values": []},
                           {"name": "Evasion Rating", "values": [["412", 1]]}],
            "requirements": [{"name": "Level", "values": [["65", 0]], "displayMode": 0}],
            "implicitMods": [{"description": "Has 3 [Charm] Slots", "mods": [{}]}],
            "explicitMods": [{"description": "+87 to maximum [Life|Life]",
                              "mods": [{"tier": "P2"}]}],
            "corrupted": True,
        }
        v = tooltip_view(item)
        self.assertEqual((v.name, v.base, v.rarity), ("Doom Visor", "Corsair Cap", "Rare"))
        self.assertEqual((v.item_class, v.item_level), ("Helmet", 81))
        self.assertEqual([[(s.text, s.tone) for s in p] for p in v.properties],
                         [[("Evasion Rating: ", "label"), ("412", "augmented")]])
        self.assertEqual([(s.text, s.tone) for s in v.requirements],
                         [("Requires: ", "label"), ("Level ", "label"), ("65", "value")])
        self.assertEqual([[(l.text, l.kind, l.tier) for l in b] for b in v.blocks], [
            [("Has 3 Charm Slots", "implicit", "")],
            [("+87 to maximum Life", "explicit", "P2")],
        ])
        self.assertEqual(v.flags, ["Corrupted"])
        self.assertEqual(v.sockets, [])

    def test_flags_and_domain_mark_lines_in_the_explicit_list(self):
        """Either marker is enough; unknown domains stay explicit."""
        mods = [{"description": "a", "flags": {"crafted": True}},
                {"description": "b", "domain": "desecrated"},
                {"description": "c", "domain": "something-new"}, "d"]
        v = tooltip_view({"typeLine": "Ring", "explicitMods": mods})
        self.assertEqual([(l.kind, l.badge) for l in v.blocks[0]],
                         [("crafted", "crafted"), ("desecrated", "desecrated"),
                          ("explicit", ""), ("explicit", "")])


    def test_tiers_as_prefix_suffix_or_plain(self):
        mods = [{"description": "a", "mods": [{"tier": "P2"}, {"tier": "P1"}]},
                {"description": "b", "mods": [{"tier": "s3"}]},
                {"description": "c", "mods": [{"tier": "4"}]},
                {"description": "d", "mods": [{"tier": "P2"}, {"tier": "P2"}]}]
        v = tooltip_view({"typeLine": "Ring", "explicitMods": mods})
        # prefixes before suffixes (the game's order); lines without P/S keep their place
        self.assertEqual([l.tier for l in v.blocks[0]], ["P2/P1", "P2", "S3", "T4"])


class RealPoe2FetchTests(unittest.TestCase):
    """The real PoE2 fetch format (verified 2026-12-05 with 11 real rare listings; cleaned
    copies of four in trade_fetch_poe2_rares.json) and the site's own render of Viper Hold
    (screenshot by the user): line kinds from each line's flags/domain, the site's block
    order, Twice Corrupted instead of Corrupted, sockets with their socketed items."""

    @classmethod
    def setUpClass(cls):
        data = json.loads((tests.FIXTURES / "pricing" / "trade_fetch_poe2_rares.json")
                          .read_text(encoding="utf-8"))
        cls.listings = {l.item["name"]: l for l in parse_fetch(data)}

    def view(self, name):
        return tooltip_view(self.listings[name].item)

    def test_viper_hold_matches_the_sites_render(self):
        v = self.view("Viper Hold")
        self.assertEqual((v.name, v.base, v.rarity), ("Viper Hold", "Sirenscale Gloves", "Rare"))
        self.assertEqual((v.item_class, v.item_level), ("Gloves", 80))
        self.assertEqual(["".join(s.text for s in p) for p in v.properties],
                         ["Quality: +24%", "Energy Shield: 307"])
        self.assertEqual("".join(s.text for s in v.requirements), "Requires: Level 80, 89 Int")
        lines = [[(l.text, l.kind, l.tier, l.badge) for l in b] for b in v.blocks]
        self.assertEqual(lines, [
            [("11% reduced Attribute Requirements", "corruption", "", "")],
            [("20% increased Armour, Evasion and Energy Shield", "rune", "", ""),
             ("Can roll Marksman modifiers", "rune", "", ""),
             ("Bonded: +20 to maximum Life", "rune", "", ""),
             ("Bonded: +20 to maximum Mana", "rune", "", ""),
             ("Bonded: 20% increased Projectile Damage", "rune", "", "")],
            [("39% increased Projectile Speed", "fractured", "P1", "fractured"),
             ("+59 to maximum Energy Shield", "explicit", "P1", ""),
             ("99% increased Energy Shield", "desecrated", "P1", "desecrated"),
             ("+2 to Level of all Projectile Skills", "explicit", "S1", ""),
             ("17% increased Rarity of Items found", "crafted", "S1", "crafted"),
             ("28% increased Critical Damage Bonus", "crafted", "S2", "crafted")],
        ])
        self.assertEqual(v.flags, ["Twice Corrupted"])   # not also "Corrupted"; no "Fractured"

    def test_sockets_with_their_runes_own_icons(self):
        v = self.view("Viper Hold")
        self.assertEqual([(s.kind, s.filled_by) for s in v.sockets],
                         [("rune", "Kolr's Hunt"), ("rune", "Perfect Iron Rune")])
        for s in v.sockets:
            self.assertTrue(s.icon.startswith("https://web.poecdn.com/gen/image/"))
            self.assertNotIn("SocketFilled", s.icon)        # never GGG's socket artwork
        self.assertEqual(len(self.view("Agony Paw").sockets), 1)

    def test_parsed_item_keeps_only_what_the_tooltip_needs_of_socketed_items(self):
        item = self.listings["Viper Hold"].item
        self.assertTrue(item["doubleCorrupted"] and item["fractured"] and item["desecrated"])
        self.assertEqual(set(item["socketedItems"][0]),
                         {"socket", "name", "typeLine", "baseType", "icon", "frameType"})

    def test_other_real_listings(self):
        kinds = lambda name: {(l.kind, l.badge) for l in self.view(name).blocks[-1]}
        self.assertLessEqual({("crafted", "crafted"), ("desecrated", "desecrated")},
                             kinds("Damnation Fingers"))
        self.assertIn("desecrated", {k for k, _ in kinds("Hate Clutches")})
        agony = self.view("Agony Paw")
        self.assertEqual([l.kind for l in agony.blocks[0]], ["corruption"])   # corrupted item
        self.assertEqual(agony.flags, ["Corrupted"])
        for name in self.listings:   # no item-level Fractured / Desecrated flag at the bottom
            self.assertLessEqual(set(self.view(name).flags), {"Corrupted", "Twice Corrupted"})

    def test_enchant_is_the_corruption_enchant_only_on_a_corrupted_item_and_not_an_anoint(self):
        enchant = lambda text: {"description": text, "domain": "enchant"}
        kinds = lambda item: [l.kind for b in tooltip_view(item).blocks for l in b]
        anoint, corruption = enchant("Allocates Dominion"), enchant("+1 to Level of all Skills")
        self.assertEqual(kinds({"enchantMods": [anoint, corruption], "corrupted": True}),
                         ["enchant", "corruption"])
        self.assertEqual(kinds({"enchantMods": [anoint, corruption]}), ["enchant", "enchant"])

    def test_in_person_listings_are_marked(self):
        rows = result_rows(parse_fetch(json.loads(
            (tests.FIXTURES / "pricing" / "trade_fetch.json").read_text(encoding="utf-8"))), NOW)
        self.assertEqual([r.in_person for r in rows], [not r.listing.instant for r in rows])
        self.assertIn(False, [r.in_person for r in rows])   # the fixture has a fee listing
        self.assertIn(True, [r.in_person for r in rows])

    def test_icon_size_is_bounded(self):
        v = tooltip_view({"typeLine": "Chaos Orb", "frameType": 5, "w": 9, "h": "x"})
        self.assertEqual((v.icon, v.cells, v.rarity), ("", (4, 1), "Currency"))


class BudgetTextTests(unittest.TestCase):
    """The label next to Search (v0.23.0): the busiest window from half of its maximum,
    amber from 65 %, red with a countdown while held back or refused."""

    def view(self, kind, used, hits, period, hold=(0.0, None)):
        from windhover.pricing.ratelimit import Pacing, Usage
        from windhover.ui.result_view import budget_view
        return budget_view(Usage(kind, used, hits, period), hold, Pacing(), 8)

    def test_levels(self):
        self.assertEqual(self.view("search", 14, 30, 300).text, "")
        v = self.view("search", 15, 30, 300)
        self.assertEqual((v.text, v.level), ("15 of 30 searches in 5 min", "neutral"))
        v = self.view("search", 18, 30, 300, (2.0, "spacing"))
        self.assertEqual((v.text, v.level), ("18 of 30 searches in 5 min", "neutral"))
        v = self.view("search", 20, 30, 300)
        self.assertEqual((v.text, v.level), ("20 of 30 searches in 5 min", "amber"))
        v = self.view("fetch", 9, 12, 4)
        self.assertEqual((v.text, v.level), ("9 of 12 result fetches in 4 s", "amber"))
        v = self.view("search", 480, 600, 21600)
        self.assertEqual(v.text, "480 of 600 searches in 6 h")

    def test_held_back_and_refused_are_red_and_differ(self):
        v = self.view("search", 24, 30, 300, (41.2, "stop"))
        self.assertEqual((v.text, v.level),
                         ("Pausing to avoid a trade site lockout: next search in 42 s", "red"))
        v = self.view("search", 3, 30, 300, (300, "restricted"))
        self.assertEqual((v.text, v.level),
                         ("Rate-limited by the trade site: next search in 300 s", "red"))
        v = self.view("search", 3, 30, 300, (561, "unknown"))
        self.assertEqual(v.text, "The trade site refused our requests: next search in 561 s")
        # a short stop is waited out on the click: not red
        v = self.view("search", 4, 5, 10, (5.0, "stop"))
        self.assertEqual(v.level, "amber")


if __name__ == "__main__":
    unittest.main()
