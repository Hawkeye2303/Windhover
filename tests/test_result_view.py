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

    def view(self, kind, used, hits, period, hold=(0.0, None), block_length=0.0):
        from windhover.pricing.ratelimit import Pacing, Usage
        from windhover.ui.result_view import budget_view
        return budget_view(Usage(kind, used, hits, period), hold, Pacing(), 8, block_length)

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
        """1.0.2.4: no number in the label: the one countdown is on the Search button."""
        import re
        from windhover.ui.result_view import PAUSE_TEXT, block_text
        v = self.view("search", 24, 30, 300, (41.2, "stop"))
        self.assertEqual((v.text, v.level, v.blocked), (PAUSE_TEXT, "red", True))
        self.assertAlmostEqual(v.wait, 41.2)
        v = self.view("search", 3, 30, 300, (300, "restricted"), 300)
        self.assertEqual((v.text, v.level, v.blocked), (block_text(300), "red", True))
        self.assertIn("will wait 5 minutes", v.text)
        # the friend's screen: 585 s left of a 600 s block, a 429 without rule headers
        v = self.view("search", 3, 30, 300, (585, "unknown"), 600)
        self.assertEqual(v.text, block_text(600))
        self.assertIn("will wait 10 minutes", v.text)
        for text in (PAUSE_TEXT, block_text(600)):
            self.assertIsNone(re.search(r"\d+ ?s\b|\d+:\d\d", text))   # no countdown
        # the last seconds of a block still hold Search (a click would wait them out)
        v = self.view("search", 3, 30, 300, (2.0, "restricted"), 600)
        self.assertTrue(v.blocked)
        # a short stop is waited out on the click: not red, not blocked
        v = self.view("search", 4, 5, 10, (5.0, "stop"))
        self.assertEqual((v.level, v.blocked), ("amber", False))

    def test_the_block_message_is_calm_and_names_no_tool(self):
        from windhover import APP_NAME
        from windhover.ui.result_view import block_text
        self.assertEqual(block_text(600),
                         f"The trade site is limiting requests right now. {APP_NAME} will "
                         "wait 10 minutes before searching again. Other trade tools running "
                         "at the same time share this limit. Your browser may still work.")
        for word in ("refused", "429", "banned", "Overlay", "Exiled"):
            self.assertNotIn(word, block_text(600))

    def window_view(self, used, hold=(0.0, None), usage=None):
        from windhover.pricing.ratelimit import Pacing, Usage
        from windhover.ui.result_view import budget_view
        return budget_view(usage, hold, Pacing(), 8, 0.0,
                           Usage("all", used, 30, 600), 25)

    def test_the_10_minute_count_is_shown_from_one_request(self):
        """1.0.2.8: every trade request in the last 10 minutes, the user's example wording;
        amber from 25 (where the spacing starts)."""
        self.assertEqual(self.window_view(0).text, "")
        v = self.window_view(1)
        self.assertEqual((v.text, v.level, v.blocked), ("1 of 30 requests in 10 min",
                                                        "neutral", False))
        v = self.window_view(12)
        self.assertEqual((v.text, v.level), ("12 of 30 requests in 10 min", "neutral"))
        v = self.window_view(25)
        self.assertEqual((v.text, v.level), ("25 of 30 requests in 10 min", "amber"))
        # a fuller per-rule window is shown instead; a less full one leaves the count
        from windhover.pricing.ratelimit import Usage
        v = self.window_view(12, usage=Usage("search", 22, 30, 300))
        self.assertEqual(v.text, "22 of 30 searches in 5 min")
        v = self.window_view(20, usage=Usage("search", 15, 30, 300))
        self.assertEqual(v.text, "20 of 30 requests in 10 min")

    def test_requests_from_other_tools_are_named_in_the_count(self):
        """1.0.2.9: the total, and how many of them came from elsewhere on the connection."""
        from windhover.pricing.ratelimit import Pacing, Usage
        from windhover.ui.result_view import SPACING_TEXT, budget_view
        window = Usage("all", 27, 30, 600, 8)
        v = budget_view(None, (0.0, None), Pacing(), 8, 0.0, window, 25)
        self.assertEqual((v.text, v.level),
                         ("27 of 30 requests in 10 min (8 from other tools)", "amber"))
        v = budget_view(None, (30.0, "spaced"), Pacing(), 8, 0.0, window, 25)
        self.assertEqual(v.text, SPACING_TEXT + " 27 of 30 requests in 10 min (8 from other "
                                                "tools).")
        v = budget_view(None, (0.0, None), Pacing(), 8, 0.0, Usage("all", 12, 30, 600), 25)
        self.assertEqual(v.text, "12 of 30 requests in 10 min")   # none from elsewhere

    def test_spacing_is_calm_amber_and_holds_search(self):
        """1.0.2.8: the user's line and the count; the countdown is on the button only."""
        import re
        from windhover import APP_NAME
        from windhover.ui.result_view import SPACING_TEXT
        self.assertEqual(SPACING_TEXT, f"{APP_NAME} is spacing out searches to stay well "
                                       "within the trade site's limits.")
        self.assertIsNone(re.search(r"\d", SPACING_TEXT))
        for reason in ("spaced", "window"):
            v = self.window_view(27, (35.0, reason))
            self.assertEqual((v.text, v.level, v.blocked),
                             (SPACING_TEXT + " 27 of 30 requests in 10 min.", "amber", True))
            self.assertAlmostEqual(v.wait, 35.0)
        for word in ("refused", "429", "banned", "limited", "Exiled"):
            self.assertNotIn(word, SPACING_TEXT)
        # the site's block still wins over our spacing
        from windhover.ui.result_view import block_text
        from windhover.pricing.ratelimit import Pacing, Usage
        from windhover.ui.result_view import budget_view
        v = budget_view(None, (500, "restricted"), Pacing(), 8, 600, Usage("all", 27, 30, 600), 25)
        self.assertEqual((v.text, v.level), (block_text(600), "red"))

    def test_on_standard_the_fullest_published_limit_is_shown(self):
        """1.0.7.1 Trade pacing: Standard shows the busiest published rule from its first
        request (the user's example "9 of 30 searches in 5 min"), never the 10-minute count;
        Careful as before."""
        from windhover.pricing.ratelimit import Pacing, Usage
        from windhover.ui.result_view import budget_view
        window = Usage("all", 18, 30, 600)

        def view(used, careful, hold=(0.0, None)):
            return budget_view(Usage("search", used, 30, 300), hold, Pacing(), 8, 0.0,
                               window, 25, careful)
        v = view(9, careful=False)
        self.assertEqual((v.text, v.level), ("9 of 30 searches in 5 min", "neutral"))
        self.assertEqual(view(1, careful=False).text, "1 of 30 searches in 5 min")
        self.assertEqual(view(0, careful=False).text, "")
        self.assertEqual(view(20, careful=False).level, "amber")     # from 65 %, as before
        self.assertEqual(view(9, careful=True).text, "18 of 30 requests in 10 min")
        # a window hold can't happen on Standard; if one were passed, it isn't worded
        v = view(9, careful=False, hold=(0.0, None))
        self.assertNotIn("10 min", v.text)

    def test_a_10_minute_unknown_block_on_standard_suggests_careful(self):
        """1.0.7.1: the user's sentence after the block's message, only on Standard, only
        for a block without rate-limit headers (unknown scope) of about 10 minutes."""
        from windhover.pricing.ratelimit import Pacing, RateLimited
        from windhover.ui.app import OverlayApp
        from windhover.ui.result_view import CAREFUL_HINT, block_text, budget_view
        self.assertEqual(CAREFUL_HINT,
                         "If this keeps happening, try Trade pacing: Careful in Settings.")
        self.assertEqual(block_text(600, True), block_text(600) + " " + CAREFUL_HINT)

        def text(careful, unknown, length):
            return budget_view(None, (length - 5, "unknown" if unknown else "restricted"),
                               Pacing(), 8, length, None, 25, careful, unknown).text
        self.assertTrue(text(False, True, 600).endswith(CAREFUL_HINT))
        for careful, unknown, length in ((True, True, 600), (False, False, 600),
                                         (False, True, 60)):
            self.assertNotIn(CAREFUL_HINT, text(careful, unknown, length))
        # the same in the other windows' messages (Find upgrades, loot mode, Load more)
        exc = RateLimited(590, restricted=True, unknown_scope=True, block_for=600,
                          standard=True)
        self.assertTrue(OverlayApp._problem_text(exc).endswith(CAREFUL_HINT))
        exc = RateLimited(590, restricted=True, unknown_scope=True, block_for=600)
        self.assertNotIn(CAREFUL_HINT, OverlayApp._problem_text(exc))

    def test_durations_and_the_buttons_countdown(self):
        from windhover.ui.result_view import countdown_text, duration_text
        self.assertEqual([duration_text(s) for s in (600, 60, 61, 45, 1, 0.2, 3600)],
                         ["10 minutes", "1 minute", "2 minutes", "45 seconds", "1 second",
                          "1 second", "60 minutes"])
        self.assertEqual([countdown_text(s) for s in (600, 585, 584.2, 60, 59.1, 59, 5, 0)],
                         ["Wait 10:00", "Wait 9:45", "Wait 9:45", "Wait 1:00", "Wait 1:00",
                          "Wait 59 s", "Wait 5 s", "Wait 0 s"])


if __name__ == "__main__":
    unittest.main()
