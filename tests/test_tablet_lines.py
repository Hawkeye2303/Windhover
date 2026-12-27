"""Tablet lines and the trade site's stats (1.0.15.31): the Expedition tablet's logbook mod,
a line whose spaces aren't ordinary ones, and a stat the downloaded list doesn't have."""
import json
import unittest

import tests
from windhover.items import parse_item
from windhover.items.parser import plain_spaces
from windhover.pricing.query_builder import build_query
from windhover.pricing.stat_match import TradeStats
from windhover.ui.price_view import NO_MATCH, NOT_LISTED_NOW, build_price_view

SUBSET = tests.FIXTURES / "pricing" / "trade_stats_subset.json"
STATS = TradeStats.from_file(SUBSET)
LOGBOOKS = "increased Quantity of Expedition Logbooks dropped by Runic Monsters in Map"
LOGBOOK_ID = "explicit.stat_1083387327"


def tablet(line, header='{ Suffix Modifier "of Knowledge" (Tier: 1) }'):
    return parse_item(
        "Item Class: Tablet\nRarity: Magic\nExpedition Tablet of Knowledge\n--------\n"
        "Item Level: 81\n--------\n{ Implicit Modifier }\n"
        "Adds a Kalguuran Expedition to a Map\n10 uses remaining\n--------\n"
        f"{header}\n{line}\n--------\n"
        "Can be used in a personal Map Device to add modifiers to a Map.\n")


def mod_row(line, stats=STATS, **kw):
    return next(r for r in build_price_view(tablet(line, **kw), None, stats).rows
                if r.section == "Mods")


def without(*ids):
    """The stat list as if the site didn't list these stats."""
    data = json.loads(SUBSET.read_text(encoding="utf-8"))
    for group in data["result"]:
        group["entries"] = [e for e in group["entries"] if e["id"] not in ids]
    return TradeStats.from_data(data)


class LogbookTests(unittest.TestCase):
    def test_the_lowest_and_the_highest_roll_match(self):
        for roll, low in ((15, 13), (25, 22)):
            for line in (f"{roll}(15-25)% {LOGBOOKS}", f"{roll}% {LOGBOOKS}"):   # game, site
                row = mod_row(line)
                self.assertEqual((row.stat_id, row.value, row.min, row.enabled),
                                 (LOGBOOK_ID, roll, low, True), line)

    def test_the_exact_query(self):
        item = tablet(f"25(15-25)% {LOGBOOKS}")
        query = build_query(item, build_price_view(item, None, STATS), STATS.rules).to_json()
        self.assertEqual(query["query"]["type"], "Expedition Tablet")
        self.assertIn({"id": LOGBOOK_ID, "disabled": False, "value": {"min": 22}},
                      query["query"]["stats"][0]["filters"])


class SpaceTests(unittest.TestCase):
    ODD = {"non-breaking": " in\u00a0Map", "narrow": " in\u202fMap", "two": "  in Map",
           "a tab": "\tin Map", "zero-width": " in \u200bMap", "soft hyphen": " in Ma\u00adp"}

    def test_a_line_that_only_looks_the_same_matches(self):
        for name, end in self.ODD.items():
            row = mod_row("25(15-25)% " + LOGBOOKS.removesuffix(" in Map") + end)
            self.assertEqual((row.stat_id, row.enabled), (LOGBOOK_ID, True), name)
            self.assertEqual(row.text, "25% " + LOGBOOKS, name)

    def test_other_lines_and_the_header_too(self):
        row = mod_row("Map has 84(70-100)% increased chance to\u00a0contain  Shrines",
                      header='{\u00a0Suffix Modifier "of\u00a0Shrines" (Tier:\u00a01) }')
        self.assertEqual((row.stat_id, row.tiers), ("explicit.stat_689816330", ("S1",)))

    def test_the_sites_list_is_read_the_same_way(self):
        stats = TradeStats.from_data({"result": [{"id": "explicit", "label": "", "entries": [
            {"id": "explicit.stat_1", "text": "#%\u00a0increased  Test in Map"}]}]})
        self.assertEqual(stats.match("#% increased Test in Map", "suffix", "Tablet", (5,)).id,
                         "explicit.stat_1")

    def test_ordinary_text_is_left_alone(self):
        for line in (LOGBOOKS, "Adds 19(12-19) to 22(22-32) Physical Damage — Unscalable Value",
                     "+13% to Chaos Resistance"):
            self.assertEqual(plain_spaces(line), line)

    def test_a_real_line_break_is_joined_only_to_a_stat_of_the_site(self):
        """Not joined before 1.0.16.44: now the mod's lines are one row when the site has
        them as one stat (the maintainer's rule), and rows of their own otherwise."""
        def found(*lines):
            return [r for r in build_price_view(tablet("\n".join(lines)), None, STATS).rows
                    if r.section == "Mods"]
        row, = found("25(15-25)% increased Quantity of Expedition Logbooks",
                     "dropped by Runic Monsters in Map")
        self.assertEqual((row.stat_id, row.value, row.enabled), (LOGBOOK_ID, 25, True))
        self.assertEqual([(r.note, r.enabled) for r in found(
            "25(15-25)% increased Quantity of Expedition Logbooks",
            "dropped by Somebody Else in Map")], [(NO_MATCH, False)] * 2)


class NotInTheListTests(unittest.TestCase):
    def test_a_stat_listings_showed_but_the_list_lacks_says_so(self):
        row = mod_row(f"25(15-25)% {LOGBOOKS}", stats=without(LOGBOOK_ID))
        self.assertEqual((row.stat_id, row.note, row.enabled, row.searchable),
                         (None, NOT_LISTED_NOW, False, False))
        self.assertFalse(row.can_match_by_hand)

    def test_an_unknown_line_still_says_no_match_known(self):
        row = mod_row("25(15-25)% increased Quantity of Something Unheard of in Map")
        self.assertEqual((row.note, row.enabled, row.can_match_by_hand), (NO_MATCH, False, True))


class ControlTests(unittest.TestCase):
    def test_a_tablet_that_already_worked(self):
        text = (tests.FIXTURES / "items" / "advanced" / "rare_expedition_tablet_vaal_relic.txt"
                ).read_text(encoding="utf-8")
        rows = build_price_view(parse_item(text), None, STATS).rows
        self.assertEqual([(r.text, r.stat_id) for r in rows if r.section == "Mods"], [
            ("Monsters have 14% increased Effectiveness", "explicit.stat_2065500219"),
            ("13% increased Experience gain in Map", "explicit.stat_57434274"),
            ("Expeditions contain 2 buried Strongboxes in Map", "explicit.stat_181823691"),
            ("Expeditions contain 1 Vaal Relic in Map", "explicit.stat_2852112245")])


if __name__ == "__main__":
    unittest.main()
