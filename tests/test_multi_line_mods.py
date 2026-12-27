"""1.0.16.44: a mod the game writes over several lines is one row when the trade site has one
stat for the lines together. The maintainer's The Fallen Formation showed "Allies in your
Presence gain added Attack Damage equal" and "to 18(10-15)% of your main hand Weapon's damage"
as two rows that couldn't be searched, the second "fixed on this unique" although it rolls:
the site has the two lines as one stat with a line break, and only a second line without a
number was joined (1.0.9.3).

`FORMATION` is the maintainer's in-game copy (Ctrl+Alt+C, 2026-12-27; item text only). The
other copies are made from it or from Path of Building's item data, in the same layout. The
trade stats are entries of the site's own /data/stats (ids and texts as downloaded)."""
import unittest
import unittest.mock
from pathlib import Path

import tests  # noqa: F401  (adds src/ to sys.path)
from tests.test_pob import HAVE_POB_ENGINE, REAL_POB
from windhover.items import parse_item
from windhover.items.from_listing import listing_text
from windhover.pob import upgrade
from windhover.pob.rules import to_pob_text
from windhover.pricing.listing_link import certain_lines
from windhover.pricing.query_builder import build_query
from windhover.pricing.stat_coverage import GameLine, check_game, evidence_from_fetch
from windhover.pricing.stat_match import TradeStats, join_lines
from windhover.items.parser import parse_stat_line
from windhover.ui.price_view import CANT_SEARCH, FIXED_UNIQUE, build_price_view

ALLIES = "explicit.stat_3868419741"
WHOLE = "Allies in your Presence gain added Attack Damage equal to {}% of your main hand Weapon's damage"
FORMATION = Path(tests.FIXTURES / "items" / "unique_two_line_mod.txt").read_text(encoding="utf-8")
UNCORRUPTED = (FORMATION.replace("18(10-15)%", "15(10-15)%").replace("+52(60)", "+60")
               .replace("--------\nCorrupted\n", ""))

SITE = [
    ("implicit", "implicit.stat_1004011302", "#% increased Cooldown Recovery Rate"),
    ("explicit", "explicit.stat_1004011302", "#% increased Cooldown Recovery Rate"),
    ("explicit", "explicit.stat_2451402625", "#% increased Armour and Evasion"),
    ("explicit", "explicit.stat_3981240776", "# to Spirit"),
    ("explicit", "explicit.stat_538848803", "# to Strength and Dexterity"),
    ("explicit", "explicit.stat_3325883026", "# Life Regeneration per second"),
    ("explicit", ALLIES, "Allies in your Presence gain added Attack Damage equal\n"
                         "to #% of your main hand Weapon's damage"),
    ("explicit", "explicit.stat_3299347043", "# to maximum Life"),
    ("explicit", "explicit.stat_1062208444", "#% increased Armour (Local)"),
    ("explicit", "explicit.stat_3917489142", "#% increased Rarity of Items found"),
    ("explicit", "explicit.stat_1602191394", "#% increased Rarity of Items found\n"
                                             "Your other Modifiers to Rarity of Items found do not apply"),
    ("explicit", "explicit.stat_331648983", "When you Reload, triggers Gemini Surge to alternately\n"
                                            "gain # Cold Surge or # Fire Surge"),
    ("explicit", "explicit.stat_2626360934", "Wind Skills which can be boosted by Elemental Ground "
                                             "Surfaces count\nas being boosted by Chilled Ground"),
    ("explicit", "explicit.stat_1555892157", "Wind Skills which can be boosted by Elemental Ground "
                                             "Surfaces have #% chance\nto count as being boosted by Ignited Ground"),
]


def site(entries=SITE) -> TradeStats:
    groups: dict[str, list] = {}
    for group, stat_id, text in entries:
        groups.setdefault(group, []).append({"id": stat_id, "text": text, "type": group})
    return TradeStats.from_data({"result": [{"id": g, "label": g, "entries": e}
                                            for g, e in groups.items()]})


STATS = site()


def rows(text, stats=STATS):
    return [r for r in build_price_view(parse_item(text), None, stats).rows
            if r.key.startswith("stat:") and r.section != "Pseudo"]


def copy(*lines, rarity="Unique", item_class="Body Armours", base="Lamellar Mail"):
    return "\n".join([f"Item Class: {item_class}", f"Rarity: {rarity}", "Test Item", base,
                      "--------", "Item Level: 82", "--------", *lines]) + "\n"


