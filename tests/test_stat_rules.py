"""General matching rules (pricing/stat_match.py, data/trade_matching.json "rules") and the
user's three Expedition tablets whose lines were "not searchable" (2026-12-06,
samples/items/NotFoundLines/ -> tests/fixtures/items/advanced/rare_expedition_tablet_*.txt).
Uses the committed subset of the trade site's real stat list; nothing is sent."""
import unittest
from dataclasses import replace

import tests
from windhover.items import parse_item
from windhover.items.parser import parse_stat_line
from windhover.pricing.exchange_ids import ExchangeIds
from windhover.pricing.query_builder import build_query
from windhover.pricing.stat_match import TradeStats, plural_forms, singular_forms
from windhover.pricing.trade import TradeConfig
from windhover.ui.price_view import build_price_view

ADVANCED = tests.FIXTURES / "items" / "advanced"
STATS = TradeStats.from_file(tests.FIXTURES / "pricing" / "trade_stats_subset.json")
IDS = ExchangeIds.from_file()
CONFIG = TradeConfig.from_file()


def view_of(name, stats=STATS):
    it = parse_item((ADVANCED / f"{name}.txt").read_text(encoding="utf-8"))
    return it, build_price_view(it, IDS.match(it.base_type), stats)


def rows(name, stats=STATS):
    return {r.text: r for r in view_of(name, stats)[1].rows}


def _rules_alone():
    return TradeStats(STATS.by_group, replace(STATS.rules, evidence={}), STATS.entries)


RULES_ALONE = _rules_alone()
"""The subset without the committed evidence (data/stat_evidence.json)."""


def match(line, kind="prefix", item_class="Tablet", stats=STATS):
    stat = parse_stat_line(line)
    return stats.match(stat.template, kind, item_class, stat.values)


class SameTextTests(unittest.TestCase):
    """1.0.16.42: a text the site lists under several ids, matched to the one the item carries
    (data/trade_matching.json "same_text"); the maintainer's '+38 to Spirit' on a body armour."""

    def ids(self, template, kind, item_class):
        found = RULES_ALONE.lookup(template, kind, item_class, (38,))
        return {i.partition(".stat_")[2] for i in (found.ids or (found.id,))}

    def test_the_one_the_class_carries(self):
        for template, kind, item_class, wanted in (
                ("+# to Spirit", "prefix", "Body Armours", "3981240776"),
                ("+# to Spirit", "unique", "Helmets", "3981240776"),
                ("+# to all Attributes", "suffix", "Rings", "1379411836"),
                ("#% increased Critical Hit Chance", "suffix", "Gloves", "587431675"),
                ("#% increased Critical Hit Chance", "suffix", "Spears", "2375316951"),
                ("#% increased Spirit", "prefix", "Sceptres", "3984865854"),
                ("#% increased Spirit", "prefix", "Body Armours", "1416406066"),
                ("#% more Spell Damage", "prefix", "Wands", "586295982"),
                ("#% more Spell Damage", "prefix", "Staves", "2886964002"),
                ("#% more Spell Damage", "prefix", "Foci", "3217704906")):
            with self.subTest(template, item_class=item_class):
                self.assertEqual(self.ids(template, kind, item_class), {wanted})

    def test_what_isnt_certain_keeps_all(self):
        self.assertEqual(len(self.ids("#% increased Critical Hit Chance", "unique", "Spears")), 2)
        self.assertEqual(len(self.ids("#% increased Spirit", "unique", "Sceptres")), 2)
        self.assertEqual(len(self.ids("+# to Spirit", "prefix", None)), 2)

    def test_no_note_and_never_an_id_the_list_lacks(self):
        found = RULES_ALONE.lookup("+# to Spirit", "prefix", "Body Armours", (38,))
        self.assertEqual((found.verified, found.ids, found.rule), (True, (), "exact"))
        rules = replace(RULES_ALONE.rules, same_text=(
            {"text": "# to Spirit", "id": "stat_1", "kinds": ["prefix"]},))
        stats = TradeStats(RULES_ALONE.by_group, rules)
        self.assertEqual(rules.one_of_same_text("# to Spirit", "prefix", "Body Armours"), "stat_1")
        hits = RULES_ALONE._exact("explicit", "+# to Spirit", "Body Armours")
        self.assertEqual(stats._one_of(hits, "prefix", "Body Armours"), hits)


