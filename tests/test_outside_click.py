"""ui/outside_click.py: a left click outside the price window closes it (raw mouse
input, only while the window is open). The Windows calls are replaced; no real input."""
import ast
import ctypes
import sys
import unittest
from ctypes import wintypes
from pathlib import Path
from unittest import mock

import tests  # noqa: F401  (adds src/ to sys.path)
from windhover import system
from windhover.system.macos import mouse as macos_mouse
from windhover.ui import outside_click
from windhover.ui.outside_click import OutsideClicks

SOURCE = Path(outside_click.__file__)
WINDOWS = SOURCE.parents[1] / "system" / "windows" / "mouse.py"
WM_INPUT = 0x00FF


class FakeClicks(OutsideClicks):
    def __init__(self, pressed=True, cursor=(50, 50), rect=(0, 0, 100, 100), group=None):
        super().__init__(group)
        self.calls, self.pressed, self.cursor, self.rect = [], pressed, cursor, rect

    def _watch(self, hwnd):
        self.calls.append(hwnd)   # None: nobody gets the presses any more
        return True

    def _button_pressed(self, message_address):
        return self.pressed and wintypes.MSG.from_address(message_address).message == WM_INPUT

    def _cursor(self):
        return self.cursor

    def _window_rect(self):
        return self.rect


def message(kind=WM_INPUT):
    msg = wintypes.MSG()
    msg.message = kind
    return msg, ctypes.addressof(msg)


class OutsideClickTests(unittest.TestCase):
    def setUp(self):
        outside_click._open.clear()   # windows left open by another test
        self.addCleanup(outside_click._open.clear)

    def test_the_last_opened_window_gets_the_presses_and_hands_them_back(self):
        """Windows keeps one raw mouse target per process: the picker over the price window
        takes it, and gives it back when it closes."""
        price, picker = FakeClicks(), FakeClicks()
        price.start(1)
        picker.start(2)
        self.assertEqual((price.active, picker.active), (False, True))
        _msg, address = message()
        self.assertFalse(price.is_outside_press(address))   # not the target now
        picker.stop()
        self.assertTrue(price.active)
        self.assertEqual(price.calls, [1, 1])
        self.assertEqual(picker.calls, [2])   # not None: price still open
        price.stop()
        self.assertEqual(price.calls[-1], None)
        # closing a window that isn't the target leaves the target alone
        price.start(1)
        picker.start(2)
        price.stop()
        self.assertTrue(picker.active)
        self.assertEqual(picker.calls[-1], 2)
    def test_peers_never_close_each_other_and_close_together(self):
        """The price window and the build comparison window (v0.29.0): a press in one is not
        outside for the other; a press outside both closes both."""
        price = FakeClicks(rect=(0, 0, 100, 100), group="item windows")
        compare = FakeClicks(rect=(200, 0, 300, 100), group="item windows")
        picker = FakeClicks(rect=(400, 0, 500, 100))
        closed = []
        price.on_outside = lambda: closed.append("price")
        compare.on_outside = lambda: closed.append("compare")
        price.start(1)
        compare.start(2)
        _msg, address = message()
        for where in ((50, 50), (250, 50)):       # in the price window, in the compare window
            compare.cursor = where
            self.assertFalse(compare.is_outside_press(address))
        self.assertEqual(closed, [])
        compare.cursor = (150, 300)              # in the game
        self.assertTrue(compare.is_outside_press(address))
        self.assertEqual(closed, ["price"])      # the target closes itself; its peer too
        # a window of no group (the picker) on top: a press in the price window closes it
        closed.clear()
        picker.start(3)
        picker.cursor = (50, 50)
        self.assertTrue(picker.is_outside_press(address))
        self.assertEqual(closed, [])             # and nothing else

    def test_registered_only_while_open(self):
        clicks = FakeClicks()
        self.assertFalse(clicks.active)
        self.assertTrue(clicks.start(1234))
        self.assertTrue(clicks.start(1234))   # idempotent: registered once
        self.assertTrue(clicks.active)
        clicks.stop()
        clicks.stop()
        self.assertFalse(clicks.active)
        self.assertEqual(clicks.calls, [1234, None])

    def test_press_outside_inside_and_other_messages(self):
        clicks = FakeClicks(cursor=(150, 50))
        _msg, address = message()
        self.assertFalse(clicks.is_outside_press(address))   # not started: nothing looked at
        clicks.start(1)
        self.assertTrue(clicks.is_outside_press(address))
        clicks.cursor = (50, 50)
        self.assertFalse(clicks.is_outside_press(address))   # a click on the window itself
        clicks.cursor, clicks.pressed = (150, 50), False
        self.assertFalse(clicks.is_outside_press(address))   # movement or a button release
        clicks.pressed = True
        _msg2, other = message(0x0200)
        self.assertFalse(clicks.is_outside_press(other))     # not raw input

    def test_rectangle_edges(self):
        clicks = FakeClicks(rect=(10, 20, 110, 220))
        clicks.start(1)
        _msg, address = message()
        for cursor, outside in (((10, 20), False), ((109, 219), False), ((110, 20), True),
                                ((9, 100), True), ((50, 220), True), ((50, 19), True)):
            clicks.cursor = cursor
            self.assertEqual(clicks.is_outside_press(address), outside, cursor)

    @unittest.skipUnless(sys.platform == "win32", "Windows' raw records")
    def test_only_a_left_press_closes(self):
        """Decided by the maintainer 2026-12-06: right, middle and side buttons (skills) never close
        the window; nor do releases or the wheel. Runs the real flag check on a raw record."""
        from windhover.system.windows import mouse
        clicks = OutsideClicks()
        clicks.hwnd = 1   # as if started; nothing is registered with Windows
        outside_click._open.append(clicks)
        flags = {}

        class FakeUser32:
            @staticmethod
            def GetRawInputData(handle, command, data, size, header_size):
                mouse._buffer.header.dwType = mouse.RIM_TYPEMOUSE
                mouse._buffer.mouse.usButtonFlags = flags["value"]
                return ctypes.sizeof(mouse._buffer)

        clicks._cursor = lambda: (500, 50)           # outside the window
        clicks._window_rect = lambda: (0, 0, 100, 100)
        with mock.patch.object(mouse, "_user32", FakeUser32):
            _msg, address = message()
            names = {0x0001: "left down", 0x0002: "left up", 0x0004: "right down",
                     0x0008: "right up", 0x0010: "middle down", 0x0020: "middle up",
                     0x0040: "button 4 down", 0x0080: "button 4 up", 0x0100: "button 5 down",
                     0x0200: "button 5 up", 0x0400: "wheel", 0x0800: "horizontal wheel",
                     0x0000: "movement", 0x0005: "left and right down"}
            for value, name in names.items():
                flags["value"] = value
                self.assertEqual(clicks.is_outside_press(address), bool(value & 0x0001), name)
            flags["value"] = 0x0001
            _msg2, other = message(0x0200)
            self.assertFalse(clicks.is_outside_press(other))     # not raw input: not looked at


