"""1.0.8.2: lines whose roll is a choice of words, marked "(…)" in an advanced copy:
Pale Sovereign's Demand's two random affinities ("no match known" before). 1.0.8.6: sent
as the site lists them, the whole id '<stat>|<choice>' (the split into the stat and
{"option": <choice>} showed "Unavailable Stat" on the site and found nothing), and the
seller's "Note:" line skipped.

`REAL_COPY_REBUILT` is rebuilt from a real in-game copy (a merchant listing, saved with Save
item text on 2026-12-19, not committed): its lines and layout, with the seller's price note
kept as a made-up one; no names.
The copies below are NOT real copies: they were rebuilt from a screenshot of Windhover's
price window for an in-game Ctrl+Alt+C copy (its two lines read "Grants Lesser Impact
Affinity(…)" and "Grants Moderate Resilience Affinity(…)"), in the layout of the real
advanced unique copies in tests/fixtures/items/advanced/, and from the trade site's stat
data. The trade stats are entries of the site's own /data/stats (the ids and texts as the
app downloads them; no id is made up). docs/pending-tests.md 1.0.9 has the in-game check.
"""
import unittest

import tests  # noqa: F401  (adds src/ to sys.path)
from windhover.items import parse_item
from windhover.items.parser import parse_stat_line
from windhover.pricing.query_builder import build_query
from windhover.pricing.stat_match import TradeStats
from windhover.pricing.trade import TradeConfig
from windhover.ui.price_view import build_price_view

# From the trade site's /data/stats, group "explicit" (the downloaded stats.json):
# one stat per affinity size, one entry per choice, '<stat>|<choice>'.
SITE_ENTRIES = [
    ("explicit.stat_1867001943|5", "Grants Lesser Impact Affinity"),
    ("explicit.stat_1867001943|19", "Grants Lesser Bewitchment Affinity"),
    ("explicit.stat_3850797892|36", "Grants Moderate Tumble Affinity"),
    ("explicit.stat_2541588780|19", "Grants Greater Bewitchment Affinity"),
    ("explicit.stat_1867001943|6", "Grants Lesser Leadership Affinity"),
    ("explicit.stat_3850797892|28", "Grants Moderate Resilience Affinity"),
    ("explicit.stat_3850797892|15", "Grants Moderate Osteomancy Affinity"),
    ("explicit.stat_2541588780|6", "Grants Greater Leadership Affinity"),
]
STATS = TradeStats.from_data({"result": [{
    "id": "explicit", "label": "Explicit",
    "entries": [{"id": i, "text": t, "type": "explicit"} for i, t in SITE_ENTRIES]}]})
CONFIG = TradeConfig.from_file()

REAL_COPY_REBUILT = """Item Class: Jewels
Rarity: Unique
Pale Sovereign's Demand
Diamond
--------
Limited to: 1
--------
Item Level: 82
--------
{ Unique Modifier }
Grants Lesser Bewitchment Affinity(...) — Unscalable Value
{ Unique Modifier }
Grants Moderate Tumble Affinity(...) — Unscalable Value
--------
Her endeavours to halt the Waking Decay demanded blood,
and the nations fell over themselves to answer her call.
Each offering was a new thread to unravel the Flaw of Flesh,
though treading new ground does result in some failures...
--------
Place into an allocated Jewel Socket on the Passive Skill Tree. Right click to remove from the Socket.
--------
Note: ~b/o 10 chaos
"""


def stat_filters(item, view):
    q = build_query(item, view, STATS.rules)
    q.validate(CONFIG)
    return sorted((f["id"], f.get("value")) for g in q.to_json()["query"].get("stats", [])
                  for f in g["filters"])