class FallenFormationTests(unittest.TestCase):
    def test_every_line_of_the_corrupted_copy_with_its_own_numbers(self):
        found = {r.stat_id: (r.value, r.note) for r in rows(FORMATION)}
        self.assertEqual(found, {
            "implicit.stat_1004011302": (16, ""), "explicit.stat_2451402625": (117, ""),
            "explicit.stat_3981240776": (52, ""), "explicit.stat_538848803": (12, ""),
            "explicit.stat_3325883026": (9.7, ""), ALLIES: (18, "")})

    def test_one_row_with_a_value_and_a_minimum(self):
        for text, roll in ((FORMATION, 18), (UNCORRUPTED, 15)):
            row, = [r for r in rows(text) if "main hand" in r.text or "Allies" in r.text]
            self.assertEqual((row.text, row.stat_id, row.value, row.searchable, row.fixed_unique),
                             (WHOLE.format(roll), ALLIES, roll, True, False))
            self.assertIsNotNone(row.min)
            self.assertLessEqual(row.min, roll)

    def test_the_query_asks_for_that_one_stat(self):
        item = parse_item(FORMATION)
        view = build_price_view(item, None, STATS)
        for r in view.rows:
            r.enabled = r.stat_id == ALLIES
        row, = [r for r in view.rows if r.enabled]
        query = build_query(item, view, STATS.rules).to_json()["query"]
        ticked = [f for g in query["stats"] for f in g["filters"] if not f.get("disabled")]
        self.assertEqual(ticked, [{"id": ALLIES, "disabled": False, "value": {"min": row.min}}])

    def test_without_headers_only_the_exact_text_is_joined(self):
        plain = copy("+52 to Spirit", "Allies in your Presence gain added Attack Damage equal",
                     "to 18% of your main hand Weapon's damage", "+12 to Strength and Dexterity")
        self.assertEqual([(r.stat_id, r.value) for r in rows(plain)],
                         [("explicit.stat_3981240776", 52), (ALLIES, 18),
                          ("explicit.stat_538848803", 12)])
        other = copy("When you Reload, triggers Gemini Surge to alternately",
                     "gain 6 Cold Surges or 6 Fire Surges")   # the site words it for one
        self.assertEqual(len(rows(other)), 2)

    def test_never_fixed_when_the_mod_has_a_range(self):
        row, = rows(copy("{ Unique Modifier }", "18(10-15)% of something the site lacks"))
        self.assertEqual((row.note, row.fixed_unique), (CANT_SEARCH, False))
        first, second = rows(copy("{ Unique Modifier }", "Something the site lacks",
                                  "that rolls 18(10-15)% of the time"))
        self.assertEqual((first.note, second.note), (CANT_SEARCH, CANT_SEARCH))
        skysliver = copy("{ Unique Modifier }", "No Physical Damage").replace("Test Item", "Skysliver")
        row, = rows(skysliver)   # data/fixed_unique_lines.json
        self.assertEqual((row.note, row.fixed_unique), (FIXED_UNIQUE, True))
        row, = rows(copy("{ Unique Modifier }", "Something fixed the site lacks"))
        self.assertEqual((row.note, row.fixed_unique), (CANT_SEARCH, False))   # nobody knows
        row, = rows(copy("Something the site lacks"))   # no headers: nobody knows
        self.assertEqual(row.note, CANT_SEARCH)


class SeveralStatsTests(unittest.TestCase):
    def test_two_real_stats_under_one_header_stay_two_rows(self):
        for rarity, header in (("Rare", '{ Prefix Modifier "Test" (Tier: 3) — Life, Defences }'),
                               ("Unique", "{ Unique Modifier }")):
            found = rows(copy(header, "30(27-32)% increased Armour", "+25(20-30) to maximum Life",
                              rarity=rarity))
            self.assertEqual([(r.stat_id, r.value) for r in found],
                             [("explicit.stat_1062208444", 30), ("explicit.stat_3299347043", 25)])

    def test_a_stat_over_two_lines_beside_another_stat(self):
        found = rows(copy("{ Unique Modifier }", "+25(20-30) to maximum Life",
                          "Allies in your Presence gain added Attack Damage equal",
                          "to 12(10-15)% of your main hand Weapon's damage"))
        self.assertEqual([(r.stat_id, r.value) for r in found],
                         [("explicit.stat_3299347043", 25), (ALLIES, 12)])

    def test_the_longer_stat_wins_over_its_first_line(self):
        """Path of Building: these two lines are stat 1602191394, not the ordinary Rarity."""
        row, = rows(copy("{ Unique Modifier }", "17(15-20)% increased Rarity of Items found",
                         "Your other Modifiers to Rarity of Items found do not apply"))
        self.assertEqual((row.stat_id, row.value), ("explicit.stat_1602191394", 17))
        row, = rows(copy("{ Unique Modifier }", "17(15-20)% increased Rarity of Items found"))
        self.assertEqual(row.stat_id, "explicit.stat_3917489142")

    def test_other_wordings_of_the_same_stat(self):
        cases = {
            ("When you Reload, triggers Gemini Surge to alternately",
             "gain 6(2-6) Cold Surges or 6(2-6) Fire Surges"): ("explicit.stat_331648983", 6),
            ("Wind Skills which can be boosted by Elemental Ground Surfaces count",
             "as being boosted by Shocked Ground"): ("explicit.stat_2626360934", None),
            ("Wind Skills which can be boosted by Elemental Ground Surfaces have:",
             "40(25-50)% chance to count as being boosted by Ignited Ground,",
             "40(25-50)% chance to count as being boosted by Shocked Ground,",
             "40(25-50)% chance to count as being boosted by Chilled Ground"):
                ("explicit.stat_1555892157", 40)}
        for lines, want in cases.items():
            row, = rows(copy("{ Unique Modifier }", *lines))
            self.assertEqual((row.stat_id, row.value), want, lines[0])

    def test_joined_numbers_keep_their_order(self):
        whole = join_lines([parse_stat_line("Lose 50(40-60)% to gain"), parse_stat_line("7 of it")])
        self.assertEqual((whole.template, whole.values, len(whole.ranges)),
                         ("Lose #% to gain # of it", (50, 7), 2))


