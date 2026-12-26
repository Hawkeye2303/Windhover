"""Waystone properties in the price check (1.0.13.2; the user's report of 2026-12-23: no
Waystone Drop Chance row for a waystone with +80%).

The row was there, ticked and searched, but scrolled out of sight: on a 1536 x 864 screen
the "not recognised" note about 1.0's new "Monster Level" line and the listings left the
stat list room for five of the six properties. Monster Level is a known property now, and
the result rows give way before a waystone's own properties. The copies are written by hand
in the advanced copy's layout; nothing is sent."""
import json
import os
import re
import unittest
from unittest import mock

import tests
from windhover.items import parse_item
from windhover.pricing.query_builder import build_query
from windhover.pricing.stat_match import TradeStats
from windhover.pricing.trade import TradeConfig
from windhover.ui.price_view import NOT_RECOGNISED, WAYSTONE_LABELS, build_price_view

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PySide6.QtWidgets import QApplication
except ImportError:
    QApplication = None

PRICING = tests.FIXTURES / "pricing"
STATS = TradeStats.from_file(PRICING / "trade_stats_subset.json")
RULES = STATS.rules
T15 = (tests.FIXTURES / "items" / "advanced" / "rare_t15_waystone.txt").read_text(encoding="utf-8")
PROPERTIES = ("Monster Level: 79", "Revives Available: 0 (augmented)",
              "Item Rarity: +24% (augmented)", "Pack Size: +7% (augmented)",
              "Monster Rarity: +18% (augmented)", "Monster Effectiveness: +28% (augmented)",
              "Waystone Drop Chance: +80% (augmented)")
"""The user's waystone, in the order 1.0's tooltip and the trade site's listings show."""


def waystone(*without, extra=()):
    lines = [p for p in PROPERTIES if not p.startswith(tuple(without) or ("\0",))]
    text, n = re.subn(r"Revives Available.*?(?=\n--------)",
                      "\n".join([*lines, *extra]), T15.replace("\r\n", "\n"), count=1, flags=re.S)
    assert n == 1
    return parse_item(text)


def view_of(item):
    return build_price_view(item, None, STATS)


def query(item):
    q = build_query(item, view_of(item), RULES)
    q.validate(TradeConfig.from_file())
    return q.to_json()


def property_rows(view):
    return [(r.text, r.value_text, r.min, r.max, r.enabled, r.filter) for r in view.rows
            if r.section == "Waystone"]


ALL_ROWS = [
    ("Revives Available", "0", 0, None, True, ("map_filters", "map_revives")),
    ("Item Rarity", "24", 24, None, True, ("map_filters", "map_iir")),
    ("Pack Size", "7", 7, None, True, ("map_filters", "map_packsize")),
    ("Monster Rarity", "18", 18, None, True, ("map_filters", "map_rare_monsters")),
    ("Monster Effectiveness", "28", 28, None, True, ("map_filters", "map_magic_monsters")),
    ("Waystone Drop Chance", "80", 80, None, True, ("map_filters", "map_bonus")),
]


class WaystonePropertyTests(unittest.TestCase):
    def test_every_property_has_its_row(self):
        self.assertEqual(property_rows(view_of(waystone())), ALL_ROWS)

    def test_without_drop_chance_only_that_row_and_filter_are_gone(self):
        item = waystone("Waystone Drop Chance")
        self.assertEqual(property_rows(view_of(item)), ALL_ROWS[:-1])
        expected = query(waystone())
        del expected["query"]["filters"]["map_filters"]["filters"]["map_bonus"]
        self.assertEqual(query(item), expected)

    def test_the_exact_query_sent(self):
        self.assertEqual(query(waystone()), {
            "query": {
                "status": {"option": "securable"},
                "type": "Waystone (Tier 15)",
                "stats": [{"type": "and", "filters": []}],
                "filters": {
                    "type_filters": {"filters": {"rarity": {"option": "nonunique"}}},
                    "misc_filters": {"filters": {"identified": {"option": "true"},
                                                 "corrupted": {"option": "false"}}},
                    "map_filters": {"filters": {
                        "map_tier": {"min": 15, "max": 15}, "map_revives": {"min": 0},
                        "map_iir": {"min": 24}, "map_packsize": {"min": 7},
                        "map_rare_monsters": {"min": 18}, "map_magic_monsters": {"min": 28},
                        "map_bonus": {"min": 80}}}}},
            "sort": {"price": "asc"}})

    def test_monster_level_is_known_and_never_searched(self):
        """The site has no filter for it; it neither shows a note nor changes the search."""
        item = waystone()
        self.assertEqual(item.unrecognised, [])
        self.assertNotIn(NOT_RECOGNISED, {r.section for r in view_of(item).rows})
        self.assertEqual(query(item), query(waystone("Monster Level")))
        self.assertNotIn("79", json.dumps(query(item)))

    def test_every_label_has_a_filter_on_the_site(self):
        self.assertEqual(set(WAYSTONE_LABELS), set(RULES.waystone_filters))


