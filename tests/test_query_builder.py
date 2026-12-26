"""Step 3: item lines -> trade stat ids (pricing/stat_match.py) and the price window's
state -> trade query (pricing/query_builder.py). Uses a subset of the trade site's real
stat list (tests/fixtures/pricing/trade_stats_subset.json); nothing is sent."""
import json
import re
import unittest
from urllib.parse import parse_qs, urlsplit

import tests
from windhover.items import parse_item
from windhover.pricing.exchange_ids import ExchangeIds
from windhover.pricing.query_builder import STATUS_ANY_ONLINE, build_query
from windhover.pricing.stat_match import TradeStats
from windhover.pricing.trade import TradeClient, TradeConfig
from windhover.ui.price_view import build_price_view

ITEMS = tests.FIXTURES / "items"
ADVANCED = ITEMS / "advanced"
STATS = TradeStats.from_file(tests.FIXTURES / "pricing" / "trade_stats_subset.json")
RULES = STATS.rules
IDS = ExchangeIds.from_file()
CONFIG = TradeConfig.from_file()


def state(name, **kw):
    it = parse_item((ADVANCED / f"{name}.txt").read_text(encoding="utf-8"))
    return it, build_price_view(it, IDS.match(it.base_type), STATS, **kw)


def query_json(name, **kw):
    it, view = state(name, **kw)
    q = build_query(it, view, RULES)
    q.validate(CONFIG)
    return q.to_json()["query"]


def stat_filters(q):
    return {f["id"]: f.get("value", {}) for g in q.get("stats", []) for f in g["filters"]}


class NumberFilterTests(unittest.TestCase):
    """1.0.2.15: Area Level, Required Level and a granted skill's level in the one search a
    price check already sends, with the site's own filter and stat ids."""

    def query(self, name, **kw):
        it = parse_item((ITEMS / "from_tooltip" / f"{name}.txt").read_text(encoding="utf-8"))
        view = build_price_view(it, IDS.match(it.base_type), STATS, **kw)
        q = build_query(it, view, RULES)
        q.validate(CONFIG)
        return q.to_json()["query"], view

    def test_the_barya_searches_its_area_level(self):
        q, _ = self.query("djinn_barya")
        self.assertEqual(q["type"], "Djinn Barya")
        self.assertEqual(q["filters"]["misc_filters"]["filters"]["area_level"], {"min": 76})
        self.assertNotIn("req_filters", q["filters"])

    def test_the_staff_searches_its_skill_level_and_required_level_only_when_ticked(self):
        q, view = self.query("rending_staff_soulrend")
        self.assertEqual(stat_filters(q)["skill.soulrend"], {"min": 16})   # no max
        self.assertNotIn("req_filters", q["filters"])                       # unticked
        q, _ = self.query("rending_staff_soulrend", req_level_ticked=True)
        # 1.0.3.1: Required Level's default is a ceiling (items for low-level characters)
        self.assertEqual(q["filters"]["req_filters"]["filters"]["lvl"], {"max": 44})
        view.chip("skill:skill.soulrend").enabled = False
        it = parse_item((ITEMS / "from_tooltip" / "rending_staff_soulrend.txt")
                        .read_text(encoding="utf-8"))
        self.assertNotIn("skill.soulrend", stat_filters(build_query(it, view, RULES)
                                                         .to_json()["query"]))

    def test_the_ids_are_the_trade_sites_own(self):
        """Every filter id is in the site's /data/filters (a real subset of the downloaded
        list), every granted-skill id in its /data/stats; 'Number of Trials' has neither."""
        filters = json.loads((tests.FIXTURES / "pricing" / "trade_filters_subset.json")
                             .read_text(encoding="utf-8"))
        listed = {(g["id"], f["id"]) for g in filters["result"] for f in g["filters"]}
        self.assertEqual(set(RULES.number_filters), {"area_level", "req_level"})
        for group_key in RULES.number_filters.values():
            self.assertIn(tuple(group_key), listed)
        self.assertTrue(STATS.has_id("skill.soulrend"))
        self.assertEqual(STATS.texts_by_id["skill.soulrend"], "Grants Skill: Level # Soulrend")
        texts = {f["text"] for g in filters["result"] for f in g["filters"]}
        self.assertNotIn("Number of Trials", texts)