class OtherPlacesTests(unittest.TestCase):
    MOD = {"description": "Allies in your [Presence] gain added Attack Damage equal\n"
                          "to 13% of your main hand Weapon's damage", "hash": f"stat.{ALLIES}"}
    ITEM = {"rarity": "Unique", "name": "The Fallen Formation", "typeLine": "Lamellar Mail",
            "baseType": "Lamellar Mail", "ilvl": 80, "identified": True,
            "properties": [{"name": "[BodyArmours|Body Armour]", "values": []}],
            "explicitMods": [MOD]}

    def test_a_listings_text_reads_as_the_same_one_row(self):
        row, = rows(listing_text(self.ITEM))
        self.assertEqual((row.stat_id, row.value), (ALLIES, 13))

    def test_the_link_to_one_listing_uses_it(self):
        self.assertEqual(certain_lines(self.ITEM), [(ALLIES, 13)])
        uses = {"description": "Adds Ritual Altars to a Map\n10 uses remaining",
                "hash": "stat.implicit.stat_1"}
        self.assertEqual(certain_lines({"implicitMods": [uses]}), [])   # the uses are no roll

    def test_the_coverage_check_and_the_evidence_join_them(self):
        lines = ("Allies in your Presence gain added Attack Damage equal",
                 "to 10(10-15)% of your main hand Weapon's damage")
        found = check_game(STATS, [GameLine("item:Coin", "Coin", "prefix", lines[0], after=lines[1:]),
                                   GameLine("item:Coin", "Coin", "prefix", lines[1], before=lines[:1])])
        self.assertEqual([r.match and r.match.id for r in found], [ALLIES, ALLIES])
        pair, = evidence_from_fetch({"result": [{"item": self.ITEM}]}, "f.json")
        self.assertEqual((pair.id, pair.template, pair.values), (ALLIES, WHOLE.format("#"), (13,)))

    def test_find_upgrades_offers_it_once(self):
        mod = {"desc": "Allies in your Presence gain added Attack Damage equal|"
                       "to #% of your main hand Weapon's damage", "affixtype": "SUFFIX",
               "affixes": [{"name": "Allies in your Presence gain added Attack Damage equal|"
                                    "to (10-12)% of your main hand Weapon's damage"}]}
        hybrid = {"desc": "#% increased Armour|+# to maximum Life", "affixtype": "PREFIX",
                  "affixes": [{"name": "(27-32)% increased Armour|+(20-30) to maximum Life"}]}
        with unittest.mock.patch.object(upgrade, "mod_pool", lambda _cls: [mod, hybrid]):
            cand, = upgrade.candidates("Amulets", frozenset(), STATS)
        self.assertEqual((cand.stat_id, cand.template, cand.minimum, cand.best, cand.problem),
                         (ALLIES, WHOLE.format("#"), 10, 12, ""))


@unittest.skipUnless(HAVE_POB_ENGINE, "Path of Building (PoE2) isn't installed")
class RealPobTests(unittest.TestCase):
    def test_pob_reads_and_counts_the_mod(self):
        from windhover.pob.client import PobWorker
        worker = PobWorker(REAL_POB)
        worker.start()
        try:
            for text, roll in ((FORMATION, 18), (listing_text(OtherPlacesTests.ITEM), 13)):
                raw = worker.request("parse_item", {"raw": to_pob_text(text)})
                self.assertTrue(raw["known"])
                self.assertIn(WHOLE.format(roll), [line["text"] for line in raw["lines"]])
                self.assertFalse([l for l in raw.get("unsupported") or () if "main hand" in str(l)])
        finally:
            worker.close()


if __name__ == "__main__":
    unittest.main()
