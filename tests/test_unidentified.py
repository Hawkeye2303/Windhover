"""Unidentified items in the price check (1.0.1.1 onwards, feature/unid-uniques).

The copies below are written by hand in the advanced copy's layout (an unidentified rare as
tests/fixtures/items/advanced/scepter_non_id.txt shows it; an unidentified unique ASSUMED
the same way: one name line, the base; docs/pending-tests.md asks for a real 1.0 copy).
Nothing is sent: the trade stats are the fixture subset."""
import unittest

import tests
from windhover.items import parse_item
from windhover.pricing.query_builder import build_query
from windhover.pricing.stat_match import TradeStats
from windhover.pricing.trade import TradeConfig
from windhover.ui.price_view import IDENTIFY_NOTE, build_price_view

STATS = TradeStats.from_file(tests.FIXTURES / "pricing" / "trade_stats_subset.json")
RULES = STATS.rules

UNID_RARE_RING = """Item Class: Rings
Rarity: Rare
Gold Ring
--------
Requires: Level 40
--------
Item Level: 81
--------
{ Implicit Modifier }
+12(6-15)% to all Elemental Resistances
--------
Unidentified
"""

UNID_MAGIC_RING = UNID_RARE_RING.replace("Rarity: Rare", "Rarity: Magic")

UNID_UNIQUE_DIAMOND = """Item Class: Jewels
Rarity: Unique
Diamond
--------
Item Level: 82
--------
Unidentified
"""


def query(text, site=None, **kw):
    item = parse_item(text)
    view = build_price_view(item, None, STATS, site=site, **kw)
    return item, view, build_query(item, view, RULES).to_json()["query"]


def type_filters(q):
    return q.get("filters", {}).get("type_filters", {}).get("filters", {})


def misc_filters(q):
    return q.get("filters", {}).get("misc_filters", {}).get("filters", {})


class UnidentifiedRareTests(unittest.TestCase):
    def test_an_unidentified_rare_searches_rares_only(self):
        _, _, q = query(UNID_RARE_RING)
        self.assertEqual(type_filters(q)["rarity"], {"option": "rare"})
        self.assertEqual(misc_filters(q)["identified"], {"option": "false"})
        self.assertEqual(q["type"], "Gold Ring")

    def test_an_identified_rare_still_searches_every_rarity_but_unique(self):
        _, _, q = query(UNID_RARE_RING.replace("\n--------\nUnidentified\n", "\n"))
        self.assertEqual(type_filters(q)["rarity"], {"option": "nonunique"})

    def test_an_unidentified_magic_item_keeps_its_magic_only_chip(self):
        _, view, q = query(UNID_MAGIC_RING)
        self.assertEqual(type_filters(q)["rarity"], {"option": "magic"})
        view.chip("rarity").enabled = False   # off: the usual every-rarity-but-unique
        item = parse_item(UNID_MAGIC_RING)
        off = build_query(item, view, RULES).to_json()["query"]
        self.assertEqual(type_filters(off)["rarity"], {"option": "nonunique"})


class UnidentifiedUniqueLevelTests(unittest.TestCase):
    def test_no_item_level_chip_or_filter_on_an_unidentified_unique(self):
        item, view, q = query(UNID_UNIQUE_DIAMOND)
        self.assertEqual(item.item_level, 82)
        self.assertIsNone(view.chip("ilvl"))
        self.assertNotIn("ilvl", type_filters(q))
        self.assertEqual(misc_filters(q)["identified"], {"option": "false"})

    def test_unidentified_rares_keep_their_item_level(self):
        _, view, q = query(UNID_RARE_RING)
        self.assertTrue(view.chip("ilvl").enabled)
        self.assertEqual(type_filters(q)["ilvl"], {"min": 81})


