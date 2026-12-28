"""The macOS hotkey backend (hotkeys/macos.py) with macOS itself faked, so it runs anywhere:
which keys are sent for a copy and a chat command, and the hotkeys themselves."""
import ast
import unittest
from pathlib import Path

import tests  # noqa: F401  (adds src/ to sys.path)
from windhover.system.macos import keys as macos
from windhover.hotkeys.chat import chat_command_events
from windhover.hotkeys.copy import item_copy_batches
from windhover.hotkeys.game_window import GameWindowMatcher
from windhover.system.macos.keys import (ANY_APP, CHOSEN_APPS, FLAG_CONTROL, FLAG_OPTION, KEYCODES,
                                     NO_APP, NOT_ALLOWED, NOT_CHOSEN, TEXT_KEYCODE, MacBackend, Stroke,
                                     carbon_modifiers, to_strokes)
from windhover.hotkeys.manager import (MOD_ALT, MOD_CONTROL, MOD_NOREPEAT, MOD_SHIFT, HotkeyManager,
                                       parse_hotkey)

SRC = Path(tests.__file__).resolve().parents[1] / "src" / "windhover"
GAME = "com.GGG.PathOfExile2"
CONTROL, OPTION, C, ENTER = 59, 58, 8, 36
LEFT_CONTROL, LEFT_OPTION = FLAG_CONTROL | 0x01, FLAG_OPTION | 0x20


class FakeApi:
    """MacApi's methods, without macOS."""

    def __init__(self):
        self.front: str | None = GAME
        self.ours_has_keyboard = False
        self.open_apps = {GAME}
        self.access = ANY_APP
        self.pid = 4242
        self.asked = 0
        self.held = 0
        self.posted: list[Stroke] = []
        self.posted_to: list[int] = []
        self.registered: dict[int, tuple[int, int]] = {}
        self.refuse = False
        self.pressed = None

    def frontmost_app(self):
        return self.front

    def we_have_the_keyboard(self):
        return self.ours_has_keyboard

    def app_open(self, bundle_id):
        return bundle_id in self.open_apps

    def key_access(self):
        return self.access

    def frontmost_pid(self):
        return self.pid

    def ask_to_post(self):
        self.asked += 1

    def flags(self):
        return self.held

    def post(self, stroke, pid=0):
        self.posted.append(stroke)
        self.posted_to.append(pid)
        return True

    def listen(self, pressed):
        self.pressed = pressed
        return True

    def stop_listening(self):
        self.pressed = None

    def register(self, hotkey_id, keycode, modifiers):
        if self.refuse:
            return None
        self.registered[hotkey_id] = (keycode, modifiers)
        return hotkey_id

    def unregister(self, ref):
        del self.registered[ref]


def keys(strokes):
    return [(s.keycode, s.down, s.flags) for s in strokes]


class StrokeTests(unittest.TestCase):
    """to_strokes: the package's key events as macOS gets them."""

    def test_a_copy_while_ctrl_is_held_adds_option_only(self):
        """Ctrl+D held: Option goes down and up around C, and C carries both."""
        press, release = item_copy_batches(ctrl_held=True, alt_held=False)
        self.assertEqual(keys(to_strokes(press, (True, False))),
                         [(OPTION, True, LEFT_CONTROL | LEFT_OPTION),
                          (C, True, LEFT_CONTROL | LEFT_OPTION),
                          (C, False, LEFT_CONTROL | LEFT_OPTION)])
        self.assertEqual(keys(to_strokes(release, (True, True))), [(OPTION, False, LEFT_CONTROL)])

    def test_a_quick_tap_gets_both_modifiers(self):
        press, release = item_copy_batches(ctrl_held=False, alt_held=False)
        self.assertEqual(keys(to_strokes(press)),
                         [(CONTROL, True, LEFT_CONTROL),
                          (OPTION, True, LEFT_CONTROL | LEFT_OPTION),
                          (C, True, LEFT_CONTROL | LEFT_OPTION),
                          (C, False, LEFT_CONTROL | LEFT_OPTION)])
        self.assertEqual(keys(to_strokes(release, (True, True))),
                         [(OPTION, False, LEFT_CONTROL), (CONTROL, False, 0)])

    def test_the_game_gets_time_to_see_a_key_held(self):
        press, _ = item_copy_batches(ctrl_held=True, alt_held=False)
        self.assertEqual([s.wait for s in to_strokes(press, (True, False))],
                         [macos.SETTLE_SECONDS, macos.HOLD_SECONDS, 0.0])

    def test_a_chat_command_carries_text_and_no_modifier(self):
        """Its characters use a code no key has, so they can't be a game keybind."""
        strokes = to_strokes(chat_command_events("/hideout"), (True, True))
        self.assertEqual({s.flags for s in strokes}, {0})
        self.assertEqual([s.keycode for s in strokes if not s.text], [ENTER] * 4)
        typed = [s for s in strokes if s.text]
        self.assertEqual("".join(s.text for s in typed if s.down), "/hideout")
        self.assertEqual({s.keycode for s in typed}, {TEXT_KEYCODE})
        self.assertNotIn(TEXT_KEYCODE, KEYCODES.values())

    def test_every_key_a_hotkey_can_have_is_known(self):
        for text in [*(f"F{n}" for n in range(1, 21)), *"ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"]:
            self.assertIn(parse_hotkey(text).vk, KEYCODES, text)
        self.assertEqual(len(set(KEYCODES.values())), len(KEYCODES))

    def test_modifiers_as_register_event_hot_key_wants_them(self):
        self.assertEqual(carbon_modifiers(MOD_CONTROL | MOD_ALT), 0x1800)
        self.assertEqual(carbon_modifiers(MOD_SHIFT), 0x0200)


