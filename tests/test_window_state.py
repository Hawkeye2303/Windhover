"""1.0.14.7: what the CPU report in error.log says about the main window
(`MainWindow.state_line`, noted by `OverlayApp.refresh`): page, tab, theme, size and state,
never a name or an item."""
import re

import tests  # noqa: F401  (adds src/ to sys.path)
from tests.test_ui import UiTestCase

LINE = re.compile(r"Main window: page (\w[\w ]*?)(?:, tab ([\w &()/,'’-]+?))?, theme (\w+), "
                  r"\d+x\d+ at \d+%, (hidden|minimised|(?:open|maximised), (?:not )?in front)")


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
