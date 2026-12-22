"""The one item tooltip (v0.36.0, CLAUDE.md 2 / docs/ui.md "Item tooltip"): the model
(ui/item_view.py) from both sources, the maintainer's two items as test cases (Bramble Mitts, a
rare with runes, Bonded lines and kinds; Drillneck, a twice corrupted unique), and the card
(ui/item_card.py) the Build page and the trade results share. Also PoB's base data and the
Bonded rule (pob/base_data.py, pob/bonded.py)."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from windhover.ui.item_view import (TooltipLine, from_pob, from_trade,
                                       mark_bonded)

FIXTURES = Path(__file__).parent / "fixtures" / "tooltip"


def trade_item(name: str) -> dict:
    data = json.loads((FIXTURES / "trade_items.json").read_text(encoding="utf-8"))
    return next(r["item"] for r in data["result"] if r["item"].get("name") == name)


def pob_text(file: str) -> str:
    return (FIXTURES / file).read_text(encoding="utf-8")


def granting_staff(*skills: str) -> dict:
    """A made-up staff listing granting these skills, in the site's own format (the field as
    a real listing of 2026-12-22 had it)."""
    item = {"name": "Test Pillar", "typeLine": "Rending Staff", "baseType": "Rending Staff",
            "rarity": "Rare", "frameType": 2, "ilvl": 76, "w": 1, "h": 4, "identified": True,
            "properties": [{"name": "[Staff]", "values": [], "displayMode": 0}],
            "requirements": [{"name": "Level", "values": [["59", 0]], "displayMode": 0},
                             {"name": "[Intelligence|Int]", "values": [["60", 0]],
                              "displayMode": 1}],
            "implicitMods": ["12% increased Test Speed"],
            "explicitMods": [
                {"description": "+4 to Level of all Chaos Spell Skills",
                 "mods": [{"name": "Test", "tier": "P2"}]},
                {"description": "+33 to [Intelligence|Intelligence]",
                 "mods": [{"name": "of Tests", "tier": "S1"}]}]}
    if skills:
        item["grantedSkills"] = [{"name": "Grants Skill", "values": [[s, 25]],
                                  "displayMode": 0, "domain": "skill"} for s in skills]
    return item


def texts(segments) -> str:
    return "".join(s.text for s in segments)


def section(view, kind):
    return next(s for s in view.sections if s.kind == kind)


class TradeSourceTests(unittest.TestCase):
    def test_bramble_mitts_like_the_game(self):
        v = from_trade(trade_item("Bramble Mitts"))
        self.assertEqual((v.name, v.base, v.rarity), ("Bramble Mitts", "Sirenscale Gloves",
                                                      "Rare"))
        self.assertEqual((v.item_class, v.item_level), ("Gloves", 84))
        # quality, then energy shield: labels grey, a value raised by mods or quality blue
        self.assertEqual([[(s.text, s.tone) for s in p] for p in v.properties],
                         [[("Quality: ", "label"), ("+25%", "augmented")],
                          [("Energy Shield: ", "label"), ("308", "augmented")]])
        self.assertEqual(texts(v.requirements), "Requires: Level 80, 101 Int")
        self.assertEqual([s.kind for s in v.sections], ["rune", "explicit"])
        # mods: prefixes before suffixes, each with its tier and kind
        mods = [(l.tier, l.kind) for l in section(v, "explicit").lines]
        self.assertEqual([t[0] for t in mods], ["P1", "P1", "P2", "S1", "S1", ""])
        self.assertIn(("S1", "fractured"), mods)
        self.assertIn(("S1", "crafted"), mods)
        self.assertIn(("P1", "desecrated"), mods)
        self.assertEqual(v.flags, ["Corrupted"])
        self.assertEqual([(s.filled_by, bool(s.icon)) for s in v.sockets],
                         [("Kolr's Hunt", True), ("Perfect Iron Rune", True)])

    def test_drillneck_like_the_game(self):
        v = from_trade(trade_item("Drillneck"))
        self.assertEqual((v.rarity, v.item_class, v.item_level), ("Unique", "Quiver", 82))
        self.assertEqual([s.kind for s in v.sections], ["enchant", "implicit", "explicit"])
        # the corruption enchant: pale like the game's, no longer red (v0.36.0)
        self.assertEqual([l.kind for l in section(v, "enchant").lines], ["corruption"])
        self.assertEqual(section(v, "implicit").lines[0].text, "100% chance to Pierce an Enemy")
        self.assertEqual(len(section(v, "explicit").lines), 6)
        self.assertEqual(v.flags, ["Twice Corrupted"])
        self.assertTrue(v.flavour.startswith('"Why waste such a fine arrow'))
        self.assertNotIn("\r", v.flavour)

    def test_usage_note_from_the_items_description(self):
        v = from_trade({"typeLine": "Penetrating Quiver", "rarity": "Unique",
                        "descrText": "Can only be equipped if you are wielding a Bow."})
        self.assertEqual(v.usage, "Can only be equipped if you are wielding a Bow.")

    def test_bonded_lines_only_when_the_build_can_use_them(self):
        """As the game: hidden (no dimmed line, no note) unless the build counts them
        (v0.44.0); without a build (None) hidden too."""
        whole = from_trade(trade_item("Bramble Mitts"))
        self.assertEqual(sum(l.text.startswith("Bonded: ")
                             for l in section(whole, "rune").lines), 3)
        for active in (False, None):
            v = mark_bonded(from_trade(trade_item("Bramble Mitts")), active)
            with self.subTest(active=active):
                runes = section(v, "rune").lines
                self.assertFalse(any(l.text.startswith("Bonded") for l in runes))
                self.assertEqual(len(runes), len(section(whole, "rune").lines) - 3)
                self.assertEqual(v.footnote, "")
        v = mark_bonded(from_trade(trade_item("Bramble Mitts")), True)
        self.assertEqual(sum(l.text.startswith("Bonded: ")
                             for l in section(v, "rune").lines), 3)
        self.assertFalse(any(l.inactive for l in section(v, "rune").lines))


class GrantedSkillTests(unittest.TestCase):
    """1.0.12.3: "Grants Skill: Level 18 …" on a listing, above the item's own mods."""

    def lines(self, item):
        return [l.text for s in from_trade(item).sections if s.kind == "granted"
                for l in s.lines]

    def test_one_skill_between_the_implicits_and_the_mods(self):
        view = from_trade(granting_staff("Level 18 Soulrend"))
        self.assertEqual([s.kind for s in view.sections], ["implicit", "granted", "explicit"])
        line, = section(view, "granted").lines
        self.assertEqual((line.text, line.kind, line.tier, line.badge),
                         ("Grants Skill: Level 18 Soulrend", "granted", "", ""))

    def test_the_level_is_the_sites_never_raised_by_the_items_mods(self):
        """The staff has +4 to Level of all Chaos Spell Skills: still the site's 18."""
        self.assertEqual(self.lines(granting_staff("Level 18 Soulrend")),
                         ["Grants Skill: Level 18 Soulrend"])

    def test_every_skill_in_the_sites_order(self):
        """Two of them, one without a level (a base's "Shrapnel Trap"), site markup cleaned."""
        self.assertEqual(self.lines(granting_staff("[ShrapnelTrap|Shrapnel Trap]",
                                                   "Level 15 Ember Fusillade")),
                         ["Grants Skill: Shrapnel Trap",
                          "Grants Skill: Level 15 Ember Fusillade"])

    def test_no_skill_changes_nothing(self):
        plain = from_trade(granting_staff())
        self.assertEqual([s.kind for s in plain.sections], ["implicit", "explicit"])
        for odd in ([], None, "text", {}, ["text"], [{}], [{"name": "Grants Skill"}]):
            with self.subTest(field=odd):
                self.assertEqual(from_trade({**granting_staff(), "grantedSkills": odd}), plain)

    def test_without_mods_it_is_still_shown(self):
        item = {**granting_staff("Level 18 Soulrend"), "explicitMods": [], "implicitMods": []}
        self.assertEqual([s.kind for s in from_trade(item).sections], ["granted"])

    def test_a_fetched_listing_keeps_the_field(self):
        from windhover.pricing.trade import parse_listing
        listing = parse_listing({"id": "a1", "listing": {},
                                 "item": granting_staff("Level 18 Soulrend")})
        self.assertEqual(self.lines(listing.item), ["Grants Skill: Level 18 Soulrend"])


