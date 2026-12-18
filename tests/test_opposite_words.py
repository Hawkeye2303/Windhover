"""1.0.6.6: lines the game words the other way than the trade site (the user's corrupted
Constricting Command: "Require 4 fewer enemies to be Surrounded" was "no match known"; the
site lists only "Require # additional enemies to be Surrounded", searched with max -4).

The word pairs are data (data/trade_matching.json "negate" and "opposite_exact"). A swapped
text is used only when the line matches nothing as written and the site lists exactly the
swapped text; the value is negated and the bounds turned round (the same search as before
for 'reduced' lines). 1.0.6.7: the row keeps the item's own words, with a grey note under
them in the site's wording ("searched as: −4 additional enemies to be Surrounded"). The helmet's copy is
`tests/fixtures/items/from_tooltip/constricting_command_corrupted.txt`, **rebuilt from a
screenshot, not a real copy**. Stat ids and texts are the trade site's (its list of
2026-12-13)."""
import json
import unittest

import tests
from tests.test_ui import UiTestCase
from windhover.items import parse_item
from windhover.pricing.query_builder import build_query
from windhover.pricing.stat_match import MatchingRules, TradeStats
from windhover.pricing.trade import TradeConfig
from windhover.ui.price_view import NO_MATCH, build_price_view

RULES = MatchingRules.from_file()
CONFIG = TradeConfig.from_file()
SURROUNDED = "explicit.stat_2267564181"
ATTACK_SPEED = "explicit.stat_681332047"
CHILL = "explicit.stat_1874553720"
GAIN_MANA = "explicit.stat_1368271171"
STATS = TradeStats.from_data({"result": [{"id": "explicit", "label": "Explicit", "entries": [
    {"id": SURROUNDED, "text": "Require # additional enemies to be Surrounded",
     "type": "explicit"},
    {"id": ATTACK_SPEED, "text": "#% increased Attack Speed", "type": "explicit"},
    {"id": CHILL, "text": "#% reduced Chill Duration on you", "type": "explicit"},
    {"id": GAIN_MANA, "text": "Gain # Mana per enemy killed", "type": "explicit"},
]}]}, RULES)
HELMET = tests.FIXTURES / "items" / "from_tooltip" / "constricting_command_corrupted.txt"


def helmet():
    return parse_item(HELMET.read_text(encoding="utf-8"))


def magic_ring(line):
    """A made-up magic ring with one line (the parser's advanced-copy form)."""
    return parse_item("Item Class: Rings\nRarity: Magic\nRuby Ring of Testing\n--------\n"
                      "Item Level: 80\n--------\n{ Suffix Modifier \"of Testing\" (Tier: 1) }\n"
                      f"{line}\n")


def only_row(view):
    rows = [r for r in view.rows if r.section != "Pseudo"]
    assert len(rows) == 1, [r.text for r in rows]
    return rows[0]


def sent_stats(item, view):
    q = build_query(item, view, RULES)
    q.validate(CONFIG)
    return [f for g in q.to_json()["query"].get("stats", []) for f in g["filters"]]


class TableTests(unittest.TestCase):
    def test_the_pairs_are_data(self):
        data = json.loads((tests.FIXTURES.parent.parent / "data" / "trade_matching.json")
                          .read_text(encoding="utf-8"))
        self.assertEqual(RULES.negate, {k: v for k, v in data["negate"].items()
                                        if not k.startswith("_")})
        self.assertEqual(RULES.opposite_exact, {"fewer": "additional", "increased": "reduced",
                                                "Lose": "Gain"})


class HelmetTests(unittest.TestCase):
    def test_the_line_matches_the_sites_opposite_stat(self):
        match = STATS.match("Require # fewer enemies to be Surrounded", "unique",
                            "Helmets", (4,))
        self.assertEqual((match.id, match.negate), (SURROUNDED, True))

    def test_the_row_keeps_the_items_words_and_is_searched_with_max_minus_4(self):
        item = helmet()
        view = build_price_view(item, None, STATS)
        row = only_row(view)
        self.assertEqual(row.text, "Require 4 fewer enemies to be Surrounded")
        self.assertEqual(row.searched_as, "Require −4 additional enemies to be Surrounded")
        self.assertEqual((row.value, row.min, row.max), (-4, None, -4))
        self.assertEqual((row.stat_id, row.negate, row.note), (SURROUNDED, False, ""))
        self.assertTrue(row.searchable)
        row.enabled = True
        self.assertEqual(sent_stats(item, view),
                         [{"id": SURROUNDED, "value": {"max": -4}, "disabled": False}])


