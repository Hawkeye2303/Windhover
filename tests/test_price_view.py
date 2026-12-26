"""What the price window shows (ui/price_view.py, pure, no Qt): the defaults decided by the
user (CLAUDE.md 4d, updated 2026-12-05: mods ticked like Exiled Exchange 2), against the
real item copies in tests/fixtures/items/ and a subset of the trade site's real stat list
(tests/fixtures/pricing/trade_stats_subset.json, tools/trade_stats_fixture.py)."""
import math
import unittest
from dataclasses import replace

import tests
from windhover.items import parse_item
from windhover.pricing.exchange_ids import ExchangeIds
from windhover.pricing.stat_match import TradeStats
from windhover.ui.price_view import build_price_view, slightly_above, slightly_below

ITEMS = tests.FIXTURES / "items"
ADVANCED = ITEMS / "advanced"
EXPORTS = ITEMS / "trade_export_unverified"
IDS = ExchangeIds.from_file()
STATS = TradeStats.from_file(tests.FIXTURES / "pricing" / "trade_stats_subset.json")


def item(name, folder=ADVANCED):
    return parse_item((folder / f"{name}.txt").read_text(encoding="utf-8"))


def view(name, folder=ADVANCED, stats=STATS, **kw):
    it = item(name, folder)
    return build_price_view(it, IDS.match(it.base_type), stats, **kw)


def rows(v, section=None):
    return {r.text: r for r in v.rows if section in (None, r.section)}


def ticked(v):
    return [r.text for r in v.rows if r.enabled]


def chips(v):
    return {c.key: c for c in v.chips}


def rows_key(defence_name):
    return STATS.rules.defence_filters[defence_name]


class BoundTests(unittest.TestCase):
    def test_slightly_below_and_above(self):
        self.assertEqual(slightly_below(117), 105)
        self.assertEqual(slightly_below(2), 2)        # small whole numbers stay
        self.assertEqual(slightly_below(6.51), 5.8)
        self.assertEqual(slightly_below(-20), -22)
        self.assertEqual(slightly_above(29), 32)
        self.assertEqual(slightly_above(3), 3)

    def test_ranges_use_the_average_and_lower_is_better_rolls_get_a_maximum(self):
        phys = rows(view("rare_ring"))["Adds 19 to 22 Physical Damage to Attacks"]
        self.assertEqual((phys.value, phys.value_text, phys.min, phys.max, phys.step),
                         (20.5, "19–22 (avg 20.5)", 18.4, None, 0.1))
        flask = rows(view("rare_t15_waystone"))["Players gain 30% reduced Flask Charges"]
        self.assertEqual((flask.min, flask.max), (None, 30))   # exact on a waystone


