"""The Build page's "All stats" tab (v0.48.0, docs/pob-compare.md "All stats"): PoB's own
numbers from the shared list (data/pob_stats.json), the file's stored values at once and the
rest after Recalculate, numbers that mean nothing hidden, the search, the stars on Overview
(saved per build), the weapon set they are for, and the layout: only the list scrolls, in
every theme and size. Against the real PoB: the file's numbers equal PoB's fresh ones for
every saved build, and the list's names, formats and flags are PoB's."""
import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path

import tests  # noqa: F401  (adds src/ to sys.path)
from windhover.pob import all_stats
from windhover.pob.numbers import catalogue
from tests.test_build_page import gear_build
from tests.test_pob import HAVE_POB, REAL_BUILD, REAL_POB, saved_by_installed_pob
from tests.test_ui import UiTestCase

STORED = {   # a build file's PlayerStat values (as PoB writes them: strings)
    "AverageHit": "0", "CritMultiplier": "2.85", "AreaOfEffectRadiusMetres": "2.2",
    "Armour": "907", "PhysicalDamageReduction": "16", "Evasion": "56", "EvadeChance": "1",
    "DeflectionRating": "0", "DeflectChance": "0", "TotalEHP": "50717.3",
    "PhysicalMaximumHitTaken": "21771", "FireMaximumHitTaken": "77114",
    "ColdMaximumHitTaken": "77114", "LightningMaximumHitTaken": "77114",
    "ChaosMaximumHitTaken": "49202", "Life": "1612", "EnergyShield": "17823",
    "Mana": "547", "Spirit": "190", "SpiritUnreserved": "-187", "IgniteDPS": "0.00001",
    "FireResist": "75", "FireResistOverCap": "4", "ColdResist": "75", "ColdResistOverCap": "0",
    "LightningResist": "74", "ChaosResist": "-3", "Str": "340", "Dex": "41", "Int": "171",
    "EffectiveMovementSpeedMod": "1.248",
}


def text_of(rows, key):
    return next(r.text() for r in rows if r.key == key)


