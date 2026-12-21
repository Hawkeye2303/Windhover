"""1.0.9.3: the blood vial lines of the Conquerors of Wraeclast league (suffixes named "of
Blood"). The maintainer's fractured Gold Ring showed "Enemies in your Storms have -17% to all
Elemental Resistances" as "no match known": the trade site lists the stat as "Enemies in
your Storms have #% to all Elemental Resistances" (explicit.stat_1427421137), and the
matcher dropped a sign only at the start of a line, never one inside it. Also: a two-line
blood vial stat's second line was a row of its own ("no match known"), and the lines the
site doesn't list at all said "no match known" with a "match…" link: now "not searchable on
the trade site right now", unticked, as a rolled choice the list lacks (1.0.8.6). 1.0.9.4: the
Storms line's negative value is its bonus (data/trade_matching.json "lower_is_better"), so it
starts ticked; any other negative value is still a drawback (v0.8.3).

`REAL_COPY_REBUILT` is rebuilt from a real in-game copy (Ctrl+Alt+C on the maintainer's
ring, 2026-12-21, not committed): its lines, ranges, headers and layout, with the item's
name and the seller's price note made up. The other copies are NOT real copies: each is one
blood vial mod from RePoE-fork's PoE2 mods (2026-12-12, domain "conquerors") written in the
real copy's layout, its range as the game writes it ("-17(-25--15)%", as in the real copy;
"15(15-20)%"). The trade stats are entries of the site's own /data/stats downloaded on
2026-12-21 (ids and texts as the app downloads them; no id is made up).
docs/pending-tests.md 1.0.9.3 has the in-game checks.
"""
import unittest

import tests  # noqa: F401  (adds src/ to sys.path)
from windhover.items import parse_item
from windhover.pricing.query_builder import build_query
from windhover.pricing.stat_match import TradeStats, drop_signs
from windhover.pricing.trade import TradeConfig
from windhover.ui.price_view import NO_MATCH, NOT_LISTED_NOW, build_price_view

# From the trade site's /data/stats of 2026-12-21: (group, id, text).
SITE_ENTRIES = [
    ("implicit", "implicit.stat_3917489142", "#% increased Rarity of Items found"),
    ("explicit", "explicit.stat_3917489142", "#% increased Rarity of Items found"),
    ("explicit", "explicit.stat_736967255", "#% increased Chaos Damage"),
    ("explicit", "explicit.stat_1050105434", "# to maximum Mana"),
    ("explicit", "explicit.stat_3962278098", "#% increased Fire Damage"),
    ("explicit", "explicit.stat_1427421137",
     "Enemies in your Storms have #% to all Elemental Resistances"),
    ("explicit", "explicit.stat_1671376347", "#% to Lightning Resistance"),
    ("explicit", "explicit.stat_513747733", "#% increased bonuses gained from left Equipped Ring"),
    ("explicit", "explicit.stat_969061981", "Grants Skill: Impurity"),
    ("explicit", "explicit.stat_3793216008",
     "Pinned you inflict on Rare or Unique targets can be Consumed # time before being removed"),
    ("explicit", "explicit.stat_1094683419",
     "Skills which can be boosted by Elemental Ground Surfaces can\nalso be Boosted by Blood Ground"),
    ("explicit", "explicit.stat_264262054|5", "Legacy of Gold"),
    ("explicit", "explicit.stat_264262054|7", "Legacy of Jade"),
    ("explicit", "explicit.stat_3834562438", "Gain # Darkness on Hit with Chaos Skills"),
    ("explicit", "explicit.stat_3954735777", "#% chance to Poison on Hit with Attacks"),
    ("explicit", "explicit.stat_1484026495", "+# maximum stacks of Puppet Master"),
    ("fractured", "fractured.stat_736967255", "#% increased Chaos Damage"),
    ("fractured", "fractured.stat_1050105434", "# to maximum Mana"),
    ("explicit", "explicit.stat_2923486259", "#% to Chaos Resistance"),
    ("fractured", "fractured.stat_1427421137",
     "Enemies in your Storms have #% to all Elemental Resistances"),
]


def site_stats() -> TradeStats:
    groups: dict[str, list] = {}
    for group, stat_id, text in SITE_ENTRIES:
        groups.setdefault(group, []).append({"id": stat_id, "text": text, "type": group})
    return TradeStats.from_data({"result": [{"id": g, "label": g.title(), "entries": e}
                                            for g, e in groups.items()]})


STATS = site_stats()
CONFIG = TradeConfig.from_file()
STORMS = "explicit.stat_1427421137"

