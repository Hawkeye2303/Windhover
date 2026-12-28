"""Linux' parts (system/linux/), with the X server's calls faked, so they run on every system."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import tests  # noqa: E402,F401  (adds src/ to sys.path)

from PySide6.QtCore import QObject, Signal  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from windhover.hotkeys.chat import chat_command_events  # noqa: E402
from windhover.hotkeys.clipboard import ClipboardBusy  # noqa: E402
from windhover.hotkeys.copy import item_copy_batches  # noqa: E402
from windhover.hotkeys.game_window import GameWindowMatcher  # noqa: E402
from windhover.hotkeys.manager import ACTIONS, HotkeyManager  # noqa: E402
from windhover.hotkeys.own_input import MOD_CONTROL, OWN_INPUT_MARKER  # noqa: E402
from windhover.system.linux import (clipboard, folders, game_log, game_windows, keys, login,  # noqa: E402
                                    mouse, path_of_building, processes)
from windhover.system.linux import x11  # noqa: E402

D, GAME = 68, ("Path of Exile 2", "steam_app_2694490")
SHIFTED = {ord(c): ord(c.lower()) for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"}


class FakeX(QObject):
    """x11.X11 without an X server: a key's code is its keysym's low byte."""
    key_pressed = Signal(int, int)
    left_pressed = Signal(int, int)
    any_pressed = Signal(int, bool, bool)
    wayland = False

    def __init__(self):
        super().__init__()
        self.calls: list = []
        self.taken: set = set()      # by other programs
        self.lacks: set = set()      # keysyms this keyboard hasn't
        self.down: set = set()
        self.open = {7: GAME, 8: ("Notes", "editor")}
        self.front = [7]
        self.copies = 0
        self.has_focus = 7
        self.text = b""

    def windows(self, name):
        return self.front if name == "_NET_ACTIVE_WINDOW" else list(self.open)

    def title_and_class(self, window):
        return self.open.get(window)

    def keycode(self, keysym):
        return 0 if keysym in self.lacks else SHIFTED.get(keysym, keysym) & 0xFF

    def has_keyboard(self, window):
        return self.has_focus == window

    def keysym(self, keycode):
        return keycode if keycode < 0x7F else 0xFF00 + keycode

    def grab(self, *key):
        self.calls.append(("grab", *key))
        return key not in self.taken

    def ungrab(self, *key):
        self.calls.append(("ungrab", *key))

    def send_key(self, keycode, down):
        self.calls.append(("key", keycode, down))

    def free_keyboard(self):
        self.calls.append(("keyboard free",))

    def is_down(self, *keysyms):
        return bool(self.down & set(keysyms))

    def flush(self): ...

    def read_events(self): ...

    def watch_left(self, on):
        self.calls.append(("left", on))
        return True

    def watch_all(self, on):
        self.calls.append(("all", on))
        return True

    def count_copies(self, on):
        self.calls.append(("count", on))

    def ask_for_text(self, seconds, clock):
        if self.text is TimeoutError:
            raise TimeoutError
        self.calls.append(("read",))
        return self.text

    def focus(self):
        return self.has_focus

    def set_focus(self, window):
        self.calls.append(("focus", window))


class FakeQtClipboard:
    ours = None

    def ownsClipboard(self):   # noqa: N802
        return self.ours is not None

    def setText(self, text):   # noqa: N802
        self.ours = text

    def text(self):
        return self.ours


class XTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        self.x = FakeX()


class KeyTests(XTest):
    def setUp(self):
        super().setUp()
        self.backend = keys.X11Backend(self.x)
        self.hits = []
        self.backend.listen(lambda *hit: self.hits.append(hit))
        self.backend.foreground_window()   # the manager asks right before each action

    def test_the_window_in_front(self):
        self.assertEqual(self.backend.foreground_window(), GAME)
        self.x.front = []
        self.assertIsNone(self.backend.foreground_window())
        self.assertTrue(self.backend.find_window(GAME[1], GAME[0]))
        self.assertFalse(self.backend.find_window("editor", GAME[0]))

    def test_the_key_is_up_before_the_game_gets_the_keyboard_back(self):
        """Wine asks which keys are down when the keyboard is free again: Ctrl+D walked right."""
        self.assertTrue(self.backend.register_hotkey(3, MOD_CONTROL | 0x4000, D))
        self.x.calls.clear()
        self.x.key_pressed.emit(ord("d"), x11.CONTROL)
        self.assertEqual(self.x.calls, [("key", ord("d"), False), ("keyboard free",)])
        self.assertEqual(self.hits, [(3, D, MOD_CONTROL)])

    def test_another_combination_of_the_key_is_no_hit(self):
        self.backend.register_hotkey(3, MOD_CONTROL, D)
        self.x.key_pressed.emit(ord("d"), x11.CONTROL | x11.ALT)
        self.backend.unregister_hotkey(3)
        self.x.key_pressed.emit(ord("d"), x11.CONTROL)
        self.assertEqual(self.hits, [])
        self.assertEqual(self.x.calls[1], ("key", ord("d"), False))   # never left held

    def test_a_key_another_program_has(self):
        self.x.taken = {(ord("d"), x11.CONTROL)}
        self.assertFalse(self.backend.register_hotkey(3, MOD_CONTROL, D))
        self.x.calls.clear()
        self.backend.unregister_hotkey(3)   # not ours: not let go either
        self.assertEqual(self.x.calls, [])

    def test_the_item_copy(self):
        press, release = item_copy_batches(ctrl_held=True, alt_held=False)
        self.assertEqual(self.backend.send_inputs(press), len(press))
        self.assertEqual(self.backend.send_inputs(release), len(release))
        sent = [c[1:] for c in self.x.calls]
        self.assertEqual(sent, [(0xE9, True), (ord("c"), True), (ord("c"), False), (0xE9, False)])

    def test_a_keyboard_without_one_of_the_copys_keys(self):
        self.x.lacks = {ord("c")}
        press, _ = item_copy_batches(ctrl_held=False, alt_held=False)
        self.assertEqual(self.backend.send_inputs(press), 0)
        self.assertEqual(self.x.calls, [])   # not half of it

    def test_typed_text_is_never_sent(self):
        """Its letters would be key presses in the game if the chat didn't open: not one key goes out,
        the Enter before them neither."""
        self.assertEqual(self.backend.send_inputs(chat_command_events("/hideout")), 0)
        self.assertFalse(ACTIONS["hideout"](self.backend, None))
        self.assertEqual(self.x.calls, [])

    def test_the_hideout_key_is_left_to_the_game(self):
        F5, F6 = 0xFFC2 & 0xFF, 0xFFC3 & 0xFF
        manager = HotkeyManager(self.backend, GameWindowMatcher(frozenset({GAME[0]}), frozenset({GAME[1]})),
                                {"hideout": "F5", "exchange": "F6"})
        manager.update_focus()
        taken = {c[1] for c in self.x.calls if c[0] == "grab"}
        self.assertEqual(taken, {F6})
        self.assertEqual(manager.error, "")
        self.x.calls.clear()
        self.x.key_pressed.emit(F5, 0)       # even if it came: no action
        self.assertEqual([c for c in self.x.calls if c[0] == "key" and c[2]], [])
        self.assertIn("Linux", manager.not_offered["hideout"])

    def test_only_linux_leaves_an_action_out(self):
        for name in ("windows", "macos"):
            source = Path(keys.__file__).parents[1] / name / "keys.py"
            self.assertNotIn("not_offered", source.read_text(encoding="utf-8"), name)
        self.assertEqual(set(keys.X11Backend.not_offered), {"hideout"})

    def test_nothing_is_sent_when_another_window_has_the_keyboard(self):
        press, release = item_copy_batches(ctrl_held=False, alt_held=False)
        self.x.has_focus = 8
        self.assertEqual(self.backend.send_inputs(press), 0)
        self.assertEqual(self.x.calls, [])
        self.backend.send_inputs(release)   # what we hold is always let go
        self.assertEqual(self.x.calls, [("key", 0xE9, False), ("key", 0xE3, False)])
        self.x.calls.clear()
        self.x.front = []
        self.backend.foreground_window()
        self.x.has_focus = 0
        self.assertEqual(self.backend.send_inputs(press), 0)

    def test_no_hotkeys_in_a_wayland_session(self):
        self.assertEqual(self.backend.hotkeys_off, "")
        self.x.wayland = True
        self.assertIn("X11", keys.X11Backend(self.x).hotkeys_off)

    def test_modifiers_held(self):
        self.x.down = {0xFFE4}   # the right Ctrl
        self.assertEqual(self.backend.modifiers_held(), (True, False))

    def test_key_codes_there_and_back(self):
        for vk in (*range(0x30, 0x3A), *range(0x41, 0x5B), *range(0x70, 0x88)):
            self.assertEqual(keys.vk_of(keys.keysym_of(vk), 1), vk)
        self.assertEqual(keys.vk_of(0x20, 65), -65)
        self.assertEqual(keys.vk_of(0xFFE4, 105), 0xA3)


class PressTests(XTest):
    """What closes the Ritual prices."""

    def test_only_while_open_and_our_own_keys_carry_the_mark(self):
        window, seen = keys.Presses(self.x), []
        window.open(seen.extend, None)
        self.x.any_pressed.emit(ord("w"), True, False)
        self.x.any_pressed.emit(ord("c"), True, True)
        self.x.any_pressed.emit(0, True, False)
        self.assertEqual(seen, [(ord("W"), True, 0), (ord("C"), True, OWN_INPUT_MARKER), None])
        window.close()
        window.close()
        self.x.any_pressed.emit(ord("w"), True, False)
        self.assertEqual(len(seen), 3)
        self.assertEqual(self.x.calls, [("all", True), ("all", False)])


class LayoutTests(XTest):
    """x11.X11.keycode and .keysym with several layouts: {key: its letter}."""
    US = {38: "a", 24: "q", 54: "c"}
    FR = {38: "q", 24: "a", 54: "c"}
    RU = {38: "\u0444", 54: "\u0441"}

    def setUp(self):
        super().setUp()
        x = self.x = x11.X11.__new__(x11.X11)
        QObject.__init__(x)
        self.active = 0
        layouts = (self.US, self.FR, self.RU)

        def symbol(code, layout, modifiers):
            letter = layouts[layout].get(code)
            return (0x6000000 if layout == 2 else 0) + ord(letter) if letter else 0
        x._layout = lambda: self.active
        x._symbol = symbol
        x._keycodes = lambda: range(8, 80)
        x.x = lambda name, keysym: {ord("c"): 54}.get(keysym, 0)   # XKeysymToKeycode: any layout

    def test_a_key_is_the_active_layouts(self):
        self.assertEqual(self.x.keycode(ord("a")), 38)
        self.active = 1
        self.assertEqual(self.x.keycode(ord("a")), 24)
        self.assertEqual(self.x.keysym(24), ord("a"))

    def test_the_copys_c_key_without_a_c_in_the_layout(self):
        self.active = 2
        self.assertEqual(self.x.keycode(ord("c")), 54)


class FocusTests(XTest):
    def test_a_window_inside_the_games_has_the_keyboard_too(self):
        x = self.x = x11.X11.__new__(x11.X11)
        QObject.__init__(x)
        parents = {70: 71, 71: 7, 7: 1000, 8: 1000, 1000: 0}

        def tree(name, window, root, parent, inside, count):
            parent._obj.value = parents[window]
            return 1
        x.x = tree
        for focus, has in ((7, True), (70, True), (8, False), (0, False), (1, False)):
            x.focus = lambda focus=focus: focus
            self.assertEqual(x.has_keyboard(7), has, focus)


class PictureTests(XTest):
    def test_only_8_bits_a_colour(self):
        import ctypes
        x = self.x = x11.X11.__new__(x11.X11)
        QObject.__init__(x)
        data = ctypes.create_string_buffer(b"BGRA" * 2, 8)
        image = x11._Image(width=2, height=1, data=ctypes.addressof(data), bytes_per_line=8,
                           bits_per_pixel=32, depth=24)
        x.root, x._late = 1, mock.Mock()
        x._calls = {"XDestroyImage": lambda image: 1}
        x.x = lambda name, *args: ctypes.pointer(image) if name == "XGetImage" else 1
        self.assertEqual(x.pixels(0, 0, 2, 1), b"BGRA" * 2)
        image.depth = 30
        with self.assertRaises(OSError):
            x.pixels(0, 0, 2, 1)


class RawTests(XTest):
    """x11.X11.raw: which raw events are passed on."""

    def setUp(self):
        super().setUp()
        x = self.x = x11.X11.__new__(x11.X11)
        QObject.__init__(x)
        x._left = x._all = False
        x._sent = []
        x._select = lambda: True
        x.pointer = lambda: (5, 6)
        x.x = lambda *args: None
        self.any, self.left = [], []
        x.any_pressed.connect(lambda *a: self.any.append(a))
        x.left_pressed.connect(lambda *a: self.left.append(a))

    def test_nothing_unasked(self):
        self.x.raw(x11._RAW_KEY_PRESS, 38)
        self.x.raw(x11._RAW_BUTTON_PRESS, 1)
        self.assertEqual((self.any, self.left), ([], []))

    def test_for_a_small_window_left_presses_only(self):
        self.x.watch_left(True)
        for button in (1, 3, 4):
            self.x.raw(x11._RAW_BUTTON_PRESS, button)
        self.x.raw(x11._RAW_KEY_PRESS, 38)
        self.assertEqual((self.any, self.left), ([], [(5, 6)]))

    def test_for_the_prices_keys_and_buttons_not_the_wheel(self):
        self.x.watch_all(True)
        for button in (3, 4, 5):
            self.x.raw(x11._RAW_BUTTON_PRESS, button)
        self.x.send_key(38, True)
        self.x.raw(x11._RAW_KEY_PRESS, 38)        # ours
        self.x.raw(x11._RAW_KEY_RELEASE, 38)      # the player's
        self.x.raw(x11._RAW_KEY_PRESS, 38)
        self.assertEqual(self.any, [(0, True, False), (38, True, True), (38, False, False),
                                    (38, True, False)])
        self.assertEqual(self.left, [])


class ClipboardTests(XTest):
    def setUp(self):
        super().setUp()
        self.board = clipboard.X11Clipboard(self.x, FakeQtClipboard())

    def test_listens_only_from_the_first_question_to_the_read(self):
        self.assertEqual(self.x.calls, [])
        self.assertEqual(self.board.sequence_number(), 0)
        self.x.copies = 1
        self.assertEqual(self.board.sequence_number(), 1)
        self.x.text = "Köder\0rest".encode()
        self.assertEqual(self.board.read_text(), "Köder")
        self.assertEqual(self.x.calls, [("count", True), ("read",), ("count", False)])
        self.assertFalse(self.board.listening)

    def test_stops_by_itself_when_nothing_is_copied(self):
        self.board.sequence_number()
        self.board._end.timeout.emit()
        self.assertEqual(self.x.calls, [("count", True), ("count", False)])

    def test_no_answer_is_busy_and_no_text_is_none(self):
        self.x.text = TimeoutError
        with self.assertRaises(ClipboardBusy):
            self.board.read_text()
        self.x.text = None
        self.assertIsNone(self.board.read_text())

    def test_write(self):
        """And our own text is read back without asking the X server: that would be ourselves."""
        self.assertTrue(self.board.write_text("ä"))
        self.x.text = TimeoutError
        self.assertEqual(self.board.read_text(), "ä")
        self.assertNotIn(("read",), self.x.calls)


class MouseTests(XTest):
    def test_only_presses_outside_our_windows_and_only_while_it_runs(self):
        seen = []
        monitor = mouse.PressMonitor(lambda: seen.append(1), self.x, lambda: [(10, 10, 5, 5)])
        self.assertTrue(monitor.start() and monitor.start())
        self.x.left_pressed.emit(12, 14)
        self.assertEqual(seen, [])
        self.x.left_pressed.emit(15, 14)
        self.assertEqual(seen, [1])
        monitor.stop()
        self.x.left_pressed.emit(0, 0)
        self.assertEqual(seen, [1])
        self.assertEqual(self.x.calls, [("left", True), ("left", False)])


class WindowTests(XTest):
    def test_offscreen_nothing_is_changed(self):
        window = QWidget()
        self.addCleanup(window.deleteLater)
        flags = window.windowFlags()
        game_windows.over_the_game(window)
        self.assertEqual(window.windowFlags(), flags)

    def test_the_players_own_choice_of_platform_wins(self):
        environ = {}
        game_windows.prepare(environ)
        self.assertEqual(environ, {"QT_QPA_PLATFORM": "xcb"})
        environ = {"QT_QPA_PLATFORM": "offscreen"}
        game_windows.prepare(environ)
        self.assertEqual(environ, {"QT_QPA_PLATFORM": "offscreen"})

    def test_the_keyboard_goes_back_to_the_game(self):
        window = QWidget()
        self.addCleanup(window.deleteLater)
        window.installEventFilter(game_windows._KeyboardBack(window, self.x))
        window.show()
        window.hide()
        self.assertEqual(self.x.calls, [])           # it never had it
        window.show()
        self.x.has_focus = int(window.winId())       # the player typed into it
        window.hide()
        self.assertEqual(self.x.calls, [("focus", 7)])


class PlaceTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve()

    def test_each_steam_once(self):
        real = self.home / ".local/share/Steam"
        flatpak = self.home / ".var/app/com.valvesoftware.Steam/.local/share/Steam"
        for steam in (real, flatpak):
            (steam / "steamapps").mkdir(parents=True)
        (self.home / ".steam").mkdir()
        try:
            (self.home / ".steam/root").symlink_to(real, target_is_directory=True)
        except OSError:
            self.skipTest("no links here")
        self.assertEqual(game_log.steam_roots(self.home), [real, flatpak])

    def test_start_at_login(self):
        entries = login.Autostart(self.home / "autostart", flatpak="")
        self.assertEqual(entries.values(), {})
        command = '"/a b/100%/python" -m windhover'
        entries.set("Windhover", command)
        self.assertEqual(entries.values(), {"Windhover": command})
        text = (self.home / "autostart/windhover.desktop").read_text(encoding="utf-8")
        self.assertIn('\nExec="/a b/100%%/python" -m windhover\n', text)
        entries.delete("Windhover")
        entries.delete("Windhover")
        self.assertEqual(entries.values(), {})

    def test_the_flatpak_is_started_as_one(self):
        entries = login.Autostart(self.home, flatpak="x.y.Z")
        entries.set("Windhover", '"/usr/bin/python3" -m windhover')
        self.assertEqual(entries.values(), {"Windhover": '"/usr/bin/python3" -m windhover'})
        self.assertIn("\nExec=flatpak run x.y.Z\n",
                      (self.home / "windhover.desktop").read_text(encoding="utf-8"))

    def test_data_folder(self):
        self.assertEqual(folders.app_data({"XDG_DATA_HOME": "/data"}), Path("/data"))
        self.assertEqual(folders.app_data({}), Path.home() / ".local" / "share")

    def test_lua_library(self):
        there = Path("/b/libluajit-5.1.so.2")   # made up: a Windows path has a ":" of its own
        with mock.patch.object(path_of_building.Path, "is_file", lambda path: path == there):
            self.assertEqual(path_of_building.lua_library({"LD_LIBRARY_PATH": "/none:/b"}), str(there))
        self.assertEqual(path_of_building.lua_library({"WINDHOVER_LUAJIT": "/x/lua.so"}), "/x/lua.so")


    def test_the_usual_builds_folder_before_it_exists(self):
        data = self.home / ".var/app/community.pathofbuilding.PathOfBuilding/data"
        usual = data / "RustyPathOfBuilding2/userdata/Path of Building (PoE2)/Builds"
        other = data / "Path of Building (PoE2)/Builds"
        with mock.patch.object(path_of_building.Path, "home", return_value=self.home):
            self.assertEqual(path_of_building.builds_folder(), usual)
            other.mkdir(parents=True)
            self.assertEqual(path_of_building.builds_folder(), other)
            usual.mkdir(parents=True)
            self.assertEqual(path_of_building.builds_folder(), usual)


class ProcessTests(unittest.TestCase):
    def test_a_job_ends_its_helpers(self):
        job = processes.KillOnCloseJob()
        proc = processes.start_quietly([sys.executable, "-c", "input()"], stdin=subprocess.PIPE)
        self.addCleanup(proc.stdin.close)
        self.addCleanup(proc.kill)
        self.assertTrue(job.add(proc))
        self.assertEqual(job.active(), 1)
        job.close()
        self.assertNotEqual(proc.wait(timeout=10), 0)
        self.assertEqual(job.active(), 0)

    @unittest.skipUnless(sys.platform == "linux", "Linux' /proc")
    def test_a_threads_processor_time(self):
        import threading
        self.assertGreaterEqual(processes.thread_cpu_seconds(threading.get_native_id()), 0.0)
        self.assertIsNone(processes.thread_cpu_seconds(-1))


if __name__ == "__main__":
    unittest.main()