class ThreeTabletsTests(unittest.TestCase):
    """The maintainer's examples. Causes: a fixed number in the site's text (Vaal Relic), a count
    the site words for one (Strongboxes, Verisium Sentries; UNVERIFIED value), a site note
    plus an 'Area' stat (Gold: ambiguous, two stats)."""

    def test_vaal_relic_count_is_its_value(self):
        """The site writes '1 Vaal Relic' into its text, but its mod rolls 1-2 (saved
        listings, 2026-12-07): the 1 is the count, searched as the value (v0.23.2; before,
        a fixed number searched without a value)."""
        row = rows("rare_expedition_tablet_vaal_relic")["Expeditions contain 1 Vaal Relic in Map"]
        self.assertEqual((row.stat_id, row.rule), ("explicit.stat_2852112245", "count number"))
        self.assertTrue(row.searchable)
        self.assertEqual((row.value, row.min, row.max), (1, 1, None))

    def test_buried_strongboxes_count_for_one(self):
        row = rows("rare_expedition_tablet_vaal_relic")["Expeditions contain 2 buried Strongboxes in Map"]
        self.assertEqual((row.stat_id, row.value, row.min), ("explicit.stat_181823691", 2, 2))
        # proven by a saved listing with 2 buried Strongboxes (2026-12-07)
        self.assertFalse(row.unverified)
        self.assertTrue(row.proven)

    def test_verisium_sentries_count_for_one(self):
        r = rows("rare_expedition_tablet_sentries")
        row = r["Expeditions contain 2 Additional Verisium Sentries in Map"]
        self.assertEqual((row.stat_id, row.value), ("explicit.stat_1109460697", 2))
        self.assertFalse(row.unverified)   # a saved listing with 2 Sentries
        chests = r["Map contains 3 additional Rare Chests"]
        self.assertEqual((chests.stat_id, chests.value), ("explicit.stat_231864447", 3))

    def test_gold_fits_two_stats_and_listings_pick_the_gold_piles(self):
        found = RULES_ALONE.lookup("#% increased Gold found in Map", "prefix", "Tablet", (27,))
        self.assertEqual(set(found.ids), {"explicit.stat_1276056105", "explicit.stat_1133965702"})
        # saved tablet listings (25-35 %, five tablet types) all show the "(Gold Piles)" stat
        row = rows("rare_expedition_tablet_gold")["27% increased Gold found in Map"]
        self.assertEqual((row.stat_id, row.unverified, row.stat_ids),
                         ("explicit.stat_1276056105", False, ()))
        self.assertTrue(row.proven)

    def test_every_other_line_still_matches_as_before(self):
        r = rows("rare_expedition_tablet_gold")
        for text, stat_id in (("6% increased Pack Size in Map", "explicit.stat_2017682521"),
                              ("Map has 96% increased chance to contain Shrines",
                               "explicit.stat_689816330"),
                              ("Map contains 20% increased number of Runic Monster Markers",
                               "explicit.stat_1640965354")):
            self.assertEqual(r[text].stat_id, stat_id, text)
            self.assertFalse(r[text].unverified, text)

    def test_queries_validate(self):
        for name in ("rare_expedition_tablet_vaal_relic", "rare_expedition_tablet_sentries"):
            it, view = view_of(name)
            for row in view.rows:
                row.enabled = row.searchable
            q = build_query(it, view, STATS.rules)
            q.validate(CONFIG)
            filters = {f["id"]: f.get("value", {})
                       for g in q.to_json()["query"]["stats"] for f in g["filters"]}
            if name.endswith("vaal_relic"):
                self.assertEqual(filters["explicit.stat_2852112245"], {"min": 1})   # a count
                self.assertEqual(filters["explicit.stat_181823691"], {"min": 2})


