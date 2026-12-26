"""Total maximum Life counts Strength and total maximum Mana Intelligence, 2 for each point,
as the trade site's own totals do (1.0.15.30; docs/research/trade-api.md section 15); the
Runes switch, on by default (1.0.15.51), leaves out what runes and other augments give when
off (1.0.15.32)."""
import unittest

import tests
from windhover.items import parse_item
from windhover.pricing.query_builder import build_query
from windhover.pricing.stat_match import TradeStats
from windhover.ui.price_view import TOTAL_SECTIONS, build_price_view

STATS = TradeStats.from_file(tests.FIXTURES / "pricing" / "trade_stats_subset.json")
LIFE = "pseudo.pseudo_total_life"
MANA = "pseudo.pseudo_total_mana"

GLOVES = """Item Class: Gloves
Rarity: Rare
Test Grip
Massive Mitts
--------
Quality: +20% (augmented)
Armour: 456 (augmented)
--------
Requires: Level 80, 101 (augmented) Str
--------
Sockets: S 
--------
Item Level: 81
--------
+15 to Strength (rune)
--------
{ Prefix Modifier "Test" (Tier: 3) — Armour }
68(68-79)% increased Armour
{ Prefix Modifier "Test" (Tier: 3) — Life, Armour }
35(33-38)% increased Armour
+29(26-32) to maximum Life
{ Desecrated Prefix Modifier "Test" (Tier: 2) — Life }
+139(120-139) to maximum Life
{ Suffix Modifier "of Test" (Tier: 1) — Attribute }
+32(31-33) to Strength
{ Suffix Modifier "of Test" (Tier: 2) — Armour, Elemental }
+32(27-32)% of Armour also applies to Elemental Damage
{ Suffix Modifier "of Test" (Tier: 2) — Chaos, Resistance }
+22(20-23)% to Chaos Resistance
"""


def rare(*mods, implicit="", item_class="Rings", base="Amethyst Ring", quality=""):
    text = f"Item Class: {item_class}\nRarity: Rare\nTest Coil\n{base}\n--------\n"
    if quality:
        text += quality + "\n--------\n"
    text += "Item Level: 80\n--------\n"
    if implicit:
        text += f"{{ Implicit Modifier }}\n{implicit}\n--------\n"
    return text + "".join(m if m.startswith("{") else f"{{ Suffix Modifier \"x\" (Tier: 1) }}\n{m}\n"
                          for m in mods)


def price_view(text, **kw):
    return build_price_view(parse_item(text), None, STATS, **kw)


def total(text, stat_id):
    return next((r for r in price_view(text).rows if r.stat_id == stat_id), None)