class PobSourceTests(unittest.TestCase):
    def mitts(self, **kw):
        kw.setdefault("item_class", "Gloves")
        kw.setdefault("base_values", {"EnergyShield": 54})
        kw.setdefault("base_req", {"level": 80, "int": 101})
        return from_pob(pob_text("bramble_mitts.pob.txt"), **kw)

    def test_bramble_mitts_from_the_build(self):
        v = self.mitts(picture=lambda name: f"https://example.invalid/{name}")
        self.assertEqual((v.name, v.base, v.rarity, v.item_class, v.item_level),
                         ("Bramble Mitts", "Sirenscale Gloves", "Rare", "Gloves", 84))
        self.assertEqual([[(s.text, s.tone) for s in p] for p in v.properties],
                         [[("Quality: ", "label"), ("+25%", "augmented")],
                          [("Energy Shield: ", "label"), ("308", "augmented")]])
        self.assertEqual(texts(v.requirements), "Requires: Level 80, 101 Int")
        self.assertEqual([(s.filled_by, s.icon) for s in v.sockets],
                         [("Kolr's Hunt", "https://example.invalid/Kolr's Hunt"),
                          ("Perfect Iron Rune", "https://example.invalid/Perfect Iron Rune")])
        # its three Bonded lines hidden: no build given (v0.44.0, as the game)
        self.assertEqual(len(section(v, "rune").lines), 2)
        self.assertEqual(len(section(self.mitts(bonded_active=True), "rune").lines), 5)
        # PoB's text has no tiers, prefix/suffix or kinds for this item: its order, no tier
        mods = section(v, "explicit").lines
        self.assertEqual([l.text for l in mods][:2], ["+2 to Level of all Projectile Skills",
                                                      "60% increased effect of Socketed "
                                                      "Augment Items"])
        self.assertEqual({(l.tier, l.kind) for l in mods}, {("", "explicit")})
        self.assertEqual(v.flags, ["Corrupted"])

    def test_no_worked_out_tiers_for_build_items(self):
        """v0.44.3 (the maintainer's decision: half-filled tiers look broken): the tiers worked
        out from PoB's mod data (v0.44.0, pob/tiers.py) are gone, with their code; a build
        item's lines carry no tier. Tiers stay where the game's copy or the trade site
        gives them (test_bramble_mitts_like_the_game)."""
        import importlib.util
        import inspect
        self.assertNotIn("tiers", inspect.signature(from_pob).parameters)
        self.assertIsNone(importlib.util.find_spec("windhover.pob.tiers"))
        for file in ("bramble_mitts.pob.txt", "drillneck.pob.txt"):
            view = from_pob(pob_text(file))
            lines = [l for s in view.sections for l in s.lines]
            self.assertTrue(lines, file)
            self.assertEqual({l.tier for l in lines}, {""}, file)

    def test_energy_shield_at_its_base_value_stays_white(self):
        v = self.mitts(base_values={"EnergyShield": 308})
        self.assertEqual(v.properties[1][1].tone, "value")

    def test_bonded_in_the_build(self):
        self.assertFalse(any(l.text.startswith("Bonded") for l in
                             section(self.mitts(bonded_active=False), "rune").lines))
        self.assertTrue(any(l.text.startswith("Bonded") for l in
                            section(self.mitts(bonded_active=True), "rune").lines))

    def test_drillneck_from_the_build(self):
        v = from_pob(pob_text("drillneck.pob.txt"), item_class="Quiver")
        self.assertEqual((v.rarity, v.name, v.base), ("Unique", "Drillneck",
                                                      "Penetrating Quiver"))
        self.assertEqual(texts(v.requirements), "Requires: Level 55")
        # PoB writes "Twice Corrupted" after the mods: still a corrupted item's enchant
        self.assertEqual([l.kind for l in section(v, "enchant").lines], ["corruption"])
        self.assertEqual([l.kind for l in section(v, "implicit").lines], ["implicit"])
        self.assertEqual(len(section(v, "explicit").lines), 6)
        self.assertEqual(v.flags, ["Twice Corrupted"])

    def test_crafted_fractured_desecrated_tags_and_ranges(self):
        raw = ("Rarity: RARE\nX\nRiveted Mitts\nImplicits: 0\n"
               "{fractured}+38% to Lightning Resistance\n"
               "{crafted}{range:0.5}+28(25-30) to maximum Mana\n"
               "{desecrated}+12 to Strength\n+79 to maximum Life")
        v = from_pob(raw)
        lines = section(v, "explicit").lines
        self.assertEqual([(l.kind, l.badge) for l in lines],
                         [("fractured", "fractured"), ("crafted", "crafted"),
                          ("desecrated", "desecrated"), ("explicit", "")])
        self.assertEqual(lines[1].parts(), [("+28", False), ("(25-30)", True),
                                            (" to maximum Mana", False)])


