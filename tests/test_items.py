"""Item parser, against real advanced copies (tests/fixtures/items/advanced/, the reference)
and, separately, trade-site exports standing in for plain copies (UNVERIFIED format)."""
import re
import unittest
from pathlib import Path

import tests
from windhover.items import ItemParseError, parse_item, parse_stat_line

ITEMS = tests.FIXTURES / "items"
ADVANCED = ITEMS / "advanced"
EXPORTS = ITEMS / "trade_export_unverified"


def item(name, folder=ADVANCED, **kwargs):
    return parse_item((folder / f"{name}.txt").read_text(encoding="utf-8"), **kwargs)


def stats(it, kind=None):
    return [(s.template, s.values) for m in it.mods if kind in (None, m.kind) for s in m.stats]


class StatLineTests(unittest.TestCase):
    def test_values_ranges_and_templates(self):
        s = parse_stat_line("+113(100-119) to maximum Life")
        self.assertEqual((s.text, s.template, s.values, s.ranges),
                         ("+113 to maximum Life", "+# to maximum Life", (113,), ((100, 119),)))
        s = parse_stat_line("Adds 75(73-97) to 121(112-149) Fire Damage")
        self.assertEqual((s.template, s.values, s.ranges),
                         ("Adds # to # Fire Damage", (75, 121), ((73, 97), (112, 149))))
        s = parse_stat_line("Leeches 9.09(9-9.9)% of Physical Damage as Life")
        self.assertEqual((s.values, s.ranges), ((9.09,), ((9, 9.9),)))

    def test_reversed_range_overroll_fixed_negative_unscalable(self):
        s = parse_stat_line("Players have 29(30-25)% less Cooldown Recovery Rate")
        self.assertEqual(s.ranges, ((30, 25),))   # kept as written (lower is better)
        s = parse_stat_line("299(150-250)% increased bonuses gained from Equipped Quiver")
        self.assertEqual((s.values, s.ranges), ((299,), ((150, 250),)))   # above its range
        s = parse_stat_line("30% increased Movement Speed")
        self.assertEqual((s.values, s.ranges), ((30,), (None,)))
        s = parse_stat_line("-1 Prefix Modifier allowed")
        self.assertEqual((s.template, s.values), ("-# Prefix Modifier allowed", (-1,)))
        s = parse_stat_line("+20% to Maximum Quality — Unscalable Value")
        self.assertTrue(s.unscalable)
        self.assertEqual((s.raw, s.template), ("+20% to Maximum Quality", "+#% to Maximum Quality"))
        s = parse_stat_line("Raven-Touched")
        self.assertEqual((s.template, s.values), ("Raven-Touched", ()))