class StatMatchTests(unittest.TestCase):
    def test_plus_sign_is_dropped(self):
        m = STATS.match("+# to maximum Life", "prefix", "Rings")
        self.assertEqual((m.id, m.text, m.negate), ("explicit.stat_3299347043", "# to maximum Life", False))

    def test_reduced_becomes_increased_negated(self):
        m = STATS.match("#% reduced Attribute Requirements", "suffix", "Bows")
        self.assertEqual((m.id, m.negate), ("explicit.stat_3639275092", True))

    def test_kind_picks_the_group(self):
        self.assertTrue(STATS.match("+#% to Chaos Resistance", "implicit", "Rings").id
                        .startswith("implicit."))
        self.assertTrue(STATS.match("+# to maximum Life", "rune", "Body Armours").id
                        .startswith("rune."))

    def test_unknown_lines_dont_match(self):
        self.assertIsNone(STATS.match("Grants the ability to fly", "prefix", "Rings"))
        self.assertIsNone(TradeStats({}, RULES).match("+# to maximum Life", "prefix"))


class RelicAndChestTests(unittest.TestCase):
    """Lines shown as "not searchable" until v0.18.2 (the maintainer's screenshots, 2026-12-06):
    relic mods live in the trade site's "sanctum" stat group, and the site words some count
    stats for one ("Map contains an additional Rare Chest")."""

    @tests.needs_regex_data
    def test_every_relic_mod_of_the_regex_data_matches_a_sanctum_stat(self):
        from windhover.items.parser import parse_stat_line
        from windhover.regex_engine import relic
        missing, ids = [], set()
        for m in relic.load().mods:
            ranges = iter(m.ranges)
            for line in m.text.split("|"):   # each '#' at the lowest roll of its range
                line = re.sub("#", lambda _: f"{min(next(ranges, (1, 1))):g}", line)
                stat = parse_stat_line(line)
                found = STATS.match(stat.template, "prefix" if m.prefix else "suffix",
                                    "Relics", stat.values)
                if found is None:
                    missing.append(line)
                else:
                    self.assertTrue(found.id.startswith("sanctum."), (line, found.id))
                    ids.add(found.id)
        self.assertEqual(missing, [])
        self.assertEqual(len(ids), 35)   # our data: 4 more relic mods than the older data had

    def test_the_real_relics_are_searchable(self):
        expected = {
            "magic_tapestry_relic": {"17% increased Honour restored": ("sanctum.stat_1583320325", False),
                                     "Restore 43 Honour on killing a Boss": ("sanctum.stat_3865020351", False)},
            "magic_urn_relic": {"Traps deal 5% reduced Damage": ("sanctum.stat_3554921410", True),
                                "+10% to Honour Resistance": ("sanctum.stat_2287831219", False)},
            "magic_urn_relic_2": {"11% increased maximum Honour": ("sanctum.stat_3970123360", False),
                                  "11% reduced Slowing Potency of Debuffs on You":
                                      ("sanctum.stat_978111083", True)},
        }
        for name, lines in expected.items():
            _, view = state(name)
            rows = {r.text: r for r in view.rows}
            for text, (stat_id, reduced) in lines.items():
                row = rows[text]
                self.assertEqual((row.stat_id, row.negate), (stat_id, False), text)
                # a relic's "reduced" range is written high-to-low ("5(7-5)%"), but the
                # reduction is the bonus: at least this much reduction. 1.0.6.6: a reduced
                # line is searched as the site's 'increased' stat negated, so that is a maximum
                # of the negative value (the same search as the minimum before); 1.0.6.7: the
                # row keeps the item's words, the site's in its note
                if reduced:
                    self.assertIn("\u2212", row.searched_as, text)
                    self.assertIsNone(row.min, text)
                    self.assertGreaterEqual(row.max, row.value, text)
                    self.assertLess(row.value, 0, text)
                else:
                    self.assertIsNone(row.max, text)
                    self.assertLessEqual(row.min, row.value, text)   # small values: as is

    def test_relic_query_uses_the_sanctum_ids_and_negates_reduced(self):
        it, view = state("magic_urn_relic")
        for row in view.rows:
            row.enabled = True
        q = build_query(it, view, RULES)
        q.validate(CONFIG)
        filters = stat_filters(q.to_json()["query"])
        traps = filters["sanctum.stat_3554921410"]
        self.assertEqual(set(traps), {"max"})            # "5% reduced" = at most -5 increased
        self.assertLess(traps["max"], 0)
        self.assertGreater(filters["sanctum.stat_2287831219"]["min"], 0)

    def test_waystone_drawbacks_keep_a_maximum(self):
        _, view = state("rare_t15_waystone")
        flask = {r.text: r for r in view.rows}["Players gain 30% reduced Flask Charges"]
        self.assertEqual((flask.min, flask.max), (None, 30))   # exact on a waystone

    def test_two_honour_numbers_use_the_chance(self):
        text = ("Item Class: Relics\nRarity: Magic\nUrn Relic of Test\n--------\n"
                "Item Level: 80\n--------\n{ Suffix Modifier \"of Test\" (Tier: 1) }\n"
                "8(5-12)% chance if you were to lose all your Honour to have 1 Honour instead\n"
                "--------\nPlace this item on the Relic Altar at the start of the Trial of the "
                "Sekhemas")
        it = parse_item(text)
        view = build_price_view(it, IDS.match(it.base_type), STATS)
        row = view.rows[0]
        self.assertEqual((row.stat_id, row.value, row.value_text),
                         ("sanctum.stat_3870327403", 8, "8"))

    def test_rare_chests_on_a_tablet(self):
        """UNVERIFIED that the site's one-chest stat finds tablets with 2-3 (see
        data/trade_matching.json)."""
        _, view = state("magic_delirium_tablet")
        row = {r.text: r for r in view.rows}["Map contains 3 additional Rare Chests"]
        self.assertEqual((row.stat_id, row.value), ("explicit.stat_231864447", 3))
        self.assertTrue(row.searchable)