class IdentifiedTests(unittest.TestCase):
    """1.0.1.3: identified magic and rare items send identified true, so a base search no
    longer mixes in unidentified listings; 1.0.1.11: identified uniques too, in their name
    search; normal items, gems and exchange items are unchanged."""

    def fixture(self, name):
        item = parse_item((tests.FIXTURES / "items" / "advanced" / f"{name}.txt")
                          .read_text(encoding="utf-8"))
        return item, build_price_view(item, None, STATS)

    def test_identified_magic_and_rare_items_send_identified_true(self):
        for name in ("rare_ring", "rare_bow", "magic_charm", "magic_two_hand_mace",
                     "rare_diamond", "magic_delirium_tablet"):
            with self.subTest(name):
                item, view = self.fixture(name)
                q = build_query(item, view, RULES).to_json()["query"]
                self.assertEqual(misc_filters(q)["identified"], {"option": "true"})

    def test_unidentified_ones_still_send_false(self):
        for text in (UNID_RARE_RING, UNID_MAGIC_RING):
            with self.subTest(text[:40]):
                self.assertEqual(misc_filters(query(text)[2])["identified"],
                                 {"option": "false"})
        # the Unidentified chip turned off: no identified filter at all (any), never true
        item = parse_item(UNID_RARE_RING)
        view = build_price_view(item, None, STATS)
        view.chip("flag:unidentified").enabled = False
        q = build_query(item, view, RULES).to_json()["query"]
        self.assertNotIn("identified", misc_filters(q))

    def test_identified_uniques_send_identified_true_in_their_name_search(self):
        # 1.0.1.11: unidentified copies (unknown rolls) no longer mix into the price
        for name in ("atziris_rule", "kalandra_touch"):
            with self.subTest(name):
                item, view = self.fixture(name)
                q = build_query(item, view, RULES).to_json()["query"]
                self.assertEqual(q["name"], item.name)
                self.assertEqual(misc_filters(q)["identified"], {"option": "true"})

    def test_normal_items_and_gems_are_unchanged(self):
        for name in ("white_flask", "white_focus", "uncut_skill_gem"):
            with self.subTest(name):
                item, view = self.fixture(name)
                q = build_query(item, view, RULES)
                if q is None:   # an exchange item would be None: these all search
                    self.fail(name)
                self.assertNotIn("identified", misc_filters(q.to_json()["query"]))

    @tests.needs_item_names
    def test_currency_never_builds_a_trade_search(self):
        from windhover.pricing.exchange_ids import ExchangeIds
        item = parse_item((tests.FIXTURES / "items" / "advanced" / "chaos.txt")
                          .read_text(encoding="utf-8"))
        view = build_price_view(item, ExchangeIds.from_file().match(item.base_type), STATS)
        self.assertIsNone(build_query(item, view, RULES))


class IdentifyNoteTests(unittest.TestCase):
    def test_unidentified_rares_and_magic_items_get_the_note(self):
        for text in (UNID_RARE_RING, UNID_MAGIC_RING):
            with self.subTest(text[:40]):
                self.assertIn(IDENTIFY_NOTE, query(text)[1].notes)
        self.assertEqual(IDENTIFY_NOTE,
                         "Unidentified: identify it (Scroll of Wisdom) for an exact price.")

    def test_identified_items_and_unidentified_uniques_dont(self):
        identified = UNID_RARE_RING.replace("\n--------\nUnidentified\n", "\n")
        for text in (identified, UNID_UNIQUE_DIAMOND):
            with self.subTest(text[:40]):
                self.assertNotIn(IDENTIFY_NOTE, query(text)[1].notes)


class UnidentifiedTierTests(unittest.TestCase):
    """1.0.1.5: the parser reads an unidentified tier line (UNVERIFIED wording, the
    patterns in data/item_text.json); the search sends it only once trade_matching.json
    marks it verified, which it doesn't yet."""

    def with_line(self, line):
        return UNID_RARE_RING.replace("Unidentified\n", f"Unidentified\n{line}\n")

    def test_each_guessed_wording_is_read_and_not_reported(self):
        for line in ("Unidentified Tier: 3", "Unidentified (Tier 3)",
                     "Unidentified Item Tier: 3"):
            with self.subTest(line):
                item = parse_item(self.with_line(line))
                self.assertEqual(item.unidentified_tier, 3)
                self.assertIn("unidentified", item.flags)
                self.assertEqual(item.unrecognised, [])
        # the line alone in its section, without the plain flag line, still counts
        item = parse_item(UNID_RARE_RING.replace("Unidentified\n", "Unidentified Tier: 2\n"))
        self.assertEqual((item.unidentified_tier, "unidentified" in item.flags), (2, True))

    def test_another_wording_shows_as_not_recognised(self):
        item = parse_item(self.with_line("Unidentified Grade: 3"))
        self.assertIsNone(item.unidentified_tier)
        self.assertEqual(item.unrecognised, ["Unidentified Grade: 3"])
        self.assertIn("unidentified", item.flags)   # still priced as unidentified

    def test_items_without_the_line_have_no_tier(self):
        self.assertIsNone(parse_item(UNID_RARE_RING).unidentified_tier)

    def test_shown_but_not_searched_while_unverified(self):
        item = parse_item(self.with_line("Unidentified Tier: 3"))
        view = build_price_view(item, None, STATS)
        self.assertIn("Unidentified tier 3", view.info)
        self.assertFalse(RULES.flags["unidentified_tier"]["verified"])
        q = build_query(item, view, RULES).to_json()["query"]
        self.assertNotIn("unidentified_tier", misc_filters(q))

    def test_once_verified_it_is_searched_exactly_with_the_chip_on(self):
        import dataclasses
        flags = dict(RULES.flags, unidentified_tier={"filter": "unidentified_tier",
                                                     "verified": True})
        rules = dataclasses.replace(RULES, flags=flags)
        item = parse_item(self.with_line("Unidentified Tier: 3"))
        view = build_price_view(item, None, STATS)
        q = build_query(item, view, rules).to_json()["query"]
        self.assertEqual(misc_filters(q)["unidentified_tier"], {"min": 3, "max": 3})
        view.chip("flag:unidentified").enabled = False   # any: no tier either
        q = build_query(item, view, rules).to_json()["query"]
        self.assertNotIn("unidentified_tier", misc_filters(q))


