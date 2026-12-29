"""The Cyberpunk theme (ui/cyber.py): its own font loads, its colours are readable, the opening
flicker plays once and never with Reduce motion, and the other themes have none of it.
Offscreen; sends nothing."""
import unittest

import tests  # noqa: F401  (adds src/ to sys.path)
from tests.test_ui import QApplication, UiTestCase

OTHERS = ("gold", "blue", "violet", "yule", "breach")


@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class CyberTokenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def test_every_bundled_font_is_there_with_its_licence_and_loads(self):
        from PySide6.QtGui import QFontDatabase
        from windhover.ui import themes
        for family, files in themes.BUNDLED.items():
            with self.subTest(family=family):
                for name in files:
                    self.assertTrue((themes.FONT_FILES / f"{name}.ttf").is_file(), name)
                licence = themes.FONT_FILES / f"OFL-{family.replace(' ', '')}.txt"
                self.assertIn("SIL OPEN FONT LICENSE", licence.read_text(encoding="utf-8"))
                self.assertEqual(themes._family((family, "Segoe UI")), family)
                self.assertIn(family, QFontDatabase.families())

    def test_an_install_from_source_carries_the_fonts_and_breachs_pictures(self):
        """pyproject.toml names their folders (1.0.19.5, 1.0.19.7): `assets/*` alone leaves
        them out."""
        import tomllib
        from fnmatch import fnmatch
        from windhover.ui import breach, themes
        root = tests.FIXTURES.parents[1]
        data = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
        patterns = data["tool"]["setuptools"]["package-data"]["windhover.ui"]
        files = sorted(themes.FONT_FILES.iterdir())
        self.assertEqual(len(files), 5)   # four fonts and their licence
        pictures = sorted(breach.ASSETS.iterdir())
        self.assertEqual([p.name for p in pictures], ["border.png", "stone.png"])
        for path in files + pictures:
            name = f"assets/{path.parent.name}/{path.name}"
            self.assertTrue(any(fnmatch(name, p) and name.count("/") == p.count("/")
                                for p in patterns), name)

    def test_the_other_themes_have_none_of_it(self):
        from windhover.ui import themes
        for key in OTHERS:
            t = themes.THEMES[key]
            self.assertEqual((t.cyber, t.surface_alpha, t.kpi_inks), (False, 1.0, ()), key)

    def test_its_own_colours_read(self):
        from windhover.ui import themes
        t = themes.THEMES["cyberpunk"]
        for ink in t.kpi_inks:
            for ground in (t.surface, t.bg):
                self.assertGreaterEqual(themes.contrast(ink, ground), 4.5, ink)
        self.assertGreaterEqual(themes.contrast(t.second, t.surface), 3.0)
        for ground in ("#eeeeee", "#f3f3f3", "#e3e3e3"):   # a light taskbar
            self.assertGreaterEqual(themes.contrast(t.logo_ink, ground), 3.0)
        for ground in ("#202020", "#1c1c1c", "#2b2b2b"):
            self.assertGreaterEqual(themes.contrast(t.accent, ground), 3.0)


@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class FontsAsFoundTests(unittest.TestCase):
    def test_a_test_leaves_no_font_behind(self):
        """tests/__init__.py: a font a test loaded isn't the next test's only one."""
        from PySide6.QtGui import QFontDatabase
        from windhover.ui import themes
        qt = QApplication.instance() or QApplication([])
        before = QFontDatabase.families()

        class Loads(unittest.TestCase):
            def runTest(self):
                themes.make_font(themes.THEMES["cyberpunk"].fonts["body"])
                self.assertIn("Chakra Petch", QFontDatabase.families())
        result = unittest.TestResult()
        Loads().run(result)
        self.assertEqual((result.errors, result.failures), ([], []))
        if not before:
            self.assertEqual(QFontDatabase.families(), [])
        self.assertIsNotNone(qt)


class CyberWindowTests(UiTestCase):
    @tests.needs_regex_data
    def test_its_font_moves_nothing_in_the_other_themes(self):
        """1.0.19.5: the regex lists' Range column is as wide as the widest theme's figures;
        Cyberpunk's own font counts only while that theme is on, before and after a switch."""
        import math
        from PySide6.QtGui import QFontMetricsF
        from windhover.ui import themes
        for key in OTHERS:
            self.assertEqual([t.key for t in themes.width_themes(themes.THEMES[key])],
                             list(OTHERS))
        self.assertEqual([t.key for t in themes.width_themes(themes.THEMES["cyberpunk"])],
                         [*OTHERS, "cyberpunk"])
        app = self.make_app()
        app.open_main_window()
        app.main_window.show_page("Regex")
        page = app.main_window.regex_page
        page.show_view("waystone")
        self.qt.processEvents()
        mods = page.builder.mods
        # measured before Cyberpunk's font is loaded: on the test platform it is then the
        # only one (tests/__init__.py)
        ranges = [r.spec.range_text for r in mods.rows.values() if r.spec.range_text]
        others = math.ceil(max(
            QFontMetricsF(themes.THEMES[k].font("figureSmall")).horizontalAdvance(x)
            for k in OTHERS for x in ranges)) + 4
        self.assertEqual(mods.range_width, others)
        for key in ("cyberpunk", "gold", "cyberpunk", "gold"):
            app.set_theme("main", key)
            self.qt.processEvents()
            with self.subTest(theme=key):
                if key == "gold":
                    self.assertEqual(mods.range_width, others)
                self.assertEqual({r.range.width() for r in mods.rows.values()},
                                 {mods.range_width})
                self.assertEqual(page.builder.range_head.width(), mods.range_width)

    def test_the_flicker_plays_once_and_leaves_nothing(self):
        from windhover.ui import cyber
        app = self.make_app()
        app.set_theme("ingame", "cyberpunk")
        w = app.price_window_widget()
        w.show()
        self.qt.processEvents()
        app.festive.plays[("cyber-glitch", id(w))].frame(0.4)
        over = w.findChildren(cyber._Glitch)
        self.assertEqual(len(over), 1)
        self.assertFalse(over[0].grab().isNull())
        app.festive.finish_all()
        self.assertFalse(over[0].isVisible())
        self.assertFalse(app.festive.running()["motion"])

    def test_reduce_motion_means_no_flicker(self):
        from windhover.ui import cyber
        app = self.make_app()
        app.set_festive_option("reduce_motion", True)
        app.set_theme("ingame", "cyberpunk")
        w = app.price_window_widget()
        w.show()
        self.qt.processEvents()
        self.assertEqual(app.festive.plays, {})
        self.assertEqual(w.findChildren(cyber._Glitch), [])


if __name__ == "__main__":
    unittest.main()