class MacPressTests(unittest.TestCase):
    """macOS (its PressMonitor instead of raw input): each reported press is outside
    all of our windows, so the target and its peers close, and a window under it stays."""

    def setUp(self):
        outside_click._open.clear()
        self.addCleanup(outside_click._open.clear)
        self.monitor = mock.Mock(**{"start.return_value": True})
        patch = mock.patch.object(macos_mouse, "_monitor", self.monitor)
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(system.use, None)
        system.use({"mouse": macos_mouse})
        self.closed = []

    def window(self, name, group=None):
        clicks = OutsideClicks(group)
        clicks.on_outside = clicks.on_press = lambda: self.closed.append(name)
        self.assertTrue(clicks.start(len(outside_click._open) + 1))
        return clicks

    def test_the_target_and_its_peers_close(self):
        self.window("exchange")
        self.window("price", "item windows")
        self.window("compare", "item windows")
        outside_click._pressed_in_another_app()
        self.assertEqual(sorted(self.closed), ["compare", "price"])

    def test_watched_only_while_a_window_is_open(self):
        price, picker = self.window("price"), self.window("picker")
        picker.stop()
        self.monitor.stop.assert_not_called()
        price.stop()
        self.monitor.stop.assert_called_once_with()
        outside_click._pressed_in_another_app()             # one still on its way
        self.assertEqual(self.closed, [])


class OutsideClickRulesTests(unittest.TestCase):
    """CLAUDE.md section 1: mouse only, nothing stored or sent, no hook."""
    trees = [ast.parse(path.read_text(encoding="utf-8")) for path in (SOURCE, WINDOWS)]

    def walk(self):
        return [node for tree in self.trees for node in ast.walk(tree)]

    def code_names(self):
        names = set()
        for node in self.walk():
            if isinstance(node, ast.Name):
                names.add(node.id)
            elif isinstance(node, ast.Attribute):
                names.add(node.attr)
        return names

    def test_mouse_usage_only(self):
        source = WINDOWS.read_text(encoding="utf-8")
        self.assertIn("USAGE_PAGE_GENERIC = 0x01\nUSAGE_MOUSE = 0x02\n", source)
        constants = {n.value for n in self.walk()
                     if isinstance(n, ast.Constant) and isinstance(n.value, int)}
        self.assertNotIn(0x06, constants)   # the keyboard usage never appears

    def test_only_these_windows_calls_and_no_files_logging_or_network(self):
        imports = set()
        for node in self.walk():
            if isinstance(node, ast.Import):
                imports |= {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                imports.add((node.module or "").split(".")[0])
        self.assertEqual(imports, {"ctypes", ""})
        names = self.code_names()
        user32 = {n.attr for n in self.walk() if isinstance(n, ast.Attribute)
                  and isinstance(n.value, ast.Name) and n.value.id == "_user32"}
        self.assertEqual(user32, {"RegisterRawInputDevices", "GetRawInputData",
                                  "GetCursorPos", "GetWindowRect"})
        for forbidden in ("open", "print", "write", "SetWindowsHookExW", "SendInput"):
            self.assertNotIn(forbidden, names)

    def test_movement_fields_are_never_read(self):
        """Only usButtonFlags of the raw mouse record is read (lLastX/lLastY are only declared)."""
        read = {n.attr for n in self.walk()
                if isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Load)}
        self.assertIn("usButtonFlags", read)
        self.assertFalse(read & {"lLastX", "lLastY", "ulRawButtons", "usButtonData",
                                 "ulExtraInformation"})


if __name__ == "__main__":
    unittest.main()