class RangeTests(unittest.TestCase):
    def test_roll_ranges_only_where_the_text_has_them(self):
        self.assertEqual(TooltipLine("35(31-40)% increased Damage").parts(),
                         [("35", False), ("(31-40)", True), ("% increased Damage", False)])
        self.assertEqual(TooltipLine("Adds 3(2-4) to 9(8-10) Fire Damage").parts(),
                         [("Adds 3", False), ("(2-4)", True), (" to 9", False),
                          ("(8-10)", True), (" Fire Damage", False)])
        for plain in ("35% increased Damage", "Grants Skill: Level 20 (Fireball)",
                      "+(15-25) to Strength"):   # no roll after a number: left alone
            self.assertEqual(TooltipLine(plain).parts(), [(plain, False)])


class BaseDataTests(unittest.TestCase):
    LUA = '''-- This file is automatically generated
local itemBases = ...
itemBases["Sirenscale Gloves"] = {
\tclass = "Gloves",
\ttype = "Gloves",
\tsubType = "Energy Shield",
\ttags = { int_armour = true, gloves = true, default = true, },
\tarmour = { EnergyShield = 54, },
\treq = { level = 80, int = 101, },
}
itemBases["Ultimate Life Flask"] = {
\ttype = "Flask",
\tsubType = "Life",
\treq = { level = 60, },
}
itemBases["Penetrating Quiver"] = {
\ttype = "Quiver",
\treq = { level = 55, },
}
'''

    def test_pobs_bases(self):
        from windhover.pob.base_data import parse_bases
        bases = parse_bases(self.LUA)
        mitts = bases["Sirenscale Gloves"]
        self.assertEqual((mitts.item_class, mitts.armour, mitts.req),
                         ("Gloves", {"EnergyShield": 54}, {"level": 80, "int": 101}))
        self.assertEqual(bases["Ultimate Life Flask"].item_class, "Life Flask")
        self.assertEqual(bases["Penetrating Quiver"].item_class, "Quiver")

    LUA_1_0 = '''-- This file is automatically generated, do not edit!
			return function(itemBases)


itemBases["Metadata/Items/Armours/Helmets/FourHelmetStr2"] = {
	name = "Soldier Greathelm",
	type = "Helmet",
	subType = "Armour",
	quality = 20,
	socketLimit = 3,
	tags = { armour = true, default = true, helmet = true, str_armour = true, },
	implicitModTypes = { },
	armour = { Armour = 80, },
	req = { level = 12, str = 19, },
}
itemBases["Metadata/Items/Armours/Helmets/FourHelmetStr2Unique1"] = {
	name = "Soldier Greathelm",
	type = "Helmet",
	subType = "Armour",
	tags = { armour = true, default = true, helmet = true, },
	armour = { Armour = 275, },
	req = { level = 38, str = 61, },
}
'''

    def test_pob_1_0_keys_bases_by_path_and_names_them_in_a_field(self):
        """v0.79.8: the user's PoB updated itself to 1.0 on 2026-12-11 and its base files
        changed form (copied from its Data/Bases/helmet.lua); both forms are read."""
        from windhover.pob.base_data import parse_bases
        bases = parse_bases(self.LUA_1_0)
        self.assertEqual(list(bases), ["Soldier Greathelm"])
        helm = bases["Soldier Greathelm"]
        self.assertEqual((helm.item_class, helm.sub_type, helm.armour, helm.req),
                         ("Helmet", "Armour", {"Armour": 80}, {"level": 12, "str": 19}))
        self.assertIn("str_armour", helm.tags)     # the first of one name, the plain base
    def test_pob_0_25_keys_a_base_by_its_id_and_names_it_in_a_field(self):
        """Path of Building 0.25.0 (2026-12-11): itemBases["Metadata/…"] = { name = "…", … }.
        The bases are still found by name; of two with one name (Runeforged) the first."""
        from windhover.pob.base_data import parse_bases
        bases = parse_bases('''local itemBases = ...
itemBases["Metadata/Items/Armours/BodyArmours/FourBodyStrDexInt1"] = {
\tname = "Grand Regalia",
\ttype = "Body Armour",
\tsubType = "Armour/Evasion/Energy Shield",
\ttags = { armour = true, body_armour = true, default = true, },
\tarmour = { Armour = 182, Evasion = 165, EnergyShield = 50, MovementPenalty = 0.04, },
\treq = { level = 65, str = 41, dex = 41, int = 41, },
}
itemBases["Metadata/Items/Armours/BodyArmours/FourBodyStrDexInt1Other"] = {
\tname = "Grand Regalia",
\ttype = "Body Armour",
\tarmour = { Armour = 1, },
}
''' + self.LUA)
        regalia = bases["Grand Regalia"]
        self.assertEqual((regalia.name, regalia.type, regalia.sub_type),
                         ("Grand Regalia", "Body Armour", "Armour/Evasion/Energy Shield"))
        self.assertEqual(regalia.armour["Evasion"], 165)             # the first of the two
        self.assertIn("body_armour", regalia.tags)
        self.assertNotIn("Metadata/Items/Armours/BodyArmours/FourBodyStrDexInt1", bases)
        self.assertEqual(bases["Sirenscale Gloves"].item_class, "Gloves")   # the older form

    def test_pob_0_26_maps_pre_1_0_base_names_to_their_new_names(self):
        """Path of Building 0.26.0 (2026-12-14): Data/RenamedBases_1_0.lua. An old name finds
        its 1.0 base (load_bases reads the file beside Data/Bases); commented lines (names
        another base reuses) stay as they are; a name that is a base itself is kept."""
        import tempfile
        from windhover.pob import base_data
        renamed = """-- Base types renamed in 1.0 (same base id, new name), keyed by pre-1.0 name.
return {
\t-- Body Armour
\t-- ["Arcane Raiment"] = "Enlightened Robe", -- reused: now FourBodyInt14
\t["Armoured Vest"] = "Adorned Coat",
\t["Sirenscale Gloves"] = "Adorned Coat",
\t["Steeltoe Boots"] = "Studded Boots",
}
"""
        self.assertEqual(base_data.parse_renamed(renamed),
                         {"Armoured Vest": "Adorned Coat", "Sirenscale Gloves": "Adorned Coat",
                          "Steeltoe Boots": "Studded Boots"})
        with tempfile.TemporaryDirectory() as folder:
            data = Path(folder) / "Data"
            (data / "Bases").mkdir(parents=True)
            (data / "Bases" / "body.lua").write_text(self.LUA + '''
itemBases["Metadata/Items/Armours/BodyArmours/FourBodyStrDex2"] = {
\tname = "Adorned Coat",
\ttype = "Body Armour",
\tarmour = { Armour = 90, Evasion = 80, },
}
''', encoding="utf-8")
            (data / "RenamedBases_1_0.lua").write_text(renamed, encoding="utf-8")
            bases = base_data.load_bases(folder)
        coat = bases["Armoured Vest"]
        self.assertIs(coat, bases["Adorned Coat"])
        self.assertEqual((coat.name, coat.armour["Evasion"]), ("Adorned Coat", 80))
        self.assertEqual(bases["Sirenscale Gloves"].item_class, "Gloves")   # still its own
        self.assertNotIn("Steeltoe Boots", bases)        # its 1.0 base isn't in these files
        self.assertNotIn("Arcane Raiment", bases)        # commented out: left as it is

    def test_no_pob_folder_no_bases(self):
        from windhover.pob.base_data import load_bases
        self.assertEqual(load_bases(None), {})