def rebuilt_copy(first: str, second: str, marker: str = "(…)") -> str:
    """An in-game-style advanced copy of the jewel, REBUILT (not a real copy)."""
    return ("Item Class: Jewels\nRarity: Unique\nPale Sovereign's Demand\nDiamond\n--------\n"
            "Item Level: 82\n--------\n"
            f"{{ Unique Modifier }}\n{first}{marker}\n"
            f"{{ Unique Modifier }}\n{second}{marker}\n--------\n"
            "Place into an allocated Jewel Socket on the Passive Skill Tree. Right click to "
            "remove from the Socket.\n")


def mod_rows(text: str, **kw):
    item = parse_item(text)
    view = build_price_view(item, None, STATS, **kw)
    return item, view, [r for r in view.rows if r.template]


class RolledChoiceTests(unittest.TestCase):
    def test_the_marker_comes_off_and_the_line_is_rolled(self):
        for marker in ("(…)", "(...)", " (…)"):
            line = parse_stat_line(f"Grants Lesser Impact Affinity{marker}")
            self.assertEqual((line.raw, line.text, line.template),
                             ("Grants Lesser Impact Affinity",) * 3, marker)
            self.assertTrue(line.rolled_choice)
            self.assertEqual(line.values, ())
        plain = parse_stat_line("Grants Lesser Impact Affinity")
        self.assertFalse(plain.rolled_choice)
        ranged = parse_stat_line("+21(20-30) to Intelligence")
        self.assertEqual((ranged.template, ranged.rolled_choice), ("+# to Intelligence", False))

    def test_the_screenshots_jewel_matches_both_affinities_ticked(self):
        item, view, rows = mod_rows(rebuilt_copy("Grants Lesser Impact Affinity",
                                                 "Grants Moderate Resilience Affinity"))
        self.assertEqual([(r.text, r.stat_id, r.enabled, r.note, r.searched_as) for r in rows],
                         [("Grants Lesser Impact Affinity", "explicit.stat_1867001943|5",
                           True, "", ""),
                          ("Grants Moderate Resilience Affinity", "explicit.stat_3850797892|28",
                           True, "", "")])
        self.assertFalse(any(r.fixed_value or r.fixed_unique for r in rows))
        # 1.0.8.6: searched with the site's whole id, no value
        self.assertEqual(stat_filters(item, view),
                         [("explicit.stat_1867001943|5", None),
                          ("explicit.stat_3850797892|28", None)])

    def test_another_combination(self):
        _, _, rows = mod_rows(rebuilt_copy("Grants Greater Leadership Affinity",
                                           "Grants Moderate Osteomancy Affinity", "(...)"))
        self.assertEqual([(r.stat_id, r.enabled) for r in rows],
                         [("explicit.stat_2541588780|6", True),
                          ("explicit.stat_3850797892|15", True)])

    def test_tick_all_mods_off_leaves_them_unticked_like_any_rolled_line(self):
        _, _, rows = mod_rows(rebuilt_copy("Grants Lesser Impact Affinity",
                                           "Grants Moderate Resilience Affinity"),
                              mods_ticked=False)
        self.assertEqual([(r.stat_id is not None, r.enabled) for r in rows],
                         [(True, False), (True, False)])

    def test_without_the_marker_a_unique_line_is_still_fixed(self):
        """The rule of 1.0.6.1 stays for lines without a range or the marker."""
        _, _, rows = mod_rows(rebuilt_copy("Grants Lesser Impact Affinity",
                                           "Grants Moderate Resilience Affinity", ""))
        self.assertTrue(all(r.fixed_value and not r.enabled for r in rows))

    def test_a_choice_the_site_doesnt_list_is_not_guessed(self):
        from windhover.ui.price_view import NOT_LISTED_NOW
        _, _, rows = mod_rows(rebuilt_copy("Grants Lesser Impact Affinity",
                                           "Grants Moderate Nonexistent Affinity"))
        self.assertEqual(rows[0].stat_id, "explicit.stat_1867001943|5")
        self.assertIsNone(rows[1].stat_id)
        self.assertFalse(rows[1].enabled)
        self.assertEqual(rows[1].note, NOT_LISTED_NOW)   # 1.0.8.6
        self.assertEqual(NOT_LISTED_NOW, "not searchable on the trade site right now")
        self.assertFalse(rows[1].can_match_by_hand)
        self.assertFalse(rows[1].fixed_unique)