DIAMOND_UNIQUES = ("Controlled Metamorphosis", "Flesh Crucible", "From Nothing",
                   "Heart of the Well", "Megalomaniac", "Pale Sovereign's Demand",
                   "Prism of Belief", "The Adorned")
"""The trade site's list of 2026-12-16 (the installed app's items.json): 8 on Diamond."""


def site_lists():
    """SiteLists from a small items.json written like the site's /data/items."""
    import json
    import tempfile
    from pathlib import Path
    from windhover.pricing.site_lists import SiteLists
    entries = [{"type": "Diamond"}, {"type": "Time-Lost Diamond"}, {"type": "Gold Ring"}]
    entries += [{"name": n, "type": "Diamond", "flags": {"unique": True}}
                for n in reversed(DIAMOND_UNIQUES)]
    entries += [{"name": "Megalomaniac", "type": "Diamond", "flags": {"unique": True}},
                {"name": "Against the Darkness", "type": "Time-Lost Diamond",
                 "flags": {"unique": True}},
                {"name": "Not A Unique", "type": "Gold Ring"}]   # no unique flag: ignored
    folder = Path(tempfile.mkdtemp())
    (folder / "items.json").write_text(json.dumps(
        {"result": [{"id": "jewel", "label": "Jewels", "entries": entries}]}),
        encoding="utf-8")
    return SiteLists.from_folder(folder)


SITE = site_lists()


