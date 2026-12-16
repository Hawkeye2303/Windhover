"""Run by tests/test_runeshape_ui.py in a subprocess with the real Windows fonts
(QT_QPA_FONTDIR): opens Settings → Hotkeys, with the Runeshape options under the price key
(1.0.1.53), at two window sizes in every theme, and prints, as JSON on the last line, the
cases where an Enabled pill or the hotkey grid reaches past the section's visible width."""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401  (blocks the network, as in the suite)
from tests.layout_check import settle  # noqa: E402
from tests.test_ui import UiTestCase  # noqa: E402

RESULT: dict = {}


class Fit(UiTestCase):
    def runTest(self):
        from windhover.ui import themes
        from windhover.ui.pages import settings as page_module
        app = self.make_app()
        app.open_main_window()
        w = app.main_window
        w.show()
        w.show_page("Settings")
        page = w.settings_page
        hotkeys = page.sections[page_module.HOTKEYS]
        page.show_section(page_module.HOTKEYS)
        cut = {}
        for size in ((1280, 860), (1024, 640)):
            for theme in themes.THEMES:
                w.resize(*size)
                app.set_theme("main", theme)
                settle()
                view = hotkeys.viewport()
                rights = [p.mapTo(view, p.rect().topRight()).x()
                          for p in page.key_pills.values()]
                if max(rights) > view.width() or page.key_grid.width() > view.width():
                    cut[f"{theme} {size[0]}x{size[1]}"] = [max(rights), view.width()]
        RESULT["cut"] = cut
        RESULT["themes"] = len(themes.THEMES)


def main() -> None:
    Fit.setUpClass()
    try:
        outcome = unittest.TextTestRunner(stream=sys.stderr, verbosity=0).run(Fit())
    finally:
        Fit.tearDownClass()
    if not outcome.wasSuccessful():
        sys.exit(1)
    print(json.dumps(RESULT))


if __name__ == "__main__":
    main()
