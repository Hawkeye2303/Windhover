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


class CyberWindowTests(UiTestCase):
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