class AdvancedCopyTests(unittest.TestCase):
    """Real game output: every fixture must parse, and the details below must hold."""

    def test_every_fixture_parses_with_all_numbers_extracted(self):
        files = sorted(ADVANCED.glob("*.txt"))
        self.assertGreaterEqual(len(files), 39)
        for path in files:
            with self.subTest(path.name):
                it = parse_item(path.read_text(encoding="utf-8"))
                self.assertEqual(it.copy_format, "advanced")
                self.assertTrue(it.base_type and it.rarity)
                for m in it.mods:
                    self.assertNotEqual(m.kind, "other", m.header)
                    for s in m.stats:
                        self.assertFalse(re.search(r"\d", s.template), s.raw)

    def test_line_endings_and_blank_space_dont_matter(self):
        crlf = (ADVANCED / "rare_ring.txt").read_text(encoding="utf-8")
        lf = crlf.replace("\r\n", "\n")
        self.assertIn("\r\n", (ADVANCED / "rare_ring.txt").read_bytes().decode())
        self.assertEqual(parse_item(crlf), parse_item("\n\n" + lf + "\n  \n"))

    def test_not_an_item(self):
        for text in ("", "hello", "Item Class: Rings\nno rarity here",
                     "Item Class: Rings\nRarity: Rare\n--------\nItem Level: 80"):
            with self.subTest(text), self.assertRaises(ItemParseError):
                parse_item(text)

    def test_rare_with_fractured_desecrated_enhancement_and_catalyst_quality(self):
        it = item("rare_absent_amulet")
        self.assertEqual((it.rarity, it.item_class, it.name, it.base_type),
                         ("Rare", "Amulets", "Corruption Clasp", "Absent Amulet"))
        self.assertEqual((it.item_level, it.quality, it.quality_kind), (80, 41, "Defence Modifiers"))
        self.assertEqual(it.requirements.level, 63)
        self.assertEqual(it.flags, {"fractured", "sanctified"})
        self.assertEqual(it.granted_skills, ["Level 20 Cast on Critical"])
        enh, imp, spirit, es, recoup, skills = it.mods
        self.assertEqual((enh.kind, enh.stats[0].template, enh.stats[0].unscalable),
                         ("enhancement", "Allocates Pliable Flesh", True))
        self.assertEqual([s.values for s in imp.stats], [(-1,), (-1,)])
        self.assertEqual((spirit.kind, spirit.origin, spirit.name, spirit.tier),
                         ("prefix", "fractured", "Countess'", 1))
        # 55 is above the range because the item is sanctified; it is still the value before
        # quality (a roll of 45-50 at +41% would be 63-70), raised to 77 (1.0.12.2)
        self.assertEqual((es.quality_boost, es.tags, es.stats[0].values, es.stats[0].ranges,
                          es.stats[0].rolled_values),
                         (41, ("Energy Shield",), (77,), ((45, 50),), (55,)))
        self.assertEqual((skills.kind, skills.origin, skills.name), ("suffix", "desecrated", "of Ulaman"))

    def test_hybrid_mod_has_one_stat_per_line(self):
        champion = item("rare_bow").mods[1]
        self.assertEqual((champion.name, champion.tier), ("Champion's", 4))
        self.assertEqual([s.template for s in champion.stats],
                         ["#% increased Physical Damage", "+# to Accuracy Rating"])
        pope = item("rare_helmet").mods[5]
        self.assertEqual([s.values for s in pope.stats], [(42,), (42,)])

    def test_runes_sockets_requirements(self):
        it = item("rare_boots")
        self.assertEqual((it.sockets, it.requirements.level, it.requirements.intelligence), (2, 80, 108))
        self.assertEqual(stats(it, "rune"), [("+# Suffix Modifier allowed", (1,)),
                                             ("Can roll Chronomancy modifiers", ())])
        self.assertEqual(it.property("Energy Shield").values, (359,))
        self.assertTrue(it.property("Energy Shield").augmented)
        crafted = [m for m in it.mods if m.origin == "crafted"][0]
        self.assertEqual((crafted.name, crafted.stats[0].ranges), ("Cheetah's", (None,)))
        bow = item("rare_bow")
        self.assertEqual((bow.requirements.level, bow.requirements.dexterity), (59, 83))
        self.assertEqual(bow.property("Physical Damage").values, (51, 86))
        self.assertEqual(item("scepter_non_id").requirements.intelligence, 87)   # 'Requires: 87 Intelligence'

    def test_jewel_notice_before_the_name(self):
        it = item("rare_diamond")
        self.assertEqual((it.name, it.base_type, it.item_class), ("Plague Dream", "Diamond", "Jewels"))
        self.assertIn("unusable", it.flags)
        empty_name = it.mods[1]
        self.assertEqual((empty_name.origin, empty_name.name), ("crafted", ""))

    def test_magic_base_type_from_affix_names(self):
        for name, base in (("magic_charm", "Antidote Charm"), ("magic_two_hand_mace", "Heavy Greathammer"),
                           ("magic_delirium_tablet", "Delirium Tablet"),
                           ("magic_t15_waystone", "Waystone (Tier 15)")):
            with self.subTest(name):
                it = item(name)
                self.assertEqual((it.base_type, it.base_type_certain, it.name), (base, True, None))

    def test_waystones(self):
        magic = item("magic_t15_waystone")
        self.assertEqual(magic.waystone_tier, 15)
        self.assertEqual(magic.waystone, {"revives": 4, "item_rarity": 12, "monster_effectiveness": 16,
                                          "waystone_drop_chance": 30})   # no Pack Size line
        rare = item("rare_t15_waystone")
        self.assertEqual(rare.waystone, {"revives": 0, "item_rarity": 12, "pack_size": 22,
                                         "monster_rarity": 23, "monster_effectiveness": 13,
                                         "waystone_drop_chance": 85})
        self.assertEqual(len(rare.mods_of("prefix", "suffix")), 6)
        t16 = item("rare_t16_waystone")
        self.assertEqual((t16.waystone_tier, t16.waystone["waystone_drop_chance"]), (16, 105))
        self.assertIn("corrupted", t16.flags)
        self.assertIsNone(t16.mods[0].tier)   # this copy shows no tiers for most mods

    def test_tablets(self):
        rare = item("rare_irradiated_tablet")
        self.assertEqual((rare.base_type, rare.uses_remaining), ("Irradiated Tablet", 10))
        self.assertEqual(stats(rare, "implicit"), [("Adds Irradiated to a Map", ()),
                                                   ("# uses remaining", (10,))])
        unique = item("visions_of_paradise")
        self.assertEqual((unique.name, unique.base_type, unique.uses_remaining),
                         ("Visions of Paradise", "Irradiated Tablet", 1))   # '1 use remaining'
        self.assertEqual(item("magic_delirium_tablet").uses_remaining, 10)

    def test_uniques(self):
        atziri = item("atziris_rule")
        self.assertEqual((atziri.name, atziri.base_type, atziri.sockets), ("Atziri's Rule", "Reflecting Staff", 3))
        self.assertEqual([m.kind for m in atziri.mods],
                         ["rune", "unique", "vaal_unique", "unique", "unique", "unique"])
        sacro = item("sacrosanctum")
        self.assertEqual(sacro.flags, {"twice_corrupted", "corrupted"})
        self.assertEqual(sacro.mods[0].kind, "corruption_enhancement")
        self.assertEqual((sacro.requirements.strength, sacro.requirements.intelligence), (67, 67))
        self.assertEqual(item("kalandra_touch").flags, {"mirrored"})
        self.assertEqual(stats(item("voices")), [("Allocates # Sinister Jewel sockets", (2,))])
        widow = item("widowhail_overroll")
        self.assertEqual(stats(widow, "rune")[0], ("-#% to all Elemental Resistances", (-20,)))

    def test_currency_augments_gems(self):
        chaos = item("chaos")
        self.assertEqual((chaos.rarity, chaos.base_type, chaos.stack_size, chaos.mods),
                         ("Currency", "Chaos Orb", (20, 20), []))
        rune = item("rune")
        self.assertEqual((rune.item_class, rune.base_type, rune.stack_size), ("Augment", "Greater Body Rune", (5, 10)))
        self.assertEqual(item("soul_core").base_type, "Hayoxi's Soul Core of Heatproofing")
        self.assertEqual((item("idol").base_type, item("idol").requirements.level), ("Idol of Oak", 50))
        uncut = item("uncut_skill_gem")
        self.assertEqual((uncut.item_class, uncut.base_type, uncut.gem_level),
                         ("Uncut Skill Gems", "Uncut Skill Gem (Level 14)", 14))
        self.assertEqual(item("uncut_spirit_gem").gem_level, 10)
        gem = item("rakiatas_flow")
        self.assertEqual((gem.rarity, gem.base_type, gem.requirements.level, gem.mods),
                         ("Gem", "Rakiata's Flow", 65, []))

    def test_normal_and_unidentified(self):
        flask = item("white_flask")
        self.assertEqual((flask.rarity, flask.base_type, flask.item_level), ("Normal", "Transcendent Life Flask", 65))
        talisman = item("white_talisman")
        self.assertEqual((talisman.sockets, stats(talisman)), (2, [("+# to Maximum Rage", (7,))]))
        scepter = item("scepter_non_id")
        self.assertEqual((scepter.name, scepter.base_type, scepter.flags), (None, "Wrath Sceptre", {"unidentified"}))
        self.assertEqual(scepter.property("Spirit").values, (100,))

    def test_charm_properties(self):
        rite = item("rite_of_passage")
        self.assertEqual((rite.quality, rite.base_type), (10, "Golden Charm"))
        self.assertIn("15% increased Rarity of Items found", rite.property_lines)
        self.assertEqual([m.kind for m in rite.mods], ["implicit", "unique"])


