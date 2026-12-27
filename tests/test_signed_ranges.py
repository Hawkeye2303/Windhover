"""1.0.17: roll ranges with a sign inside. The maintainer's Ventor's Gamble showed
"+12(-40-+40)% to Fire Resistance, the trade site can't search this" for its three
resistances, and no total Elemental Resistance: the parser knew "(-25-25)" but no plus sign
inside the brackets, so the range stayed in the text and no trade stat fitted.

`RING` is the maintainer's in-game copy (Ctrl+Alt+C, 2026-12-27; item text only). The other
copies are made from it. The trade stats are entries of the site's own /data/stats."""
import re
import unittest

import tests  # noqa: F401  (adds src/ to sys.path)
from tests.test_multi_line_mods import site
from tests.test_pob import HAVE_POB_ENGINE, REAL_POB
from windhover.items import parse_item, parse_stat_line
from windhover.pob.rules import to_pob_text
from windhover.pricing.query_builder import build_query
from windhover.ui.item_view import from_copy
from windhover.ui.price_view import (CANT_SEARCH, NOT_RECOGNISED, UNREAD, UNRECOGNISED_NOTE,
                                     build_price_view)

RING = """Item Class: Rings
Rarity: Unique
Ventor's Gamble
Gold Ring
--------
Requires: Level 64
--------
Item Level: 81
--------
{ Implicit Modifier }
14(6-15)% increased Rarity of Items found
--------
{ Unique Modifier — Life }
+36(0-80) to maximum Life
{ Unique Modifier }
+20(0-20) to Spirit
{ Unique Modifier }
24(-25-25)% increased Rarity of Items found
{ Unique Modifier — Elemental, Fire, Resistance }
+12(-40-+40)% to Fire Resistance
{ Unique Modifier — Elemental, Cold, Resistance }
+31(-40-+40)% to Cold Resistance
{ Unique Modifier — Elemental, Lightning, Resistance }
+8(-40-+40)% to Lightning Resistance
--------
In a blaze of glory,
An anomaly defying all odds
The "unkillable" beast met the divine
And Ventor met his latest trophy.
"""
NEGATIVE = (RING.replace("+12(", "-15(").replace("+31(", "-31(")
            .replace("24(-25-25)% increased", "10(25--25)% reduced"))
FIRE, COLD, LIGHTNING = ("explicit.stat_3372524247", "explicit.stat_4220027924",
                         "explicit.stat_1671376347")
RARITY = "explicit.stat_3917489142"
TOTAL = "pseudo.pseudo_total_elemental_resistance"
STATS = site([
    ("implicit", "implicit.stat_3917489142", "#% increased Rarity of Items found"),
    ("explicit", RARITY, "#% increased Rarity of Items found"),
    ("explicit", "explicit.stat_3299347043", "# to maximum Life"),
    ("explicit", "explicit.stat_3981240776", "# to Spirit"),
    ("explicit", FIRE, "#% to Fire Resistance"),
    ("explicit", COLD, "#% to Cold Resistance"),
    ("explicit", LIGHTNING, "#% to Lightning Resistance"),
    ("explicit", "explicit.stat_2901986750", "#% to all Elemental Resistances"),
    ("explicit", "explicit.stat_681332047", "#% increased Attack Speed"),
    ("pseudo", TOTAL, "+#% total Elemental Resistance"),
    ("pseudo", "pseudo.pseudo_total_life", "+# total maximum Life"),
])


def view_of(text):
    return build_price_view(parse_item(text), None, STATS)


def by_stat(text):
    return {r.stat_id: r for r in view_of(text).rows if r.stat_id}


def rare(*lines):
    return "\n".join(["Item Class: Rings", "Rarity: Rare", "Test Coil", "Ruby Ring", "--------",
                      "Item Level: 80", "--------", *lines]) + "\n"


