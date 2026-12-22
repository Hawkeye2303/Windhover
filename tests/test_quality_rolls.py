"""1.0.12.2: typed quality ("Quality (Caster Modifiers): +35%") in an item's values, and mod
headers with several origin words ("Fractured Crafted Prefix Modifier").

The amulet is the maintainer's real copy of 2026-12-22, rebuilt without its name and price note.
The site's side (it stores the raised value, rounded down) comes from one real search of the
same day: docs/price-checker.md "Typed quality"."""
import os
import unittest
from pathlib import Path

from tests.test_price_view import item, rows, view
from windhover.items.from_listing import listing_text
from windhover.items.parser import parse_item, raised
from windhover.pricing.query_builder import build_query
from windhover.pricing.stat_match import MatchingRules, TradeStats
from windhover.ui.item_view import from_copy
from windhover.ui.price_view import NOT_LISTED_NOW, build_price_view

AMULET = """Item Class: Amulets
Rarity: Rare
Example Choker
Gold Amulet
--------
Quality (Caster Modifiers): +35% (augmented)
--------
Requires: Level 59
--------
Item Level: 81
--------
{ Implicit Modifier }
19(12-20)% increased Rarity of Items found
--------
{ Fractured Crafted Prefix Modifier "Breachlord's" (Tier: 1) }
+20% to Maximum Quality — Unscalable Value
{ Prefix Modifier "Countess'" (Tier: 1) }
+47(47-50) to Spirit
{ Prefix Modifier "Wraith's" (Tier: 4) — Evasion }
29(27-32)% increased Evasion Rating
{ Fractured Suffix Modifier "of the Sorcerer" (Tier: 1) — Caster, Gem — 35% Increased }
+3 to Level of all Spell Skills
{ Suffix Modifier "of the Phantom" (Tier: 1) — Attribute }
+33(31-33) to Dexterity
{ Desecrated Suffix Modifier "of Ulaman" (Tier: 1) — Speed }
3(3-6)% increased Skill Speed
--------
Fractured Item
"""
RULES = MatchingRules.from_file()
NAMES = {"124131830": "# to Level of all Spell Skills", "2039822488": "#% to Maximum Quality",
         "970213192": "#% increased Skill Speed", "3981240776": "# to Spirit",
         "3261801346": "# to Dexterity", "2106365538": "#% increased Evasion Rating"}


def site(*without) -> TradeStats:
    """The amulet's stats as the trade site listed them on 2026-12-13."""
    return TradeStats.from_data({"result": [
        {"id": group, "entries": [{"id": f"{group}.stat_{n}", "text": t, "type": group}
                                  for n, t in NAMES.items() if n not in without]}
        for group in ("explicit", "fractured", "desecrated", "crafted")]}, RULES)


def price_view(text=AMULET, stats=None):
    return build_price_view(parse_item(text), None, stats or site())


def texts(it):
    return [s.text for m in it.mods for s in m.stats]