class PseudoTotalTests(unittest.TestCase):
    def test_the_gloves_count_their_strength(self):
        v = price_view(GLOVES, runes=True)
        row = next(r for r in v.rows if r.stat_id == LIFE)
        self.assertEqual((row.text, row.value, row.min, row.max, row.enabled),
                         ("+262 total maximum Life", 262, 235, None, True))
        self.assertEqual(row.made_of, "168 from life, 94 from 47 Strength")   # 32 + the rune's 15

    def test_the_gloves_other_rows_and_ticks_are_as_before(self):
        self.assertEqual([(r.text, r.min, r.enabled)
                          for r in price_view(GLOVES, runes=True).rows], [
            ("Armour: 456", 410, True),
            ("+262 total maximum Life", 235, True),
            ("+47 total to Attributes", 42, False),
            ("+47 total to Strength", 42, False),
            ("+15 to Strength", 13, False),
            ("103% increased Armour", 92, False),
            ("+168 to maximum Life", 151, False),
            ("+32 to Strength", 28, True),
            ("+32% of Armour also applies to Elemental Damage", 28, True),
            ("+22% to Chaos Resistance", 19, True)])

    def test_the_exact_query(self):
        query = build_query(parse_item(GLOVES), price_view(GLOVES, runes=True),
                            STATS.rules).to_json()
        self.assertEqual(query["query"]["type"], "Massive Mitts")
        self.assertEqual(query["query"]["stats"], [{"type": "and", "filters": [
            {"id": LIFE, "disabled": False, "value": {"min": 235}},
            {"id": "explicit.stat_4080418644", "disabled": False, "value": {"min": 28}},
            {"id": "explicit.stat_3362812763", "disabled": False, "value": {"min": 28}},
            {"id": "explicit.stat_2923486259", "disabled": False, "value": {"min": 19}}]}])
        self.assertEqual(query["query"]["filters"]["equipment_filters"]["filters"],
                         {"ar": {"min": 410}})

    def test_all_attributes_and_double_mods_count_once_each(self):
        row = total(rare("+50 to maximum Life", "+10 to all Attributes"), LIFE)
        self.assertEqual((row.value, row.made_of), (70, "50 from life, 20 from 10 Strength"))
        text = rare("+50 to maximum Life", "+20 to Strength and Intelligence",
                    "+60 to maximum Mana", implicit="+10 to all Attributes",
                    item_class="Amulets", base="Stellar Amulet")
        self.assertEqual(total(text, LIFE).value, 110)   # 50 + 2 x (20 + 10)
        self.assertEqual(total(text, MANA).value, 120)   # 60 + 2 x (20 + 10)
        self.assertEqual(total(text, "pseudo.pseudo_total_strength").value, 30)

    def test_intelligence_counts_for_mana(self):
        v = price_view(rare("+60 to maximum Mana", "+30 to Intelligence"))
        row = next(r for r in v.rows if r.stat_id == MANA)   # the site's own listing's numbers
        self.assertEqual((row.value, row.min, row.enabled), (120, 108, False))   # never a lead
        self.assertEqual(row.made_of, "60 from mana, 60 from 30 Intelligence")
        line = next(r for r in v.rows if r.text == "+60 to maximum Mana")
        self.assertTrue(line.enabled)

    def test_dexterity_gives_accuracy_which_the_site_has_no_total_for(self):   # 1.0.15.33
        v = price_view(rare("+30 to Dexterity", "+120 to Accuracy Rating",
                            "+50 to maximum Life", "+60 to maximum Mana"))
        self.assertFalse([p for p in STATS.rules.pseudo if "accuracy" in p["id"]])
        self.assertFalse([r for r in v.rows if r.section == "Pseudo" and "Accuracy" in r.text])
        line = next(r for r in v.rows if r.text == "+120 to Accuracy Rating")
        self.assertEqual((line.value, line.enabled), (120, True))   # searched by its own line
        self.assertEqual(next(r for r in v.rows if r.stat_id == LIFE).value, 50)

    def test_intelligence_gives_no_energy_shield(self):   # 1.0.15.33
        """As the site's total on a Lapis Amulet, whose implicit is always Intelligence."""
        row = total(rare("+77 to maximum Energy Shield", implicit="+14 to Intelligence",
                         item_class="Amulets", base="Lapis Amulet"),
                    "pseudo.pseudo_total_energy_shield")
        self.assertEqual((row.value, row.made_of), (77, ""))

    def test_only_life_and_mana_count_an_attribute(self):   # 1.0.15.33
        self.assertEqual({p["id"]: (p["attribute"]["name"], p["attribute"]["per_point"])
                          for p in STATS.rules.pseudo if p.get("attribute")},
                         {LIFE: ("Strength", 2), MANA: ("Intelligence", 2)})

    def test_life_only_is_unchanged(self):
        row = total(rare("+117 to maximum Life", "+30 to Intelligence"), LIFE)
        self.assertEqual((row.value, row.min, row.enabled, row.made_of), (117, 105, True, ""))
        # one mana line alone still says it all: no total
        self.assertIsNone(total(rare("+60 to maximum Mana", "+30 to Strength"), MANA))

    def test_an_attribute_without_life_or_mana_makes_no_row(self):
        text = rare("+30 to Strength", "+30 to Intelligence", "+10 to all Attributes")
        self.assertIsNone(total(text, LIFE))
        self.assertIsNone(total(text, MANA))

    def test_percentages_stay_out(self):
        row = total(rare("+50 to maximum Life", "10% increased Strength",
                         "8% increased maximum Life"), LIFE)
        self.assertEqual((row.value, row.made_of), (50, ""))

    def test_a_value_raised_by_quality_counts_raised(self):
        text = rare("+50 to maximum Life",
                    '{ Suffix Modifier "x" (Tier: 1) — Attribute — 20% Increased }\n'
                    "+30(28-30) to Strength\n",
                    quality="Quality (Attribute Modifiers): +20% (augmented)")
        self.assertEqual(total(text, LIFE).value, 122)   # 50 + 2 x 36

    def test_a_drawback_lowers_the_total(self):
        row = total(rare("+100 to maximum Life", "-10 to Strength"), LIFE)
        self.assertEqual((row.value, row.min), (80, 72))


def with_runes(text, *lines):
    """The item with these rune lines after its item level."""
    runes = "".join(f"{line} (rune)\n" for line in lines)
    return text.replace("Item Level: 80\n--------\n",
                        f"Item Level: 80\n--------\n{runes}--------\n", 1)