class EquipmentDefaultTests(unittest.TestCase):
    def test_rare_mods_ticked_with_minimum_slightly_below(self):
        v = view("rare_ring")
        self.assertEqual((v.title, v.subtitle, v.rarity), ("Plague Whorl", "Amethyst Ring", "Rare"))
        life = rows(v)["+117 to maximum Life"]
        self.assertEqual((life.section, life.min, life.enabled, life.tiers, life.kinds,
                          life.stat_id),
                         ("Mods", 105, False, ("P1",), (),
                          "explicit.stat_3299347043"))   # unticked: total Life covers it
        self.assertEqual(rows(v, "Implicit")["+13% to Chaos Resistance"].min, 11)
        self.assertEqual(v.counts(), (7, 9))

    def test_settings_option_starts_with_all_mods_unticked(self):
        v = view("rare_ring", mods_ticked=False)
        self.assertEqual(ticked(v), [])
        self.assertEqual(v.counts(), (0, 9))

    def test_same_stat_from_two_mods_is_one_row_with_both_tiers(self):
        v = view("rare_helmet")
        es = rows(v)["140% increased Energy Shield"]
        self.assertEqual((es.value, es.tiers, es.kinds), (140, ("P1", "P1"), ("Fractured",)))

    def test_pseudo_totals_come_first_and_unticked(self):
        v = view("rare_ring")
        # chaos resistance only: no total Resistance (it would equal the chaos total)
        self.assertEqual([(r.text, r.stat_id, r.enabled) for r in v.rows[:2]],
                         [("+117 total maximum Life", "pseudo.pseudo_total_life", True),
                          ("+26% total to Chaos Resistance", "pseudo.pseudo_total_chaos_resistance", False)])
        self.assertNotIn("pseudo.pseudo_total_resistance", [r.stat_id for r in v.rows])
        self.assertTrue(rows(v)["+13% to Chaos Resistance"].enabled)   # lines stay ticked
        wand = rows(view("rare_wand"), "Pseudo")
        # rune 270 + mod 87 + 2 x 30 Intelligence (1.0.15.30)
        self.assertEqual(wand["+417 total maximum Mana"].min, 375)
        wand = rows(view("rare_wand", runes=False), "Pseudo")   # the Runes switch off (1.0.15.32)
        self.assertEqual(wand["+147 total maximum Mana"].min, 132)

    def test_defence_totals_ticked_and_local_defence_mods_unticked(self):
        v = view("rare_boots")
        es = v.rows[0]
        self.assertEqual((es.section, es.text, es.value, es.min, es.enabled, es.filter),
                         ("Defences", "Energy Shield: 359", 359, 323, True,
                          ("equipment_filters", "es")))
        r = rows(v)
        self.assertFalse(r["99% increased Energy Shield"].enabled)
        self.assertFalse(r["+60 to maximum Energy Shield"].enabled)
        self.assertTrue(r["19% increased Energy Shield Recharge Rate"].enabled)   # not a total

        body = view("sacrosanctum")   # three flat runes; without them below
        d = rows(body, "Defences")
        self.assertEqual([(t, x.min, x.filter[1]) for t, x in d.items()],
                         [("Armour: 698", 628, "ar"), ("Evasion Rating: 36", 32, "ev"),
                          ("Energy Shield: 198", 178, "es")])
        self.assertFalse(rows(body)["92% increased Armour and Energy Shield"].enabled)
        body = view("sacrosanctum", runes=False)   # 1.0.15.35: the base's own numbers, no Evasion at all
        self.assertEqual([(t, x.min) for t, x in rows(body, "Defences").items()],
                         [("Armour: 629", 566), ("Energy Shield: 175", 157)])
        self.assertFalse(rows(body)["92% increased Armour and Energy Shield"].enabled)
        focus = rows(view("white_focus"), "Defences")["Energy Shield: 81 → 97 at Q20"]
        self.assertEqual((focus.value, focus.min, focus.enabled), (97, 87, True))   # 0 % quality

    def test_no_defence_rows_off_armour_and_unticked_with_the_setting(self):
        self.assertEqual(rows(view("rare_ring"), "Defences"), {})
        self.assertEqual(rows(view("rare_bow"), "Defences"), {})
        self.assertFalse(rows(view("rare_boots", mods_ticked=False))["Energy Shield: 359"].enabled)

    def test_weapon_dps_rows_total_ticked_and_local_damage_mods_unticked(self):
        v = view("rare_bow")   # phys 51-86, cold 43-77, chaos 14-32, 1.20 APS, 0 % quality
        d = rows(v, "Damage")
        self.assertEqual([(t, x.value, x.enabled, x.filter) for t, x in d.items()],
                         [("Total DPS: 181.8 → 198.2 at Q20", 198.24, True,
                           ("equipment_filters", "dps")),
                          ("Physical DPS: 82.2 → 98.6 at Q20", 98.64, False,
                           ("equipment_filters", "pdps")),
                          ("Elemental DPS: 72", 72, False, ("equipment_filters", "edps"))])
        self.assertEqual(d["Total DPS: 181.8 → 198.2 at Q20"].min, slightly_below(198.24))
        self.assertEqual([r.section for r in v.rows[:3]], ["Damage"] * 3)
        r = rows(v)
        self.assertFalse(r["Adds 43 to 77 Cold Damage"].enabled)
        self.assertFalse(r["46% increased Physical Damage"].enabled)
        self.assertTrue(r["+102 to Accuracy Rating"].enabled)          # stays ticked
        self.assertTrue(r["+2.05% to Critical Hit Chance"].enabled)    # stays ticked

        mace = view("magic_two_hand_mace")   # phys 94-127, fire 75-121, 1.10 APS
        d = rows(mace, "Damage")
        self.assertEqual([x.key for x in d.values()], ["dps:dps", "dps:pdps", "dps:edps"])
        self.assertAlmostEqual(d["Elemental DPS: 107.8"].value, 107.8)   # no quality scaling
        self.assertFalse(rows(mace)["Adds 75 to 121 Fire Damage"].enabled)
        self.assertTrue(rows(mace)["Leeches 9.09% of Physical Damage as Life"].enabled)

        bow = rows(view("widowhail_overroll"), "Damage")   # physical only: no elemental row
        self.assertEqual(list(bow), ["Total DPS: 10.8", "Physical DPS: 10.8"])

    def test_dps_matches_real_trade_site_listings(self):
        """Five bow listings checked by the maintainer on the trade site (2026-12-05): damage as
        shown on the listing; the site's DPS / Physical DPS / Elemental DPS (at Q20)."""
        cases = [
            (20, {"Physical": (167, 311), "Chaos": (24, 45)}, 1.23, 336.41, 293.97, None),
            (20, {"Physical": (55, 83), "Lightning": (1, 6), "Chaos": (65, 99)}, 1.20,
             185.4, 82.8, 4.2),
            (20, {"Physical": (118, 209), "Chaos": (76, 132)}, 1.10, 294.25, 179.85, None),
            (0, {"Physical": (38, 57), "Cold": (36, 59)}, 1.41, 147.35, 80.37, 66.98),
            (0, {"Physical": (47, 88), "Lightning": (1, 68)}, 1.15, 132.83, 93.15, 39.68),
        ]
        for quality, damage, aps, dps, pdps, edps in cases:
            with self.subTest(damage=damage):
                lines = [f"Quality: +{quality}% (augmented)"] if quality else []
                lines += [f"{kind} Damage: {lo}-{hi}" for kind, (lo, hi) in damage.items()]
                lines += ["Critical Hit Chance: 5.00%", f"Attacks per Second: {aps:.2f}"]
                text = ("Item Class: Bows\nRarity: Rare\nTest Arc\nRecurve Bow\n--------\n"
                        + "\n".join(lines) + "\n--------\nItem Level: 80\n")
                it = parse_item(text)
                v = build_price_view(it, None, STATS)
                got = {r.key: r.value for r in v.rows if r.section == "Damage"}
                self.assertEqual(got["dps:dps"], dps)
                self.assertEqual(got["dps:pdps"], pdps)
                if edps is None:
                    self.assertNotIn("dps:edps", got)
                else:
                    self.assertEqual(got["dps:edps"], edps)
        # shown value and Q20 value in the row text; minimum from the Q20 value
        pdps = rows(build_price_view(it, None, STATS), "Damage")[
            "Physical DPS: 77.6 → 93.2 at Q20"]
        self.assertEqual(pdps.min, slightly_below(93.15))

    def test_defences_match_real_trade_site_listings(self):
        """Four 0 % quality helmets checked by the maintainer on the trade site (2026-12-05): the
        defence as shown on the listing, the site's Q20 value (the bar under the listing).
        The site scales the exact value, the text shows it rounded: ours may be 1 off."""
        cases = [
            ({"Energy Shield": 73}, {"es": 88}),                        # no % mods
            ({"Energy Shield": 223}, {"es": 267}),                       # 65% inc + flat ES
            ({"Armour": 188, "Evasion Rating": 171}, {"ar": 226, "ev": 205}),
            ({"Armour": 217, "Evasion Rating": 197}, {"ar": 260, "ev": 237}),   # hybrid 21%
        ]
        for shown, site in cases:
            with self.subTest(shown=shown):
                lines = "\n".join(f"{name}: {value}" for name, value in shown.items())
                text = ("Item Class: Helmets\nRarity: Rare\nTest Visage\nTest Helm\n--------\n"
                        + lines + "\n--------\nItem Level: 80\n")
                v = build_price_view(parse_item(text), None, STATS)
                got = {r.filter[1]: r for r in v.rows if r.section == "Defences"}
                self.assertEqual(set(got), set(site))
                for key, expected in site.items():
                    row = got[key]
                    self.assertLessEqual(abs(row.value - expected), 1)
                    exact = next(x for n, x in shown.items()
                                 if rows_key(n) == key) * 1.2
                    self.assertEqual(row.min, slightly_below(math.floor(exact + 1e-9)))
                    self.assertIn(f" → {row.value} at Q20", row.text)

    def test_quality_above_max_keeps_the_value_and_catalyst_quality_is_ignored(self):
        boots = rows(view("rare_boots"), "Defences")   # quality 26 %
        self.assertIn("Energy Shield: 359", boots)
        from windhover.ui.price_view import at_max_quality
        ring = item("rare_amulet")
        ring.quality, ring.quality_kind = 0, "Defence Modifiers"
        self.assertEqual(at_max_quality(100, ring), 100)
        ring.quality_kind = None
        self.assertAlmostEqual(at_max_quality(100, ring), 120)
        ring.quality = 10
        self.assertAlmostEqual(at_max_quality(110, ring), 120)

    def test_corrupted_items_keep_the_numbers_they_have(self):   # 1.0.15.52, PA-8
        def of(name, flag=""):
            text = (ADVANCED / f"{name}.txt").read_text(encoding="utf-8")
            it = parse_item(text.rstrip() + (f"\n--------\n{flag}\n" if flag else "\n"))
            return build_price_view(it, IDS.match(it.base_type), STATS)
        self.assertIn("Energy Shield: 81 → 97 at Q20", rows(of("white_focus"), "Defences"))
        for flag in ("Corrupted", "Twice Corrupted"):
            focus = rows(of("white_focus", flag), "Defences")["Energy Shield: 81"]
            self.assertEqual((focus.value, focus.min, focus.enabled), (81, 72, True))
        self.assertIn("Physical DPS: 82.2 → 98.6 at Q20", rows(of("rare_bow"), "Damage"))
        bow = rows(of("rare_bow", "Corrupted"), "Damage")
        self.assertEqual((bow["Total DPS: 181.8"].value, bow["Physical DPS: 82.2"].value),
                         (181.8, 82.2))

    def test_no_dps_rows_off_weapons(self):
        self.assertEqual(rows(view("rare_ring"), "Damage"), {})
        ring = rows(view("rare_ring"))
        self.assertTrue(ring["Adds 19 to 22 Physical Damage to Attacks"].enabled)
        self.assertFalse(rows(view("rare_bow", mods_ticked=False))
                         ["Total DPS: 181.8 → 198.2 at Q20"].enabled)

    def test_total_life_ticked_and_its_lines_unticked(self):
        r = rows(view("rare_helmet"))
        self.assertTrue(r["+42 total maximum Life"].enabled)
        self.assertFalse(r["+42 to maximum Life"].enabled)
        self.assertFalse(rows(view("rare_ring", mods_ticked=False))
                         ["+117 total maximum Life"].enabled)

    def test_reduced_lines_search_the_increased_stat_negated(self):
        # 1.0.6.6: the value negated and the bounds turned round (min 18 negated in the query
        # before; the same search); 1.0.6.7: the item's words, the site's in the note
        r = rows(view("rare_bow"))["20% reduced Attribute Requirements"]
        self.assertEqual((r.stat_id, r.negate, r.value, r.min, r.max, r.searched_as),
                         ("explicit.stat_3639275092", False, -20, None, -18,
                          "−20% increased Attribute Requirements"))

    def test_augments_unticked_and_not_searchable_lines_noted(self):
        v = view("sacrosanctum")
        self.assertFalse(any(r.enabled for r in v.rows if r.section == "Augments"))
        rarity = rows(view("rare_helmet"))["18% increased Rarity of Items found"]
        self.assertEqual((rarity.searchable, rarity.enabled, rarity.note, len(rarity.stat_ids)),
                         (True, True, "any of 3 stats, unverified", 3))   # a count group
        # on rings saved listings (prefix and suffix alike) show the one stat (v0.24.4)
        ring = rows(view("rare_ring"))["16% increased Rarity of Items found"]
        self.assertEqual((ring.stat_id, ring.stat_ids, ring.note),
                         ("explicit.stat_3917489142", (), ""))
        it = parse_item((ADVANCED / "rare_irradiated_tablet.txt").read_text(encoding="utf-8")
                        .replace("Gold found in Map", "Gold found while flying"))
        fly = rows(build_price_view(it, IDS.match(it.base_type), STATS))[
            "25% increased Gold found while flying"]
        self.assertEqual((fly.searchable, fly.enabled, fly.note),
                         (False, False, "no match known"))

    def test_kind_badges_only_fractured_crafted_desecrated(self):
        v = view("rare_absent_amulet")
        self.assertEqual(rows(v)["+50 to Spirit"].kinds, ("Fractured",))
        self.assertEqual(rows(v)["+1 to Level of all Skills"].kinds, ("Desecrated",))
        # no Explicit, Implicit, Vaal or Corrupted badges (decided by the maintainer 2026-12-05)
        self.assertEqual(rows(view("atziris_rule"))[
            "15% of Maximum Life Converted to Energy Shield"].kinds, ())
        self.assertEqual(rows(view("sacrosanctum"), "Enchants")["+38 to maximum Life"].kinds, ())
        badges = {k for name in ("rare_ring", "rare_helmet", "sacrosanctum", "atziris_rule")
                  for r in view(name).rows for k in r.kinds}
        self.assertLessEqual(badges, {"Fractured", "Crafted", "Desecrated", "Pseudo"})

    def test_enchant_rows_start_unticked(self):
        for name in ("sacrosanctum", "rare_helmet", "rare_absent_amulet"):   # incl. 'Allocates …'
            enchants = [r for r in view(name).rows if r.section == "Enchants"]
            self.assertTrue(enchants, name)
            self.assertFalse(any(r.enabled for r in enchants), name)