class RuleTests(unittest.TestCase):
    def test_exact_text_still_wins(self):
        m = match("+113(100-119) to maximum Life", "prefix", "Rings")
        self.assertEqual((m.id, m.rule), ("explicit.stat_3299347043", "exact"))

    def test_a_class_note_only_on_that_class(self):
        """'#% increased Duration (Charm)' is the charm prefix; the alias it replaced pointed
        at '#% increased Charm Effect Duration', the belt/amulet stat (wrong)."""
        m = match("28(26-30)% increased Duration", "prefix", "Charms")
        self.assertEqual((m.id, m.rule), ("explicit.stat_2541588185", "note"))
        self.assertIsNone(match("28(26-30)% increased Duration", "prefix", "Jewels"))

    def test_a_fixed_number_must_be_the_same(self):
        self.assertEqual(match("Expeditions contain 1 Vaal Relic in Map", "suffix").rule,
                         "count number")   # its '1' is a count (count_literals)
        self.assertIsNone(match("Expeditions contain 1 golden Vaal Relic in Map", "suffix"))
        # '2 Vaal Relics' is the count rule, not this one
        self.assertEqual(match("Expeditions contain 2(1-2) Vaal Relics in Map", "suffix").rule,
                         "count for one")

    def test_honour_chance_value_is_the_chance(self):
        m = match("8(5-12)% chance if you were to lose all your Honour to have 1 Honour instead",
                  "suffix", "Relics")
        self.assertEqual((m.id, m.value_slots, m.rule), ("sanctum.stat_3870327403", (0,),
                                                        "fixed number"))
        self.assertIsNone(match("8% chance if you were to lose all your Honour to have 2 "
                                "Honour instead", "suffix", "Relics"))

    def test_plural_after_a_number(self):
        self.assertEqual(match("Has 2 Charm Slots", "implicit", "Belts").rule, "singular")

    def test_count_for_one_words(self):
        for line, item_class, stat_id, verified in (
                # proven by a saved listing with 3 Rare Chests (2026-12-07)
                ("Map contains 3(2-3) additional Rare Chests", "Tablet", "explicit.stat_231864447",
                 True),
                # only a one-room listing seen: still unverified for more
                ("2(1-4) additional Rooms are revealed on the Trial Map", "Relics",
                 "sanctum.stat_386901949", False)):
            m = match(line, "prefix", item_class)
            self.assertEqual((m.id, m.rule, m.verified), (stat_id, "count for one", verified), line)
            m = match(line, "prefix", item_class, stats=RULES_ALONE)
            self.assertFalse(m.verified, line)

    def test_negation_word_slower(self):
        m = match("Delirium Fog in Map dissipates 20(30-20)% slower", "suffix")
        self.assertTrue(m.negate)
        self.assertIn("faster", m.text)

    def test_wrong_matches_are_refused(self):
        """No loose similarity: a line with another number written in, or other words, has
        no match."""
        self.assertIsNone(match("Expeditions contain 1 golden Strongbox in Map", "suffix"))
        self.assertIsNone(match("Grants the ability to fly", "prefix", "Rings"))

    def test_word_forms(self):
        self.assertEqual(singular_forms("Sentries")[0], "Sentry")
        self.assertEqual(singular_forms("Strongboxes")[0], "Strongbox")
        self.assertEqual(singular_forms("Relics")[0], "Relic")
        self.assertEqual(singular_forms("Glass"), [])
        self.assertEqual(plural_forms("Arrow"), ["Arrows"])
        self.assertEqual(plural_forms("Sentry"), ["Sentries"])


class CountGroupTests(unittest.TestCase):
    """A line whose text fits several stats is searched as "at least 1 of these" (v0.21.0,
    UNVERIFIED until checked on the trade site)."""

    def test_ambiguous_lines_give_every_stat(self):
        m = match("27% increased Gold found in Map", stats=RULES_ALONE)
        self.assertEqual(set(m.ids), {"explicit.stat_1276056105", "explicit.stat_1133965702"})
        self.assertTrue(m.uniform)
        # an exact text the site lists under several ids
        m = match("16(13-18)% increased Rarity of Items found", "suffix", "Helmets")
        self.assertEqual(len(m.ids), 3)
        # rings: saved listings show the one stat, for the prefix and the suffix alike
        for kind in ("prefix", "suffix"):
            m = match("16(13-18)% increased Rarity of Items found", kind, "Rings")
            self.assertEqual((m.id, m.ids, m.proven > 0),
                             ("explicit.stat_3917489142", (), True), kind)

    def test_without_count_groups_the_old_behaviour(self):
        old = TradeStats(STATS.by_group, RULES_ALONE.rules, STATS.entries, count_groups=False)
        self.assertIsNone(match("27% increased Gold found in Map", stats=old))
        m = match("16(13-18)% increased Rarity of Items found", "suffix", "Rings", stats=old)
        self.assertEqual((m.ids, m.id), ((), "explicit.stat_3917489142"))

    def test_stats_that_take_the_value_differently_are_not_grouped(self):
        from windhover.pricing.stat_match import _Hit
        hits = [_Hit("explicit.stat_1", "a #", False, None, "note"),
                _Hit("explicit.stat_2", "a #", True, None, "wording")]
        found = STATS._result(hits)
        self.assertFalse(found.uniform)

    def test_validate_count_groups(self):
        from windhover.pricing.trade import StatFilter, StatGroup, TradeQuery
        q = TradeQuery(type="Precursor Tablet")
        q.stats.append(StatGroup("count", [StatFilter("explicit.stat_1"),
                                           StatFilter("explicit.stat_2")], min=1))
        q.validate(CONFIG)
        for bad in (StatGroup("count", [], min=1),
                    StatGroup("count", [StatFilter("explicit.stat_1")]),
                    StatGroup("count", [StatFilter("explicit.stat_1")], min=2)):
            q.stats[-1] = bad
            with self.assertRaises(ValueError):
                q.validate(CONFIG)