class BondedRuleTests(unittest.TestCase):
    TREE = '''nodes = {
\t[42253] = { skill = 42253, name = "Wisdom of the Maji", isNotable = true,
\t\tstats = { "Gain the benefits of Bonded modifiers on Runes and Idols" }, },
\t[100] = { skill = 100, name = "Other", stats = { "+10 to Strength" }, },
}'''

    def test_the_node_found_in_the_tree(self):
        from windhover.pob.bonded import nodes_in_tree, stat_text
        self.assertEqual(nodes_in_tree(self.TREE, stat_text()), frozenset({42253}))

    def test_allocated_node_or_item_stat(self):
        from windhover.pob.bonded import can_use_bonded
        # no PoB folder: the node known for tree 0_5 (data/pob.json)
        self.assertTrue(can_use_bonded({42253, 7}, [], None, "0_5"))
        self.assertFalse(can_use_bonded({7}, [], None, "0_5"))
        self.assertTrue(can_use_bonded(
            {7}, ["Gain the benefits of Bonded modifiers on Runes and Idols"], None, "0_5"))
        self.assertIsNone(can_use_bonded({7}, [], None, "9_9"))   # not known


try:
    from PySide6.QtWidgets import QApplication  # noqa: F401
    HAVE_QT = True
except ImportError:   # pragma: no cover
    HAVE_QT = False