class ChipTests(unittest.TestCase):
    def test_class_chip_switches_base_and_category_for_non_uniques(self):
        c = chips(view("rare_ring"))["class"]
        self.assertEqual((c.mode, c.options, c.choice), ("cycle", ("Amethyst Ring", "Ring"), 0))
        self.assertEqual(chips(view("sacrosanctum"))["class"].mode, "static")

    def test_corrupted_chip_cycles_and_other_flags_toggle(self):
        self.assertEqual(chips(view("rare_boots"))["flag:corrupted"].label, "Corrupted")
        self.assertEqual(chips(view("rare_ring"))["flag:corrupted"].label, "Not corrupted")
        self.assertEqual(chips(view("rare_ring"))["flag:corrupted"].options[2], "Corrupted: any")
        c = chips(view("sacrosanctum"))
        self.assertEqual(c["flag:twice_corrupted"].mode, "toggle")
        self.assertTrue(c["flag:twice_corrupted"].enabled)
        a = chips(view("rare_absent_amulet"))
        self.assertEqual((a["flag:fractured"].label, a["flag:sanctified"].label),
                         ("Fractured: any", "Sanctified: any"))
        self.assertTrue(a["flag:fractured"].is_any)
        self.assertEqual(a["flag:fractured"].options[:2], ("Fractured", "Not fractured"))
        m = chips(view("kalandra_touch"))["flag:mirrored"]
        self.assertEqual((m.mode, m.label, m.is_any), ("cycle", "Mirrored", False))

    def test_item_level_on_for_normal_and_unidentified_only(self):
        self.assertTrue(chips(view("white_flask"))["ilvl"].enabled)
        self.assertTrue(chips(view("scepter_non_id"))["ilvl"].enabled)
        self.assertTrue(chips(view("scepter_non_id"))["flag:unidentified"].enabled)
        self.assertFalse(chips(view("magic_charm"))["ilvl"].enabled)
        self.assertEqual(chips(view("rare_ring"))["ilvl"].value, 80)   # exact, not lowered

    def test_area_level_skill_level_and_required_level_beside_item_level(self):
        """1.0.2.15, the user's Djinn Barya ("Nothing to filter on this item besides its name
        and base") and a staff granting "Level 16 Soulrend": Area Level and Skill Level
        ticked at the item's number, Required Level unticked unless Settings ticks it."""
        tip = ITEMS / "from_tooltip"
        barya = chips(view("djinn_barya", tip))
        self.assertEqual((barya["area_level"].label, barya["area_level"].value,
                          barya["area_level"].enabled), ("Area Level", 76, True))
        self.assertNotIn("ilvl", barya)
        self.assertFalse(any("trial" in k for k in barya))   # no filter for the count
        staff = view("rending_staff_soulrend", tip)
        c = chips(staff)
        self.assertEqual((c["skill:skill.soulrend"].label, c["skill:skill.soulrend"].value,
                          c["skill:skill.soulrend"].enabled), ("Skill Level", 16, True))
        # 1.0.3.1: Required Level's default is a ceiling, "Required Level ≤ 44"
        self.assertEqual((c["req_level"].label, c["req_level"].value, c["req_level"].max_value,
                          c["req_level"].enabled), ("Required Level", None, 44, False))
        keys = [x.key for x in staff.chips]
        self.assertEqual(keys[keys.index("ilvl") + 1:keys.index("ilvl") + 3],
                         ["req_level", "skill:skill.soulrend"])   # beside Item Level
        self.assertTrue(chips(view("rending_staff_soulrend", tip, req_level_ticked=True))
                        ["req_level"].enabled)
        self.assertIn("skill:skill.chaosbolt", chips(view("rare_wand")))
        self.assertNotIn("skill:skill.soulrend", chips(view("rending_staff_soulrend", tip,
                                                            stats=None)))   # no list: no id

    def test_a_skill_the_site_lists_under_several_ids_gets_no_chip(self):
        """'Grants Skill: Level # Lightning Bolt' is skill.lightning_bolt and
        skill.unique_breach_lightning_bolt: never a guess."""
        it = item("rending_staff_soulrend", ITEMS / "from_tooltip")
        it.granted_skills = ["Level 9 Lightning Bolt"]
        v = build_price_view(it, None, STATS)
        self.assertFalse(any(k.startswith("skill:") for k in chips(v)))
        self.assertIsNone(STATS.granted_skill_id("Lightning Bolt"))
        self.assertEqual(STATS.granted_skill_id("Soulrend"), "skill.soulrend")
        self.assertIsNone(STATS.granted_skill_id("No Such Skill"))

    def test_sockets_and_quality_off_for_equipment(self):
        c = chips(view("rare_boots"))
        self.assertEqual([(c[k].enabled, c[k].value) for k in ("sockets", "quality")],
                         [(False, 2), (False, 26)])