class QueryTests(unittest.TestCase):
    def test_rare_searches_base_type_with_ticked_mods(self):
        q = query_json("rare_ring")
        self.assertEqual(q["type"], "Amethyst Ring")
        self.assertEqual(q["filters"]["type_filters"]["filters"]["rarity"], {"option": "nonunique"})
        self.assertEqual(q["status"], {"option": "securable"})
        f = stat_filters(q)
        self.assertEqual(f["pseudo.pseudo_total_life"], {"min": 105})   # total Life ticked
        self.assertNotIn("explicit.stat_3299347043", f)                  # its line unticked
        self.assertNotIn("pseudo.pseudo_total_chaos_resistance", f)          # pseudo rows start off
        self.assertEqual(q["filters"]["misc_filters"]["filters"]["corrupted"], {"option": "false"})

    def test_defence_totals_search_equipment_filters(self):
        q = query_json("rare_boots")
        self.assertEqual(q["filters"]["equipment_filters"]["filters"]["es"], {"min": 323})
        f = stat_filters(q)
        self.assertNotIn("explicit.stat_4015621042", f)                     # % ES unticked
        eq = query_json("sacrosanctum", runes=False)["filters"]["equipment_filters"]["filters"]
        self.assertEqual(eq, {"ar": {"min": 566}, "es": {"min": 157}})   # without its runes
        eq = query_json("sacrosanctum")["filters"]["equipment_filters"]["filters"]
        self.assertEqual((eq["ar"], eq["ev"], eq["es"]), ({"min": 628}, {"min": 32}, {"min": 178}))

    def test_dps_rows_any_combination(self):
        it, view = state("rare_bow")
        rows = {r.key: r for r in view.rows}

        def eq():
            q = build_query(it, view, RULES).to_json()["query"]
            return q.get("filters", {}).get("equipment_filters", {}).get("filters", {})

        self.assertEqual(eq(), {"dps": {"min": rows["dps:dps"].min}})   # total only at first
        self.assertNotIn("explicit.stat_1509134228", stat_filters(
            build_query(it, view, RULES).to_json()["query"]))          # % phys unticked
        for combo in (("pdps",), ("edps",), ("pdps", "edps"), ("dps", "pdps", "edps"), ()):
            for key in ("dps", "pdps", "edps"):
                rows[f"dps:{key}"].enabled = key in combo
            self.assertEqual(set(eq()), set(combo), combo)
        rows["dps:edps"].enabled, rows["dps:edps"].max = True, 80
        self.assertEqual(eq()["edps"], {"min": rows["dps:edps"].min, "max": 80})

    def test_unticked_mods_and_chips_are_left_out(self):
        q = query_json("rare_ring", mods_ticked=False)
        self.assertEqual(stat_filters(q), {})
        self.assertNotIn("ilvl", q["filters"].get("type_filters", {}).get("filters", {}))

    def test_negated_reduced_line(self):
        f = stat_filters(query_json("rare_bow"))
        self.assertEqual(f["explicit.stat_3639275092"], {"max": -18})

    def test_class_chip_on_category_searches_the_category(self):
        it, view = state("rare_ring")
        view.chip("class").choice = 1
        q = build_query(it, view, RULES).to_json()["query"]
        self.assertNotIn("type", q)
        self.assertEqual(q["filters"]["type_filters"]["filters"]["category"], {"option": "accessory.ring"})

    def test_edited_rows_and_chips(self):
        it, view = state("rare_ring")
        life = next(r for r in view.rows if r.text == "+117 to maximum Life")
        life.enabled, life.min, life.max = True, 100, 120
        pseudo = next(r for r in view.rows if r.stat_id == "pseudo.pseudo_total_chaos_resistance")
        pseudo.enabled = True
        ilvl = view.chip("ilvl")
        ilvl.enabled, ilvl.value = True, 82
        view.chip("flag:corrupted").choice = 0
        q = build_query(it, view, RULES, STATUS_ANY_ONLINE).to_json()["query"]
        f = stat_filters(q)
        self.assertEqual(f["explicit.stat_3299347043"], {"min": 100, "max": 120})
        self.assertEqual(f["pseudo.pseudo_total_chaos_resistance"], {"min": 23})
        self.assertEqual(q["filters"]["type_filters"]["filters"]["ilvl"], {"min": 82})
        self.assertEqual(q["filters"]["misc_filters"]["filters"]["corrupted"], {"option": "true"})
        self.assertEqual(q["status"], {"option": "available"})

    def test_unique_searches_name_and_base(self):
        q = query_json("atziris_rule")
        self.assertEqual((q["name"], q["type"]), ("Atziri's Rule", "Reflecting Staff"))
        self.assertEqual(q["filters"]["misc_filters"]["filters"]["corrupted"], {"option": "true"})

    def test_waystone_tier_and_properties(self):
        q = query_json("rare_t15_waystone")
        maps = q["filters"]["map_filters"]["filters"]
        self.assertEqual(maps["map_tier"], {"min": 15, "max": 15})
        self.assertEqual(maps["map_iir"], {"min": 12})
        self.assertEqual(stat_filters(q), {})   # map mods start unticked

    def test_flags(self):
        q = query_json("scepter_non_id")
        misc = q["filters"]["misc_filters"]["filters"]
        self.assertEqual(misc["identified"], {"option": "false"})
        self.assertEqual(q["filters"]["type_filters"]["filters"]["ilvl"], {"min": 54})
        q = query_json("kalandra_touch")
        self.assertEqual(q["filters"]["misc_filters"]["filters"]["mirrored"], {"option": "true"})

    def test_three_way_flags(self):
        def misc(it, view):
            q = build_query(it, view, RULES).to_json()["query"]
            return q.get("filters", {}).get("misc_filters", {}).get("filters", {})

        it, view = state("rare_ring")
        corrupted = view.chip("flag:corrupted")
        self.assertEqual(misc(it, view)["corrupted"], {"option": "false"})
        corrupted.choice = 0
        self.assertEqual(misc(it, view)["corrupted"], {"option": "true"})
        corrupted.choice = 2   # any: no corrupted filter
        self.assertNotIn("corrupted", misc(it, view))

        it, view = state("rare_absent_amulet")
        self.assertNotIn("fractured_item", misc(it, view))   # starts at any
        view.chip("flag:fractured").choice = 0
        view.chip("flag:sanctified").choice = 1
        f = misc(it, view)
        self.assertEqual((f["fractured_item"], f["sanctified"]),
                         ({"option": "true"}, {"option": "false"}))

        it, view = state("kalandra_touch")
        view.chip("flag:mirrored").choice = 1
        self.assertEqual(misc(it, view)["mirrored"], {"option": "false"})

    def test_tablet_uses_remaining(self):
        f = stat_filters(query_json("rare_irradiated_tablet"))
        self.assertEqual(f["pseudo.pseudo_number_of_uses_remaining"], {"min": 10})

    def test_unsearchable_rows_are_never_sent(self):
        it, view = state("rare_irradiated_tablet")
        for row in view.rows:
            row.enabled = True
        ids = stat_filters(build_query(it, view, RULES).to_json()["query"])
        self.assertTrue(all(ids))
        self.assertEqual(len(ids), sum(len(r.stat_ids) or 1 for r in view.rows
                                       if r.searchable and r.filter is None))

    def test_rarity_as_prefix_and_suffix_is_one_summed_stat(self):
        """v0.24.4 (Part B of 2026-12-07): the saved listings show "#% increased Rarity of
        Items found" under one id, explicit.stat_3917489142, as a prefix (Hoarder's, P1) and
        as a suffix (of Archaeology S1, of Raiding S2, of Plunder S3), on rings and gloves;
        and two mods of one stat on an item are one line on the site with the summed value
        and both tiers (gloves: 128% increased Energy Shield from P1 + P2). So the row sums
        both mods and is searched as that one stat with the sum, not as a count group."""
        text = (ADVANCED / "rare_ring.txt").read_text(encoding="utf-8").replace(
            '{ Prefix Modifier "Flaming" (Tier: 5) — Damage, Elemental, Fire, Attack }\n'
            "Adds 12(12-13) to 20(18-20) Fire damage to Attacks",
            '{ Prefix Modifier "Hoarder\'s" (Tier: 1) }\n'
            "17(16-19)% increased Rarity of Items found")
        it = parse_item(text)
        view = build_price_view(it, IDS.match(it.base_type), STATS)
        rarity = [r for r in view.rows if "Rarity of Items" in r.text]
        self.assertEqual(len(rarity), 1)
        row = rarity[0]
        self.assertEqual((row.text, row.value, row.stat_id, row.stat_ids),
                         ("33% increased Rarity of Items found", 33,
                          "explicit.stat_3917489142", ()))
        for r in view.rows:
            r.enabled = r is row
        q = build_query(it, view, RULES)
        q.validate(CONFIG)
        groups = q.to_json()["query"]["stats"]
        self.assertEqual([g["type"] for g in groups], ["and"])
        self.assertEqual(stat_filters(q.to_json()["query"]),
                         {"explicit.stat_3917489142": {"min": row.min}})

    def test_a_text_with_several_stats_is_a_count_group(self):
        """'18% increased Rarity of Items found' is listed as three stats on the site: at
        least one of them, each with the row's minimum (UNVERIFIED). (Until v0.23.2 the
        example was the tablets' gold line, until v0.24.4 a ring's rarity line; saved
        listings now pick their stat. Helmets have no saved listing yet.)"""
        text = "18% increased Rarity of Items found"
        it, view = state("rare_helmet")
        for row in view.rows:
            row.enabled = row.text == text
        q = build_query(it, view, RULES)
        q.validate(CONFIG)
        groups = q.to_json()["query"]["stats"]
        count = [g for g in groups if g["type"] == "count"]
        self.assertEqual(len(count), 1)
        self.assertEqual(count[0]["value"], {"min": 1})
        gold = next(r for r in view.rows if r.text == text)
        self.assertEqual({f["id"]: f["value"] for f in count[0]["filters"]},
                         {i: {"min": gold.min} for i in ("explicit.stat_3917489142",
                                                         "explicit.stat_1602191394",
                                                         "explicit.stat_2261942307")})
        # the Trade link carries the same query, and the cache key tells it apart
        self.assertIn('"count"', q.key())
        # a negated count group negates each filter's bounds
        gold.negate, gold.min, gold.max = True, 20, None
        q = build_query(it, view, RULES)
        f = next(g for g in q.to_json()["query"]["stats"] if g["type"] == "count")["filters"]
        self.assertTrue(all(x["value"] == {"max": -20} for x in f))

    def test_fractured_row_searched_as_explicit_unless_fractured_only(self):
        """Decided by the maintainer 2026-12-05: a ticked fractured line is an explicit stat by
        default; the row's 'fractured only' toggle sends the site's fractured.stat_… id."""
        it, view = state("rare_helmet")
        es = next(r for r in view.rows if r.text == "140% increased Energy Shield")
        es.enabled = True
        explicit = es.stat_id
        self.assertTrue(explicit.startswith("explicit."))
        self.assertEqual(es.fractured_id, "fractured." + explicit.split(".", 1)[1])
        self.assertIn(explicit, stat_filters(build_query(it, view, RULES).to_json()["query"]))
        es.fractured_only = True
        ids = stat_filters(build_query(it, view, RULES).to_json()["query"])
        self.assertIn(es.fractured_id, ids)
        self.assertNotIn(explicit, ids)
        self.assertEqual(ids[es.fractured_id], {"min": es.min})
        # rows without a fractured line get no toggle
        self.assertEqual([r.text for r in view.rows if r.fractured_id],
                         ["140% increased Energy Shield"])

    @tests.needs_item_names
    def test_exchange_items_get_no_trade_query(self):
        it, view = state("chaos")
        self.assertIsNone(build_query(it, view, RULES))


