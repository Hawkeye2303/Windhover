"""Items with unrevealed (desecrated) mods (1.0.16.40; docs/price-checker.md "Unrevealed
mods"): counted, one ticked row with the trade site's own number of them, prefixes and suffixes
apart only beside other mods; a trade listing keeps them, for its card and for the build
comparison; loot mode prices such a unique apart from a revealed one."""
import json
import unittest

import tests
from tests.test_ui import UiTestCase
from windhover.items import parse_item
from windhover.items.from_listing import listing_text, unrevealed_mods
from windhover.pob.rules import to_pob_text
from windhover.pricing.query_builder import build_query
from windhover.pricing.stat_match import TradeStats
from windhover.pricing.trade import _item_part
from windhover.ui.item_view import from_copy, from_trade
from windhover.ui.price_view import NOT_LISTED_NOW, build_price_view

ITEMS = tests.FIXTURES / "items"
PRICING = tests.FIXTURES / "pricing"
STATS = TradeStats.from_file(PRICING / "trade_stats_subset.json")
ALL = "pseudo.pseudo_number_of_unrevealed_mods"
PREFIX = "pseudo.pseudo_number_of_unrevealed_prefix_mods"
SUFFIX = "pseudo.pseudo_number_of_unrevealed_suffix_mods"
HIDDEN = '{ Prefix Modifier "" }\nDesecrated Prefix\n'


def text(name, folder="advanced"):
    return (ITEMS / folder / f"{name}.txt").read_text(encoding="utf-8").replace("\r\n", "\n")


UNREVEALED = text("heart_of_the_well_unrevealed")
REVEALED = text("heart_of_the_well_revealed", "from_tooltip")
GLOVES = text("rare_gloves_one_unrevealed", "from_tooltip")


def checked(copy, stats=STATS, **kw):
    item = parse_item(copy)
    return item, build_price_view(item, None, stats, **kw)


def hidden_rows(view):
    return [(r.text, r.enabled, r.min, r.max, r.stat_id)
            for r in view.rows if r.key.startswith("unrevealed:")]


def sent(item, view):
    query = build_query(item, view, STATS.rules).to_json()["query"]
    return {f["id"]: f.get("value") for g in query["stats"] for f in g["filters"]}


def listed():
    """The real listing as the app keeps it."""
    return _item_part(json.loads(
        (PRICING / "trade_item_unrevealed.json").read_text(encoding="utf-8")))


class PriceCheckTests(unittest.TestCase):
    def test_four_unrevealed_mods_are_one_ticked_row(self):
        item, view = checked(UNREVEALED)
        self.assertEqual([item.unrevealed_count(k) for k in (None, "prefix", "suffix")],
                         [4, 2, 2])
        self.assertEqual(hidden_rows(view), [("4 Unrevealed Modifiers", True, 4, None, ALL)])
        self.assertEqual(len(view.rows), 1)          # none of the four lines, no unknown text
        self.assertEqual((view.counts(), view.notes), ((1, 1), []))
        self.assertEqual(sent(item, view), {ALL: {"min": 4}})

    def test_ticked_whatever_the_setting_for_mods_says(self):
        _, view = checked(UNREVEALED, mods_ticked=False)
        self.assertTrue(hidden_rows(view)[0][1])

    def test_a_rare_with_one_beside_ordinary_mods(self):
        item, view = checked(GLOVES)
        self.assertEqual(hidden_rows(view), [
            ("1 Unrevealed Modifier", True, 1, None, ALL),
            ("1 Unrevealed Prefix Modifier", False, 1, None, PREFIX)])
        self.assertNotIn("Desecrated Prefix", [r.text for r in view.rows])
        filters = sent(item, view)
        self.assertEqual(filters[ALL], {"min": 1})
        self.assertNotIn(PREFIX, filters)
        self.assertIn("explicit.stat_1202301673", filters)      # its other mods as before
        next(r for r in view.rows if r.stat_id == PREFIX).enabled = True
        self.assertEqual(sent(item, view)[PREFIX], {"min": 1})

    def test_revealed_and_unrevealed_mods_together(self):
        start = REVEALED.index("{ Desecrated Prefix")
        end = REVEALED.index("{ Desecrated Suffix")
        half = (REVEALED[:start] + HIDDEN + REVEALED[start:end]
                + HIDDEN.replace("Prefix", "Suffix") * 2 + REVEALED[REVEALED.index("--------\nCount"):])
        item, view = checked(half)
        self.assertEqual([r[0] for r in hidden_rows(view)], [
            "3 Unrevealed Modifiers", "1 Unrevealed Prefix Modifier",
            "2 Unrevealed Suffix Modifiers"])
        self.assertEqual([r[4] for r in hidden_rows(view)], [ALL, PREFIX, SUFFIX])
        self.assertEqual([r[1] for r in hidden_rows(view)], [True, False, False])
        self.assertIn("explicit.stat_1177404658", sent(item, view))

    def test_every_class_and_rarity(self):
        """The line alone decides: any item, also a magic one, a waystone and a plain copy."""
        for name in ("rare_ring", "rare_wand", "rare_diamond", "magic_two_hand_mace",
                     "rare_t15_waystone", "atziris_rule"):
            copy = text(name)
            at = next(copy.index(h) for h in ("{ Prefix", "{ Suffix", "{ Unique", "{ Fractured",
                                              "{ Crafted", "{ Desecrated") if h in copy)
            with self.subTest(name):
                item, view = checked(copy[:at] + HIDDEN + copy[at:])
                self.assertEqual(item.unrevealed_count(), 1)
                self.assertEqual(hidden_rows(view)[0], ("1 Unrevealed Modifier", True, 1, None, ALL))
                self.assertEqual(item.base_type, parse_item(copy).base_type)
                self.assertEqual(item.unrecognised, parse_item(copy).unrecognised)
        plain = "\n".join(l for l in UNREVEALED.split("\n") if not l.startswith("{ "))
        self.assertEqual(hidden_rows(checked(plain)[1])[0][:3], ("4 Unrevealed Modifiers", True, 4))

    def test_an_empty_name_alone_is_an_ordinary_mod(self):
        """The real rare Diamond's '{ Crafted Prefix Modifier "" }' stands over a real mod."""
        copy = text("rare_diamond")
        self.assertIn('{ Crafted Prefix Modifier "" }', copy)
        item, view = checked(copy)
        self.assertEqual((item.unrevealed_count(), hidden_rows(view)), (0, []))

    def test_normal_and_revealed_items_have_no_such_row(self):
        for copy in (REVEALED, text("white_focus"), text("rare_gloves")):
            item, view = checked(copy)
            self.assertEqual((item.unrevealed_count(), hidden_rows(view)), (0, []))
            self.assertFalse({ALL, PREFIX, SUFFIX} & set(sent(item, view)))
        rows = checked(REVEALED)[1].rows
        self.assertEqual([(r.enabled, bool(r.stat_id)) for r in rows], [(True, True)] * 4)

    def test_the_id_comes_from_the_downloaded_list_only(self):
        data = {g: {t: i for t, i in texts.items() if "Unrevealed" not in t}
                for g, texts in STATS.by_group.items()}
        item, view = checked(UNREVEALED, TradeStats(data, STATS.rules))
        self.assertEqual(hidden_rows(view), [("4 Unrevealed Modifiers", False, 4, None, None)])
        self.assertEqual(view.rows[0].note, NOT_LISTED_NOW)
        self.assertEqual(sent(item, view), {})
        self.assertEqual(hidden_rows(checked(UNREVEALED, None)[1])[0][1:],
                         (False, 4, None, None))