class SpecialClassTests(unittest.TestCase):
    def test_waystone_summary_properties_ticked_map_mods_not(self):
        v = view("rare_t15_waystone")
        self.assertEqual([(r.text, r.value_text, r.min, r.filter) for r in v.rows
                          if r.section == "Waystone"][:2],
                         [("Revives Available", "0", 0, ("map_filters", "map_revives")),
                          ("Item Rarity", "12", 12, ("map_filters", "map_iir"))])
        self.assertTrue(all(r.enabled for r in v.rows if r.section == "Waystone"))
        maps = [r for r in v.rows if r.section == "Map mods"]
        self.assertEqual(len(maps), 6)
        self.assertFalse(any(r.enabled for r in maps))
        self.assertEqual((chips(v)["tier"].value, "ilvl" in chips(v)), (15, False))

    def test_tablet_uses_remaining_ticked_and_not_listed_twice(self):
        v = view("rare_irradiated_tablet")
        self.assertEqual(rows(v)["Uses Remaining"].min, 10)
        self.assertEqual(list(rows(v, "Implicit")), ["Adds Irradiated to a Map"])
        self.assertNotIn("ilvl", chips(v))
        unique = view("visions_of_paradise")
        self.assertEqual((unique.title, rows(unique)["Uses Remaining"].value_text),
                         ("Visions of Paradise", "1"))

    @tests.needs_item_names
    def test_currency_exchange_items_get_the_exchange_layout(self):
        for name, cx_id, stack in (
                ("chaos", "Metadata/Items/Currency/CurrencyRerollRare", (20, 20)),
                ("rune", "Metadata/Items/SoulCores/RuneLifeGreater", (5, 10)),
                ("idol", "Metadata/Items/SoulCores/IdolSpecial4", (5, 10)),
                ("soul_core", "Metadata/Items/SoulCores/SoulCoreSpecial1", (1, 10)),
                ("uncut_skill_gem", "Metadata/Items/Gems/SkillGemUncut14", None),
                ("uncut_spirit_gem", "Metadata/Items/Gems/ReservationGemUncut10", None),
                ("rakiatas_flow", "Metadata/Items/Gem/SupportGemRakiatasFlow", None)):
            with self.subTest(name):
                v = view(name)
                self.assertEqual((v.exchange.exchange_id, v.exchange.stack), (cx_id, stack))
                self.assertEqual((v.rows, v.chips), ([], []))
                self.assertEqual((v.exchange.unit_price, v.exchange.stack_value), ("—", "—"))

    def test_gems_without_an_exchange_id_get_level_and_quality(self):
        """No real copy of a levelled skill gem yet: the lineage gem with a level and
        quality filled in stands in (quality on for gems, CLAUDE.md 4d)."""
        gem = replace(item("rakiatas_flow"), quality=20, gem_level=19)
        c = chips(build_price_view(gem, None, STATS))
        self.assertEqual([(c[k].enabled, c[k].value) for k in ("gem_level", "quality")],
                         [(True, 19), (True, 20)])

    def test_uniques_and_rares_never_get_the_exchange_layout(self):
        self.assertIsNone(build_price_view(item("rare_ring"), "Metadata/Whatever", STATS).exchange)

    def test_hand_mapped_exchange_items_use_it_at_any_rarity(self):
        """Every Expedition Logbook is the one exchange item (decided by the maintainer)."""
        logbook = replace(item("rare_ring"), base_type="Expedition Logbook", name=None)
        v = build_price_view(logbook, IDS.match("Expedition Logbook"), STATS)
        self.assertEqual(v.exchange.exchange_id, "Metadata/Items/Expedition/Expedition2Logbook")


