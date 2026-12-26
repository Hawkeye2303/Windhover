"""1.0.14.7: what the CPU report in error.log says about the main window
(`MainWindow.state_line`, noted by `OverlayApp.refresh`): page, tab, theme, size and state,
never a name or an item."""
import re

import tests  # noqa: F401  (adds src/ to sys.path)
from tests.test_ui import UiTestCase

LINE = re.compile(r"Main window: page (\w[\w ]*?)(?:, tab ([\w &()/,'’-]+?))?, theme (\w+), "
                  r"\d+x\d+ at \d+%, (hidden|minimised|(?:open|maximised), (?:not )?in front)")


class LostWindowTests(UiTestCase):
    """Review findings IA-3 and IA-1: the overlay or the price window saved on a monitor that
    is gone opened where nobody sees it, and the main window stayed minimised."""

    RING = ("Item Class: Rings\nRarity: Rare\nDoom Loop\nRuby Ring\n--------\n"
            "Item Level: 80\n--------\n+30 to maximum Life\n")

    def started(self, x, y):
        from windhover.config.settings import Settings
        s = Settings.load(self.settings_path)
        s.overlay_x, s.overlay_y = s.price_window_x, s.price_window_y = x, y
        s.save(self.settings_path)
        app = self.make_app(overlay=False)
        app.set_overlay_visible(True)
        app.show_price_check(self.RING)
        self.qt.processEvents()
        return app

    def test_saved_places_off_every_screen_open_on_the_nearest(self):
        from PySide6.QtWidgets import QApplication
        area = QApplication.primaryScreen().availableGeometry()
        app = self.started(area.right() + 3000, area.top() + 40)
        for window in (app.window, app.price_window):
            rect = window.frameGeometry()
            self.assertTrue(window.isVisible())
            self.assertGreaterEqual(rect.left(), area.left(), type(window).__name__)
            self.assertEqual(rect.right(), max(area.right(), rect.width() - 1))
            self.assertGreaterEqual(rect.top(), area.top())
        s = self.saved()                               # the monitor may come back
        self.assertEqual((s.overlay_x, s.price_window_x), (area.right() + 3000,) * 2)
        app.price_window.hide()                        # gone again while it was hidden
        app.price_window.move(area.left() - 5000, area.top() - 900)
        app.show_price_check(self.RING)
        self.assertTrue(area.contains(app.price_window.pos()))

    def test_a_window_a_little_over_the_edge_stays_where_it_was_put(self):
        from PySide6.QtWidgets import QApplication
        area = QApplication.primaryScreen().availableGeometry()
        app = self.started(area.left() - 30, area.top() + 40)
        for window in (app.window, app.price_window):
            self.assertEqual(window.x(), area.left() - 30, type(window).__name__)

    def test_opening_a_minimised_window_restores_it(self):
        app = self.make_app()
        app.open_main_window()
        window = app.main_window
        for maximised in (False, True):
            with self.subTest(maximised=maximised):
                window.showMaximized() if maximised else window.showNormal()
                window.showMinimized()
                self.qt.processEvents()
                self.assertTrue(window.isMinimized())
                app.open_main_window()
                self.qt.processEvents()
                self.assertFalse(window.isMinimized())
                self.assertEqual(window.isMaximized(), maximised)

    def test_the_setup_comes_back_too(self):
        from windhover.ui.first_setup import bring_to_front, open_window
        window = open_window(self.make_app())
        window.showMinimized()
        self.assertTrue(window.isMinimized())
        bring_to_front(window)
        self.assertFalse(window.isMinimized())
        window.close()


class WindowStateTests(UiTestCase):
    def line(self) -> str:
        self.app.refresh()   # the 1 s tick
        return self.app.window_state[1]

    def test_before_the_window_is_opened(self):
        self.make_app()
        self.assertEqual(self.line(), "Main window: not opened yet")

    def test_every_page_names_itself_and_its_tab(self):
        app = self.make_app()
        app.open_main_window()
        window = app.main_window
        window.resize(1437, 800)
        for title, _, page in window.pages:
            window.show_page(title)
            self.assertRegex(self.line(), LINE)
            found = LINE.fullmatch(self.line())
            self.assertEqual(found[1], title)
            self.assertEqual(bool(found[2]), hasattr(page, "tab_name"), self.line())
        self.assertIn("theme gold, 1437x800 at 100%", self.line())

    def test_the_tabs(self):
        app = self.make_app()
        app.open_main_window()
        window = app.main_window
        window.show_page("Regex")
        page = window.current_page()
        self.assertIn("page Regex, tab Saved,", self.line())
        page.show_view("waystone")
        self.assertIn("page Regex, tab Waystones (expanded),", self.line())
        window.show_page("Settings")
        window.current_page().show_section("Hotkeys")
        self.assertIn("page Settings, tab Hotkeys,", self.line())
        window.show_page("Build")
        self.assertIn("page Build, tab Overview,", self.line())

    def test_minimised_and_hidden(self):
        app = self.make_app()
        app.open_main_window()
        app.main_window.showMinimized()
        self.assertTrue(self.line().endswith(", minimised"), self.line())
        app.main_window.showMaximized()
        self.assertIn(", maximised, ", self.line())
        app.main_window.hide()
        self.assertTrue(self.line().endswith(", hidden"), self.line())

    def test_no_names(self):
        """A saved entry's, a character's and a build's name are never part of it."""
        app = self.make_app()
        app.settings.my_characters = ["Secretname"]
        app.settings.pob_build = r"C:\Projects\Secretbuild.xml"
        app.open_main_window()
        for title, _, _ in app.main_window.pages:
            app.main_window.show_page(title)
            self.assertNotIn("secret", self.line().lower())


if __name__ == "__main__":
    import unittest
    unittest.main()