class MacBackendTests(unittest.TestCase):
    def setUp(self):
        self.api = FakeApi()
        self.pauses = []
        self.backend = MacBackend(self.api, pause=self.pauses.append)

    def manager(self, bindings=None, **more):
        manager = HotkeyManager(self.backend, GameWindowMatcher.from_file(),
                                bindings or {"price_check": "Ctrl+D", "hideout": "F5"}, **more)
        self.backend.clipboard_sequence = lambda: 41
        self.backend.listen(manager.on_hotkey)
        return manager

    def test_the_game_is_known_by_its_bundle_id(self):
        manager = self.manager()
        manager.update_focus()
        self.assertTrue(manager.game_focused)
        self.assertTrue(manager.game_window_open())
        self.api.front, self.api.open_apps = "com.apple.Safari", set()
        manager.update_focus()
        self.assertFalse(manager.game_focused)
        self.assertFalse(manager.game_window_open())
        self.api.front = None
        self.assertIsNone(self.backend.foreground_window())

    def test_typing_in_our_own_window_is_not_the_game(self):
        """A click into a number field gives our window the keys while the game's app stays in
        front: a copy sent then would be typed into the field."""
        self.api.ours_has_keyboard = True
        manager = self.manager()
        manager.update_focus()
        self.assertFalse(manager.game_focused)
        self.assertEqual(self.api.registered, {})

    def test_hotkeys_exist_only_while_the_game_is_in_front(self):
        manager = self.manager()
        self.assertEqual(self.api.registered, {})
        manager.update_focus()
        self.assertEqual(sorted(self.api.registered.values()), [(2, 0x1000), (96, 0)])
        self.api.front = "com.apple.finder"
        manager.update_focus()
        self.assertEqual(self.api.registered, {})

    def test_a_press_copies_once(self):
        done = []
        manager = self.manager(on_action=lambda action, result: done.append((action, result.error)))
        manager.update_focus()
        self.api.held = FLAG_CONTROL
        price_check = next(i for i, (code, _) in self.api.registered.items() if code == 2)
        self.api.pressed(price_check)
        self.assertEqual(done, [("price_check", "")])
        self.assertEqual([s.keycode for s in self.api.posted], [OPTION, C, C, OPTION])
        self.assertEqual(set(self.api.posted_to), {0})      # as if typed on the keyboard
        self.api.pressed(price_check)                       # too soon: once per second
        self.assertEqual(len(self.api.posted), 4)

    def test_a_press_after_the_game_lost_the_front_sends_nothing(self):
        manager = self.manager()
        manager.update_focus()
        self.api.front = "com.apple.finder"
        for hotkey_id in list(self.api.registered):
            self.api.pressed(hotkey_id)
        self.assertEqual(self.api.posted, [])

    def test_without_the_permission_nothing_is_sent_and_macos_asks_once(self):
        self.api.access = NO_APP
        results = []
        manager = self.manager({"price_check": "Ctrl+D"}, clock=iter(range(0, 100, 10)).__next__,
                               on_action=lambda _action, result: results.append(result.error))
        manager.update_focus()
        self.assertEqual(self.api.asked, 0)                 # never before a press needs it
        self.api.pressed(1)
        self.api.pressed(1)
        self.assertEqual(self.api.posted, [])
        self.assertEqual(self.api.asked, 1)
        self.assertEqual(results, [NOT_ALLOWED, NOT_ALLOWED])

    def test_allowed_for_chosen_apps_the_keys_go_to_the_game_alone(self):
        """macOS 27.3's "Choose Apps": keys sent as if typed are dropped, even for a chosen
        app in front; those sent to its process arrive."""
        self.api.access, self.api.held = CHOSEN_APPS, FLAG_CONTROL
        results = []
        manager = self.manager({"price_check": "Ctrl+D"},
                               on_action=lambda _action, result: results.append(result.error))
        manager.update_focus()
        self.api.pressed(1)
        self.assertEqual(results, [""])
        self.assertEqual([s.keycode for s in self.api.posted], [OPTION, C, C, OPTION])
        self.assertEqual(set(self.api.posted_to), {4242})
        self.assertEqual(self.api.asked, 0)

    def test_a_copy_that_brought_nothing_may_be_the_wrong_chosen_app(self):
        hints = []
        for self.api.access in (ANY_APP, CHOSEN_APPS):
            hints.append(self.backend.nothing_copied_hint())
        self.assertEqual(hints, ["", NOT_CHOSEN])
        self.assertIn("Path of Exile 2", NOT_CHOSEN)

    def test_chosen_apps_but_nothing_in_front_sends_nothing(self):
        self.api.access, self.api.pid = CHOSEN_APPS, 0
        self.assertEqual(self.backend.send_inputs(chat_command_events("/hideout")), 0)
        self.assertEqual(self.api.posted, [])

    def test_a_key_macos_refuses_or_doesnt_have(self):
        self.assertFalse(self.backend.register_hotkey(1, 0, parse_hotkey("F21").vk))
        self.api.refuse = True
        self.assertFalse(self.backend.register_hotkey(1, 0, parse_hotkey("F5").vk))
        self.backend.unregister_hotkey(1)                   # nothing to release

    def test_registering_again_releases_the_old_key(self):
        self.assertTrue(self.backend.register_hotkey(1, MOD_NOREPEAT, parse_hotkey("F5").vk))
        self.assertTrue(self.backend.register_hotkey(1, MOD_NOREPEAT, parse_hotkey("F6").vk))
        self.assertEqual(self.api.registered, {1: (97, 0)})

    def test_listening_stops(self):
        self.backend.listen(lambda *_: None)
        self.backend.listen(None)
        self.assertIsNone(self.api.pressed)
        self.api.listen = lambda pressed: False
        with self.assertRaises(OSError):
            self.backend.listen(lambda *_: None)

    def test_loot_modes_key_is_never_registered(self):
        """macOS would hand our own copy's C back to us, as Windows does."""
        manager = self.manager(optional={"loot_copy": "Ctrl+Alt+C"})
        manager.update_focus()
        self.assertFalse(manager.set_enabled("loot_copy", True))
        self.assertNotIn(C, [code for code, _ in self.api.registered.values()])