class ExactNumberTests(unittest.TestCase):
    """1.0.15.2 (the maintainer's request of 2026-12-24): a waystone's rows start at the
    item's own number; every other item keeps the usual 10 % below it."""

    MODS = [("Monsters have 17% chance to inflict Bleeding on Hit", 17, None, False),
            ("Monsters have 29% chance to Poison on Hit", 29, None, False),
            ("21% more Monster Life", 21, None, False),
            ("Players gain 30% reduced Flask Charges", None, 30, False),   # lower is better
            ("Area has patches of Chilled Ground", None, None, False),
            ("Players are periodically Cursed with Temporal Chains", None, None, False)]

    def mods(self, view):
        return [(r.text, r.min, r.max, r.enabled) for r in view.rows if r.section == "Map mods"]

    def test_the_mods_start_at_the_exact_number_and_unticked(self):
        self.assertEqual(self.mods(view_of(waystone())), self.MODS)

    def test_ticked_mods_are_searched_at_the_exact_number(self):
        item = waystone()
        view = view_of(item)
        for row in view.rows:
            if row.section == "Map mods" and row.searchable:
                row.enabled = True
        q = build_query(item, view, RULES)
        q.validate(TradeConfig.from_file())
        sent = {f["id"]: f.get("value") for g in q.to_json()["query"]["stats"]
                for f in g["filters"]}
        self.assertEqual(sent, {"explicit.stat_2506820610": {"min": 17},
                                "explicit.stat_95221307": {"min": 29},
                                "explicit.stat_95249895": {"min": 21},
                                "explicit.stat_2549889921": {"max": 30},
                                "explicit.stat_349586058": None,
                                "explicit.stat_1629357380": None})

    def test_exact_whatever_the_usual_percentage_is(self):
        with mock.patch("windhover.ui.price_view.BELOW", 0.5):
            view = view_of(waystone())
            self.assertEqual(property_rows(view), ALL_ROWS)
            self.assertEqual(self.mods(view), self.MODS)

    def test_other_items_keep_ten_percent(self):
        def first(name, text):
            item = parse_item((tests.FIXTURES / "items" / "advanced" / f"{name}.txt")
                              .read_text(encoding="utf-8"))
            return next(r for r in view_of(item).rows if r.text == text)
        ring = first("rare_ring", "+117 to maximum Life")
        self.assertEqual((ring.min, ring.max), (105, None))
        tablet = first("rare_expedition_tablet_vaal_relic",
                       "Monsters have 14% increased Effectiveness")
        self.assertEqual((tablet.min, tablet.max), (12, None))


@unittest.skipIf(QApplication is None, "needs PySide6")
class WaystoneRowsInViewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def window(self, item):
        import dataclasses
        from datetime import datetime, timedelta, timezone
        from tests.pricing_fakes import fixture
        from windhover.pricing.trade import parse_fetch
        from windhover.ui.price_window import PriceWindow
        from windhover.ui.result_view import result_rows
        now = datetime(2026, 12, 23, tzinfo=timezone.utc)
        base = [l for l in parse_fetch(fixture("trade_fetch.json")) if l.item]
        listings = [dataclasses.replace(base[i % len(base)], id=f"x{i}", amount=i + 1,
                                        currency="exalted", indexed=now - timedelta(minutes=i))
                    for i in range(10)]
        w = PriceWindow()
        self.addCleanup(w.deleteLater)
        self.addCleanup(w.close)
        w.show_view(view_of(item), "Standard", search_ready=True)
        w.results.show_results(37, result_rows(listings, now), "")
        self.fit(w)
        return w

    def fit(self, w, height=2000):
        """Fitted as on a screen `height` px high."""
        from windhover.ui import price_window as P
        screen = w.screen().availableGeometry().height()
        with mock.patch.object(P, "SCREEN_MARGIN", screen - height):
            for _ in range(3):
                self.qt.processEvents()
                w._fit()

    def shown(self, w):
        return [r.row.text for r in w.row_widgets.values()
                if r.row.section == "Waystone" and r.isVisible()
                and r.geometry().bottom() < w.scroll.height()]

    def test_listings_give_way_before_the_properties(self):
        """An unknown line's note (as Monster Level's was) and any smaller height: all six
        rows whole while the listings still have room to give."""
        from windhover.ui.price_window import MIN_SCROLL_HEIGHT
        labels = [r[0] for r in ALL_ROWS]
        w = self.window(waystone(extra=("Map Depth: 80",)))
        full, listings = w.height(), w.results.list.height()
        rows = w.scroll.height()
        w.set_collapsed(True)
        self.fit(w)
        spare = rows - w.scroll.height()    # what the rows below the properties take
        w.set_collapsed(False)
        least = full - spare - (listings - MIN_SCROLL_HEIGHT)
        for height in range(full, least + 10, -7):
            self.fit(w, height)
            self.assertEqual(self.shown(w), labels, height)
            self.assertLessEqual(w.height(), height)
        self.fit(w, least - 60)             # nothing left to give: they scroll, as before
        self.assertLess(len(self.shown(w)), len(labels))
        self.assertGreater(w.scroll.verticalScrollBar().maximum(), 0)

    def test_without_the_property_the_window_is_as_high_as_before(self):
        w = self.window(waystone("Waystone Drop Chance"))
        self.assertEqual(self.shown(w), [r[0] for r in ALL_ROWS[:-1]])
        self.assertEqual(w.scroll.verticalScrollBar().maximum(), 0)


if __name__ == "__main__":
    unittest.main()