class NotesTests(unittest.TestCase):
    def test_plain_copies_are_marked_unverified(self):
        v = view("mageblood", EXPORTS)
        self.assertIn("Plain copy: this format isn't verified against the game yet.", v.notes)
        self.assertEqual((v.title, v.subtitle), ("Mageblood", "Utility Belt"))

    def test_uncertain_base_type_is_noted(self):
        v = view("magic_amulet", EXPORTS)
        self.assertIn("Base type uncertain (Settings → Update trade data).", v.notes)

    def test_without_trade_data_rows_show_but_cant_be_searched(self):
        v = view("rare_ring", stats=None)
        self.assertTrue(any("not downloaded" in n for n in v.notes))
        self.assertEqual(v.counts(), (0, 0))
        self.assertIn("+117 to maximum Life", rows(v))

    def test_unverified_exchange_level_is_noted(self):
        v = build_price_view(item("chaos"), IDS.match("Thaumaturgic Flux (Level 7)"), STATS)
        self.assertFalse(v.exchange.verified)
        self.assertTrue(any("not seen in exchange data" in n for n in v.notes))


if __name__ == "__main__":
    unittest.main()


def ring(*lines, implicit=(), item_class="Rings", base="Ruby Ring", **kw):
    """A rare ring (or other jewellery) with the given implicits and one explicit suffix
    per line (advanced copy)."""
    implicits = "".join(f"{{ Implicit Modifier }}\n{line}\n" for line in implicit)
    mods = "".join(f'{{ Suffix Modifier "of Test{i}" (Tier: 1) }}\n{line}\n'
                   for i, line in enumerate(lines))
    text = (f"Item Class: {item_class}\nRarity: Rare\nTest Coil\n{base}\n--------\n"
            "Item Level: 80\n--------\n" + (implicits + "--------\n" if implicits else "")
            + mods)
    return build_price_view(parse_item(text), None, STATS, **kw)