class MacRulesTests(unittest.TestCase):
    """docs/rules.md on macOS: checked in the source, like tests/test_hotkeys.py's."""

    @staticmethod
    def code_strings(path):
        """The names and strings a module uses, its docstrings left out."""
        tree = ast.parse(path.read_text(encoding="utf-8"))
        docs = {id(node.value) for node in ast.walk(tree) if isinstance(node, ast.Expr)}
        return ({n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
                | {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant)
                   and isinstance(n.value, str) and id(n) not in docs})

    def test_each_call_only_where_it_belongs(self):
        places = {"CGEventPost": "system/macos/keys.py", "CGEventPostToPid": "system/macos/keys.py",
                  "RegisterEventHotKey": "system/macos/keys.py",
                  "NSPasteboard": "system/macos/clipboard.py",
                  "generalPasteboard": "system/macos/clipboard.py",
                  "addGlobalMonitorForEventsMatchingMask:handler:": "system/macos/mouse.py"}
        for path in SRC.rglob("*.py"):
            used = self.code_strings(path)
            for call, home in places.items():
                if path != SRC / home:
                    self.assertNotIn(call, used, path)

    def test_no_event_tap_no_screen_no_window_titles(self):
        for path in SRC.rglob("*.py"):
            for word in ("CGEventTapCreate", "CGWindowListCreateImage",
                         "CGWindowListCopyWindowInfo", "AXUIElementCreateApplication"):
                self.assertNotIn(word, self.code_strings(path), path)


if __name__ == "__main__":
    unittest.main()