class ReadingTests(unittest.TestCase):
    def test_every_way_a_range_is_written(self):
        cases = {
            "+12(-40-+40)%": (12, (-40, 40)), "-15(-40-+40)%": (-15, (-40, 40)),
            "+12(+5-+40)%": (12, (5, 40)), "-15(-40--5)%": (-15, (-40, -5)),
            "+12(+40--40)%": (12, (40, -40)), "24(-25-25)%": (24, (-25, 25)),
            "+1.5(-2.5-+2.5)%": (1.5, (-2.5, 2.5)), "+52(60)%": (52, (60, 60)),
            "-3(-5)%": (-3, (-5, -5)), "+3(+5)%": (3, (5, 5)),
            "+12(-40\u2013+40)%": (12, (-40, 40)), "+12(\u221240\u2014+40)%": (12, (-40, 40)),
            "\u221215(\u221240\u2212+40)%": (-15, (-40, 40)),
            "+12(\u201140\u2011+40)%": (12, (-40, 40)),
            "+12(-40% - +40%)%": (12, (-40, 40)), "+12(-40 to +40)%": (12, (-40, 40)),
        }
        for number, (value, roll) in cases.items():
            line = parse_stat_line(number + " to Fire Resistance")
            with self.subTest(number):
                self.assertEqual((line.values, line.ranges, line.unread), ((value,), (roll,), False))
                self.assertEqual(line.template, ("-" if value < 0 else "+")*(number[0] not in "0123456789")
                                 + "#% to Fire Resistance")
                self.assertNotRegex(line.text, r"[()]")

    def test_brackets_that_are_no_range_stay(self):
        line = parse_stat_line("Grants a (small) bonus of 5% (Local)")
        self.assertEqual((line.text, line.unread), ("Grants a (small) bonus of 5% (Local)", False))

    def test_an_unknown_bracket_never_reaches_the_text(self):
        line = parse_stat_line("+12(-40|40|x)% to Fire Resistance")
        self.assertEqual((line.text, line.values, line.unread),
                         ("+12% to Fire Resistance", (12,), True))

    def test_the_tooltip_dims_the_whole_range(self):
        line = next(l for s in from_copy(parse_item(RING)).sections for l in s.lines
                    if "Fire" in l.text)
        self.assertEqual(line.parts(), [("+12", False), ("(-40-+40)", True),
                                        ("% to Fire Resistance", False)])


class RingTests(unittest.TestCase):
    def test_the_ring_as_any_other(self):
        rows = by_stat(RING)
        for stat, value in ((FIRE, 12), (COLD, 31), (LIGHTNING, 8), (RARITY, 24)):
            row = rows[stat]
            self.assertEqual((row.value, row.note, row.searchable, row.max), (value, "", True, None))
            self.assertLessEqual(row.min, value)
        self.assertEqual((rows[TOTAL].value, rows[TOTAL].enabled, rows[TOTAL].max), (51, True, None))
        self.assertLess(rows[TOTAL].min, 51)

    def test_negative_rolls_get_a_minimum_below_the_item(self):
        rows = by_stat(NEGATIVE)
        for stat, value in ((FIRE, -15), (COLD, -31), (TOTAL, -38)):
            row = rows[stat]
            self.assertEqual((row.value, row.max, row.enabled), (value, None, False), row.text)
            self.assertLess(row.min, value)
            self.assertGreater(row.min, value * 1.25)

    def test_reduced_is_searched_as_a_negative_increase(self):
        item = parse_item(NEGATIVE)
        view = build_price_view(item, None, STATS)
        for r in view.rows:
            r.enabled = r.stat_id in (RARITY, FIRE)
        query = build_query(item, view, STATS.rules).to_json()["query"]
        sent = {f["id"]: f["value"] for g in query["stats"] for f in g["filters"]
                if not f.get("disabled")}
        self.assertEqual(set(sent), {RARITY, FIRE})
        for stat, value in ((RARITY, -10), (FIRE, -15)):
            self.assertEqual(set(sent[stat]), {"min"})
            self.assertLess(sent[stat]["min"], value)

    def test_no_row_shows_a_range(self):
        for text in (RING, NEGATIVE, RING.replace("(-40-+40)", "(-40|x|+40)"),
                     RING.replace("+12(-40-+40)% to Fire", "+12(-40|x|+40)% to Blorb")):
            for row in view_of(text).rows:
                self.assertNotRegex(row.text, r"\d\(", row.text)

    def test_a_small_negative_roll_still_gets_a_lower_minimum(self):
        for value in (-1, -2, -5):
            row = by_stat(RING.replace("+12(", f"{value}("))[FIRE]
            self.assertLess(row.min, value)

    def test_a_line_that_is_always_negative_stays_a_drawback(self):
        row = by_stat(RING.replace("+12(-40-+40)", "-15(-20--10)"))[FIRE]
        self.assertEqual((row.min, row.enabled), (None, False))
        self.assertGreater(row.max, -15)