try:
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QContextMenuEvent
    from PySide6.QtWidgets import QApplication
except ImportError:   # pragma: no cover
    QApplication = None


@unittest.skipIf(QApplication is None, "PySide6 not installed")
class TextStatTooltipTests(unittest.TestCase):
    """1.0.8.7: a row matched to a stat whose number is in its own text has no hover tip;
    its right-click menu stays; other rows keep theirs."""

    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def test_no_tip_on_an_affinity_row_and_its_right_click_stays(self):
        from windhover.ui.price_window import RowWidget
        _, _, rows = mod_rows(REAL_COPY_REBUILT)
        for row in rows:
            self.assertTrue(row.can_choose_stat)      # the menu still has its choice
            widget = RowWidget(row)
            self.assertEqual(widget.text.toolTip(), "")
            self.assertEqual(widget.badges.toolTip(), "")
            seen = []
            widget.match_requested.connect(seen.append)
            widget.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Reason.Mouse,
                                                      QPoint(1, 1), QPoint(1, 1)))
            self.assertEqual(seen, [widget])

    def test_other_rows_keep_their_tips(self):
        from windhover.ui.price_window import RowWidget
        rare = ("Item Class: Rings\nRarity: Rare\nDoom Loop\nRuby Ring\n--------\n"
                "Item Level: 80\n--------\n{ Prefix Modifier \"Hale\" (Tier: 1) }\n"
                "+30(25-35) to maximum Life\n")
        stats = TradeStats.from_data({"result": [{
            "id": "explicit", "label": "Explicit",
            "entries": [{"id": "explicit.stat_3299347043", "text": "+# to maximum Life",
                         "type": "explicit"}]}]})
        view = build_price_view(parse_item(rare), None, stats)
        row = next(r for r in view.rows if r.text == "+30 to maximum Life")
        self.assertIsNotNone(row.value)
        self.assertTrue(row.can_choose_stat)
        self.assertIn("Right-click: choose another trade stat for this line.",
                      RowWidget(row).text.toolTip())


