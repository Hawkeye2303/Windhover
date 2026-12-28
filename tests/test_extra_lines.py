"""1.0.17.3: mods with several lines (docs/price-checker.md "Mods with several lines"): the
main line first with its tier, the others under it; a line that is the same on every item
with the mod ("15% increased Light Radius" beside Mana Regeneration) starts unticked, on
everything but uniques, unless data/trade_matching.json "extra_lines" keeps it."""
import json
import re
import unittest
from unittest import mock

import tests
from tests.test_ui import QApplication, UiTestCase
from windhover.items import parse_item
from windhover.pricing.query_builder import build_query
from windhover.pricing.stat_match import MatchingRules, TradeStats
from windhover.ui.price_view import build_price_view

STATS = TradeStats.from_file(tests.FIXTURES / "pricing" / "trade_stats_subset.json")
LIGHT = "explicit.stat_1263695895"
HEARTH = """{ Suffix Modifier "of the Hearth" (Tier: 1) — Mana }
22(18-22)% increased Mana Regeneration Rate
15% increased Light Radius"""
RING = f"""Item Class: Rings
Rarity: Rare
Apocalypse Circle
Prismatic Ring
--------
Requires: Level 60
--------
Item Level: 80
--------
{{ Implicit Modifier — Elemental, Fire, Cold, Lightning, Resistance }}
+9(7-10)% to all Elemental Resistances
--------
{{ Prefix Modifier "Zaffre" (Tier: 1) — Mana }}
+178(165-179) to maximum Mana
{{ Prefix Modifier "Cremating" (Tier: 1) — Damage, Elemental, Fire, Attack }}
Adds 29(25-29) to 42(37-45) Fire damage to Attacks
{{ Suffix Modifier "of the Remora" (Tier: 1) — Life, Physical, Attack }}
Leech 7.64(7-7.9)% of Physical Attack Damage as Life
{HEARTH}
"""
SHINING = """{ Suffix Modifier "of Shining" (Tier: 3) — Attack }
15% increased Light Radius
+45(41-60) to Accuracy Rating"""
CHAOS_MAX = """{ Suffix Modifier "of Exile" (Tier: 3) — Chaos, Resistance }
+24(22-25)% to Chaos Resistance
+2% to Maximum Chaos Resistance"""


def copy(*mods, rarity="Rare", item_class="Rings", base="Gold Ring"):
    return "\n".join([f"Item Class: {item_class}", f"Rarity: {rarity}", "Example Loop", base,
                      "--------", "Item Level: 80", "--------", *mods]) + "\n"


def fixture(name):
    return (tests.FIXTURES / "items" / "advanced" / f"{name}.txt").read_text(encoding="utf-8")


def view_of(text, stats=STATS, **kwargs):
    return build_price_view(parse_item(text), None, stats, **kwargs)


def mods(text, **kwargs):
    """(text, ticked, under which text) of the item's own mod rows, in their order."""
    rows = [r for r in view_of(text, **kwargs).rows if r.key.startswith("stat:")]
    names = {r.key: r.text for r in rows}
    return [(r.text, r.enabled, names.get(r.extra_of, r.extra_of)) for r in rows]


def without_the_rule(text):
    """The rows as they were before 1.0.17.3: (text, ticked), in any order."""
    with mock.patch("windhover.ui.price_view._extra_lines", return_value={}), \
            mock.patch.object(MatchingRules, "worthless", return_value=False):
        return sorted((r.text, r.enabled) for r in view_of(text).rows)


def now(text):
    return sorted((r.text, r.enabled) for r in view_of(text).rows)


class RingTests(unittest.TestCase):
    def test_only_light_radius_changes(self):
        before, after = without_the_rule(RING), now(RING)
        self.assertEqual(set(before) - set(after), {("15% increased Light Radius", True)})
        self.assertEqual(set(after) - set(before), {("15% increased Light Radius", False)})

    def test_it_stands_under_mana_regeneration(self):
        regen = "22% increased Mana Regeneration Rate"
        self.assertEqual(mods(RING)[-2:], [(regen, True, ""),
                                           ("15% increased Light Radius", False, regen)])

    def test_the_search_leaves_it_out_until_it_is_ticked(self):
        view, item = view_of(RING), parse_item(RING)
        row = next(r for r in view.rows if r.stat_id == LIGHT)
        self.assertTrue(row.searchable and row.extra_fixed)
        self.assertEqual((row.min, row.max), (15, None))   # it can't roll: no leeway
        self.assertEqual(next(r.min for r in view.rows if "Regeneration" in r.text), 19)
        self.assertNotIn(LIGHT, json.dumps(build_query(item, view, STATS.rules).to_json()))
        row.enabled = True
        self.assertIn(LIGHT, json.dumps(build_query(item, view, STATS.rules).to_json()))

    def test_a_copy_without_headers(self):
        plain = "\n".join(l for l in RING.splitlines() if not l.startswith("{"))
        plain = re.sub(r"\([\d.]+-[\d.]+\)", "", plain)
        plain = plain.replace("Elemental Resistances", "Elemental Resistances (implicit)")
        self.assertEqual(parse_item(plain).copy_format, "plain")
        light = next(r for r in view_of(plain).rows if r.stat_id == LIGHT)
        self.assertEqual((light.enabled, light.extra_of), (False, ""))

    def test_a_light_radius_of_its_own(self):
        text = copy('{ Suffix Modifier "of Test" (Tier: 1) }', "15(10-20)% increased Light Radius")
        self.assertEqual(mods(text), [("15% increased Light Radius", False, "")])

    def test_the_item_itself_keeps_every_line(self):   # listings, Compare and Copy for PoB
        lines = [s.text for m in parse_item(RING).mods for s in m.stats]
        self.assertIn("15% increased Light Radius", lines)
        self.assertEqual(len(lines), 6)