class PseudoTests(unittest.TestCase):
    def pseudo(self, v):
        return {r.stat_id: (r.value, r.enabled) for r in v.rows if r.section == "Pseudo"}

    def test_total_elemental_resistance_leads_and_its_lines_untick(self):
        a = ring("+40% to Lightning Resistance", "+30% to Fire Resistance")
        b = ring("+40% to Cold Resistance", "+30% to Lightning Resistance")
        for v in (a, b):   # 40 % lightning + 30 % fire matches 40 % cold + 30 % lightning
            self.assertEqual(self.pseudo(v),
                             {"pseudo.pseudo_total_elemental_resistance": (70, True)})
            self.assertFalse(any(r.enabled for r in v.rows if r.section == "Mods"))
        self.assertEqual(rows(a)["+70% total Elemental Resistance"].min, 63)

    def test_total_resistance_leads_when_the_item_also_has_chaos(self):
        v = ring("+40% to Lightning Resistance", "+17% to Chaos Resistance")
        self.assertEqual(self.pseudo(v), {"pseudo.pseudo_total_elemental_resistance": (40, True),
                                          "pseudo.pseudo_total_resistance": (57, True)})
        self.assertFalse(rows(v)["+17% to Chaos Resistance"].enabled)

    def test_dual_resistance_lines_count_per_element(self):
        v = ring("+20% to Fire and Chaos Resistances", "+30% to Cold and Lightning Resistances")
        self.assertEqual(self.pseudo(v), {
            "pseudo.pseudo_total_elemental_resistance": (80, True),
            "pseudo.pseudo_total_resistance": (100, True),
            "pseudo.pseudo_total_fire_resistance": (20, False),    # secondary: unticked
            "pseudo.pseudo_total_cold_resistance": (30, False),
            "pseudo.pseudo_total_lightning_resistance": (30, False),
            "pseudo.pseudo_total_chaos_resistance": (20, False)})
        self.assertFalse(any(r.enabled for r in v.rows if r.section == "Mods"))

    def test_energy_shield_on_jewellery_and_not_on_armour(self):
        amulet = view("rare_amulet")   # +39 to maximum ES, +15 % to all elemental res
        p = self.pseudo(amulet)
        self.assertEqual(p["pseudo.pseudo_total_energy_shield"], (39, True))
        self.assertEqual(p["pseudo.pseudo_total_elemental_resistance"], (45, True))
        self.assertEqual(p["pseudo.pseudo_total_fire_resistance"], (15, False))
        self.assertFalse(rows(amulet)["+39 to maximum Energy Shield"].enabled)
        self.assertFalse(rows(amulet)["+15% to all Elemental Resistances"].enabled)
        # armour: flat ES is local, covered by the Energy Shield defence row
        self.assertNotIn("pseudo.pseudo_total_energy_shield", self.pseudo(view("rare_boots")))

    def test_total_attributes_stays_secondary(self):
        v = ring("+10 to Strength", "+5 to all Attributes")
        p = self.pseudo(v)
        self.assertEqual(p["pseudo.pseudo_total_attributes"], (25, False))
        self.assertEqual(p["pseudo.pseudo_total_strength"], (15, False))
        self.assertTrue(rows(v)["+10 to Strength"].enabled)
        self.assertTrue(rows(v)["+5 to all Attributes"].enabled)

    def test_setting_off_unticks_lead_totals_too(self):
        v = ring("+40% to Lightning Resistance", "+17% to Chaos Resistance", mods_ticked=False)
        self.assertEqual([r.text for r in v.rows if r.enabled], [])



class SignedTextTests(unittest.TestCase):
    """'+-20%' / '--40%' (the maintainer's corrupted Widowhail, 2026-12-06): the sign comes from
    the value, never doubled; stat ids still match."""

    def test_fill_template(self):
        from windhover.ui.price_view import fill_template
        cases = [("+#% total Elemental Resistance", [-60], "-60% total Elemental Resistance"),
                 ("+#% total Elemental Resistance", [60], "+60% total Elemental Resistance"),
                 ("+#% total Elemental Resistance", [0], "+0% total Elemental Resistance"),
                 ("-#% to all Elemental Resistances", [-40], "-40% to all Elemental Resistances"),
                 ("-#% to all Elemental Resistances", [5], "+5% to all Elemental Resistances"),
                 ("+#% to Fire Resistance", [-10.5], "-10.5% to Fire Resistance"),
                 ("#% increased Armour", [-10], "-10% increased Armour"),
                 ("Adds #-# Fire Damage", [3, 7], "Adds 3-7 Fire Damage"),
                 ("Adds # to # Fire Damage", [3, 7], "Adds 3 to 7 Fire Damage")]
        for template, values, text in cases:
            self.assertEqual(fill_template(template, values), text)

    def test_negative_all_elemental_pseudo_rows(self):
        v = ring("-20% to all Elemental Resistances")
        texts = {r.stat_id: r.text for r in v.rows}
        self.assertEqual(texts["pseudo.pseudo_total_elemental_resistance"],
                         "-60% total Elemental Resistance")
        self.assertEqual(texts["pseudo.pseudo_total_all_elemental_resistances"],
                         "-20% total to all Elemental Resistances")
        for element in ("Fire", "Cold", "Lightning"):
            self.assertIn(f"-20% total to {element} Resistance", texts.values())
        self.assertFalse([t for t in texts.values() if "+-" in t or "--" in t])
        mod = next(r for r in v.rows if r.section != "Pseudo")
        self.assertEqual(mod.text, "-20% to all Elemental Resistances")
        self.assertIsNotNone(mod.stat_id)                            # still matched

    def test_summed_negative_lines_keep_one_sign_and_match(self):
        v = ring("-20% to all Elemental Resistances",
                 implicit=["-20% to all Elemental Resistances"])
        rows = [r for r in v.rows if r.section != "Pseudo"]
        self.assertTrue(all(r.stat_id for r in rows))
        self.assertIn("-20% to all Elemental Resistances", [r.text for r in rows])
        mixed = ring("-20% to all Elemental Resistances", "+12% to all Elemental Resistances")
        row = next(r for r in mixed.rows if r.section == "Mods")
        self.assertEqual((row.text, row.value), ("-8% to all Elemental Resistances", -8))
        self.assertIsNotNone(row.stat_id)
        self.assertEqual(next(r.text for r in mixed.rows
                              if r.stat_id == "pseudo.pseudo_total_elemental_resistance"),
                         "-24% total Elemental Resistance")