class RealCopyTests(unittest.TestCase):
    """1.0.8.6: the real in-game copy's form (rebuilt, see the module doc)."""

    def test_both_lines_match_ticked_and_are_sent_whole(self):
        item, view, rows = mod_rows(REAL_COPY_REBUILT)
        self.assertEqual([(r.text, r.stat_id, r.enabled, r.note) for r in rows],
                         [("Grants Lesser Bewitchment Affinity", "explicit.stat_1867001943|19",
                           True, ""),
                          ("Grants Moderate Tumble Affinity", "explicit.stat_3850797892|36",
                           True, "")])
        self.assertEqual(stat_filters(item, view),
                         [("explicit.stat_1867001943|19", None),
                          ("explicit.stat_3850797892|36", None)])
        for f in build_query(item, view, STATS.rules).to_json()["query"]["stats"][0]["filters"]:
            self.assertNotIn("value", f)   # never {"option": …}: the site lists no such stat

    def test_the_sellers_note_is_skipped_silently(self):
        item = parse_item(REAL_COPY_REBUILT)
        self.assertEqual(item.unrecognised, [])   # no "new game text" warning, no Save prompt
        self.assertEqual(item.price_note, "~b/o 10 chaos")
        _, view, _ = mod_rows(REAL_COPY_REBUILT)
        self.assertFalse(any("Note" in r.text for r in view.rows))

    def test_a_note_on_any_item_is_never_a_mod(self):
        rare = ("Item Class: Rings\nRarity: Rare\nDoom Loop\nRuby Ring\n--------\n"
                "Item Level: 80\n--------\n+30 to maximum Life\n--------\nNote: ~price 1 exalted\n")
        item = parse_item(rare)
        self.assertEqual((item.unrecognised, item.price_note), ([], "~price 1 exalted"))
        self.assertEqual([s.text for m in item.mods for s in m.stats], ["+30 to maximum Life"])

    def test_a_greater_affinity(self):
        item, view, rows = mod_rows(rebuilt_copy("Grants Greater Bewitchment Affinity",
                                                 "Grants Moderate Tumble Affinity", "(...)"))
        self.assertEqual([(r.stat_id, r.enabled) for r in rows],
                         [("explicit.stat_2541588780|19", True),
                          ("explicit.stat_3850797892|36", True)])
        self.assertEqual(stat_filters(item, view)[0], ("explicit.stat_2541588780|19", None))

    def test_any_id_with_a_choice_is_sent_as_listed(self):
        """'Allocates <notable>' and the belts' 'Legacy of …' too: as the site's own listings
        name such a mod (a saved fetch: "explicit.stat_264262054|2")."""
        from windhover.pricing.query_builder import _stat_filter
        self.assertEqual(_stat_filter("explicit.stat_2954116742|11184", None, None).to_json(),
                         {"id": "explicit.stat_2954116742|11184", "disabled": False})
        self.assertEqual(_stat_filter("explicit.stat_3299347043", 50, None).to_json(),
                         {"id": "explicit.stat_3299347043", "disabled": False,
                          "value": {"min": 50}})

    def test_compare_and_copy_for_pob_get_the_lines(self):
        """The browser's Compare and Copy for PoB write a listing's item as text for Path of
        Building (items/from_listing.py, pob/rules.py; no stat matching there): a stand-in
        listing of this jewel in the site's format keeps both lines."""
        from windhover.items.from_listing import listing_text
        from windhover.pob.rules import to_pob_text
        listing = {"rarity": "Unique", "name": "Pale Sovereign's Demand", "baseType": "Diamond",
                   "typeLine": "Diamond", "frameType": 3, "ilvl": 82, "identified": True,
                   "explicitMods": [{"description": "Grants Lesser Bewitchment Affinity",
                                     "domain": "explicit"},
                                    {"description": "Grants Moderate Tumble Affinity",
                                     "domain": "explicit"}]}
        text = to_pob_text(listing_text(listing))
        self.assertIn("{ Unique Modifier }\nGrants Lesser Bewitchment Affinity\n"
                      "{ Unique Modifier }\nGrants Moderate Tumble Affinity", text)


FROM_NOTHING = """Item Class: Jewels
Rarity: Unique
From Nothing
Diamond
--------
Limited to: 1
Radius: Small
--------
Item Level: 81
--------
{ Unique Modifier }
Passives in Radius of Whispers of Doom() can be Allocated
without being connected to your tree — Unscalable Value
--------
Corrupted
"""
"""Rebuilt from a player's screenshot of the item and the price window (NOT a real copy)."""


class EmptyMarkerTests(unittest.TestCase):
    """From Nothing's keystone is followed by an empty "()": its lines matched nothing, so their
    tick boxes couldn't be clicked."""

    def test_from_nothing_is_searched_by_its_keystone(self):
        ident = "explicit.stat_2422708892|47759"
        stats = TradeStats.from_data({"result": [{
            "id": "explicit", "label": "Explicit",
            "entries": [{"id": ident, "type": "explicit",
                         "text": "Passives in Radius of Whispers of Doom can be Allocated\n"
                                 "without being connected to your tree"}]}]})
        item = parse_item(FROM_NOTHING)
        view = build_price_view(item, None, stats)
        rows = [r for r in view.rows if r.section == "Mods"]
        self.assertEqual([(r.text, r.stat_id, r.searchable, r.enabled) for r in rows], [(
            "Passives in Radius of Whispers of Doom can be Allocated "
            "without being connected to your tree", ident, True, True)])
        self.assertEqual([i for i, _ in stat_filters(item, view)], [ident])


if __name__ == "__main__":
    unittest.main()
