"""1.0.12.5: mods that only ever exist as fractured ones (data/trade_matching.json
"always_fractured": the Breach essence's "Breachlord's" and the blood vials' "of Blood").
Their fractured line has no "Fractured Only" switch and is searched by its fractured trade
stat at once; every other fractured mod keeps the switch, an implicit is never touched.

The copies are rebuilt ones (tests/test_quality_rolls.py, tests/test_blood_vial.py); the stat
ids are the trade site's own (its lists of 2026-12-13 and 2026-12-21)."""
import unittest

import tests  # noqa: F401  (adds src/ to sys.path)
from tests.test_blood_vial import REAL_COPY_REBUILT, SITE_ENTRIES
from tests.test_quality_rolls import AMULET
from windhover.items import parse_item
from windhover.pricing.query_builder import build_query
from windhover.pricing.stat_match import MatchingRules, TradeStats
from windhover.ui.price_view import build_price_view

QUALITY, SPELLS = "stat_2039822488", "stat_124131830"
STORMS, CHAOS = "stat_1427421137", "stat_736967255"
ENTRIES = SITE_ENTRIES + [
    (group, f"{group}.{stat}", text) for group in ("explicit", "fractured", "implicit")
    for stat, text in ((QUALITY, "#% to Maximum Quality"),
                       (SPELLS, "# to Level of all Spell Skills"))]
RING = """Item Class: Rings
Rarity: Rare
Example Loop
Breach Ring
--------
Item Level: 82
--------
{ Implicit Modifier }
+20% to Maximum Quality
--------
{ Fractured Prefix Modifier "Vile" (Tier: 1) — Damage, Chaos }
36(35-40)% increased Chaos Damage
--------
Fractured Item
"""


def site(*without: str) -> TradeStats:
    groups: dict[str, list] = {}
    for group, stat_id, text in ENTRIES:
        if stat_id not in without:
            groups.setdefault(group, []).append({"id": stat_id, "text": text, "type": group})
    return TradeStats.from_data({"result": [{"id": g, "entries": e}
                                            for g, e in groups.items()]},
                                MatchingRules.from_file())


def view_of(text: str, *without: str):
    return build_price_view(parse_item(text), None, site(*without))


def row_of(view, stat: str):
    return next(r for r in view.rows if r.stat_id and r.stat_id.endswith("." + stat))


def searched(text: str, view, row) -> str:
    """The one stat id the query asks for with only this row ticked."""
    for r in view.rows:
        r.enabled = r is row
    query = build_query(parse_item(text), view, site().rules).to_json()["query"]
    (only,) = [f["id"] for g in query["stats"] for f in g["filters"]]
    return only


class AlwaysFracturedTests(unittest.TestCase):
    def test_the_rule_names_these_two_only(self):
        self.assertEqual(MatchingRules.from_file().always_fractured,
                         {"Breachlord's", "of Blood"})

    def test_the_essence_line_is_searched_as_fractured(self):
        view = view_of(AMULET)
        row = row_of(view, QUALITY)
        self.assertTrue(row.fractured_always and row.enabled)
        self.assertEqual(row.kinds, ("Fractured", "Crafted"))
        self.assertEqual(searched(AMULET, view, row), f"fractured.{QUALITY}")

    def test_a_blood_vial_line_is_searched_as_fractured(self):
        view = view_of(REAL_COPY_REBUILT)
        row = row_of(view, STORMS)
        self.assertTrue(row.fractured_always)
        self.assertEqual(row.kinds, ("Fractured",))
        self.assertEqual((row.min, row.max), (None, -15))   # its bounds as before
        self.assertEqual(searched(REAL_COPY_REBUILT, view, row), f"fractured.{STORMS}")

    def test_without_a_fractured_id_the_normal_one(self):
        for text, stat in ((AMULET, QUALITY), (REAL_COPY_REBUILT, STORMS)):
            with self.subTest(stat=stat):
                view = view_of(text, f"fractured.{stat}")
                row = row_of(view, stat)
                self.assertFalse(row.fractured_always)
                self.assertEqual(searched(text, view, row), f"explicit.{stat}")

    def test_the_same_mod_not_fractured_is_searched_as_before(self):
        text = AMULET.replace("Fractured Crafted Prefix", "Crafted Prefix")
        view = view_of(text)
        row = row_of(view, QUALITY)
        self.assertFalse(row.fractured_always)
        self.assertEqual(searched(text, view, row), f"explicit.{QUALITY}")

    def test_an_ordinary_fractured_mod_keeps_its_choice(self):
        for text, stat in ((AMULET, SPELLS), (REAL_COPY_REBUILT, CHAOS)):
            with self.subTest(stat=stat):
                view = view_of(text)
                row = row_of(view, stat)
                self.assertFalse(row.fractured_always)
                self.assertEqual(searched(text, view, row), f"explicit.{stat}")
                row.fractured_only = True
                self.assertEqual(searched(text, view, row), f"fractured.{stat}")

    def test_the_rings_implicit_stays_an_implicit(self):
        view = view_of(RING)
        row = row_of(view, QUALITY)
        self.assertEqual((row.stat_id, row.fractured_id, row.fractured_always, row.kinds),
                         (f"implicit.{QUALITY}", None, False, ()))
        self.assertEqual(searched(RING, view, row), f"implicit.{QUALITY}")


try:
    from tests.test_ui import QApplication, UiTestCase
except ImportError:   # pragma: no cover
    QApplication = None
    UiTestCase = unittest.TestCase


@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class SwitchTests(UiTestCase):
    def window(self, text):
        from windhover.ui.price_window import PriceWindow
        w = PriceWindow()
        self.addCleanup(w.deleteLater)
        w.show_view(view_of(text), "Standard")
        return {r.row.stat_id.partition(".")[2]: r for r in w.row_widgets.values()
                if r.row.stat_id}

    def test_no_switch_on_the_line_its_badges_stay(self):
        rows = self.window(AMULET)
        essence, spells = rows[QUALITY], rows[SPELLS]
        self.assertIsNone(essence.fractured_only)
        self.assertNotIn("Only", essence.text.text())
        for word in ("Fractured", "Crafted"):
            self.assertIn(word, essence.badges.text() + essence.text.text())
        self.assertIsNotNone(spells.fractured_only)
        self.assertIn("Fractured&nbsp;Only", spells.text.text())

    def test_a_blood_vial_line_and_the_ring(self):
        rows = self.window(REAL_COPY_REBUILT)
        self.assertIsNone(rows[STORMS].fractured_only)
        self.assertIn("Fractured", rows[STORMS].badges.text() + rows[STORMS].text.text())
        self.assertIsNotNone(rows[CHAOS].fractured_only)
        rows = self.window(RING)
        self.assertIsNone(rows[QUALITY].fractured_only)
        self.assertIsNotNone(rows[CHAOS].fractured_only)


if __name__ == "__main__":
    unittest.main()