def widowhail(*runes, mods=("+30% to Lightning Resistance",), **kw):
    """A corrupted Widowhail (Crude Bow) with the given rune lines (advanced copy)."""
    rune_lines = "".join(f"{line} (rune)\n" for line in runes)
    unique = "".join(f"{{ Unique Modifier — Test }}\n{line}\n" for line in mods)
    text = ("Item Class: Bows\nRarity: Unique\nWidowhail\nCrude Bow\n--------\n"
            "Sockets: S S \n--------\nItem Level: 80\n--------\n" + rune_lines
            + "--------\n" + unique + "--------\nCorrupted\n")
    return build_price_view(parse_item(text), None, STATS, **kw)


class NegativeValueTests(unittest.TestCase):
    """Negative values are drawbacks (decided by the maintainer 2026-12-06): unticked, searched with
    a maximum slightly above; a negative pseudo total doesn't untick its lines."""

    def row(self, v, stat_id=None, text=None):
        return next(r for r in v.rows if (stat_id and r.stat_id == stat_id)
                    or (text and r.text == text))

    def test_negative_mod_unticked_with_a_maximum(self):
        v = ring("-20% to all Elemental Resistances", "+40% to Fire Resistance")
        neg = self.row(v, text="-20% to all Elemental Resistances")
        self.assertEqual((neg.enabled, neg.min, neg.max), (False, None, -18))
        small = self.row(ring("-5% to Fire Resistance"), text="-5% to Fire Resistance")
        self.assertEqual((small.enabled, small.min, small.max), (False, None, -5))
        pos = self.row(v, text="+40% to Fire Resistance")
        self.assertEqual((pos.min, pos.max), (36, None))   # positives unchanged

    def test_negative_pseudo_unticked_and_lines_keep_defaults(self):
        v = ring("-20% to all Elemental Resistances", "+10% to Cold Resistance")
        total = self.row(v, "pseudo.pseudo_total_elemental_resistance")
        self.assertEqual((total.value, total.enabled, total.min, total.max), (-50, False, None, -45))
        self.assertTrue(self.row(v, text="+10% to Cold Resistance").enabled)   # not unticked
        self.assertFalse(self.row(v, text="-20% to all Elemental Resistances").enabled)
        positive = ring("+40% to Fire Resistance", "+30% to Cold Resistance")
        self.assertTrue(self.row(positive, "pseudo.pseudo_total_elemental_resistance").enabled)
        self.assertFalse(self.row(positive, text="+40% to Fire Resistance").enabled)

    def test_query_sends_the_maximum(self):
        from windhover.pricing.query_builder import build_query
        v = ring("-20% to all Elemental Resistances")
        row = self.row(v, text="-20% to all Elemental Resistances")
        row.enabled = True
        body = build_query(parse_item(
            "Item Class: Rings\nRarity: Rare\nTest Coil\nRuby Ring\n--------\nItem Level: 80\n"
            "--------\n{ Suffix Modifier \"of Test0\" (Tier: 1) }\n"
            "-20% to all Elemental Resistances\n"), v, STATS.rules, "securable").to_json()
        filters = [f for g in body["query"]["stats"] for f in g["filters"]]
        self.assertIn({"id": row.stat_id, "value": {"max": -18}},
                      [{"id": f["id"], "value": f.get("value")} for f in filters])

    def test_verified_widowhail_rune_totals(self):
        """Verified by the user on the trade site (2026-12-06): a Widowhail listing with a rune
        giving -20% to all Elemental Resistances shows -60% total Elemental Resistance; its
        -20% to Chaos Resistance isn't in the elemental total."""
        v = widowhail("-20% to all Elemental Resistances", "-20% to Chaos Resistance", mods=(),
                      runes=True)
        total = self.row(v, "pseudo.pseudo_total_elemental_resistance")
        self.assertEqual((total.text, total.value, total.enabled),
                         ("-60% total Elemental Resistance", -60, False))
        rune_rows = [r for r in v.rows if r.section == "Augments"]
        self.assertEqual(len(rune_rows), 2)
        self.assertTrue(all(r.stat_id for r in rune_rows))
        self.assertTrue(all(r.stat_id.startswith("rune.") for r in rune_rows))
        everything = self.row(v, "pseudo.pseudo_total_resistance")   # elemental + chaos
        self.assertEqual((everything.value, everything.enabled), (-80, False))


class VerifiedPseudoTests(unittest.TestCase):
    """Rings and an amulet checked by the maintainer on the trade site (grey pseudo lines on the
    listings, 2026-12-05)."""

    def total(self, v, stat_id):
        return next(r.value for r in v.rows if r.stat_id == stat_id)

    def test_two_element_line_counts_twice_and_implicits_count(self):
        v = ring("+10% to Cold and Lightning Resistances",
                 implicit=["+14% to Cold and Lightning Resistances"])
        self.assertEqual(self.total(v, "pseudo.pseudo_total_elemental_resistance"), 48)

    def test_fire_and_chaos_line(self):
        v = ring("+9% to Chaos Resistance", "+17% to Fire and Chaos Resistances",
                 implicit=["+29% to Fire Resistance"])
        self.assertEqual(self.total(v, "pseudo.pseudo_total_elemental_resistance"), 46)
        only = ring("+17% to Fire and Chaos Resistances")
        self.assertEqual(self.total(only, "pseudo.pseudo_total_elemental_resistance"), 17)
        self.assertEqual(self.total(only, "pseudo.pseudo_total_resistance"), 34)

    def test_all_elemental_counts_three_times(self):
        v = ring("+12% to all Elemental Resistances",
                 implicit=["+10% to all Elemental Resistances"])
        self.assertEqual(self.total(v, "pseudo.pseudo_total_elemental_resistance"), 66)
        row = next(r for r in v.rows
                   if r.stat_id == "pseudo.pseudo_total_all_elemental_resistances")
        self.assertEqual((row.text, row.enabled),
                         ("+22% total to all Elemental Resistances", False))   # secondary
        single = ring("+12% to all Elemental Resistances")   # shown for a single line too
        self.assertIn("pseudo.pseudo_total_all_elemental_resistances",
                      [r.stat_id for r in single.rows])

    def test_jewellery_energy_shield(self):
        v = ring("+77 to maximum Energy Shield", item_class="Amulets", base="Lapis Amulet")
        self.assertEqual(self.total(v, "pseudo.pseudo_total_energy_shield"), 77)