REAL_COPY_REBUILT = """Item Class: Rings
Rarity: Rare
Gloom Coil
Gold Ring
--------
Requires: Level 65
--------
Item Level: 82
--------
{ Implicit Modifier }
13(6-15)% increased Rarity of Items found
--------
{ Fractured Prefix Modifier "Vile" (Tier: 1) — Damage, Chaos }
36(35-40)% increased Chaos Damage
{ Fractured Prefix Modifier "Gentian" (Tier: 5) — Mana }
+99(90-104) to maximum Mana
{ Prefix Modifier "Magmatic" (Tier: 1) — Damage, Elemental, Fire }
39(35-40)% increased Fire Damage
{ Fractured Suffix Modifier "of Blood" (Tier: 1) }
Enemies in your Storms have -17(-25--15)% to all Elemental Resistances
{ Suffix Modifier "of Ephij" (Tier: 1) — Elemental, Lightning, Resistance }
+41(41-45)% to Lightning Resistance
{ Crafted Suffix Modifier "of Archaeology" (Tier: 1) }
17(15-18)% increased Rarity of Items found
--------
Fractured Item
--------
Note: ~b/o 10 divine
"""


def blood_copy(item_class: str, base: str, *lines: str) -> str:
    """One blood vial suffix in the real copy's layout: REBUILT, not a real copy."""
    body = "\n".join(lines)
    return (f"Item Class: {item_class}\nRarity: Rare\nGloom Coil\n{base}\n--------\n"
            "Requires: Level 65\n--------\nItem Level: 82\n--------\n"
            f'{{ Suffix Modifier "of Blood" (Tier: 1) }}\n{body}\n')


def mod_rows(text: str):
    item = parse_item(text)
    view = build_price_view(item, stats=STATS)
    return item, view, [r for r in view.rows if r.section == "Mods"]


def stat_filters(item, view):
    q = build_query(item, view, STATS.rules)
    q.validate(CONFIG)
    return [(f["id"], f.get("value")) for g in q.to_json()["query"].get("stats", [])
            for f in g["filters"]]


class SignInsideTheLineTests(unittest.TestCase):
    def test_the_sign_before_a_number_inside_a_line_goes_into_the_value(self):
        template = "Enemies in your Storms have -#% to all Elemental Resistances"
        self.assertEqual(drop_signs(template),
                         "Enemies in your Storms have #% to all Elemental Resistances")
        match = STATS.match(template, "suffix", "Rings", (-17,))
        self.assertEqual(match.id, STORMS)
        self.assertFalse(match.negate)   # the value is already -17
        self.assertEqual(match.rule, "exact")

    def test_a_dash_between_numbers_and_a_leading_sign_are_unchanged(self):
        self.assertEqual(drop_signs("Adds #-# Fire Damage"), "Adds #-# Fire Damage")
        self.assertEqual(drop_signs("+# to maximum Mana"), "# to maximum Mana")

    def test_the_text_as_written_still_wins(self):
        """A site text with the sign inside it keeps matching as written."""
        stats = TradeStats.from_data({"result": [{"id": "explicit", "entries": [
            {"id": "explicit.stat_1", "text": "Minions have +#% to all Resistances"},
            {"id": "explicit.stat_2", "text": "Minions have #% to all Resistances"}]}]})
        self.assertEqual(stats.match("Minions have +#% to all Resistances", "suffix").id,
                         "explicit.stat_1")
        self.assertEqual(stats.match("Minions have -#% to all Resistances", "suffix",
                                     values=(-5,)).id, "explicit.stat_2")


class RealCopyTests(unittest.TestCase):
    def setUp(self):
        self.item, self.view, self.rows = mod_rows(REAL_COPY_REBUILT)
        self.storms = next(r for r in self.rows if r.stat_id == STORMS)

    def test_every_line_of_the_ring_matches(self):
        self.assertTrue(all(r.searchable for r in self.rows), [r.text for r in self.rows])
        self.assertFalse(self.item.unrecognised)

    def test_the_storms_line_is_searched_at_most_its_value(self):
        """Lower is better here (enemies lose more resistance): a maximum slightly above
        -17, no minimum, so a search finds rings at least as strong (-15 to -25)."""
        row = self.storms
        self.assertEqual(row.text, "Enemies in your Storms have -17% to all Elemental Resistances")
        self.assertEqual(row.value, -17)
        self.assertIsNone(row.min)
        self.assertEqual(row.max, -15)
        self.assertFalse(row.negate)
        self.assertTrue(row.enabled)   # 1.0.9.4: on the "lower_is_better" list, a bonus
        self.assertEqual(row.note, "")
        self.assertEqual(row.fractured_id, "fractured.stat_1427421137")
        self.assertIn("Fractured", row.kinds)

    def test_the_query_asks_for_at_most_minus_15(self):
        for row in self.view.rows:
            row.enabled = row.stat_id == STORMS
        self.assertEqual(stat_filters(self.item, self.view), [(STORMS, {"max": -15})])
        self.storms.fractured_only = True
        self.assertEqual(stat_filters(self.item, self.view),
                         [("fractured.stat_1427421137", {"max": -15})])


