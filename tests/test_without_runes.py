"""Defences and damage rows without what runes and other augments add (1.0.15.35,
items/without_runes.py). The items are made up; the numbers follow the game's own calculation:
round((base + flat) x (1 + increased) x (1 + quality))."""
import unittest

from tests.test_pseudo_totals import STATS, price_view
from windhover.items import parse_item
from windhover.items.without_runes import without_runes
from windhover.pricing.query_builder import build_query


def item(item_class, base, properties, *mods, runes=()):
    lines = "".join(f"{line} (rune)\n" for line in runes)
    return (f"Item Class: {item_class}\nRarity: Rare\nTest Grip\n{base}\n--------\n"
            + "".join(f"{p}\n" for p in properties)
            + "--------\nSockets: S S \n--------\nItem Level: 80\n--------\n"
            + (f"{lines}--------\n" if lines else "")
            + "".join(f"{{ Prefix Modifier \"Test\" (Tier: 1) }}\n{m}\n" for m in mods))


def gloves(armour, *mods, runes=(), quality=20):
    properties = [f"Quality: +{quality}% (augmented)"] if quality else []
    return item("Gloves", "Massive Mitts", properties + armour, *mods, runes=runes)


# base 125, quality 20: 125 x 1.7 x 1.2 = 255; with the rune's 20 %: 125 x 1.9 x 1.2 = 285
GAUNTLETS = gloves(["Armour: 285 (augmented)"], "70(68-79)% increased Armour",
                   runes=["20% increased Armour, Evasion and Energy Shield"])


def mace(properties, *mods, runes=(), quality=0):
    first = [f"Quality: +{quality}% (augmented)"] if quality else []
    return item("One Hand Maces", "Wooden Club", first + properties, *mods, runes=runes)


SPEED = "Attacks per Second: 1.45"
# 27.6 average damage at 1.45 a second, 20 % quality; the rune adds 14.3 average fire damage
MACE = mace(["Physical Damage: 20-35 (augmented)", "Fire Damage: 11-17 (augmented)",
             "Critical Hit Chance: 5.00%", SPEED], quality=20,
            runes=["Adds 11 to 17 Fire Damage"])


def rows(text, runes=False):
    return {r.key: r for r in price_view(text, runes=runes).rows
            if r.section in ("Defences", "Damage")}


def numbers(text):
    """(property -> values without runes, the uncertain ones)"""
    result = without_runes(parse_item(text), STATS.rules.weapon_damage)
    return ({p.name: tuple(p.values) for p in result.item.properties
             if "Damage" in p.name or p.name in ("Armour", "Evasion Rating", "Energy Shield",
                                                 "Attacks per Second")}, result.uncertain)


class DefenceTests(unittest.TestCase):
    def test_an_increased_rune_and_quality(self):
        row = rows(GAUNTLETS)["def:ar"]
        self.assertEqual((row.text, row.min, row.enabled, row.made_of),
                         ("Armour: 255", 229, True, "255 without runes, 285 with them"))
        row = rows(GAUNTLETS, runes=True)["def:ar"]
        self.assertEqual((row.text, row.min, row.enabled, row.made_of),
                         ("Armour: 285", 256, True, ""))

    def test_the_search(self):
        for runes, minimum in ((False, 229), (True, 256)):
            query = build_query(parse_item(GAUNTLETS), price_view(GAUNTLETS, runes=runes),
                                STATS.rules).to_json()["query"]
            self.assertEqual(query["filters"]["equipment_filters"]["filters"],
                             {"ar": {"min": minimum}})
            self.assertEqual(query["stats"][0]["filters"], [])   # the local lines stay covered

    def test_a_flat_rune_is_raised_by_the_increases_and_quality(self):
        text = gloves(["Armour: 347 (augmented)"], "70(68-79)% increased Armour",
                      runes=["+45 to Armour"])   # (125 + 45) x 1.7 x 1.2 = 346.8
        self.assertEqual(numbers(text), ({"Armour": (255,)}, frozenset()))

    def test_two_runes_at_once(self):
        text = gloves(["Armour: 388 (augmented)"], "70(68-79)% increased Armour",
                      runes=["+45 to Armour", "20% increased Armour, Evasion and Energy Shield"])
        self.assertEqual(numbers(text), ({"Armour": (255,)}, frozenset()))   # 170 x 1.9 x 1.2

    def test_quality_below_the_maximum_says_both_numbers(self):
        text = gloves(["Armour: 238 (augmented)"], "70(68-79)% increased Armour", quality=0,
                      runes=["20% increased Armour, Evasion and Energy Shield"])
        row = rows(text)["def:ar"]              # 125 x 1.7 = 212.5, 125 x 1.9 = 237.5
        self.assertEqual(row.made_of,
                         "213 without runes, 238 with them (256 and 286 at Q20)")
        self.assertEqual(row.min, 229)   # from 255, rounded down first (as always)

    def test_a_defence_only_a_rune_gives_is_left_out(self):
        text = gloves(["Armour: 255 (augmented)", "Evasion Rating: 36 (augmented)"],
                      "70(68-79)% increased Armour", runes=["+30 to Evasion Rating"])
        view = price_view(text, runes=False)
        self.assertEqual(set(rows(text)), {"def:ar"})
        self.assertTrue(view.runes_matter)
        self.assertEqual(set(rows(text, runes=True)), {"def:ar", "def:ev"})

    def test_without_runes_nothing_changes_and_no_switch(self):
        text = gloves(["Armour: 255 (augmented)"], "70(68-79)% increased Armour")
        parsed = parse_item(text)
        self.assertIs(without_runes(parsed, STATS.rules.weapon_damage).item, parsed)
        view = price_view(text, runes=False)
        self.assertFalse(view.runes_matter)
        self.assertEqual([(r.text, r.min, r.enabled, r.made_of) for r in view.rows],
                         [(r.text, r.min, r.enabled, r.made_of)
                          for r in price_view(text, runes=True).rows])
        other = gloves(["Armour: 255 (augmented)"], "70(68-79)% increased Armour",
                       runes=["+12% to Fire Resistance"])
        self.assertEqual(rows(other)["def:ar"].made_of, "")

    def test_a_number_that_doesnt_fit_stays_and_says_so(self):
        text = gloves(["Armour: 5 (augmented)"], "70(68-79)% increased Armour",
                      runes=["+45 to Armour"])   # the rune alone gives more than is shown
        self.assertEqual(numbers(text), ({"Armour": (5,)}, {"Armour"}))
        row = rows(text)["def:ar"]
        self.assertEqual(row.text, rows(text, runes=True)["def:ar"].text)
        self.assertIn("can't be worked out for certain", row.made_of)