class TradeLinkTests(unittest.TestCase):
    def client(self):
        return TradeClient(transport=None, user_agent=lambda: "test/1 (contact: test)")

    def test_trade_button_link_carries_the_query(self):
        it, view = state("rare_ring")
        url = self.client().open_in_browser_url(build_query(it, view, RULES), "Forbidden Rites")
        parts = urlsplit(url)
        self.assertEqual(parts.path, "/trade2/search/poe2/Forbidden%20Rites")
        q = json.loads(parse_qs(parts.query)["q"][0])
        self.assertEqual(q["query"]["type"], "Amethyst Ring")

    def test_exchange_link(self):
        self.assertEqual(self.client().exchange_url("Forbidden Rites"),
                         "https://www.pathofexile.com/trade2/exchange/poe2/Forbidden%20Rites")


if __name__ == "__main__":
    unittest.main()


class CollapseTests(unittest.TestCase):
    """v0.77.0: Settings' "Collapse listings by account" (on by default) sends the site's
    own trade_filters.collapse option, which its /data/filters lists."""

    def test_on_sends_the_site_option(self):
        it, view = state("rare_ring")
        q = build_query(it, view, RULES, collapse=True)
        q.validate(CONFIG)
        self.assertEqual(q.to_json()["query"]["filters"]["trade_filters"],
                         {"filters": {"collapse": {"option": "true"}}})

    def test_off_sends_nothing(self):
        self.assertNotIn("trade_filters", query_json("rare_ring").get("filters", {}))

    def test_on_by_default_in_settings(self):
        from windhover.config.settings import Settings
        self.assertTrue(Settings().price_collapse_accounts)

    @tests.needs_item_names
    def test_exchange_items_never_get_a_query(self):
        it, view = state("chaos")
        self.assertIsNone(build_query(it, view, RULES, collapse=True))


