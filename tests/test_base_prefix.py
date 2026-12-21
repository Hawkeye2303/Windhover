"""Items on Superior or Exceptional bases, every rarity (1.0.11.1; the user's report of
2026-12-21: a white "Exceptional Blacksteel Gauntlets" said its base wasn't on the trade
site's list and searched any item of its class).

The parser takes the game's word off the base line for the base type on every rarity
(data/item_text.json "unidentified_base_prefixes"); the item's own name never changes. An
Exceptional item that isn't corrupted may carry a bonus socket: its Sockets chip starts
ticked at its socket count, so the search asks for at least that many (equipment_filters.
rune_sockets). The copies are written by hand in the advanced copy's layout; nothing is sent.
"""
import json
import tempfile
import unittest
from pathlib import Path

import tests
from windhover.items import parse_item
from windhover.pricing.query_builder import build_query
from windhover.pricing.site_lists import SiteLists
from windhover.pricing.stat_match import TradeStats
from windhover.ui.price_view import build_price_view, pick_unique

STATS = TradeStats.from_file(tests.FIXTURES / "pricing" / "trade_stats_subset.json")
RULES = STATS.rules
BASE = "Blacksteel Gauntlets"
UNIQUES = ("Gauntlet Unique One", "Gauntlet Unique Two")
"""Made-up uniques on a real base (the trade site's list as tests' items.json writes it)."""


def site():
    entries = [{"type": BASE}, {"type": "Gold Ring"}, {"type": "Exceptional Idol"}]
    entries += [{"name": n, "type": BASE, "flags": {"unique": True}} for n in UNIQUES]
    folder = Path(tempfile.mkdtemp())
    (folder / "items.json").write_text(json.dumps(
        {"result": [{"id": "armour", "label": "Armour", "entries": entries}]}),
        encoding="utf-8")
    return SiteLists.from_folder(folder)


SITE = site()


def gloves(type_line, rarity="Normal", name=None, corrupted=False, unidentified=False,
           sockets="S S", mods=""):
    """An advanced copy of gloves (the layout of tests/fixtures/items/advanced/
    rare_gloves.txt, nothing of the user's)."""
    head = f"Item Class: Gloves\nRarity: {rarity}\n" + (f"{name}\n" if name else "")
    text = (f"{head}{type_line}\n--------\nQuality: +20% (augmented)\n"
            f"Armour: 124 (augmented)\nEvasion Rating: 113 (augmented)\n--------\n"
            f"Requires: Level 80\n--------\n"
            + (f"Sockets: {sockets} \n--------\n" if sockets else "")
            + "Item Level: 81\n--------\n")
    if mods:
        text += mods + "--------\n"
    if unidentified:
        text += "Unidentified\n--------\n"
    if corrupted:
        text += "Corrupted\n"
    return text


def check(text, site=SITE):
    item = parse_item(text)
    view = build_price_view(item, None, STATS, site=site)
    return item, view, build_query(item, view, RULES).to_json()["query"]


def rune_sockets(q):
    return (q.get("filters", {}).get("equipment_filters", {}).get("filters", {})
            .get("rune_sockets"))


class NormalItemTests(unittest.TestCase):
    def test_exceptional_not_corrupted_searches_its_base_and_its_bonus_socket(self):
        item, view, q = check(gloves(f"Exceptional {BASE}"))
        self.assertEqual((item.type_line, item.base_type, item.display_prefix),
                         (f"Exceptional {BASE}", BASE, "Exceptional"))
        self.assertFalse(view.base_unknown)
        self.assertFalse(any("isn't on the trade site's list" in n for n in view.notes))
        self.assertEqual(view.title, f"Exceptional {BASE}")   # as the game names it
        self.assertEqual(view.chip("class").options[0], BASE)  # searched as the plain base
        self.assertEqual(q["type"], BASE)
        chip = view.chip("sockets")
        self.assertTrue(chip.enabled)
        self.assertEqual(chip.value, 2)
        self.assertEqual(rune_sockets(q), {"min": 2})
        chip.enabled = False   # the player can still untick it
        self.assertIsNone(rune_sockets(build_query(item, view, RULES).to_json()["query"]))

    def test_exceptional_corrupted_keeps_sockets_as_before(self):
        item, view, q = check(gloves(f"Exceptional {BASE}", corrupted=True))
        self.assertEqual(item.base_type, BASE)
        self.assertEqual(q["type"], BASE)
        chip = view.chip("sockets")
        self.assertFalse(chip.enabled)
        self.assertEqual(chip.value, 2)
        self.assertIsNone(rune_sockets(q))

    def test_superior_searches_its_base_with_sockets_and_quality_as_before(self):
        item, view, q = check(gloves(f"Superior {BASE}"))
        self.assertEqual((item.base_type, item.display_prefix), (BASE, "Superior"))
        self.assertEqual(view.title, f"Superior {BASE}")
        self.assertEqual(q["type"], BASE)
        self.assertFalse(view.chip("sockets").enabled)
        self.assertFalse(view.chip("quality").enabled)
        self.assertIsNone(rune_sockets(q))

    def test_an_unprefixed_base_is_unchanged(self):
        item, view, q = check(gloves(BASE))
        self.assertEqual((item.type_line, item.base_type, item.display_prefix),
                         (BASE, BASE, None))
        self.assertEqual(view.title, BASE)
        self.assertEqual(q["type"], BASE)
        self.assertFalse(view.chip("sockets").enabled)
        self.assertFalse(view.chip("quality").enabled)
        self.assertIsNone(rune_sockets(q))

    def test_without_sockets_there_is_no_sockets_chip(self):
        item, view, q = check(gloves(f"Exceptional {BASE}", sockets=""))
        self.assertEqual(item.base_type, BASE)
        self.assertIsNone(view.chip("sockets"))
        self.assertIsNone(rune_sockets(q))

    def test_a_real_base_that_starts_with_the_word_stays_whole(self):
        # data/item_text.json "keep": with or without the site's base list
        text = gloves("Exceptional Idol").replace("Item Class: Gloves", "Item Class: Idols")
        for base_types in (None, {"Exceptional Idol", "Idol"}):
            with self.subTest(base_list=base_types is not None):
                item = parse_item(text, base_types=base_types)
                self.assertEqual((item.base_type, item.display_prefix),
                                 ("Exceptional Idol", None))