class UniqueCandidateTests(unittest.TestCase):
    """1.0.1.6: an unidentified unique's possible uniques come from the downloaded trade
    item list (no request); one is searched at once, several wait for a pick."""

    def test_the_site_lists_give_the_uniques_of_a_base(self):
        self.assertEqual(SITE.uniques_on("Diamond"), DIAMOND_UNIQUES)   # sorted, each once
        self.assertEqual(SITE.uniques_on("Time-Lost Diamond"), ("Against the Darkness",))
        self.assertEqual(SITE.uniques_on("Gold Ring"), ())
        self.assertEqual(SITE.uniques_on(None), ())
        self.assertIn("Gold Ring", SITE.bases)

    def test_several_candidates_wait_for_a_pick(self):
        from windhover.ui.price_view import PICK_NOTE
        item, view, q = query(UNID_UNIQUE_DIAMOND, site=SITE)
        self.assertEqual(view.candidates, DIAMOND_UNIQUES)
        self.assertTrue(view.picking)
        self.assertIsNone(view.picked)
        self.assertEqual((view.title, view.subtitle), ("Diamond", ""))
        self.assertIn(PICK_NOTE.format(n=8), view.notes)
        # nothing picked: the query (never sent by the window while picking) mixes them
        self.assertNotIn("name", q)
        self.assertEqual(type_filters(q)["rarity"], {"option": "unique"})

    def test_the_exact_query_after_a_pick(self):
        from windhover.ui.price_view import PICK_NOTE, PICKED_NOTE, pick_unique
        item, view, _ = query(UNID_UNIQUE_DIAMOND, site=SITE)
        pick_unique(view, "Megalomaniac")
        self.assertFalse(view.picking)
        self.assertEqual((view.title, view.subtitle), ("Megalomaniac", "Diamond"))
        self.assertIn(PICKED_NOTE.format(name="Megalomaniac"), view.notes)
        self.assertNotIn(PICK_NOTE.format(n=8), view.notes)
        q = build_query(item, view, RULES, collapse=True)
        q.validate(TradeConfig.from_file())
        self.assertEqual(q.to_json()["query"], {
            "status": {"option": "securable"},
            "name": "Megalomaniac", "type": "Diamond",
            "stats": [{"type": "and", "filters": []}],
            "filters": {"trade_filters": {"filters": {"collapse": {"option": "true"}}},
                        "misc_filters": {"filters": {"corrupted": {"option": "false"},
                                                     "identified": {"option": "false"}}}},
        })

    def test_a_name_that_isnt_a_candidate_is_refused(self):
        from windhover.ui.price_view import pick_unique
        _, view, _ = query(UNID_UNIQUE_DIAMOND, site=SITE)
        with self.assertRaises(ValueError):
            pick_unique(view, "Andvarius")
        self.assertIsNone(view.picked)

    def test_choose_another_goes_back_to_the_picker(self):
        from windhover.ui.price_view import PICK_NOTE, pick_unique, unpick_unique
        _, view, _ = query(UNID_UNIQUE_DIAMOND, site=SITE)
        pick_unique(view, "The Adorned")
        unpick_unique(view)
        self.assertTrue(view.picking)
        self.assertEqual((view.title, view.subtitle), ("Diamond", ""))
        self.assertEqual(sum(n == PICK_NOTE.format(n=8) for n in view.notes), 1)

    def test_one_candidate_is_searched_by_name_at_once(self):
        from windhover.ui.price_view import ONLY_UNIQUE_NOTE
        text = UNID_UNIQUE_DIAMOND.replace("\nDiamond\n", "\nTime-Lost Diamond\n")
        item, view, q = query(text, site=SITE)
        self.assertFalse(view.picking)
        self.assertEqual(view.picked, "Against the Darkness")
        self.assertIn(ONLY_UNIQUE_NOTE.format(name="Against the Darkness"), view.notes)
        self.assertEqual((q["name"], q["type"]), ("Against the Darkness", "Time-Lost Diamond"))
        self.assertEqual(misc_filters(q)["identified"], {"option": "false"})
        self.assertNotIn("rarity", type_filters(q))
        self.assertNotIn("ilvl", type_filters(q))

    def test_a_rare_diamond_goes_the_normal_rare_path(self):
        text = UNID_UNIQUE_DIAMOND.replace("Rarity: Unique", "Rarity: Rare")
        item, view, q = query(text, site=SITE)
        self.assertEqual(view.candidates, ())
        self.assertFalse(view.picking)
        self.assertNotIn("name", q)
        self.assertEqual(type_filters(q)["rarity"], {"option": "rare"})

    def test_an_identified_unique_is_searched_by_name_identified_only(self):
        text = UNID_UNIQUE_DIAMOND.replace("Diamond\n", "Megalomaniac\nDiamond\n", 1) \
            .replace("\n--------\nUnidentified\n", "\n")
        item, view, q = query(text, site=SITE)
        self.assertEqual(view.candidates, ())
        self.assertFalse(view.picking)
        self.assertEqual((q["name"], q["type"]), ("Megalomaniac", "Diamond"))
        self.assertEqual(misc_filters(q)["identified"], {"option": "true"})   # 1.0.1.11

    def test_no_list_or_no_unique_known_keeps_the_base_search_with_a_note(self):
        from windhover.ui.price_view import NO_UNIQUE_KNOWN_NOTE
        for site in (None, SITE):
            text = (UNID_UNIQUE_DIAMOND if site is None
                    else UNID_UNIQUE_DIAMOND.replace("\nDiamond\n", "\nGold Ring\n"))
            with self.subTest(site=site is not None):
                item, view, q = query(text, site=site)
                self.assertEqual(view.candidates, ())
                self.assertIn(NO_UNIQUE_KNOWN_NOTE, view.notes)
                self.assertNotIn("name", q)
                self.assertEqual(type_filters(q)["rarity"], {"option": "unique"})


if __name__ == "__main__":
    unittest.main()