class RowTests(unittest.TestCase):
    def test_the_files_numbers_show_in_pobs_format(self):
        rows = all_stats.stat_rows(STORED, None)
        keys = [r.key for r in rows]
        self.assertEqual(text_of(rows, "CritMultiplier"), "285%")          # pc: x100
        self.assertEqual(text_of(rows, "AreaOfEffectRadiusMetres"), "2.2m")
        self.assertEqual(text_of(rows, "TotalEHP"), "50,717")
        self.assertEqual(text_of(rows, "FireResist"), "75% (+4%)")          # over the cap
        self.assertEqual(text_of(rows, "ColdResist"), "75%")
        self.assertEqual(text_of(rows, "ChaosResist"), "−3%")
        self.assertEqual(text_of(rows, "SpiritUnreserved"), "−187")
        self.assertEqual(text_of(rows, "EffectiveMovementSpeedMod"), "+24.8%")   # mod
        # 0 means nothing for the build (a stray 0.00001 shows "0.0" in PoB's format)
        for key in ("AverageHit", "DeflectionRating", "DeflectChance", "IgniteDPS"):
            self.assertNotIn(key, keys)
        # numbers PoB has no value for aren't shown; derived ones never (a goal only)
        self.assertNotIn("Ward", keys)
        self.assertNotIn("LowestMaximumHit", keys)

    def test_numbers_pob_never_stores_show_a_dash_until_recalculate(self):
        rows = all_stats.stat_rows(STORED, None)
        pending = {r.key for r in rows if r.pending}
        self.assertEqual(pending, {"LifeRecoup", "EnergyShieldRecharge", "EnergyShieldRecoup",
                                   "ManaRecoup", "StunThreshold", "AilmentThreshold"})
        self.assertEqual(text_of(rows, "LifeRecoup"), "—")
        fresh = dict(STORED, LifeRecoup=136.8, EnergyShieldRecoup=117.0, ManaRecoup=3.0,
                     StunThreshold=8632)
        rows = all_stats.stat_rows(STORED, fresh)
        self.assertFalse(any(r.pending for r in rows))
        self.assertEqual(text_of(rows, "LifeRecoup"), "136.8%")
        self.assertEqual(text_of(rows, "ManaRecoup"), "3.0%")
        keys = [r.key for r in rows]
        self.assertNotIn("EnergyShieldRecharge", keys)   # PoB answered none: not shown
        self.assertNotIn("AilmentThreshold", keys)

    def test_equal_elemental_max_hits_are_one_row_as_in_pob(self):
        rows = all_stats.stat_rows(STORED, None)
        hits = [(r.label, r.text()) for r in rows if r.number.group == "max_hits"]
        self.assertEqual(hits, [("Effective Hit Pool", "50,717"), ("Phys Max Hit", "21,771"),
                                ("Elemental Max Hit", "77,114"), ("Chaos Max Hit", "49,202")])
        rows = all_stats.stat_rows(dict(STORED, ColdMaximumHitTaken="60000"), None)
        labels = [r.label for r in rows if r.number.group == "max_hits"]
        self.assertIn("Fire Max Hit", labels)
        self.assertIn("Cold Max Hit", labels)
        self.assertIn("Lightning Max Hit", labels)

    def test_skill_flags_hide_what_pobs_sidebar_hides(self):
        fresh = dict(STORED, ProjectileCount=1, AverageDamage=4314.4, CombinedDPS=1495.7)
        keys = [r.key for r in all_stats.stat_rows(STORED, fresh, ["hit", "showAverage"])]
        self.assertNotIn("ProjectileCount", keys)     # not a projectile skill
        self.assertNotIn("AverageDamage", keys)       # neither attack nor monsterExplode
        self.assertNotIn("CombinedDPS", keys)         # an average-hit skill
        keys = [r.key for r in all_stats.stat_rows(STORED, fresh,
                                                   ["attack", "notAverage", "projectile"])]
        for key in ("ProjectileCount", "AverageDamage", "CombinedDPS"):
            self.assertIn(key, keys)
        # no flags in PoB's answer (an older worker): nothing hidden for them
        keys = [r.key for r in all_stats.stat_rows(STORED, fresh, None)]
        self.assertIn("ProjectileCount", keys)

    def test_search_by_any_words_of_the_name_or_group(self):
        rows = all_stats.stat_rows(STORED, None)

        def found(query):
            return [r.label for g in all_stats.grouped(rows, query) for r in g.rows]
        self.assertEqual(found("resist"), ["Fire Resistance", "Cold Resistance",
                                           "Lightning Resistance", "Chaos Resistance"])
        self.assertEqual(found("max hit"), ["Effective Hit Pool", "Phys Max Hit",   # group
                                            "Elemental Max Hit", "Chaos Max Hit"])
        self.assertEqual(found("chaos"), ["Chaos Max Hit", "Chaos Resistance"])
        self.assertEqual(found("RECOUP"), ["Life Recoup", "ES Recoup", "Mana Recoup"])
        self.assertIn("Strength", found("attributes"))          # the group's title
        self.assertEqual(found("nothing like this"), [])
        groups = [g.title for g in all_stats.grouped(rows)]
        self.assertEqual(groups[:3], ["Offence", "Armour and evasion", "Maximum hits"])
        self.assertNotIn("Charges", groups)                     # no charges stored

    def test_stars_are_cleaned_limited_and_shown_in_order(self):
        self.assertEqual(all_stats.clean_stars(["Life", "Life", "Nope", "LowestMaximumHit",
                                                3, "TotalEHP"]), ["Life", "TotalEHP"])
        self.assertEqual(all_stats.clean_stars("Life"), [])
        many = ["Life", "Mana", "Armour", "Evasion", "Spirit", "Str", "Dex"]
        self.assertEqual(len(all_stats.clean_stars(many)), all_stats.MAX_STARS)
        six = many[:6]
        self.assertIsNone(all_stats.toggled(six, "Int"))           # a seventh is refused
        self.assertEqual(all_stats.toggled(six, "Mana"), [k for k in six if k != "Mana"])
        self.assertEqual(all_stats.toggled([], "Life"), ["Life"])
        rows = all_stats.stat_rows(STORED, None)
        shown = all_stats.starred(rows, ["TotalEHP", "FireMaximumHitTaken", "LifeRecoup",
                                         "DeflectChance", "LifeLeechGainRate"], stored=STORED)
        self.assertEqual([(s.key, s.label, s.text, s.note) for s in shown],
                         [("TotalEHP", "Effective Hit Pool", "50,717", ""),
                          ("FireMaximumHitTaken", "Elemental Max Hit", "77,114", ""),
                          ("LifeRecoup", "Life Recoup", "—", "after Recalculate"),
                          ("DeflectChance", "Deflect Chance", "0%", "none in this build"),
                          ("LifeLeechGainRate", "Life Leech/On Hit Rate", "—",
                           "after Recalculate")])
        self.assertIn("Calcs tab", shown[2].tip)
        self.assertIn("as 0 for this build", shown[3].tip)
        # after Recalculate: not given at all, or not for this kind of skill
        fresh = dict(STORED, ProjectileCount=1)
        rows = all_stats.stat_rows(STORED, fresh, ["hit"])
        shown = all_stats.starred(rows, ["LifeLeechGainRate", "ProjectileCount"], STORED,
                                  fresh, ["hit"], "Frostbolt")
        self.assertEqual([(s.text, s.note) for s in shown],
                         [("—", "not given"), ("—", "not for this skill")])
        self.assertIn("Frostbolt", shown[1].tip)

    def test_offence_waits_for_recalculate_when_another_skill_is_chosen(self):
        """The file stores the offence numbers for its main skill only: with another DPS
        skill chosen on the page they wait for Recalculate (v0.48.2)."""
        stored = dict(STORED, AverageHit="5120", Speed="1.6", CombinedDPS="8000",
                      FullDPS="9000")
        rows = all_stats.stat_rows(stored, None, None, skill_pending=True)
        offence = {r.key: r for r in rows if r.number.group == "offence"}
        for key in ("AverageHit", "Speed", "CombinedDPS"):
            self.assertEqual((offence[key].pending, offence[key].why), (True, all_stats.SKILL))
        self.assertFalse(offence["FullDPS"].pending)      # not one skill's number
        self.assertEqual(text_of(rows, "Life"), "1,612")    # the rest stays the file's
        tip = all_stats.pending_tip(offence["AverageHit"], "Frostbolt",
                                    "On Kill Monster Explosion")
        self.assertIn("for On Kill Monster Explosion, not for Frostbolt", tip)
        stars = all_stats.starred(rows, ["AverageHit"], stored, None, None, "Frostbolt",
                                  "On Kill Monster Explosion")
        self.assertEqual((stars[0].text, stars[0].note), ("—", "after Recalculate"))
        self.assertIn("Frostbolt", stars[0].tip)
        rows = all_stats.stat_rows(stored, None)            # the main skill chosen
        self.assertEqual(text_of(rows, "AverageHit"), "5,120.0")

    def test_a_different_weapon_set_on_the_page_is_warned(self):
        self.assertEqual(all_stats.weapon_note(2, 2), "")
        self.assertEqual(all_stats.weapon_note(1, 0), "")      # the file's own set shown
        text = all_stats.weapon_note(1, 2)
        self.assertIn("set I's numbers", text)
        self.assertIn("not set II's", text)
        self.assertEqual((all_stats.set_name(1), all_stats.set_name(2)), ("I", "II"))

    def test_the_list_is_well_formed(self):
        cat = catalogue()
        groups = dict(cat.groups)
        labels = [n.label for n in cat.numbers]
        self.assertEqual(len(labels), len(set(labels)))
        for n in cat.numbers:
            self.assertIn(n.group, groups, n.key)
            self.assertTrue(n.stored or not n.derived, n.key)
        keys = cat.output_keys()
        for key in ("BlockChanceOverCap", "FireResistOverCap", "LifeRecoup"):
            self.assertIn(key, keys)