class FromTooltipTests(unittest.TestCase):
    """1.0.2.15: the lines the price window's Area Level, Skill Level and Required Level
    filters read (tests/fixtures/items/from_tooltip/: rebuilt from the game's tooltip, not a
    game copy; README there)."""

    def test_the_barya_has_its_area_level_and_number_of_trials(self):
        it = item("djinn_barya", ITEMS / "from_tooltip")
        self.assertEqual(it.base_type, "Djinn Barya")
        self.assertEqual(it.property("Area Level").values, (76,))
        self.assertEqual(it.property("Number of Trials").values, (4,))
        self.assertEqual(it.unrecognised, [])     # both names are known properties
        self.assertEqual(it.mods, [])

    def test_a_staff_grants_its_skill_at_a_level(self):
        it = item("rending_staff_soulrend", ITEMS / "from_tooltip")
        self.assertEqual(it.granted_skills, ["Level 16 Soulrend"])
        self.assertEqual(it.requirements.level, 44)
        self.assertEqual(it.item_level, 58)
        from windhover.ui.price_view import granted_skill_levels
        self.assertEqual(granted_skill_levels(it), [(16, "Soulrend")])
        self.assertEqual(granted_skill_levels(item("rare_wand")), [(18, "Chaos Bolt")])


class PlainCopyUnverifiedTests(unittest.TestCase):
    """UNVERIFIED: trade-site exports stand in for plain copies (Ctrl+C); no real plain copy
    has been seen. If a real one differs, the real one wins and these tests change."""

    def test_every_export_parses_as_plain(self):
        for path in sorted(EXPORTS.glob("*.txt")):
            with self.subTest(path.name):
                self.assertEqual(parse_item(path.read_text(encoding="utf-8")).copy_format, "plain")

    def test_annotated_and_explicit_lines(self):
        it = item("rare_talisman", EXPORTS)
        self.assertEqual((it.name, it.base_type, it.item_level), ("Primal Solace", "Alpha Talisman", 76))
        self.assertEqual(stats(it, "implicit"), [("+#% to Block chance", (17,))])
        self.assertEqual(stats(it, "explicit")[0], ("Adds # to # Physical Damage", (17, 22)))
        mageblood = item("mageblood", EXPORTS)
        self.assertEqual(len(mageblood.mods_of("explicit")), 5)
        self.assertIn("corrupted", mageblood.flags)

    def test_magic_base_needs_the_base_list(self):
        it = item("magic_amulet", EXPORTS)
        self.assertFalse(it.base_type_certain)
        bases = {"Lunar Amulet", "Amulet", "Abyss Tablet", "Jacket", "Hawker's Jacket"}
        it = item("magic_amulet", EXPORTS, base_types=bases)
        self.assertEqual((it.base_type, it.base_type_certain), ("Lunar Amulet", True))
        self.assertEqual(item("magic_abyss_tablet", EXPORTS, base_types=bases).base_type, "Abyss Tablet")
        self.assertEqual(item("magic_abyss_tablet", EXPORTS).uses_remaining, 10)

    def test_missing_item_class_and_unidentified_unique(self):
        way = item("t15_waystone", EXPORTS)
        self.assertEqual((way.item_class, way.waystone_tier, way.waystone["pack_size"]), (None, 15, 21))
        unid = item("mageblood3", EXPORTS)
        self.assertEqual((unid.name, unid.base_type, unid.flags), (None, "Utility Belt", {"unidentified"}))


class IsolationTests(unittest.TestCase):
    def test_parser_has_no_qt_network_or_input(self):
        src = Path(tests.__file__).resolve().parents[1] / "src" / "windhover" / "items"
        banned = re.compile(r"^\s*(?:from|import)\s+\S*(PySide6|urllib|http|socket|hotkeys|"
                            r"pricing|ctypes|ui)\b", re.M)
        for path in src.glob("*.py"):
            found = banned.search(path.read_text(encoding="utf-8"))
            self.assertIsNone(found, f"{path.name} imports {found and found.group(1)}")


if __name__ == "__main__":
    unittest.main()