class OtherItemsTests(unittest.TestCase):
    def test_accuracy_leads_though_light_radius_comes_first(self):
        text = copy(SHINING, item_class="Helmets", base="Iron Hat")
        self.assertEqual(mods(text), [
            ("+45 to Accuracy Rating", True, ""),
            ("15% increased Light Radius", False, "+45 to Accuracy Rating")])

    def test_a_double_mod_with_two_rolls_only_groups(self):
        for name in ("rare_bow", "rare_helmet"):
            self.assertEqual(now(fixture(name)), without_the_rule(fixture(name)), name)
        under = {text: main for text, _, main in mods(fixture("rare_bow")) if main}
        self.assertEqual(under, {"+102 to Accuracy Rating": "46% increased Physical Damage"})

    def test_a_line_that_is_also_a_mod_of_its_own_keeps_its_place(self):
        hybrid = ('{ Prefix Modifier "Test\'s" (Tier: 2) }\n40(39-42)% increased Energy Shield\n'
                  '+42(42-49) to maximum Life')
        life = '{ Prefix Modifier "Virile" (Tier: 1) — Life }\n+117(100-119) to maximum Life'
        rows = mods(copy(hybrid, life, item_class="Helmets", base="Iron Hat"))
        self.assertIn("+159 to maximum Life", [t for t, _, _ in rows])
        self.assertEqual({main for _, _, main in rows}, {""})

    def test_a_unique_keeps_its_ticks(self):
        text = copy("{ Unique Modifier }", "+45(41-60) to Accuracy Rating",
                    "15(10-20)% increased Light Radius", rarity="Unique")
        self.assertEqual(mods(text), [
            ("+45 to Accuracy Rating", True, ""),
            ("15% increased Light Radius", True, "+45 to Accuracy Rating")])

    def test_normal_items_stay_as_they_were(self):
        for name in ("rare_ring", "rare_gloves", "rare_boots", "rare_wand", "rare_amulet",
                     "sacrosanctum", "atziris_rule", "rare_t15_waystone", "magic_charm",
                     "rare_expedition_tablet_gold"):
            with self.subTest(name):
                self.assertEqual(now(fixture(name)), without_the_rule(fixture(name)))

    def test_a_line_worth_something_stays_ticked(self):
        text = copy(CHAOS_MAX)
        self.assertEqual([on for _, on, _ in mods(text)], [True, True])
        self.assertTrue(mods(text)[1][2])
        # the same mod without the entry in the data: unticked like any other
        with mock.patch.object(MatchingRules, "extra_matters", return_value=False):
            self.assertEqual([on for _, on, _ in mods(text)], [True, False])

    def test_the_kept_lines_as_the_game_writes_them(self):
        rules = MatchingRules.from_file()
        for line in ("+# to Level of all Spell Skills", "# to Level of all Melee Skills",
                     "+#% to Maximum Fire Resistance", "You can apply an additional Curse",
                     "#% increased chance to inflict Bleeding", "You have Unholy Might",
                     "+# to maximum number of Summoned Totems"):
            self.assertTrue(rules.extra_matters(line), line)
        for line in ("#% increased Light Radius", "Removes #% of Life Recovered from Mana when used",
                     "Poison you inflict is Reflected to you"):
            self.assertFalse(rules.extra_matters(line), line)


def hybrid(name, *lines, kind="Prefix"):
    return "\n".join((f'{{ {kind} Modifier "{name}" (Tier: 1) }}', *lines))


ARMOUR_LIFE = hybrid("Crocodile's", "41(39-42)% increased Armour", "+45(42-49) to maximum Life")
SHIELD_MANA = hybrid("Medved's", "40(6-52)% increased Energy Shield", "+50(7-57) to maximum Mana")
ARMOUR_EVASION = hybrid("Versatile", "+160(150-170) to Armour", "+150(142-161) to Evasion Rating")
SPELL_MANA = hybrid("Lich's", "92(89-98)% increased Spell Damage", "+85(83-90) to maximum Mana")
LIFE = hybrid("Virile", "+110(100-119) to maximum Life")
MANA = hybrid("Zaffre", "+170(165-179) to maximum Mana")