@unittest.skipUnless(HAVE_POB, "Path of Building (PoE2) and a saved build aren't installed")
class RealPobTests(unittest.TestCase):
    """The user's PoB (read only) and every saved build in the builds folder."""

    def test_the_list_uses_pobs_names_formats_and_flags(self):
        src = (REAL_POB / "Modules" / "BuildDisplayStats.lua").read_text(encoding="utf-8")
        main = src.split("local minionDisplayStats")[0]
        minion = src.split("local minionDisplayStats")[1].split("local extraSaveStats")[0]
        extra = set(re.findall(r'"(\w+)"', src[src.index("local extraSaveStats"):]))
        entries: dict[str, list] = {}
        for part, where in ((main, "player"), (minion, "minion")):
            for line in part.splitlines():
                m = re.search(r'stat\s*=\s*"(\w+)",\s*label\s*=\s*"([^"]+)"', line)
                if m:
                    fmt = re.search(r'fmt\s*=\s*"([^"]+)"', line)
                    flag = re.search(r'\bflag\s*=\s*"(\w+)"', line)
                    entries.setdefault(m.group(1), []).append(
                        (where, m.group(2), fmt.group(1) if fmt else "d",
                         flag.group(1) if flag else None))
        calcs = (REAL_POB / "Modules" / "CalcSections.lua").read_text(encoding="utf-8")
        for n in catalogue().numbers:
            if n.derived:
                continue
            with self.subTest(key=n.key):
                player = [e for e in entries.get(n.key, []) if e[0] == "player"]
                # stored in the file exactly when PoB's sidebar or extra list has it
                self.assertEqual(n.stored, bool(player) or n.key in extra)
                if player:
                    named = [e for e in entries[n.key] if e[1] == n.label]
                    self.assertTrue(named, f"{n.label} isn't one of PoB's names for {n.key}")
                    self.assertTrue(any(e[2] == n.fmt for e in player))
                    if all(e[3] for e in player):
                        self.assertEqual(set(n.flags), {e[3] for e in player})
                    else:
                        self.assertEqual(n.flags, ())
                else:
                    self.assertIn(n.key, calcs)       # a number of PoB's Calcs tab

    def test_the_files_numbers_equal_pobs_fresh_ones_for_every_build(self):
        from windhover.pob.builds import read_details
        from windhover.pob.engine import PobComparer
        builds = sorted(REAL_BUILD.parent.glob("*.xml"))
        self.assertTrue(builds)
        for path in builds:
            with self.subTest(build=path.name):
                details = read_details(path)
                engine = PobComparer(REAL_POB, path, working_folder=None)
                try:
                    result = engine.recalculate()
                finally:
                    engine.close()
                self.assertEqual(result["weaponSet"], details.info.weapon_set or 1)
                stored = {r.key: r for r in all_stats.stat_rows(details.stats, None)}
                fresh = {r.key: r for r in all_stats.stat_rows(details.stats, result["metrics"],
                                                               result["skillFlags"])}
                # v0.79.11: a file's numbers are PoB's of the day it was saved. Saved before
                # the installed PoB updated itself (0.25.0 on 2026-12-11 brought 1.0's gem and
                # item data), they differ where that data changed (the maintainer's Twister builds:
                # damage, life, resistances); a build saved by 0.23.1 still matches in all 30
                saved_by_this_pob = saved_by_installed_pob(path)   # shared rule, tests/test_pob.py
                for key, row in stored.items():
                    if row.pending:
                        continue
                    self.assertIn(key, fresh)
                    if saved_by_this_pob:
                        self.assertEqual(row.text(), fresh[key].text(), key)
                self.assertFalse(any(r.pending for r in fresh.values()))