class LowerIsBetterTests(unittest.TestCase):
    """1.0.9.4: data/trade_matching.json "lower_is_better" (by trade stat id): a negative
    value there is the bonus and follows its section's usual tick; any other negative value
    is still a drawback (v0.8.3)."""

    def test_the_list_takes_any_group_and_choice(self):
        rules = STATS.rules
        for stat_id in (STORMS, "fractured.stat_1427421137", "desecrated.stat_1427421137|3"):
            self.assertTrue(rules.is_lower_better(stat_id), stat_id)
        self.assertFalse(rules.is_lower_better("explicit.stat_2923486259"))

    def test_the_storms_line_starts_ticked_and_searches_at_most_minus_15(self):
        item, view, rows = mod_rows(REAL_COPY_REBUILT)
        storms = next(r for r in rows if r.stat_id == STORMS)
        self.assertTrue(storms.enabled)
        self.assertEqual((storms.min, storms.max), (None, -15))
        self.assertIn((STORMS, {"max": -15}), stat_filters(item, view))

    def test_the_storms_line_follows_tick_all_mods(self):
        item = parse_item(REAL_COPY_REBUILT)
        view = build_price_view(item, stats=STATS, mods_ticked=False)
        self.assertFalse(next(r for r in view.rows if r.stat_id == STORMS).enabled)

    def test_an_ordinary_negative_value_is_still_a_drawback(self):
        text = REAL_COPY_REBUILT.replace(
            "+41(41-45)% to Lightning Resistance", "-12(-15--10)% to Chaos Resistance")
        item, view, rows = mod_rows(text)
        chaos = next(r for r in rows if r.stat_id == "explicit.stat_2923486259")
        self.assertEqual((chaos.value, chaos.enabled, chaos.min, chaos.max),
                         (-12, False, None, -10))
        self.assertTrue(next(r for r in rows if r.stat_id == STORMS).enabled)


class OtherBloodVialLinesTests(unittest.TestCase):
    def one_row(self, *args):
        item, view, rows = mod_rows(blood_copy(*args))
        self.assertEqual(len(rows), 1, [r.text for r in rows])
        return item, view, rows[0]

    def test_a_rolled_range(self):
        _, _, row = self.one_row("Belts", "Heavy Belt",
                                 "15(15-20)% increased bonuses gained from left Equipped Ring")
        self.assertEqual((row.stat_id, row.min, row.max, row.enabled),
                         ("explicit.stat_513747733", 13, None, True))

    def test_a_granted_skill(self):
        _, _, row = self.one_row("Amulets", "Gold Amulet", "Grants Skill: Impurity")
        self.assertEqual((row.stat_id, row.value, row.enabled),
                         ("explicit.stat_969061981", None, True))

    def test_a_fixed_number_and_a_plus_inside_the_line(self):
        _, _, row = self.one_row("Amulets", "Gold Amulet", "Gain 1 Darkness on Hit with Chaos Skills")
        self.assertEqual((row.stat_id, row.min), ("explicit.stat_3834562438", 1))
        _, _, row = self.one_row("Gloves", "Suede Bracers", "Pinned you inflict on Rare or Unique "
                                 "targets can be Consumed +1 time before being removed")
        self.assertEqual((row.stat_id, row.min), ("explicit.stat_3793216008", 1))

    def test_a_two_line_stat_is_one_row(self):
        item, view, row = self.one_row(
            "Amulets", "Gold Amulet",
            "Skills which can be boosted by Elemental Ground Surfaces can",
            "also be Boosted by Blood Ground")
        self.assertEqual(row.stat_id, "explicit.stat_1094683419")
        self.assertEqual(row.text, "Skills which can be boosted by Elemental Ground Surfaces "
                                   "can also be Boosted by Blood Ground")
        self.assertTrue(row.enabled)
        self.assertEqual(stat_filters(item, view), [("explicit.stat_1094683419", None)])

    def test_a_choice_is_sent_whole(self):
        item, view, row = self.one_row("Belts", "Heavy Belt", "Legacy of Gold(…)")
        self.assertEqual(row.stat_id, "explicit.stat_264262054|5")
        self.assertEqual(stat_filters(item, view), [("explicit.stat_264262054|5", None)])

    def test_lines_the_site_does_not_list_are_never_guessed(self):
        for args in (("Sceptres", "Rattling Sceptre", "20(20-30)% increased Effect of Puppet Master"),
                     ("Bows", "Shortbow", "Always Poison on Hit with Attacks"),
                     ("Quarterstaves", "Wrapped Quarterstaff", "10(10-20)% chance to Daze on Hit")):
            with self.subTest(args[2]):
                item, view, row = self.one_row(*args)
                self.assertIsNone(row.stat_id)
                self.assertEqual(row.note, NOT_LISTED_NOW)
                self.assertFalse(row.enabled)
                self.assertFalse(row.can_match_by_hand)   # no "match…" link
                self.assertEqual(stat_filters(item, view), [])

    def test_other_suffixes_keep_no_match_known(self):
        text = blood_copy("Rings", "Gold Ring", "10(10-20)% chance to Daze on Hit").replace(
            '"of Blood"', '"of the Test"')
        _, _, rows = mod_rows(text)
        self.assertEqual(rows[0].note, NO_MATCH)
        self.assertTrue(rows[0].can_match_by_hand)


if __name__ == "__main__":
    unittest.main()
