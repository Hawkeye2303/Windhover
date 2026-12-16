"""Item text the app doesn't know yet (v0.25.4, Part F of 2026-12-07): invented variants of
real copies, as the 1.0 launch may bring them. Nothing crashes, nothing is misread in
silence: unknown text is listed (Item.unrecognised, the "Not recognised" rows), never
searched, and the item stays searchable by its base and its recognised mods."""
import json
import tempfile
import unittest
from pathlib import Path

import tests
from windhover.items import parse_item
from windhover.pricing.query_builder import build_query
from windhover.pricing.site_lists import SiteLists, class_key
from windhover.pricing.stat_match import TradeStats
from windhover.pricing.trade import TradeConfig
from windhover.ui.price_view import NOT_RECOGNISED, UNRECOGNISED_NOTE, build_price_view

ADVANCED = tests.FIXTURES / "items" / "advanced"
STATS = TradeStats.from_file(tests.FIXTURES / "pricing" / "trade_stats_subset.json")
CONFIG = TradeConfig.from_file()


def variant(name: str, *swaps: tuple[str, str]) -> str:
    """A real copy with some text swapped (each piece must be in it, exactly once)."""
    text = (ADVANCED / f"{name}.txt").read_text(encoding="utf-8").replace("\r\n", "\n")
    for old, new in swaps:
        assert text.count(old) == 1, (name, old)
        text = text.replace(old, new)
    return text


def priced(text: str, site: SiteLists | None = None):
    """Parse, build the window's view and the query, and validate the query as the app
    would before sending it."""
    item = parse_item(text)
    view = build_price_view(item, None, STATS, site=site)
    query = build_query(item, view, STATS.rules)
    query.validate(CONFIG)
    return item, view, query.to_json()["query"]


def stat_ids(query) -> set[str]:
    return {f["id"] for g in query.get("stats", []) for f in g["filters"]}


def unknown_rows(view) -> list[str]:
    return [r.text for r in view.rows if r.section == NOT_RECOGNISED]


SITE = SiteLists(bases=frozenset({"Sirenscale Gloves", "Heavy Greathammer", "Waystone (Tier 15)"}),
                 categories={"gloves": "armour.gloves", "two hand mace": "weapon.twomace",
                             "harpoon": "weapon.harpoon"})
"""A stand-in for the downloaded lists: a few bases and a site that has added a
'Harpoon' category (an invented weapon type)."""


class RealCopiesTests(unittest.TestCase):
    def test_no_real_copy_has_unrecognised_text(self):
        """Every real copy and trade export: flavour, help text and descriptions are prose,
        so nothing is reported (the rule has no false alarms on what we have)."""
        files = sorted(ADVANCED.glob("*.txt")) + sorted(
            (tests.FIXTURES / "items" / "trade_export_unverified").glob("*.txt"))
        self.assertGreater(len(files), 40)
        for path in files:
            item = parse_item(path.read_text(encoding="utf-8"))
            self.assertEqual(item.unrecognised, [], path.name)