BELT_STATS = TradeStats.from_data({"result": [
    {"id": "explicit", "label": "Explicit", "entries": [
        {"id": "explicit.stat_3299347043", "text": "# to maximum Life", "type": "explicit"},
        {"id": "explicit.stat_3947672598", "type": "explicit",
         "text": "Life Recovery from Regeneration is not applied"},
        {"id": "explicit.stat_175767143", "type": "explicit",
         "text": "Every 4 seconds, Recover 4 Life for every # Life Recovery per second from "
                 "Regeneration"},
        {"id": "explicit.stat_3325883026", "type": "explicit",
         "text": "# Life Regeneration per second"}]},
    {"id": "implicit", "label": "Implicit", "entries": [
        {"id": "implicit.stat_4080418644", "text": "# to Strength", "type": "implicit"}]},
    {"id": "pseudo", "label": "Pseudo", "entries": [
        {"id": "pseudo.pseudo_total_life", "text": "+# total maximum Life",
         "type": "pseudo"}]}]})
"""The trade site's texts for a made-up unique belt (ids and texts as the site's list of
2026-12-13 has them; fix/unknown-stat)."""

BELT = """Item Class: Belts
Rarity: Unique
Test Name
Heavy Belt
--------
Requires: Level 40
--------
Item Level: 70
--------
{ Implicit Modifier — Attribute }
+30 to Strength
--------
{ Unique Modifier — Life }
+80(60-100) to maximum Life
{ Unique Modifier — Life }
Life Recovery from Regeneration is not applied
{ Unique Modifier — Life }
Every 4 seconds, Recover 4 Life for every 0.2 Life Recovery per second from Regeneration
{ Unique Modifier — Life }
12(10-15) Life Regeneration per second
"""


class FixedUniqueLineTests(unittest.TestCase):
    """fix/unknown-stat: a unique's fixed line (the same on every copy: no roll range in the
    advanced copy) adds nothing to a search by the unique's name, so it starts unticked,
    whatever "Tick all mods" says; it can still be ticked by hand. Lines whose value can
    differ (a range, a corrupted '13(12)') keep the default."""
    FIXED = ("+30 to Strength", "Life Recovery from Regeneration is not applied",
             "Every 4 seconds, Recover 4 Life for every 0.2 Life Recovery per second from "
             "Regeneration")

    def belt(self, text=BELT, **kw):
        return build_price_view(parse_item(text), None, BELT_STATS, **kw)

    def test_fixed_lines_start_unticked_and_can_be_ticked_by_hand(self):
        from windhover.pricing.query_builder import build_query
        v = self.belt()
        r = rows(v)
        for text in self.FIXED:
            self.assertTrue(r[text].fixed_value, text)
            self.assertTrue(r[text].searchable, text)    # can be ticked by hand
            self.assertFalse(r[text].enabled, text)
        self.assertEqual(ticked(v), ["+140 total maximum Life",   # 80 + 2 x 30 Strength
                                     "12 Life Regeneration per second"])
        self.assertFalse(r["+80 to maximum Life"].fixed_value)
        self.assertFalse(r["+140 total maximum Life"].fixed_value)
        query = build_query(parse_item(BELT), v, BELT_STATS.rules).to_json()
        self.assertNotIn("explicit.stat_175767143", str(query))
        r[self.FIXED[2]].enabled = True                  # by hand
        query = build_query(parse_item(BELT), v, BELT_STATS.rules).to_json()
        self.assertIn("explicit.stat_175767143", str(query))

    def test_tick_all_mods_never_ticks_them_and_off_leaves_all_unticked(self):
        self.assertEqual(ticked(self.belt(mods_ticked=False)), [])
        self.assertTrue(set(self.FIXED).isdisjoint(ticked(self.belt(mods_ticked=True))))

    def test_a_corrupted_value_keeps_the_default(self):
        text = (BELT.replace("for every 0.2 Life", "for every 0.25(0.2) Life")
                + "--------\nCorrupted\n")
        r = rows(self.belt(text))
        line = ("Every 4 seconds, Recover 4 Life for every 0.25 Life Recovery per second "
                "from Regeneration")
        self.assertFalse(r[line].fixed_value)
        self.assertTrue(r[line].enabled)

    def test_a_total_of_fixed_lines_starts_unticked(self):
        r = rows(self.belt(BELT.replace("+80(60-100) to maximum Life", "+80 to maximum Life")))
        self.assertTrue(r["+140 total maximum Life"].fixed_value)
        self.assertFalse(r["+140 total maximum Life"].enabled)

    def test_a_rolled_attribute_beside_fixed_life_leaves_the_tick_alone(self):
        r = rows(self.belt(BELT.replace("+80(60-100) to maximum Life", "+80 to maximum Life")
                           .replace("+30 to Strength", "+30(20-30) to Strength")))
        total = r["+140 total maximum Life"]
        self.assertFalse(total.enabled)
        self.assertFalse(total.fixed_value)   # not "the same on every copy"

    def test_only_an_identified_uniques_advanced_copy(self):
        rare = parse_item(BELT.replace("Rarity: Unique", "Rarity: Rare").replace(
            "{ Unique Modifier — Life }", "{ Prefix Modifier \"Hale\" (Tier: 1) — Life }"))
        plain = parse_item(BELT)
        plain.copy_format = "plain"   # a plain copy shows no ranges: nothing is fixed there
        for it in (rare, plain):
            v = build_price_view(it, None, BELT_STATS)
            self.assertFalse(any(r.fixed_value for r in v.rows))
            self.assertIn("Life Recovery from Regeneration is not applied", ticked(v))