class RarityOnlyTests(unittest.TestCase):
    """v0.79.27 (the maintainer's request): a magic or normal item gets a "Magic only" / "Normal
    only" chip next to Corrupted / Not corrupted, on by default, that searches its own rarity
    with the site's type_filters.rarity in the same single search; off: "nonunique" as
    before. Rares, uniques and the exchange path are unchanged."""

    def rarity(self, it, view):
        q = build_query(it, view, RULES)
        q.validate(CONFIG)
        return q.to_json()["query"]["filters"]["type_filters"]["filters"].get("rarity")

    def test_magic_and_normal_items_search_their_own_rarity_by_default(self):
        for name, label, option in (("magic_charm", "Magic only", "magic"),
                                    ("magic_two_hand_mace", "Magic only", "magic"),
                                    ("magic_urn_relic", "Magic only", "magic"),
                                    ("white_flask", "Normal only", "normal"),
                                    ("white_focus", "Normal only", "normal")):
            with self.subTest(name):
                it, view = state(name)
                chip = view.chip("rarity")
                self.assertEqual((chip.mode, chip.label, chip.enabled), ("toggle", label, True))
                keys = [c.key for c in view.chips]   # right after Corrupted / Not corrupted
                self.assertEqual(keys[keys.index("flag:corrupted") + 1], "rarity")
                self.assertEqual(self.rarity(it, view), {"option": option})

    def test_off_searches_every_rarity_but_unique_and_changes_nothing_else(self):
        it, view = state("magic_two_hand_mace")
        on = build_query(it, view, RULES).to_json()["query"]
        view.chip("rarity").enabled = False
        off = build_query(it, view, RULES).to_json()["query"]
        self.assertEqual(off["filters"]["type_filters"]["filters"]["rarity"],
                         {"option": "nonunique"})
        on["filters"]["type_filters"]["filters"].pop("rarity")
        off["filters"]["type_filters"]["filters"].pop("rarity")
        self.assertEqual(on, off)   # the type, the stats and every other filter as before

    def test_the_class_chip_keeps_the_rarity(self):
        it, view = state("magic_two_hand_mace")
        view.chip("class").choice = 1   # any item of the class
        q = build_query(it, view, RULES).to_json()["query"]
        self.assertNotIn("type", q)
        self.assertEqual(q["filters"]["type_filters"]["filters"]["rarity"], {"option": "magic"})

    def test_rares_and_uniques_get_no_chip_and_search_as_before(self):
        it, view = state("rare_ring")
        self.assertIsNone(view.chip("rarity"))
        self.assertEqual(self.rarity(it, view), {"option": "nonunique"})
        for name in ("atziris_rule", "kalandra_touch"):
            with self.subTest(name):
                it, view = state(name)
                self.assertIsNone(view.chip("rarity"))
                q = build_query(it, view, RULES).to_json()["query"]
                self.assertEqual(q["name"], it.name)
                self.assertNotIn("rarity", q.get("filters", {}).get("type_filters", {})
                                 .get("filters", {}))

    @tests.needs_item_names
    def test_the_exchange_path_is_untouched(self):
        it, view = state("chaos")   # currency: the exchange, never a trade search
        self.assertIsNotNone(view.exchange)
        self.assertEqual(view.chips, [])
        self.assertIsNone(build_query(it, view, RULES))
        # a normal item the exchange lists: the exchange layout, no chip, no query
        it = parse_item((ADVANCED / "white_flask.txt").read_text(encoding="utf-8"))
        view = build_price_view(it, "some-exchange-id", STATS)
        self.assertIsNotNone(view.exchange)
        self.assertIsNone(view.chip("rarity"))
        self.assertIsNone(build_query(it, view, RULES))

    def test_the_trade_button_carries_the_same_rarity(self):
        it, view = state("white_flask")
        url = TradeClient(transport=None, user_agent=lambda: "test/1 (contact: test)") \
            .open_in_browser_url(build_query(it, view, RULES), "Forbidden Rites")
        q = json.loads(parse_qs(urlsplit(url).query)["q"][0])
        self.assertEqual(q["query"]["filters"]["type_filters"]["filters"]["rarity"],
                         {"option": "normal"})