OVERSEER = """Item Class: Tablet
Rarity: Magic
Overseer Precursor Tablet of Plenty
--------
Item Level: 81
--------
{ Implicit Modifier }
Adds a Map Boss to a Map
10 uses remaining
--------
{ Suffix Modifier "of Plenty" (Tier: 1) }
Map contains {count} additional Strongboxes
--------
Can be used in a personal Map Device to add modifiers to a Map.
"""
"""A made-up magic tablet with the Strongbox suffix (no real copy of the maintainer's Overseer
Tablet was saved; its line is the one from the maintainer's report of 2026-12-07)."""

STRONGBOX_N = "explicit.stat_3240183538"     # 'Map contains # additional Strongboxes'
STRONGBOX_AN = "explicit.stat_3040603554"    # 'Map contains an additional Strongbox'


def strongbox_row(count, stats=STATS):
    text = OVERSEER.replace("{count} additional Strongboxes", count)
    it = parse_item(text)
    view = build_price_view(it, IDS.match(it.base_type), stats)
    row = next(r for r in view.rows if "Strongbox" in r.text)
    return it, view, row


class CountFamilyTests(unittest.TestCase):
    """'an additional X' and '# additional Xs' are separate trade stats meaning the same
    count (the maintainer's Overseer Tablet search, 2026-12-07: min 2 on the '#' stat found
    nothing, the 'an' stat has 2 and more). Searched as "at least 1 of these"."""

    def query_filters(self, it, view, stats=STATS):
        for row in view.rows:
            row.enabled = row.searchable and "Strongbox" in row.text
        q = build_query(it, view, stats.rules)
        q.validate(CONFIG)
        groups = q.to_json()["query"]["stats"]
        return [g for g in groups if g["type"] == "count"]

    def test_strongbox_line_with_two(self):
        it, view, row = strongbox_row("2(1-2) additional Strongboxes")
        self.assertEqual(set(row.stat_ids), {STRONGBOX_N, STRONGBOX_AN})
        self.assertTrue(row.family)
        self.assertEqual((row.value, row.min), (2, 2))
        (group,) = self.query_filters(it, view)
        self.assertEqual(group["value"], {"min": 1})
        self.assertEqual({f["id"]: f["value"] for f in group["filters"]},
                         {STRONGBOX_N: {"min": 2}, STRONGBOX_AN: {"min": 2}})

    def test_strongbox_line_with_one(self):
        it, view, row = strongbox_row("1 additional Strongbox")
        self.assertEqual(set(row.stat_ids), {STRONGBOX_N, STRONGBOX_AN})
        self.assertEqual((row.value, row.min), (1, 1))
        (group,) = self.query_filters(it, view)
        self.assertEqual({f["value"]["min"] for f in group["filters"]}, {1})

    def test_an_additional_strongbox_is_the_value_one(self):
        it, view, row = strongbox_row("an additional Strongbox")
        self.assertEqual(set(row.stat_ids), {STRONGBOX_N, STRONGBOX_AN})
        self.assertEqual((row.value, row.min), (1, 1))
        (group,) = self.query_filters(it, view)
        self.assertEqual({f["id"]: f["value"] for f in group["filters"]},
                         {STRONGBOX_N: {"min": 1}, STRONGBOX_AN: {"min": 1}})

    def test_the_trade_link_uses_the_same_group(self):
        from windhover.pricing.trade import TradeClient
        it, view, row = strongbox_row("2(1-2) additional Strongboxes")
        for r in view.rows:
            r.enabled = r is row
        q = build_query(it, view, STATS.rules)
        from urllib.parse import unquote
        url = unquote(TradeClient(None, lambda: "test", CONFIG).open_in_browser_url(q, "Standard"))
        self.assertIn('"type": "count"'.replace(" ", ""), url.replace(" ", ""))
        self.assertIn(STRONGBOX_AN, url)
        self.assertIn(STRONGBOX_N, url)

    def test_evidence_for_the_value_one_never_narrows_a_search_for_two(self):
        """A saved listing with 'an additional Strongbox' under the '#' stat proves that
        stat for 1, not that the 'an' stat can't have 2."""
        from dataclasses import replace
        evidence = {("explicit", "Tablet", "Map contains # additional Strongboxes"): {STRONGBOX_N: 1},
                    ("explicit", "Tablet", "Map contains an additional Strongbox"): {STRONGBOX_N: 1}}
        stats = TradeStats(STATS.by_group, replace(STATS.rules, evidence=evidence), STATS.entries)
        for line in ("Map contains 2(1-2) additional Strongboxes",
                     "Map contains an additional Strongbox"):
            m = match(line, "suffix", stats=stats)
            self.assertEqual(set(m.ids), {STRONGBOX_N, STRONGBOX_AN}, line)
            self.assertTrue(m.family and m.uniform and m.proven, line)

    def test_other_scopes_are_not_grouped(self):
        """Same stat id, another text: 'Areas with Powerful Map Bosses contain an additional
        Strongbox' is a boss-area stat, not the map count."""
        m = match("Areas with Powerful Map Bosses contain an additional Strongbox", "suffix")
        self.assertEqual((m.id, m.ids, m.family), (STRONGBOX_AN, (), False))
        from windhover.pricing.stat_match import family_key
        rules = STATS.rules
        key = lambda t: family_key(t, rules.family_word, rules.family_units, rules.verbs)
        self.assertEqual(key("Map contains # additional Strongboxes"),
                         key("Map contains an additional Strongbox"))
        self.assertNotEqual(key("Map contains # additional Strongboxes"),
                            key("Your Maps contain an additional Strongbox"))
        self.assertNotEqual(key("Map contains # additional Abysses"),
                            key("Area contains an additional Abyss"))
        self.assertIsNone(key("Delirium Fog in Map lasts # additional seconds before dissipating"))

    def test_every_family_in_the_list(self):
        families = {frozenset(i for i, _ in m) for d in STATS.families.values() for m in d.values()}
        self.assertIn(frozenset({STRONGBOX_N, STRONGBOX_AN}), families)
        self.assertIn(frozenset({"explicit.stat_3490187949", "explicit.stat_1070816711"}), families)
        self.assertIn(frozenset({"explicit.stat_358129101", "explicit.stat_775597083"}), families)
        self.assertTrue(all(len(f) <= STATS.rules.family_max_ids for f in families))
        # one group each; seconds (a unit) are never a family
        self.assertFalse(any("explicit.stat_3226351972" in f for f in families))

    def test_an_identical_text_twice_gets_the_value_one(self):
        m = match("Map contains an additional Essence", "suffix")
        self.assertEqual((len(m.ids), m.const_value, m.family), (2, 1, True))


class LocalStatTests(unittest.TestCase):
    """Verified with the site's own stat ids on 11 real glove listings (2026-12-05 fetches):
    a glove's attack speed and accuracy are the global stats, its flat ES the local one."""

    def test_gloves_use_global_attack_stats(self):
        self.assertEqual(match("12% increased Attack Speed", "suffix", "Gloves").id,
                         "explicit.stat_681332047")
        self.assertEqual(match("+150 to Accuracy Rating", "prefix", "Gloves").id,
                         "explicit.stat_803737631")
        self.assertEqual(match("+44 to maximum Energy Shield", "prefix", "Gloves").id,
                         "explicit.stat_4052037485")

    def test_weapons_use_local_attack_stats(self):
        self.assertEqual(match("12% increased Attack Speed", "suffix", "Bows").id,
                         "explicit.stat_210067635")


if __name__ == "__main__":
    unittest.main()