class NoteTests(unittest.TestCase):
    def note(self, line):
        view = view_of(RING.replace("+20(0-20) to Spirit", line))
        return view, next(r for r in view.rows if "Blorb" in r.text or "Spirit" in r.text
                          or "Rarity while" in r.text)

    def test_words_the_site_lacks(self):
        self.assertEqual(self.note("+20(0-20) to Blorbs")[1].note, CANT_SEARCH)

    def test_a_line_we_failed_to_read(self):
        view, row = self.note("+20(0|x|20) to Blorbs")
        self.assertEqual((row.note, row.text, row.min, row.max, row.searchable),
                         (UNREAD, "+20 to Blorbs", None, None, False))
        self.assertTrue(view.unread)
        self.assertIn(UNRECOGNISED_NOTE, view.notes)
        self.assertNotEqual(row.section, NOT_RECOGNISED)

    def test_words_the_site_has_are_never_called_unsearchable(self):
        self.assertTrue(STATS.knows_words("+#% to Fire Resistance"))
        self.assertTrue(STATS.knows_words("#% reduced Rarity of Items found"))
        self.assertFalse(STATS.knows_words("+# to Blorbs"))


class OrdinaryItemTests(unittest.TestCase):
    """Three ordinary rings give what they always gave."""

    def test_positive_plain_and_fixed_negative(self):
        rows = by_stat(rare("{ Suffix Modifier \"of A\" (Tier: 1) }", "+40(36-40)% to Fire Resistance",
                            "{ Suffix Modifier \"of B\" (Tier: 1) }", "+30(26-30)% to Cold Resistance"))
        self.assertEqual((rows[FIRE].min, rows[FIRE].max, rows[TOTAL].value, rows[TOTAL].enabled),
                         (36, None, 70, True))
        rows = by_stat(rare("+40% to Fire Resistance", "+7% increased Attack Speed"))
        self.assertEqual((rows[FIRE].min, rows[FIRE].max), (36, None))
        rows = by_stat(rare("-20% to all Elemental Resistances"))
        self.assertEqual((rows["explicit.stat_2901986750"].min, rows["explicit.stat_2901986750"].max,
                          rows[TOTAL].max), (None, -18, -54))


class FindUpgradesTests(unittest.TestCase):
    def test_a_negative_line_is_nothing_to_keep(self):
        from windhover.pob.upgrade import Candidate, keep_results
        cands = [Candidate("+#% to Fire Resistance", "suffix", text="+45% to Fire Resistance",
                           stat_id=FIRE),
                 Candidate("#% increased Rarity of Items found", "suffix",
                           text="15% increased Rarity of Items found", stat_id=RARITY)]
        lines = ("+12% to Fire Resistance", "-15% to Fire Resistance",
                 "10% reduced Rarity of Items found", "-3% to Blorbs")
        probe = {"keepBase": {"metrics": {}, "dps": {}},
                 "keep": [{"text": l, "kind": "explicit", "metrics": {}, "dps": {}} for l in lines]}
        kept, fire, rarity, other = [r.candidate for r in keep_results(probe, cands)]
        self.assertEqual((kept.stat_id, kept.problem), (FIRE, ""))
        self.assertLess(kept.minimum, 12)
        self.assertEqual((fire.problem, rarity.problem),
                         ("a negative roll: nothing to keep",) * 2)
        self.assertIn("not one of the slot's own stats", other.problem)


class PobTextTests(unittest.TestCase):
    def test_ranges_as_path_of_building_reads_them(self):
        text = to_pob_text(NEGATIVE.replace("+8(-40-+40)", "+8(-40\u2013+40)"))
        for line in ("-15(-40-40)% to Fire Resistance", "+8(-40-40)% to Lightning Resistance",
                     "10(25--25)% reduced Rarity of Items found", "+36(0-80) to maximum Life"):
            self.assertIn(line, text.splitlines())
        self.assertIsNone(re.search(r"\([^()]*\+\d", text))


@unittest.skipUnless(HAVE_POB_ENGINE, "Path of Building (PoE2) isn't installed")
class RealPobTests(unittest.TestCase):
    def test_path_of_building_reads_the_resistances(self):
        from windhover.pob.client import PobWorker
        worker = PobWorker(REAL_POB)
        worker.start()
        try:
            for text, wanted in (
                    (RING, ("+12% to Fire Resistance", "+31% to Cold Resistance",
                            "+8% to Lightning Resistance")),
                    (NEGATIVE, ("-15% to Fire Resistance", "-31% to Cold Resistance"))):
                raw = worker.request("parse_item", {"raw": to_pob_text(text)})
                shown = [line["text"] for line in raw["lines"]]
                for line in wanted:
                    self.assertIn(line, shown)
                self.assertFalse([l for l in raw.get("unsupported") or () if "Resist" in str(l)])
        finally:
            worker.close()



if __name__ == "__main__":
    unittest.main()