class InventedVariantTests(unittest.TestCase):
    def test_unknown_item_class(self):
        item, view, query = priced(variant("rare_gloves", ("Item Class: Gloves", "Item Class: Traps")))
        self.assertIsNone(view.category)
        self.assertTrue(any("“Traps” isn't in our data" in n for n in view.notes))
        self.assertEqual(query["type"], "Sirenscale Gloves")          # its base still searches
        self.assertIn("explicit.stat_1202301673", stat_ids(query))     # and its mods
        self.assertEqual(item.unrecognised, [])                        # a class isn't text
        # the site has no "Trap" category: still the base type only
        _, view, query = priced(variant("rare_gloves", ("Item Class: Gloves", "Item Class: Traps")),
                                SITE)
        self.assertIsNone(view.category)
        self.assertEqual(query["type"], "Sirenscale Gloves")

    def test_weapon_class_missing_from_our_data_keeps_dps_and_gets_the_sites_category(self):
        text = variant("magic_two_hand_mace", ("Item Class: Two Hand Maces", "Item Class: Harpoons"))
        item, view, query = priced(text)
        dps = {r.text.split(":")[0] for r in view.rows if r.section == "Damage"}
        self.assertEqual(dps, {"Total DPS", "Physical DPS", "Elemental DPS"})   # from its lines
        self.assertIsNone(view.category)
        self.assertEqual(query["type"], "Heavy Greathammer")
        self.assertIn("dps", query["filters"]["equipment_filters"]["filters"])
        # with the site's lists: its "Harpoon" category, the class chip can switch to it
        item, view, query = priced(text, SITE)
        self.assertEqual(view.category, "weapon.harpoon")
        chip = view.chip("class")
        self.assertEqual((chip.mode, chip.options[0]), ("cycle", "Heavy Greathammer"))
        chip.choice = 1
        query = build_query(item, view, STATS.rules).to_json()["query"]
        self.assertNotIn("type", query)
        self.assertEqual(query["filters"]["type_filters"]["filters"]["category"],
                         {"option": "weapon.harpoon"})

    def test_unknown_base_is_never_sent_as_the_type(self):
        text = variant("rare_gloves", ("Sirenscale Gloves", "Abyssal Gauntlets"))
        _, view, query = priced(text)                        # no base list: nothing to check
        self.assertEqual(query["type"], "Abyssal Gauntlets")
        _, view, query = priced(text, SITE)
        self.assertTrue(view.base_unknown)
        self.assertNotIn("type", query)
        self.assertEqual(query["filters"]["type_filters"]["filters"]["category"],
                         {"option": "armour.gloves"})
        self.assertIn("explicit.stat_1202301673", stat_ids(query))     # the mods still count
        self.assertTrue(any("“Abyssal Gauntlets” isn't on the trade site's list" in n
                            for n in view.notes))
        # an unknown base and an unknown class: rarity and the ticked mods
        _, view, query = priced(variant("rare_gloves", ("Sirenscale Gloves", "Abyssal Gauntlets"),
                                        ("Item Class: Gloves", "Item Class: Traps")), SITE)
        self.assertNotIn("type", query)
        self.assertNotIn("category", query["filters"]["type_filters"]["filters"])
        self.assertEqual(query["filters"]["type_filters"]["filters"]["rarity"],
                         {"option": "nonunique"})
        self.assertIn("explicit.stat_1202301673", stat_ids(query))

    def test_unknown_unique_base_is_searched_by_name(self):
        text = (ADVANCED / "kalandra_touch.txt").read_text(encoding="utf-8")
        item = parse_item(text)
        _, view, query = priced(text, SiteLists(bases=frozenset({"Something Else"})))
        self.assertTrue(view.base_unknown)
        self.assertEqual(query["name"], item.name)
        self.assertNotIn("type", query)

    def test_unknown_property_line(self):
        text = variant("rare_t15_waystone", ("Revives Available: 0 (augmented)\n",
                                             "Revives Available: 0 (augmented)\nMonster Level: 80\n"))
        item, view, query = priced(text, SITE)
        self.assertEqual(item.unrecognised, ["Monster Level: 80"])
        self.assertEqual(len(item.waystone), 6)                       # the rest is read as before
        self.assertEqual(item.waystone_tier, 15)
        self.assertEqual(unknown_rows(view), ["Monster Level: 80"])
        row = next(r for r in view.rows if r.section == NOT_RECOGNISED)
        self.assertFalse(row.searchable or row.enabled or row.can_match_by_hand)
        self.assertIn(UNRECOGNISED_NOTE, view.notes)
        self.assertEqual(query["filters"]["map_filters"]["filters"]["map_tier"], {"min": 15, "max": 15})

    def test_unknown_section(self):
        text = variant("rare_gloves", ("Item Level: 84\n--------\n",
                                       "Item Level: 84\n--------\nMemory Strands: 12\n--------\n"))
        item, view, _ = priced(text)
        self.assertEqual(item.unrecognised, ["Memory Strands: 12"])
        self.assertEqual(unknown_rows(view), ["Memory Strands: 12"])
        # prose in a new section is flavour text: not reported
        text = variant("rare_gloves", ("--------\nCorrupted", "--------\nA whisper lingers.\n"
                                       "--------\nCorrupted"))
        self.assertEqual(parse_item(text).unrecognised, [])

    def test_unknown_flag(self):
        alone = variant("rare_gloves", ("--------\nCorrupted", "--------\nBlessed\n--------\nCorrupted"))
        item, view, _ = priced(alone)
        self.assertEqual(item.unrecognised, ["Blessed"])
        self.assertTrue({"corrupted", "fractured"} <= item.flags)
        together = variant("rare_gloves", ("--------\nCorrupted", "--------\nCorrupted\nBlessed"))
        item, view, query = priced(together)
        self.assertEqual(item.unrecognised, ["Blessed"])
        self.assertIn("corrupted", item.flags)                         # never lost
        self.assertEqual(query["filters"]["misc_filters"]["filters"]["corrupted"], {"option": "true"})

    def test_unknown_modifier_header(self):
        header = '{ Ancestral Modifier "of Archaeology" (Tier: 1) }'
        text = variant("rare_gloves", ('{ Crafted Suffix Modifier "of Archaeology" (Tier: 1) }', header))
        item, view, query = priced(text)
        self.assertEqual(item.unrecognised, [header])
        mod = next(m for m in item.mods if m.header == header)
        self.assertEqual(mod.kind, "other")
        row = next(r for r in view.rows if r.text == "18% increased Rarity of Items found")
        self.assertFalse(row.searchable)                               # shown, never guessed
        self.assertEqual(unknown_rows(view), [header])
        self.assertIn("explicit.stat_1202301673", stat_ids(query))     # the other mods search

    def test_several_fractured_mods(self):
        text = variant("rare_gloves",
                       ('{ Prefix Modifier "Blazing"', '{ Fractured Prefix Modifier "Blazing"'),
                       ('{ Prefix Modifier "Indomitable"', '{ Fractured Prefix Modifier "Indomitable"'))
        item, view, _ = priced(text)
        self.assertEqual(item.unrecognised, [])
        fractured = [m for m in item.mods if m.origin == "fractured"]
        self.assertEqual(len(fractured), 3)
        rows = [r for r in view.rows if "Fractured" in r.kinds]
        self.assertEqual(len(rows), 3)
        with_id = [r for r in rows if r.fractured_id]
        self.assertTrue(with_id)
        for row in with_id:                       # each its own "Fractured Only" toggle
            self.assertEqual(row.fractured_id, STATS.fractured_id(row.stat_id))
            row.enabled = row.fractured_only = True
        query = build_query(item, view, STATS.rules).to_json()["query"]
        self.assertTrue({r.fractured_id for r in with_id} <= stat_ids(query))