class PageTests(UiTestCase):
    def setUp(self):
        super().setUp()
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def build_text(self, second_set=False):
        """gear_build with STORED as its PlayerStat lines (its own ones replaced)."""
        stats = "".join(f'<PlayerStat stat="{k}" value="{v}"/>' for k, v in STORED.items())
        text = re.sub(r'<PlayerStat [^>]*/>\s*', "", gear_build(second_set=second_set))
        return text.replace('mainSocketGroup="1">', 'mainSocketGroup="1">' + stats, 1)

    def page_for(self, size=(1280, 800), second_set=False):
        path = self.builds_dir / "Test.xml"
        path.write_text(self.build_text(second_set), encoding="utf-8")
        app = self.make_app()
        app.set_pob(pob_build=str(path))
        app.open_main_window()
        window = app.main_window
        window.resize(*size)
        window.show_page("Build")
        self.qt.processEvents()
        self.path = path
        return window.build_page

    def all_tab(self, page):
        page.tabs.group.button(1).click()
        for _ in range(6):
            self.qt.processEvents()

    def shown_rows(self, page):
        return [(rows[0].label, value.text()) for _h, _t, entries in page._stat_widgets
                for rows, _s, _l, value in entries if value is not None and not value.isHidden()]

    def test_offence_follows_the_dps_skill_chosen_on_the_page(self):
        """v0.48.2: the file stores offence numbers for its main skill (Fireball); with
        Frostbolt chosen, the Offence group is titled Frostbolt and its numbers wait for
        Recalculate in one line, the DPS tile asks for it too, and a starred offence number
        says why it has none. PoB isn't started."""
        from windhover.ui.pages.build import RECALC_DPS
        page = self.page_for()
        self.all_tab(page)
        heads = [h.text() for h, _t, _e in page._stat_widgets]
        self.assertEqual(heads[0], "Offence · Fireball")
        self.assertIn(("Crit Multiplier", "285%"), self.shown_rows(page))
        self.app.settings.pob_stars = {str(self.path): ["CritMultiplier", "DeflectChance"]}
        self.app.set_pob_dps_skill({"skill": "Frostbolt"})
        page.refresh()
        for _ in range(4):
            self.qt.processEvents()
        heads = [h.text() for h, _t, _e in page._stat_widgets]
        self.assertEqual(heads[0], "Offence · Frostbolt")
        note = page._stat_widgets[0][2][0][2]
        self.assertIn("stored these for Fireball", note.text())
        self.assertIn("Recalculate calculates them for Frostbolt", note.text())
        self.assertNotIn("Crit Multiplier", [label for label, _v in self.shown_rows(page)])
        self.assertEqual(page.tiles["dps"].value.text(), RECALC_DPS)
        tiles = [page.stars_grid.itemAt(i).widget() for i in range(page.stars_grid.count())]
        shown = [(t.value.text(), t.note.text()) for t in tiles]
        self.assertEqual(shown, [("—", "after Recalculate"), ("0%", "none in this build")])
        self.assertIn("not for Frostbolt", tiles[0].value.toolTip())
        self.assertIsNone(self.app._pob)

    def test_the_tab_shows_the_files_numbers_without_starting_pob(self):
        page = self.page_for()
        self.assertTrue(page.tiles_box.isVisible())
        self.assertFalse(page.all_box.isVisible())
        self.all_tab(page)
        self.assertTrue(page.all_box.isVisible())
        self.assertFalse(page.tiles_box.isVisible())
        self.assertFalse(page.overview_rest.isVisible())
        rows = dict(self.shown_rows(page))
        self.assertEqual(rows["Effective Hit Pool"], "50,717")
        self.assertEqual(rows["Fire Resistance"], "75% (+4%)")
        self.assertEqual(rows["Life Recoup"], "—")
        self.assertIn("Saved numbers", page.stats_kind.text())
        self.assertIn("weapon set I.", page.stats_kind.text())
        self.assertIn("A dash", page.stats_kind.text())
        self.assertTrue(page.stats_set_note.isHidden())
        self.assertTrue(page.source_box.isVisible())              # Recalculate stays at hand
        pob = self.app._pob
        self.assertTrue(pob is None or not pob.running)           # never started by itself
        self.assertIsNone(self.app._pob_job)

    def test_fresh_numbers_replace_the_dashes_and_say_so(self):
        page = self.page_for()
        fresh = {k: float(v) for k, v in STORED.items()}
        fresh.update(LifeRecoup=136.8, EnergyShieldRecoup=117.0, Life=1700)
        self.app.pob_recalc_for_now = lambda: {"metrics": fresh, "mainSkill": "Fireball",
                                               "dpsMode": "", "weaponSet": 1,
                                               "at": 1765290720.0, "skillFlags": ["hit"]}
        page.refresh_pob()
        self.all_tab(page)
        rows = dict(self.shown_rows(page))
        self.assertEqual(rows["Life Recoup"], "136.8%")
        self.assertEqual(rows["Total Life"], "1,700")
        self.assertIn("Fresh numbers from Path of Building at ", page.stats_kind.text())
        self.assertNotIn("A dash", page.stats_kind.text())

    def test_search_filters_and_says_when_nothing_matches(self):
        page = self.page_for()
        self.all_tab(page)
        page.stats_search.setText("resist")
        self.assertEqual([label for label, _v in self.shown_rows(page)],
                         ["Fire Resistance", "Cold Resistance", "Lightning Resistance",
                          "Chaos Resistance"])
        headings = [h for h, _t, _e in page._stat_widgets if not h.isHidden()]
        self.assertEqual(len(headings), 1)
        self.assertTrue(page.stats_empty.isHidden())
        page.stats_search.setText("zzz")
        self.assertEqual(self.shown_rows(page), [])
        self.assertFalse(page.stats_empty.isHidden())
        self.assertIn("zzz", page.stats_empty.text())
        page.stats_search.setText("")
        self.assertGreater(len(self.shown_rows(page)), 20)

    def test_stars_show_on_overview_are_saved_per_build_and_six_at_most(self):
        from windhover.config.settings import Settings
        page = self.page_for()
        self.all_tab(page)
        self.assertFalse(page.stars_hint.isHidden())

        def star(label):
            for _h, _t, entries in page._stat_widgets:
                for rows, button, _l, _v in entries:
                    if button is not None and rows[0].label == label:
                        button.click()
                        return button
            self.fail(label)
        button = star("Effective Hit Pool")
        self.assertTrue(button.property("starred"))
        saved = Settings.load(self.app.settings_path)
        self.assertEqual(saved.pob_stars, {str(self.path): ["TotalEHP"]})
        for label in ("Life Recoup", "Armour", "Strength", "Total Spirit", "Chaos Max Hit"):
            star(label)
        self.assertEqual(len(Settings.load(self.app.settings_path).pob_stars[str(self.path)]), 6)
        star("Dexterity")                                     # a seventh: refused, said why
        self.assertFalse(page.stats_note.isHidden())
        self.assertEqual(len(Settings.load(self.app.settings_path).pob_stars[str(self.path)]), 6)
        page.tabs.group.button(0).click()
        self.qt.processEvents()
        tiles = [page.stars_grid.itemAt(i).widget() for i in range(page.stars_grid.count())]
        self.assertEqual([(t.caption.text(), t.value.text()) for t in tiles][:3],
                         [("Effective Hit Pool", "50,717"), ("Life Recoup", "—"),
                          ("Armour", "907")])
        self.assertTrue(page.stars_hint.isHidden())
        star_button = star("Effective Hit Pool")              # unstar
        self.assertFalse(star_button.property("starred"))
        self.assertNotIn("TotalEHP",
                         Settings.load(self.app.settings_path).pob_stars[str(self.path)])

    def test_the_weapon_set_note_follows_the_page_choice(self):
        page = self.page_for()
        self.all_tab(page)
        self.assertTrue(page.stats_set_note.isHidden())
        page.weapon_sets.button("2").click()
        page.refresh_pob()
        self.assertFalse(page.stats_set_note.isHidden())
        self.assertIn("not set II's", page.stats_set_note.text())
        self.assertIn("weapon set I.", page.stats_kind.text())   # the numbers don't move

    def test_no_build_chosen_shows_no_tabs(self):
        app = self.make_app()
        app.open_main_window()
        app.main_window.resize(1280, 800)
        app.main_window.show_page("Build")
        self.qt.processEvents()
        page = app.main_window.build_page
        self.assertFalse(page.tabs.isVisible())
        self.assertFalse(page.all_box.isVisible())

    def test_only_the_list_scrolls_in_every_theme_and_size(self):
        for theme in ("blue", "gold", "violet"):
            for size in ((1024, 640), (1280, 800), (1920, 1080)):
                with self.subTest(theme=theme, size=size):
                    if self.app is not None:
                        self.app.quit()
                    page = self.page_for(size=size)
                    self.app.set_theme("main", theme)
                    self.all_tab(page)
                    view = page.scroll.viewport()
                    if size != (1024, 640):   # there the gear alone is taller than the view
                        self.assertEqual(page.scroll.verticalScrollBar().maximum(), 0)
                    self.assertLessEqual(page.overview_card.height(), page.scroll.height())
                    from PySide6.QtCore import QPoint
                    for widget in (page.stats_search, page.stats_scroll,
                                   page.recalculate.parentWidget()):
                        bottom = widget.mapTo(view, QPoint(0, widget.height())).y()
                        self.assertLessEqual(bottom, view.height(), type(widget).__name__)
                    self.assertGreaterEqual(page.stats_scroll.height(), 120)
                    # the list's rows stay inside the column (nothing cut on the right)
                    holder = page.stats_scroll.widget()
                    self.assertLessEqual(holder.width(), page.stats_scroll.viewport().width())

    def test_one_resize_one_calculation_on_all_stats(self):
        page = self.page_for(size=(1280, 800))
        self.all_tab(page)
        calls = []
        original = page.plan
        page.plan = lambda: calls.append(1) or original()
        try:
            self.app.main_window.resize(1700, 1000)
            for _ in range(8):
                self.qt.processEvents()
            self.assertEqual(len(calls), 1)
        finally:
            del page.plan
        self.assertEqual(page.scroll.verticalScrollBar().maximum(), 0)


if __name__ == "__main__":
    unittest.main()