@unittest.skipUnless(HAVE_QT, "needs PySide6")
class ItemCardTests(unittest.TestCase):
    """The card both windows show."""

    @classmethod
    def setUpClass(cls):
        import os
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        cls.qt = QApplication.instance() or QApplication([])

    def card(self, view, key="gold"):
        from windhover.ui import themes
        from windhover.ui.item_card import ItemCard
        card = ItemCard(view, themes.THEMES[key])
        self.addCleanup(card.deleteLater)
        card.adjustSize()
        card.show()
        self.qt.processEvents()
        return card

    def named(self, card, name):
        from PySide6.QtWidgets import QLabel
        return [l for l in card.findChildren(QLabel, name) if l.isVisible()]

    @unittest.skipUnless(Path("C:/Windows/Fonts").is_dir(), "needs the Windows fonts")
    def test_no_line_cut_with_the_windows_fonts(self):
        """Both items, both sources, every theme (a subprocess: tests/card_fit.py)."""
        import os
        import subprocess
        import sys
        import tempfile
        script = Path(__file__).resolve().parent / "card_fit.py"
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "screen.json").write_text(json.dumps({"screens": [{
                "name": "s", "x": 0, "y": 0, "width": 1920, "height": 1080,
                "logicalDpi": 96, "physicalDpi": 96}]}), encoding="utf-8")
            env = dict(os.environ, QT_QPA_PLATFORM="offscreen:configfile=screen.json",
                       QT_QPA_FONTDIR="C:/Windows/Fonts")
            done = subprocess.run([sys.executable, str(script)], capture_output=True,
                                  text=True, env=env, timeout=120, cwd=d)
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])
        result = json.loads(done.stdout.strip().splitlines()[-1])
        self.assertEqual(result["cut"], {})
        for key, width in result["widths"].items():   # the game's narrow box
            with self.subTest(card=key):
                self.assertGreaterEqual(width, 380)
                self.assertLessEqual(width, 440)

    def test_tiers_at_the_left_edge_kind_words_at_the_right_text_centred(self):
        from PySide6.QtCore import QPoint, Qt
        card = self.card(from_trade(trade_item("Bramble Mitts")))
        tiers = [t for t in self.named(card, "tipTier") if t.text()]
        self.assertTrue(tiers)
        left = {t.mapTo(card, QPoint(0, 0)).x() for t in tiers}
        self.assertLess(max(left), 12)   # at the edge (after the kind bar)
        words = [w for w in self.named(card, "tipKind") if w.text()]
        self.assertEqual({w.text() for w in words}, {"crafted", "desecrated", "fractured"})
        for w in words:
            self.assertEqual(w.mapTo(card, QPoint(w.width(), 0)).x(), card.width())
        mods = [l for l in card.line_labels if l.property("kind") not in
                ("rune", "enchant", "implicit", "corruption")]
        for label in mods:   # the same room on both sides: centred on the card
            x = label.mapTo(card, QPoint(0, 0)).x()
            with self.subTest(line=label.text()[-40:]):
                self.assertTrue(label.alignment() & Qt.AlignmentFlag.AlignHCenter)
                self.assertLessEqual(abs(x - (card.width() - x - label.width())), 1)

    def test_header_properties_and_flags_centred(self):
        from PySide6.QtCore import Qt
        card = self.card(from_trade(trade_item("Drillneck")))
        for name in ("tipName", "tipBase", "tipProperty", "tipFlavour"):
            for label in self.named(card, name):
                with self.subTest(name=name):
                    self.assertTrue(label.alignment() & Qt.AlignmentFlag.AlignHCenter)
        self.assertEqual([l.text() for l in self.named(card, "tipFlag")], ["Twice Corrupted"])

    def test_ranges_dimmed_and_inactive_bonded_lines_hidden(self):
        from windhover.ui import themes
        t = themes.THEMES["gold"]
        view = mark_bonded(from_pob(pob_text("bramble_mitts.pob.txt")), False)
        view.sections[-1].lines.append(TooltipLine("35(31-40)% increased Damage"))
        card = self.card(view)
        ranged = next(l for l in card.line_labels if "31-40" in l.text())
        self.assertIn(f"color:{t.help}'>(31-40)", ranged.text())
        self.assertFalse([l for l in card.line_labels if "Bonded" in l.text()])
        self.assertEqual(self.named(card, "tipFootnote"), [])

    def test_game_order_separators_and_no_headings(self):
        """Header band, the values beside a small picture, then the groups after thin
        separator lines, no 'Enchant' or 'Mods' headings (v0.44.0)."""
        from PySide6.QtCore import QPoint
        from PySide6.QtWidgets import QFrame, QWidget
        view = from_trade(trade_item("Bramble Mitts"))
        view.icon = "https://example.invalid/mitts.png"
        card = self.card(view)
        self.assertEqual(self.named(card, "tipHeading"), [])
        band = card.findChild(QFrame, "tipHeader")
        name = self.named(card, "tipName")[0]
        self.assertIs(name.parentWidget(), band)
        separators = card.findChildren(QWidget, "tipSeparator")
        self.assertEqual(len(separators), len(view.sections) + bool(view.flags))
        picture = card.picture.geometry()
        for label in self.named(card, "tipProperty"):   # beside the picture, never on it
            box = label.geometry().translated(label.parentWidget().mapTo(card, QPoint(0, 0))
                                              if label.parentWidget() is not card
                                              else QPoint(0, 0))
            self.assertFalse(box.intersects(picture))
        runes = self.named(card, "tipRune")
        from html import unescape
        self.assertEqual([unescape(r.text()) for r in runes],
                         [s.filled_by for s in view.sockets])
        self.assertEqual(len({r.mapTo(card, QPoint(0, 0)).x() for r in runes}), 1)

    def test_granted_skills_on_the_card_above_the_mods(self):
        from html import unescape

        from PySide6.QtCore import QPoint, Qt
        from windhover.ui import ingame, themes
        view = from_trade(granting_staff("Level 18 Soulrend", "Level 15 Ember Fusillade"))
        for key, t in themes.THEMES.items():
            with self.subTest(theme=key):
                card = self.card(view, key)
                granted = [l for l in card.line_labels if l.property("kind") == "granted"]
                self.assertEqual([unescape(l.text()).split(">")[1].split("<")[0]
                                  for l in granted],
                                 ["Grants Skill: Level 18 Soulrend",
                                  "Grants Skill: Level 15 Ember Fusillade"])
                where = {l: l.mapTo(card, QPoint(0, 0)).y() for l in card.line_labels}
                for l in granted:
                    self.assertTrue(l.alignment() & Qt.AlignmentFlag.AlignHCenter)
                    self.assertIn(ingame.mod_colour("granted", t), l.text())
                    self.assertTrue(all(where[l] < y for other, y in where.items()
                                        if other.property("kind") == "explicit"))
                    self.assertTrue(all(where[l] > y for other, y in where.items()
                                        if other.property("kind") == "implicit"))
                for behind in filter(None, (t.panel_fill, t.surface,
                                            getattr(t, "stone_light", ""))):
                    self.assertGreaterEqual(
                        themes.contrast(ingame.mod_colour("granted", t), behind), 4.5)

    def test_long_item_fits_a_short_screen_in_steps(self):
        """Tighter, then no picture, then smaller text; never two columns."""
        from windhover.ui import themes
        from windhover.ui.item_card import card_height, fitting_card
        from PySide6.QtWidgets import QWidget
        host = QWidget()
        self.addCleanup(host.deleteLater)
        view = from_trade(trade_item("Bramble Mitts"))
        view.icon = "https://example.invalid/mitts.png"
        t = themes.THEMES["blue"]
        full = card_height(fitting_card(view, t, host, max_height=10_000))
        seen = []
        for room in (full, full - 30, full - 90, full - 150, 200):
            card = fitting_card(view, t, host, max_height=room)
            seen.append(card.fit_step)
            with self.subTest(room=room):
                self.assertLessEqual(card.width(), 412)
                if card.fit_step < 4:
                    self.assertLessEqual(card_height(card), room)
                if card.fit_step >= 2:
                    self.assertIsNone(card.picture)
        self.assertEqual(seen[0], 0)
        self.assertEqual(seen, sorted(seen))
        self.assertEqual(seen[-1], 4)

    def test_rare_yellow_and_unique_orange_differ_in_every_theme(self):
        from windhover.ui import ingame, themes
        for key, t in themes.THEMES.items():
            rare, unique = ingame.rarity_colour("Rare", t), ingame.rarity_colour("Unique", t)
            with self.subTest(theme=key):
                self.assertNotEqual(rare, unique)
                r = [int(rare[i:i + 2], 16) for i in (1, 3, 5)]
                u = [int(unique[i:i + 2], 16) for i in (1, 3, 5)]
                self.assertGreater(sum(abs(a - b) for a, b in zip(r, u)), 90)
                self.assertGreater(r[1], r[0] * 0.85)   # yellow: green near red
                self.assertLess(u[1], u[0] * 0.75)      # orange: green well below red

    def test_rune_pictures_on_the_rings(self):
        from PySide6.QtGui import QColor, QPixmap
        from windhover.ui.item_card import RuneRing
        card = self.card(from_trade(trade_item("Bramble Mitts")))
        rings = card.findChildren(RuneRing)
        self.assertEqual(len(rings), 2)
        pix = QPixmap(20, 20)
        pix.fill(QColor("#355"))
        for url in card.links():
            card.set_pixmap(url, pix)
        self.assertTrue(all(r.pixmap is not None for r in rings))
        self.assertEqual(card.picture.pixmap is not None, True)


if __name__ == "__main__":
    unittest.main()