class RunesSwitchTests(unittest.TestCase):
    """The Runes switch: off, the totals leave out runes and other augments."""

    def test_a_new_check_counts_runes(self):   # 1.0.15.51
        v = price_view(GLOVES)
        self.assertTrue(v.runes)
        self.assertTrue(v.runes_matter)
        self.assertEqual((self.pseudo(v)[LIFE].value, self.pseudo(v)[LIFE].min), (262, 235))
        query = build_query(parse_item(GLOVES), v, STATS.rules).to_json()
        self.assertIn({"id": LIFE, "disabled": False, "value": {"min": 235}},
                      query["query"]["stats"][0]["filters"])

    def pseudo(self, v):
        return {r.stat_id: r for r in v.rows if r.section == "Pseudo"}

    def rest(self, v):
        return [(r.text, r.min, r.max, r.enabled) for r in v.rows
                if r.section not in TOTAL_SECTIONS]

    def test_the_gloves_off_and_on(self):
        v = price_view(GLOVES, runes=False)
        self.assertFalse(v.runes)
        self.assertTrue(v.runes_matter)
        life = self.pseudo(v)[LIFE]
        self.assertEqual((life.text, life.value, life.min, life.enabled, life.made_of),
                         ("+232 total maximum Life", 232, 208, True,
                          "168 from life, 64 from 32 Strength; runes left out: 30"))
        strength = self.pseudo(v)["pseudo.pseudo_total_strength"]
        self.assertEqual((strength.value, strength.enabled, strength.made_of),
                         (32, False, "Runes left out: 15"))
        rest = self.rest(v)
        v.set_runes(True)
        life = self.pseudo(v)[LIFE]
        self.assertEqual((life.value, life.min, life.enabled, life.made_of),
                         (262, 235, True, "168 from life, 94 from 47 Strength"))
        self.assertEqual(self.rest(v), rest)   # the Augments row and the mods as they were
        self.assertEqual([(r.text, r.min, r.enabled) for r in v.rows],
                         [(r.text, r.min, r.enabled)
                          for r in price_view(GLOVES, runes=True).rows])
        v.set_runes(False)
        self.assertEqual([(r.text, r.min, r.enabled) for r in v.rows],
                         [(r.text, r.min, r.enabled) for r in price_view(GLOVES, runes=False).rows])

    def test_the_search_without_runes(self):
        query = build_query(parse_item(GLOVES), price_view(GLOVES, runes=False), STATS.rules).to_json()
        self.assertIn({"id": LIFE, "disabled": False, "value": {"min": 208}},
                      query["query"]["stats"][0]["filters"])

    def test_typed_numbers_and_ticks_stay(self):
        v = price_view(GLOVES, runes=False)
        life = self.pseudo(v)[LIFE]
        life.min, life.enabled = 200, False
        life.typed.add("min")
        strength = self.pseudo(v)["pseudo.pseudo_total_strength"]
        strength.enabled = True
        v.set_runes(True)
        life, strength = (self.pseudo(v)[i] for i in (LIFE, "pseudo.pseudo_total_strength"))
        self.assertEqual((life.value, life.min, life.enabled), (262, 200, False))
        self.assertEqual((strength.value, strength.min, strength.enabled), (47, 42, True))
        life.min = 250                     # typed again with the switch on
        v.set_runes(False)
        life = self.pseudo(v)[LIFE]
        self.assertEqual((life.value, life.min, life.enabled), (232, 250, False))

    def test_a_total_only_a_rune_gives(self):
        v = price_view(with_runes(rare("+30 to Dexterity"), "+40 to maximum Life"), runes=False)
        self.assertTrue(v.runes_matter)
        self.assertNotIn(LIFE, self.pseudo(v))
        v.set_runes(True)
        self.assertEqual((self.pseudo(v)[LIFE].value, self.pseudo(v)[LIFE].enabled), (40, True))
        self.pseudo(v)[LIFE].enabled = False   # unticked by the user: remembered
        v.set_runes(False)
        self.assertNotIn(LIFE, self.pseudo(v))
        v.set_runes(True)
        self.assertFalse(self.pseudo(v)[LIFE].enabled)

    def test_strength_without_life_but_a_life_rune(self):
        """The rune's life is the only life: without it, Strength alone makes no row."""
        v = price_view(with_runes(rare("+30 to Strength"), "+40 to maximum Life"), runes=False)
        self.assertNotIn(LIFE, self.pseudo(v))
        v.set_runes(True)
        self.assertEqual(self.pseudo(v)[LIFE].made_of, "40 from life, 60 from 30 Strength")

    def test_an_item_whose_runes_change_no_total_has_no_switch(self):
        for text in (rare("+50 to maximum Life", "+30 to Strength"),
                     with_runes(rare("+50 to maximum Life"), "10% increased Attack Speed")):
            v = price_view(text, runes=False)
            self.assertFalse(v.runes_matter)
            self.assertEqual(self.pseudo(v)[LIFE].min, 45 if "+30" not in text else 99)

    def test_a_line_is_searched_once_when_its_total_comes_and_goes(self):
        """Elemental resistance from a rune only: with it, total Resistance sums the chaos
        line, so that line's tick moves to the total, and back."""
        chaos = "+20% to Chaos Resistance"
        text = with_runes(rare(chaos), "+18% to Fire Resistance")
        total = "pseudo.pseudo_total_resistance"
        for start in (False, True):
            v = price_view(text, runes=start)
            for on in (start, not start, start):
                v.set_runes(on)
                line = next(r for r in v.rows if r.text == chaos)
                self.assertEqual((line.enabled, total in self.pseudo(v)), (not on, on))
        v = price_view(text, runes=False)   # unticked by the user: it stays so
        next(r for r in v.rows if r.text == chaos).enabled = False
        v.set_runes(True)
        v.set_runes(False)
        self.assertFalse(next(r for r in v.rows if r.text == chaos).enabled)


if __name__ == "__main__":
    unittest.main()