class OtherRarityTests(unittest.TestCase):
    def test_an_identified_exceptional_unique_keeps_its_name_and_searches_the_bonus_socket(self):
        name = "Superior Grip of Testing"   # a name that starts with the word stays whole
        item, view, q = check(gloves(f"Exceptional {BASE}", "Unique", name=name))
        self.assertEqual((item.name, item.base_type), (name, BASE))
        self.assertEqual((view.title, view.subtitle), (name, f"Exceptional {BASE}"))
        self.assertEqual((q["name"], q["type"]), (name, BASE))
        self.assertTrue(view.chip("sockets").enabled)
        self.assertEqual(rune_sockets(q), {"min": 2})
        self.assertEqual(q["filters"]["misc_filters"]["filters"]["identified"],
                         {"option": "true"})

    def test_a_corrupted_exceptional_unique_keeps_sockets_as_before(self):
        item, view, q = check(gloves(f"Exceptional {BASE}", "Unique", name="Some Grip",
                                     corrupted=True))
        self.assertEqual((q["name"], q["type"]), ("Some Grip", BASE))
        self.assertFalse(view.chip("sockets").enabled)
        self.assertIsNone(rune_sockets(q))

    def test_an_unidentified_exceptional_unique_shows_the_picker_with_sockets_ticked(self):
        item, view, _ = check(gloves(f"Exceptional {BASE}", "Unique", unidentified=True))
        self.assertEqual(item.base_type, BASE)
        self.assertTrue(view.picking)
        self.assertEqual(view.candidates, UNIQUES)
        self.assertEqual((view.title, view.subtitle), (BASE, ""))   # 1.0.10.2's picker
        self.assertTrue(view.chip("sockets").enabled)
        pick_unique(view, UNIQUES[1])
        q = build_query(item, view, RULES).to_json()["query"]
        self.assertEqual((q["name"], q["type"]), (UNIQUES[1], BASE))
        self.assertEqual(rune_sockets(q), {"min": 2})

    def test_an_exceptional_rare_searches_its_base_and_its_bonus_socket(self):
        item, view, q = check(gloves(f"Exceptional {BASE}", "Rare", name="Doom Grasp"))
        self.assertEqual((item.name, item.base_type), ("Doom Grasp", BASE))
        self.assertEqual((view.title, view.subtitle), ("Doom Grasp", f"Exceptional {BASE}"))
        self.assertFalse(view.base_unknown)
        self.assertEqual(q["type"], BASE)
        self.assertTrue(view.chip("sockets").enabled)
        self.assertEqual(rune_sockets(q), {"min": 2})

    def test_a_superior_rare_searches_its_base_with_sockets_off(self):
        item, view, q = check(gloves(f"Superior {BASE}", "Rare", name="Doom Grasp"))
        self.assertEqual(item.base_type, BASE)
        self.assertEqual(q["type"], BASE)
        self.assertFalse(view.chip("sockets").enabled)

    def test_an_exceptional_magic_item_loses_the_word_and_its_affix_names(self):
        mods = ('{ Prefix Modifier "Hale" (Tier: 1) — Life }\n+30(25-34) to maximum Life\n'
                '{ Suffix Modifier "of the Fox" (Tier: 1) — Attribute }\n'
                '+20(18-22) to Dexterity\n')
        text = gloves(f"Exceptional Hale {BASE} of the Fox", "Magic", mods=mods)
        for base_types in (None, {BASE, "Gold Ring"}):
            with self.subTest(base_list=base_types is not None):
                item = parse_item(text, base_types=base_types)
                self.assertEqual((item.base_type, item.display_prefix), (BASE, "Exceptional"))
                self.assertTrue(item.base_type_certain)
        item, view, q = check(text)
        self.assertEqual(view.title, f"Exceptional {BASE}")
        self.assertEqual(q["type"], BASE)
        self.assertEqual(rune_sockets(q), {"min": 2})

    def test_a_magic_prefix_named_like_the_word_is_an_affix(self):
        mods = '{ Prefix Modifier "Superior" (Tier: 1) — Life }\n+30(25-34) to maximum Life\n'
        item = parse_item(gloves(f"Superior {BASE}", "Magic", mods=mods))
        self.assertEqual((item.base_type, item.display_prefix), (BASE, None))


if __name__ == "__main__":
    unittest.main()
