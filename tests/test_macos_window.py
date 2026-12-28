"""How the in-game windows are set up on macOS (system/macos/game_windows.py), with AppKit faked."""
import contextlib
import os
import re
import types
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import tests  # noqa: E402,F401  (adds src/ to sys.path)

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from windhover.system.macos import game_windows as macos_window  # noqa: E402

UI = Path(tests.__file__).resolve().parents[1] / "src" / "windhover" / "ui"
CAN_JOIN_ALL_SPACES, MOVE_TO_ACTIVE_SPACE, FULL_SCREEN_AUXILIARY = 1 << 0, 1 << 1, 1 << 8


class MacWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        self.sent = {}
        self.panel = True

        def send(target, name, *args, **_types):
            self.sent[name] = args
            return 0x201B if name == "styleMask" else 1
        fake = types.SimpleNamespace(
            send=send, cls=lambda name: name, nsstring=lambda text: text,
            pool=contextlib.nullcontext, responds=lambda *_: True,
            is_a=lambda _window, name: self.panel and name == "NSPanel")
        for patch in (mock.patch.object(macos_window, "macos", fake),
                      mock.patch.object(macos_window, "_native", lambda: True)):
            patch.start()
            self.addCleanup(patch.stop)

    def test_the_environment_is_only_for_macos_and_the_users_own_wins(self):
        environ = {}
        macos_window.prepare("win32", environ)
        self.assertEqual(environ, {})
        environ = {"QT_MAC_SET_RAISE_PROCESS": "1"}
        macos_window.prepare("darwin", environ)
        self.assertEqual(environ, {**macos_window.ENVIRONMENT, "QT_MAC_SET_RAISE_PROCESS": "1"})

    def test_a_panel_never_activates_the_app_and_shows_over_a_full_screen_game(self):
        macos_window.set_up_panel(5)
        self.assertEqual(self.sent["setStyleMask:"], (0x201B | 1 << 7,))   # the rest is kept
        self.assertEqual(self.sent["setHidesOnDeactivate:"], (False,))
        behaviour, = self.sent["setCollectionBehavior:"]
        self.assertTrue(behaviour & CAN_JOIN_ALL_SPACES and behaviour & FULL_SCREEN_AUXILIARY)
        self.assertFalse(behaviour & MOVE_TO_ACTIVE_SPACE)   # AppKit refuses both together

    def test_a_window_that_is_no_panel_is_left_alone(self):
        self.panel = False
        macos_window.set_up_panel(5)
        self.assertEqual(list(self.sent), ["window"])

    def test_set_up_at_every_show(self):
        window = QWidget(None, Qt.WindowType.Tool)
        self.addCleanup(window.deleteLater)
        macos_window.over_the_game(window)
        self.assertTrue(window.testAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow))
        self.assertEqual(self.sent, {})
        for _ in range(2):
            self.sent.clear()
            window.show()
            self.assertIn("setCollectionBehavior:", self.sent)
            window.hide()

    def test_the_app_becomes_a_menu_bar_app(self):
        from PySide6.QtGui import QFont
        for font in macos_window.FONTS:
            self.addCleanup(QFont.removeSubstitutions, font)
        macos_window.started()
        self.assertEqual([name.lower() for name in QFont.substitutes("Segoe UI")],
                         ["helvetica neue"])
        self.assertEqual(self.sent["setActivationPolicy:"], (1,))
        self.assertIn("beginActivityWithOptions:reason:", self.sent)

    def test_elsewhere_nothing_happens(self):
        with mock.patch.object(macos_window, "_native", lambda: False):
            window = QWidget()
            self.addCleanup(window.deleteLater)
            macos_window.over_the_game(window)
            window.show()
            window.hide()
            macos_window.started()
            macos_window.bring_app_to_front()
        self.assertEqual(self.sent, {})

    def test_every_in_game_window_is_set_up(self):
        """A new window shown without activating must call over_the_game too (the Runeshape
        prices don't exist on macOS yet)."""
        for path in UI.glob("*.py"):
            text = path.read_text(encoding="utf-8")
            shown = len(re.findall(r"setAttribute\(Qt\.WidgetAttribute\.WA_ShowWithoutActivating\)",
                                   text))
            if shown and path.name != "runeshape.py":
                self.assertEqual(len(re.findall(r"^ +game_windows\.over_the_game\(", text, re.M)), shown, path)


if __name__ == "__main__":
    unittest.main()