class DamageTests(unittest.TestCase):
    def test_added_damage(self):
        free = rows(MACE)
        self.assertEqual((free["dps:dps"].text, free["dps:dps"].min, free["dps:dps"].enabled),
                         ("Total DPS: 39.9", 35.8, True))
        self.assertNotIn("dps:edps", free)
        with_runes = rows(MACE, runes=True)
        self.assertEqual(with_runes["dps:dps"].text, "Total DPS: 60.2")
        self.assertEqual(with_runes["dps:edps"].text, "Elemental DPS: 20.3")
        self.assertEqual(free["dps:pdps"].made_of, "")   # not touched by this rune
        self.assertEqual(free["dps:dps"].made_of, "39.9 without runes, 60.2 with them")

    def test_increased_physical_damage(self):
        # base 10-20: x (1 + 0.5 + 0.2) x 1.2 = 20-41, without the rune x 1.5 x 1.2 = 18-36
        text = mace(["Physical Damage: 20-41 (augmented)", SPEED],
                    "50(50-64)% increased Physical Damage", quality=20,
                    runes=["20% increased Physical Damage"])
        self.assertEqual(numbers(text)[0]["Physical Damage"], (18, 36))

    def test_flat_and_increased_physical_together(self):
        # (10 + 5)-(20 + 9), x 1.7 x 1.2
        text = mace(["Physical Damage: 31-59 (augmented)", SPEED],
                    "50(50-64)% increased Physical Damage", quality=20,
                    runes=["20% increased Physical Damage", "Adds 5 to 9 Physical Damage"])
        self.assertEqual(numbers(text)[0]["Physical Damage"], (18, 36))

    def test_added_chaos_damage_in_the_sites_own_spelling(self):
        text = mace(["Physical Damage: 10-20", "Chaos Damage: 9-14 (augmented)", SPEED],
                    runes=["Adds 9 to 14 Chaos damage"])
        self.assertEqual(numbers(text)[0], {"Physical Damage": (10, 20),
                                            "Attacks per Second": (1.45,)})

    def test_attack_speed_changes_every_dps(self):
        text = mace(["Physical Damage: 10-20", "Attacks per Second: 1.60 (augmented)"],
                    runes=["10% increased Attack Speed"])
        self.assertEqual(numbers(text)[0]["Attacks per Second"], (1.45,))
        self.assertEqual(rows(text)["dps:pdps"].text.partition(" →")[0], "Physical DPS: 21.8")

    def test_an_own_line_of_the_same_kind_stays(self):
        text = mace(["Physical Damage: 10-20", "Fire Damage: 21-37 (augmented)", SPEED],
                    "Adds 10(8-11) to 20(18-22) Fire Damage", runes=["Adds 11 to 17 Fire Damage"])
        self.assertEqual(numbers(text)[0]["Fire Damage"], (10, 20))

    def test_uncertain_elements(self):
        combined = mace(["Physical Damage: 10-20", "Elemental Damage: 21-37 (augmented)", SPEED],
                        runes=["Adds 11 to 17 Fire Damage"])
        raised = mace(["Physical Damage: 10-20", "Fire Damage: 40-60 (augmented)", SPEED],
                      "30(25-34)% increased Fire Damage", runes=["Adds 11 to 17 Fire Damage"])
        for text, name in ((combined, "Elemental Damage"), (raised, "Fire Damage")):
            self.assertEqual(numbers(text)[1], {name})
            free, own = rows(text), rows(text, runes=True)
            for key in ("dps:dps", "dps:edps"):
                self.assertEqual((free[key].text, free[key].min), (own[key].text, own[key].min))
                self.assertIn("can't be worked out for certain", free[key].made_of)
            self.assertEqual(free["dps:pdps"].made_of, "")


class SwitchTests(unittest.TestCase):
    def test_typed_numbers_and_ticks_stay(self):
        view = price_view(GAUNTLETS, runes=False)
        row = next(r for r in view.rows if r.key == "def:ar")
        row.min, row.enabled = 200, False
        row.typed.add("min")
        view.set_runes(True)
        row = next(r for r in view.rows if r.key == "def:ar")
        self.assertEqual((row.text, row.min, row.enabled), ("Armour: 285", 200, False))
        view.set_runes(False)
        row = next(r for r in view.rows if r.key == "def:ar")
        self.assertEqual((row.text, row.min, row.enabled), ("Armour: 255", 200, False))

    def test_switching_equals_building_and_keeps_the_order(self):
        for text in (GAUNTLETS, MACE):
            view = price_view(text, runes=False)
            for on in (True, False):
                view.set_runes(on)
                self.assertEqual([(r.text, r.min, r.enabled) for r in view.rows],
                                 [(r.text, r.min, r.enabled)
                                  for r in price_view(text, runes=on).rows])


if __name__ == "__main__":
    unittest.main()