class TypedQualityTests(unittest.TestCase):
    def test_the_amulet_shows_and_searches_the_raised_value(self):
        v = price_view()
        row = rows(v)["+4 to Level of all Spell Skills"]
        self.assertEqual((row.value, row.min, row.max, row.enabled), (4, 4, None, True))
        self.assertEqual((row.kinds, row.tiers), (("Fractured",), ("S1",)))
        q = build_query(parse_item(AMULET), v, RULES).to_json()["query"]
        wanted = {f["id"]: f["value"] for g in q["stats"] for f in g["filters"]}
        self.assertEqual(wanted["explicit.stat_124131830"], {"min": 4})

    def test_mods_the_quality_does_not_touch_keep_their_roll(self):
        self.assertEqual(texts(parse_item(AMULET)), [
            "19% increased Rarity of Items found", "+20% to Maximum Quality", "+47 to Spirit",
            "29% increased Evasion Rating", "+4 to Level of all Spell Skills",
            "+33 to Dexterity", "3% increased Skill Speed"])

    def test_the_roll_is_kept_beside_the_raised_value(self):
        line = next(s for m in parse_item(AMULET).mods for s in m.stats if "Spell" in s.text)
        self.assertEqual((line.raw, line.values, line.rolled_values),
                         ("+3 to Level of all Spell Skills", (4,), (3,)))
        shown = [l.text for s in from_copy(parse_item(AMULET)).sections for l in s.lines]
        self.assertIn("+4 to Level of all Spell Skills", shown)   # the item card too
        self.assertIn("+47(47-50) to Spirit", shown)

    def test_other_quality_types_on_real_copies(self):
        ring = texts(item("rare_breach_ring"))   # Cold, +60%
        for line in ("48% increased Cold Damage", "+25% to all Elemental Resistances",
                     "Gain 19% of Damage as Extra Cold Damage with Spells",
                     "+113 to maximum Life", "+32 to Strength"):
            self.assertIn(line, ring)
        self.assertIn("+219 to maximum Mana", texts(item("rare_amulet")))   # Mana, 183 at +20%
        self.assertIn("77% increased maximum Energy Shield",   # Defence, 55 at +41%
                      texts(item("rare_absent_amulet")))

    def test_a_header_note_from_another_mod_counts_too(self):
        jewel = texts(item("rare_diamond"))   # Defence +20%, "56% increased Effect of Suffixes"
        self.assertIn("21% increased maximum Energy Shield", jewel)
        self.assertIn("29% increased Critical Damage Bonus", jewel)
        self.assertIn("56% increased Effect of Suffixes", jewel)   # unscalable

    def test_pseudo_totals_use_the_raised_values(self):
        v = view("rare_breach_ring")
        total = next(r for r in v.rows if r.section == "Pseudo" and "Elemental Resistance" in r.text)
        self.assertEqual(total.value, 75)   # 3 x 25, not 3 x 16

    def test_an_item_without_quality_is_unchanged(self):
        plain = AMULET.replace("Quality (Caster Modifiers): +35% (augmented)\n--------\n", "")
        plain = plain.replace(" — 35% Increased", "")
        it = parse_item(plain)
        self.assertIn("+3 to Level of all Spell Skills", texts(it))
        self.assertTrue(all(s.rolled_values == () for m in it.mods for s in m.stats))
        self.assertEqual(rows(price_view(plain))["+3 to Level of all Spell Skills"].min, 3)

    def test_plain_quality_raises_no_mod(self):
        it = parse_item(AMULET.replace("Quality (Caster Modifiers)", "Quality")
                        .replace(" — 35% Increased", ""))
        self.assertIn("+3 to Level of all Spell Skills", texts(it))

    def test_without_a_note_the_header_tags_decide(self):
        it = parse_item(AMULET.replace(" — 35% Increased", ""))
        self.assertIn("+4 to Level of all Spell Skills", texts(it))
        self.assertIn("+47 to Spirit", texts(it))   # no tags: never guessed
        # an unknown quality type raises nothing by tags
        it = parse_item(AMULET.replace(" — 35% Increased", "").replace("(Caster ", "(Odd "))
        self.assertIn("+3 to Level of all Spell Skills", texts(it))

    def test_a_text_without_headers_is_never_raised(self):
        lines = [l + " (implicit)" if "Rarity of" in l else l
                 for l in AMULET.split("\n") if not l.startswith("{")]
        it = parse_item("\n".join(lines).replace("+3 to Level", "+4 to Level"))
        self.assertIn("+4 to Level of all Spell Skills", texts(it))

    def test_rounding(self):
        self.assertEqual(raised(14, 34), 18)      # 18.76: the listing that settled it
        self.assertEqual(raised(45, 40), 63)      # exactly 63, never 62 by a binary fraction
        self.assertEqual(raised(-14, 34), -18)
        self.assertEqual(raised(31.8, 20, 1), 38.2)

    def test_numbers_that_are_wording_stay(self):
        head = AMULET.split("{ Prefix Modifier")[0]
        for line, want in (
                ("25(20-30)% increased Damage against Enemies within 2m",
                 "50% increased Damage against Enemies within 2m"),
                ("1% increased Attack Speed per 10 Dexterity",
                 "2% increased Attack Speed per 10 Dexterity"),
                ("Adds 1 to 45(40-50) Lightning Damage", "Adds 2 to 90 Lightning Damage"),
                ("Adds 3(2-4) to 5 Cold Damage", "Adds 6 to 10 Cold Damage"),
                ("Adds 3 to 5 Fire Damage", "Adds 6 to 10 Fire Damage")):
            it = parse_item(head + '{ Prefix Modifier "X" (Tier: 1) — 100% Increased }\n' + line)
            self.assertEqual(texts(it)[-1], want)