class ListingTests(unittest.TestCase):
    def test_a_listing_reads_like_the_games_copy(self):
        """The site's own field for them, back through our parser: the same four mods."""
        self.assertEqual(len(unrevealed_mods(listed())), 4)
        copy = listing_text(listed())
        mods = UNREVEALED[UNREVEALED.index("{ Prefix"):UNREVEALED.index("--------\nCountless")]
        self.assertIn(mods, copy)
        item = parse_item(copy)
        self.assertEqual((item.name, item.unrevealed_count()), ("Heart of the Well", 4))
        self.assertIn("Desecrated Suffix", to_pob_text(copy))   # PoB's parser knows the line

    def test_odd_data_is_left_out(self):
        for odd in (None, "x", {"a": 1}, [None, 3, {}, {"description": "Something"}]):
            self.assertEqual(unrevealed_mods(dict(listed(), veiledMods=odd)), [])
            listing_text(dict(listed(), veiledMods=odd))

    def test_the_cards_show_the_four_lines(self):
        lines = ["Desecrated Prefix"] * 2 + ["Desecrated Suffix"] * 2
        self.assertEqual([l.text for l in from_trade(listed()).lines()], lines)
        self.assertEqual([l.text for l in from_copy(parse_item(UNREVEALED)).lines()], lines)


class LootTests(UiTestCase):
    @tests.needs_item_names
    def test_loot_mode_prices_the_two_kinds_apart(self):
        """The price of an unrevealed Heart, kept for an hour, is never a revealed one's."""
        from tests.test_loot_flow import LootFlowTests as Loot
        from windhover.items import parse_item as parse
        for name in ("CX", "REF"):
            setattr(self, name, getattr(Loot, name))
        for name in ("market", "digest", "app_with", "wait_jobs", "ready", "rows"):
            setattr(self, name, getattr(Loot, name).__get__(self))
        app = self.ready()
        flow, run = app.loot_flow_widget(), app.loot.run
        for copy, searches in ((UNREVEALED, 1), (UNREVEALED, 1), (REVEALED, 2), (REVEALED, 2)):
            flow._take(parse(copy), copy, run)
            self.wait_jobs(app)
            self.assertEqual(self.transport.count("/search/"), searches)
        rows = self.rows(app)
        self.assertEqual([r["name"] for r in rows], ["Heart of the Well"] * 4)
        self.assertTrue(all(r["value_div"] for r in rows))


if __name__ == "__main__":
    unittest.main()