class SiteListsTests(unittest.TestCase):
    def test_categories_and_bases_from_the_downloaded_files(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            (folder / "filters.json").write_text(json.dumps({"result": [{"id": "type_filters",
                "filters": [{"id": "category", "option": {"options": [
                    {"id": None, "text": "Any"}, {"id": "weapon", "text": "Any Weapon"},
                    {"id": "weapon.twomace", "text": "Two-Handed Mace"},
                    {"id": "weapon.staff", "text": "Staff"}, {"id": "armour.focus", "text": "Focus"},
                    {"id": "weapon.harpoon", "text": "Harpoon"}]}}]}]}), encoding="utf-8")
            (folder / "items.json").write_text(json.dumps({"result": [{"id": "weapon", "entries": [
                {"type": "Heavy Greathammer"}, {"name": "Some Unique", "type": "Heavy Greathammer"}]}]}),
                encoding="utf-8")
            site = SiteLists.from_folder(folder)
        self.assertEqual(site.bases, frozenset({"Heavy Greathammer"}))
        self.assertTrue(site.knows_base("Heavy Greathammer"))
        self.assertFalse(site.knows_base("Abyssal Gauntlets"))
        for item_class, category in (("Two Hand Maces", "weapon.twomace"), ("Staves", "weapon.staff"),
                                     ("Foci", "armour.focus"), ("Harpoons", "weapon.harpoon"),
                                     ("Traps", None), ("Weapons", None), (None, None)):
            self.assertEqual(site.category_for(item_class), category, item_class)

    def test_nothing_downloaded(self):
        with tempfile.TemporaryDirectory() as d:
            site = SiteLists.from_folder(Path(d))
        self.assertIsNone(site.knows_base("Anything"))
        self.assertIsNone(site.category_for("Gloves"))

    def test_our_category_table_agrees_with_the_sites_names(self):
        """Checked once against the downloaded /data/filters (2026-12-07): every class in
        data/trade_matching.json gets the same category by name, except Jewels (the site's
        'Any Jewel' has no sub-category). Here: the names our table maps to."""
        names = {"weapon.twomace": "Two-Handed Mace", "weapon.onesword": "One-Handed Sword",
                 "weapon.warstaff": "Quarterstaff", "armour.chest": "Body Armour",
                 "flask.charm": "Charm", "map.tablet": "Tablet", "sanctum.relic": "Relic"}
        site = SiteLists(categories={class_key(t): i for i, t in names.items()})
        for item_class, category in (("Two Hand Maces", "weapon.twomace"),
                                     ("One Hand Swords", "weapon.onesword"),
                                     ("Quarterstaves", "weapon.warstaff"),
                                     ("Body Armours", "armour.chest"), ("Charms", "flask.charm"),
                                     ("Tablet", "map.tablet"), ("Relics", "sanctum.relic")):
            self.assertEqual(site.category_for(item_class), category)
            self.assertEqual(STATS.rules.categories[item_class], category)


@tests.needs_regex_data
class WaystoneRegexTests(unittest.TestCase):
    def test_no_waystone_regex_matches_a_monster_level_line(self):
        """Part F: if 1.0 adds 'Monster Level: N' to waystones, no term of the waystone
        builder matches that line alone (both copy forms)."""
        from windhover.regex_builder.search import matches, split_terms
        from windhover.regex_engine import waystone as W
        data = W.load()
        picks = [W.Picks(wanted=[m.id]) for m in data.mods]
        picks += [W.Picks(minimums={p.key: n}, round10=r) for p in data.properties
                  for n in (1, 5, 9, 10, 15, 50, 65, 79, 80, 99, 100, 101, 150) for r in (False, True)]
        picks += [W.Picks(tier_min=lo, tier_max=hi) for lo in range(1, 17) for hi in range(lo, 17)]
        picks += [W.Picks(revives_min=lo, revives_max=hi) for lo in range(0, 7)
                  for hi in range(lo, 7)]
        picks += [W.Picks(corrupted="yes"), W.Picks(corrupted="no"), W.Picks(normal=True),
                  W.Picks(magic=True), W.Picks(rare=True), W.Picks(normal=True, rare=True)]
        terms = []
        for pick in picks:
            for _negated, term in split_terms(W.build(pick, data)):
                terms.append(f'"{term}"')   # an excluding term must not hit it either
        terms = [t for t in dict.fromkeys(terms) if t]
        self.assertGreater(len(terms), 100)
        for level in (1, 5, 9, 10, 15, 50, 65, 79, 80, 83, 99, 100):   # every digit shape
            for line in (f"Monster Level: {level}", f"Monster Level: {level} (augmented)"):
                hits = [t for t in terms if matches(t, line)]
                self.assertEqual(hits, [], line)


if __name__ == "__main__":
    unittest.main()