class NeverTwiceTests(unittest.TestCase):
    """The site's own item data already holds the raise."""

    LISTING = {
        "rarity": "Rare", "name": "Example Medallion", "baseType": "Gold Amulet",
        "typeLine": "Gold Amulet", "ilvl": 82, "identified": True, "fractured": True,
        "properties": [{"name": "Amulet", "values": [], "type": 109},
                       {"name": "[Quality] (Caster Modifiers)", "values": [["+34%", 1]],
                        "displayMode": 0}],
        "explicitMods": [
            {"description": "+20% to Maximum [Quality]", "domain": "fractured",
             "flags": {"fractured": True, "crafted": True},
             "mods": [{"name": "Breachlord's", "tier": "P1",
                       "magnitudes": [{"min": "20", "max": "20"}]}]},
            {"description": "+4 to Level of all [Spell] Skills", "domain": "explicit",
             "mods": [{"name": "of the Sorcerer", "tier": "S1",
                       "magnitudes": [{"min": "3", "max": "3"}]}]},
            {"description": "18% increased Cast Speed", "domain": "explicit",
             "mods": [{"name": "of Nimbleness", "tier": "S5",
                       "magnitudes": [{"min": "13", "max": "14"}]}]}]}

    def test_a_listing_read_back_keeps_the_sites_values(self):
        text = listing_text(self.LISTING)
        self.assertIn('{ Fractured Crafted Prefix Modifier "Breachlord\'s" (Tier: 1) }', text)
        self.assertEqual(texts(parse_item(text)), [
            "+20% to Maximum Quality", "+4 to Level of all Spell Skills",
            "18% increased Cast Speed"])

    POB = Path(os.environ.get("WINDHOVER_POB_FOLDER") or
               Path(os.environ.get("APPDATA", "")) / "Path of Building Community (PoE2)")

    @unittest.skipUnless((POB / "Launch.lua").exists(), "Path of Building (PoE2) isn't installed")
    def test_path_of_building_counts_it_once(self):
        """Compare (the game's copy: PoB raises the roll itself) and Compare / Copy for PoB on
        a listing (already raised): both +4."""
        from windhover.pob.client import PobWorker
        from windhover.pob.rules import to_pob_text
        worker = PobWorker(self.POB)
        worker.start()
        try:
            for text, more in ((AMULET, "+47 to Spirit"),
                               (listing_text(self.LISTING), "18% increased Cast Speed")):
                got = [l["text"] for l in worker.request(
                    "parse_item", {"raw": to_pob_text(text)})["lines"]]
                self.assertIn("+4 to Level of all Spell Skills", got)
                self.assertIn(more, got)
        finally:
            worker.close()


class CombinedHeaderTests(unittest.TestCase):
    def test_the_amulet_has_nothing_unrecognised(self):
        it = parse_item(AMULET)
        self.assertEqual(it.unrecognised, [])
        mod = it.mods[1]
        self.assertEqual((mod.kind, mod.origin, mod.origins, mod.name, mod.tier),
                         ("prefix", "fractured", ("fractured", "crafted"), "Breachlord's", 1))

    def test_any_origins_in_any_order(self):
        for words, want in (("Crafted Fractured", ("fractured", "crafted")),
                            ("Fractured Desecrated", ("fractured", "desecrated")),
                            ("Desecrated Crafted", ("desecrated", "crafted")),
                            ("Fractured Desecrated Crafted",
                             ("fractured", "desecrated", "crafted")),
                            ("Crafted", ("crafted",)), ("", ())):
            header = f"{words} Suffix Modifier".strip()
            it = parse_item(AMULET.replace("Fractured Crafted Prefix Modifier", header))
            self.assertEqual((it.mods[1].kind, it.mods[1].origins, it.mods[1].origin),
                             ("suffix", want, want[0] if want else None), words)

    def test_an_unknown_word_is_still_reported(self):
        it = parse_item(AMULET.replace("Fractured Crafted Prefix", "Fractured Odd Prefix"))
        self.assertEqual(len(it.unrecognised), 1)

    def test_maximum_quality_finds_its_stat(self):
        row = rows(price_view())["+20% to Maximum Quality"]
        self.assertEqual((row.stat_id, row.fractured_id, row.kinds, row.tiers, row.enabled),
                         ("explicit.stat_2039822488", "fractured.stat_2039822488",
                          ("Fractured", "Crafted"), ("P1",), True))

    def test_not_listed_is_said_never_guessed(self):
        row = rows(price_view(stats=site("2039822488")))["+20% to Maximum Quality"]
        self.assertEqual((row.searchable, row.enabled, row.note, row.can_match_by_hand),
                         (False, False, NOT_LISTED_NOW, False))

    def test_the_badges_sit_on_the_right_lines(self):
        kinds = {r.text: r.kinds for r in price_view().rows if r.section == "Mods"}
        self.assertEqual(kinds, {
            "+20% to Maximum Quality": ("Fractured", "Crafted"), "+47 to Spirit": (),
            "29% increased Evasion Rating": (),
            "+4 to Level of all Spell Skills": ("Fractured",), "+33 to Dexterity": (),
            "3% increased Skill Speed": ("Desecrated",)})


if __name__ == "__main__":
    unittest.main()
