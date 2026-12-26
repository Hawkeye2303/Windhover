"""No page keeps laying itself out while nothing happens (fix/regex-cpu, 2026-12-23): every
page and tab of the main window in every theme, shown and minimised, and at a sweep of window
sizes (1.0.15.17), with Windows' fonts (tests/idle_scan.py, one subprocess per theme, all at
once)."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import tests
from tests.test_ui import UiTestCase

SCRIPT = Path(__file__).resolve().parent / "idle_scan.py"


@tests.needs_regex_data
class IdlePagesTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32" and Path("C:/Windows/Fonts").is_dir(),
                         "needs the Windows fonts")
    def test_every_page_and_tab_gets_quiet_in_every_theme_also_minimised(self):
        import tests  # noqa: F401  (adds src/ to sys.path)
        from windhover.ui.themes import THEMES
        with tempfile.TemporaryDirectory() as d:
            # the config path must be relative (a "C:" breaks the platform argument)
            (Path(d) / "screen.json").write_text(json.dumps({"screens": [{
                "name": "s", "x": 0, "y": 0, "width": 1920, "height": 1080,
                "logicalDpi": 96, "physicalDpi": 96}]}), encoding="utf-8")
            env = dict(os.environ, QT_QPA_PLATFORM="offscreen:configfile=screen.json",
                       QT_QPA_FONTDIR="C:/Windows/Fonts")
            runs = {}
            try:
                for theme in THEMES:
                    runs[theme] = subprocess.Popen([sys.executable, str(SCRIPT), theme],
                                                   stdout=subprocess.PIPE, text=True,
                                                   stderr=subprocess.PIPE, env=env, cwd=d)
                for theme, run in runs.items():
                    with self.subTest(theme=theme):
                        out, err = run.communicate(timeout=300)
                        self.assertEqual(run.returncode, 0, err[-2000:])
                        result = json.loads(out.strip().splitlines()[-1])
                        self.assertEqual(result["busy"], {})
                        opened = result["opened"]
                        for label in ("Session", "Runs", "About", "What this tool reads",
                                      "Settings / Appearance", "Build / all stats",
                                      "Regex / saved", "Regex / waystone",
                                      "Regex / waystone, other layout", "Regex / item"):
                            self.assertIn(label, opened)
                            self.assertIn(f"{label}, minimised", opened)
                        self.assertGreater(sum(" at " in label for label in opened), 80)
            finally:
                for run in runs.values():
                    if run.poll() is None:
                        run.kill()
                    run.stdout.close()
                    run.stderr.close()
                    run.wait()


class AlignAgainTests(UiTestCase):
    def test_aligning_the_hotkeys_again_asks_for_no_new_layout(self):
        """1.0.14.4: each hint's top margin was set to 0 and back on every style or font
        event, two layout requests per hint with nothing changed."""
        from PySide6.QtCore import QEvent, QObject
        from windhover.ui.pages.settings import _KeyGrid
        app = self.make_app(overlay=False)
        app.open_main_window()
        window = app.main_window
        window.resize(1900, 900)   # hints beside the fields
        window.show_page("Settings")
        window.settings_page.show_section("Hotkeys", remember=False)
        for _ in range(10):
            self.qt.processEvents()
        grid = window.settings_page.findChildren(_KeyGrid)[0]
        seen = []

        class Watch(QObject):
            def eventFilter(self, obj, event):   # noqa: N802
                if event.type() == QEvent.Type.LayoutRequest:
                    seen.append(type(obj).__name__)
                return False
        watch = Watch()
        self.assertTrue(grid.wide)
        margins = [hint.contentsMargins() for _, _, hint in grid.rows]
        self.assertTrue(any(m.top() for m in margins))
        self.qt.installEventFilter(watch)
        grid._align()
        for _ in range(5):
            self.qt.processEvents()
        self.qt.removeEventFilter(watch)
        self.assertEqual(seen, [])
        self.assertEqual([hint.contentsMargins() for _, _, hint in grid.rows], margins)


if __name__ == "__main__":
    unittest.main()