class ReducedIncreasedTests(unittest.TestCase):
    def test_a_reduced_line_shows_the_increased_stat_negated(self):
        item = magic_ring("10% reduced Attack Speed")
        view = build_price_view(item, None, STATS)
        row = only_row(view)
        self.assertEqual(row.text, "10% reduced Attack Speed")
        self.assertEqual(row.searched_as, "−10% increased Attack Speed")
        self.assertEqual((row.value, row.min, row.max, row.negate), (-10, None, -9, False))
        filters = sent_stats(item, view)
        self.assertEqual(filters[0]["id"], ATTACK_SPEED)
        self.assertEqual(filters[0]["value"], {"max": -9})   # the same as min 9 negated

    def test_an_increased_line_the_site_lists_only_as_reduced(self):
        item = magic_ring("15% increased Chill Duration on you")
        row = only_row(build_price_view(item, None, STATS))
        self.assertEqual((row.stat_id, row.text, row.searched_as, row.value, row.max),
                         (CHILL, "15% increased Chill Duration on you",
                          "−15% reduced Chill Duration on you", -15, -13))

    def test_as_written_wins_when_the_site_has_both(self):
        both = TradeStats.from_data({"result": [{"id": "explicit", "entries": [
            {"id": "explicit.a", "text": "#% increased Chill Duration on you"},
            {"id": "explicit.b", "text": "#% reduced Chill Duration on you"}]}]}, RULES)
        match = both.match("#% increased Chill Duration on you", "suffix", "Rings", (15,))
        self.assertEqual((match.id, match.negate), ("explicit.a", False))

    def test_lose_is_gain_negated(self):
        match = STATS.match("Lose # Mana per enemy killed", "suffix", "Rings", (3,))
        self.assertEqual((match.id, match.negate), (GAIN_MANA, True))


class NoOppositeTests(unittest.TestCase):
    def test_a_line_without_the_opposite_text_on_the_site_stays_no_match(self):
        line = ("12% chance to gain a Power Charge on Killing an Enemy affected by "
                "fewer than 5 Poisons")   # 'additional than 5' is no stat: never a guess
        item = magic_ring(line)
        self.assertIsNone(STATS.match(item.mods[0].stats[0].template, "suffix", "Rings",
                                      (12, 5)))
        row = only_row(build_price_view(item, None, STATS))
        self.assertEqual((row.stat_id, row.note, row.text, row.searched_as),
                         (None, NO_MATCH, line, ""))
        self.assertFalse(row.searchable)


class RowNoteTests(UiTestCase):
    """1.0.6.7: the price window's row draws the note in grey under the item's words."""

    def test_the_note_is_under_the_items_words_in_grey(self):
        from windhover.ui import themes
        from windhover.ui.price_window import RowWidget
        row = only_row(build_price_view(helmet(), None, STATS))
        t = themes.get(themes.DEFAULT_INGAME)
        widget = RowWidget(row, t)
        html = widget.text.text()
        words = html.index("Require 4 fewer enemies to be Surrounded")
        note = html.index("searched as: Require −4 additional enemies to be Surrounded")
        self.assertLess(words, html.index("<br>"), html)
        self.assertLess(html.index("<br>"), note, html)
        self.assertIn(f"color:{t.muted}", html[html.index("<br>"):])
        self.assertEqual((widget.min.value(), widget.max.value()), (None, -4))
        widget.deleteLater()

    def test_a_row_matched_as_written_has_no_note(self):
        from windhover.ui.price_window import RowWidget
        row = only_row(build_price_view(magic_ring("10% increased Attack Speed"), None, STATS))
        self.assertEqual(row.searched_as, "")
        widget = RowWidget(row)
        self.assertNotIn("searched as", widget.text.text())
        widget.deleteLater()


if __name__ == "__main__":
    unittest.main()