class HybridTests(unittest.TestCase):
    """Real mods whose lines all roll, alone and with a second mod for the same stat: a line
    a ticked total covers starts unticked, any other ticked, and nothing counts twice."""

    def rows(self, *mods, props="", item_class="Body Armours", base="Lamellar Mail"):
        text = copy(*mods, item_class=item_class, base=base)
        if props:
            text = text.replace("--------\nItem Level", f"--------\n{props}\n--------\nItem Level")
        rows = view_of(text).rows
        names = {r.key: r.text for r in rows}
        return {r.text.partition(" \u2192")[0]: (r.enabled, r.min, r.tiers, names.get(r.extra_of, ""))
                for r in rows}

    def test_armour_and_life(self):
        found = self.rows(ARMOUR_LIFE, props="Armour: 500 (augmented)")
        self.assertEqual(found, {
            "Armour: 500": (True, 540, (), ""),
            "+45 total maximum Life": (True, 40, (), ""),
            "41% increased Armour": (False, 36, ("P1",), ""),
            "+45 to maximum Life": (False, 40, ("P1",), "41% increased Armour")})

    def test_with_a_life_mod_of_its_own_the_sum_is_searched_once(self):
        found = self.rows(ARMOUR_LIFE, LIFE, props="Armour: 500 (augmented)")
        self.assertEqual(found, {
            "Armour: 500": (True, 540, (), ""),
            "+155 total maximum Life": (True, 139, (), ""),
            "41% increased Armour": (False, 36, ("P1",), ""),
            "+155 to maximum Life": (False, 139, ("P1", "P1"), "")})

    def test_energy_shield_and_mana(self):   # Mana has no total of its own: ticked
        props = "Energy Shield: 200 (augmented)"
        self.assertEqual(self.rows(SHIELD_MANA, props=props), {
            "Energy Shield: 200": (True, 216, (), ""),
            "40% increased Energy Shield": (False, 36, ("P1",), ""),
            "+50 to maximum Mana": (True, 45, ("P1",), "40% increased Energy Shield")})
        self.assertEqual(self.rows(SHIELD_MANA, MANA, props=props)["+220 to maximum Mana"],
                         (True, 198, ("P1", "P1"), ""))

    def test_two_flat_defences(self):
        found = self.rows(ARMOUR_EVASION, props="Armour: 500 (augmented)\n"
                                                "Evasion Rating: 400 (augmented)")
        self.assertEqual(found, {
            "Armour: 500": (True, 540, (), ""), "Evasion Rating: 400": (True, 432, (), ""),
            "+160 to Armour": (False, 144, ("P1",), ""),
            "+150 to Evasion Rating": (False, 135, ("P1",), "+160 to Armour")})

    def test_two_stats_without_a_total(self):
        place = dict(item_class="Wands", base="Withered Wand")
        self.assertEqual(self.rows(SPELL_MANA, **place), {
            "92% increased Spell Damage": (True, 82, ("P1",), ""),
            "+85 to maximum Mana": (True, 76, ("P1",), "92% increased Spell Damage")})
        self.assertEqual(self.rows(SPELL_MANA, MANA, **place), {
            "92% increased Spell Damage": (True, 82, ("P1",), ""),
            "+255 to maximum Mana": (True, 229, ("P1", "P1"), "")})


@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class LootTests(UiTestCase):
    def test_loot_modes_search_leaves_it_out_too(self):
        app = self.make_app(overlay=False)
        with mock.patch.object(app, "trade_stats", lambda: STATS):
            query = json.dumps(app.loot_flow_widget()._query(parse_item(RING)).to_json())
        self.assertIn("explicit.stat_789117908", query)   # Mana Regeneration
        self.assertNotIn(LIGHT, query)


@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class WindowTests(unittest.TestCase):
    def setUp(self):
        from windhover.ui.price_window import PriceWindow
        self.app = QApplication.instance() or QApplication([])
        self.window = PriceWindow("breach")
        self.addCleanup(self.window.close)
        self.window.show_view(view_of(RING), "Standard", search_ready=True)

    def widgets(self):
        found = {w.row.text: w for w in self.window.row_widgets.values()}
        return (found["22% increased Mana Regeneration Rate"],
                found["15% increased Light Radius"])

    def test_the_extra_line_is_indented_and_has_no_tier(self):
        main, extra = self.widgets()
        self.assertIn("S1", main.badges.text())
        self.assertNotIn("S1", extra.badges.text())
        self.assertLess(main.layout().contentsMargins().left(),
                        extra.layout().contentsMargins().left())
        self.assertFalse(extra.box.isChecked())
        self.assertTrue(extra.box.isEnabled() and extra.min.isEnabled())

    def test_collapsed_without_its_main_line_it_shows_the_tier(self):
        main, extra = self.widgets()
        extra.box.setChecked(True)
        self.window.set_collapsed(True)
        self.assertNotIn("S1", extra.badges.text())   # both shown
        self.window.set_collapsed(False)
        main.box.setChecked(False)
        self.window.set_collapsed(True)
        self.assertTrue(main.isHidden() and not extra.isHidden())
        self.assertIn("S1", extra.badges.text())
        self.assertEqual(extra.layout().contentsMargins().left(), 0)
        self.window.set_collapsed(False)
        self.assertNotIn("S1", extra.badges.text())


if __name__ == "__main__":
    unittest.main()
