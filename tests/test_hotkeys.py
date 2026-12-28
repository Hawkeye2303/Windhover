"""Hotkeys: registration only while PoE2 is in front, one fixed action per press, and isolation."""
import ast
import sys
import unittest
from pathlib import Path

import tests  # noqa: F401  (adds src/ to sys.path)
from windhover.hotkeys.bindings import TOOL_KEYS, check_binding
from windhover.hotkeys.chat import (
    KEYEVENTF_KEYUP, KEYEVENTF_UNICODE, VK_RETURN, KeyEvent, chat_command_events,
)
from windhover.hotkeys.clipboard import ClipboardBusy, ClipboardWait, CopyStarted
from windhover.hotkeys.copy import (
    SCAN_C, SCAN_CONTROL, SCAN_MENU, VK_C, VK_CONTROL, VK_MENU, item_copy_batches,
    item_copy_events,
)
from windhover.hotkeys.game_window import GameWindowMatcher
from windhover.hotkeys.manager import (
    ACTIONS, MOD_ALT, MOD_CONTROL, MOD_NOREPEAT, MOD_SHIFT, HotkeyManager,
    copy_item, parse_hotkey,
)

GAME = ("Path of Exile 2", "POEWindowClass")
OTHER = ("Notes - Editor", "Notepad")
F5 = 0x74
SRC = Path(tests.__file__).resolve().parents[1] / "src" / "windhover"


_MOD_OF_VK = {VK_CONTROL: MOD_CONTROL, VK_MENU: MOD_ALT, 0x10: MOD_SHIFT}


class FakeBackend:
    """Windows stand-in. A 'C' key-down that reaches the game acts like the game's copy: if
    an item is 'hovered', the clipboard gets its text and the sequence number goes up.

    Key events go the way Windows sends them (v0.51.7, `deliver`): the keyboard hook first
    (a FakeHook, if one is attached), then RegisterHotKey, which takes **injected keys too**
    and keeps them from every window (it posts a WM_HOTKEY to us instead: `posted`), and
    only then the game (`game_keys`). `held` is what the user holds during a `press`."""

    def __init__(self):
        self.window = OTHER
        self.registered: dict[int, tuple[int, int]] = {}
        self.hook = None             # a FakeHook, when the test has one
        self.held: int | None = None
        """MOD_* flags the user holds right now. None: the test doesn't model the keyboard
        (it calls the manager directly): `modifiers_held` can't tell, so copy_item keeps the
        hotkey's own modifiers as held, and the game copies on any C. An int (during
        `press`, or set by a test): the real state; the game then copies only on Ctrl+C or
        Ctrl+Alt+C, as the real game does (a bare C copies nothing, v0.76.12)."""
        self.posted: list[tuple[int, int, int]] = []   # WM_HOTKEY (id, vk, modifiers)
        self.hits: list[str] = []    # the hook's "hit <action>" lines
        self.game_keys: list[tuple[int, int]] = []     # key-downs the game got (mods, vk)
        self.refuse = False
        self.sent: list[list[KeyEvent]] = []
        self.hovered: str | None = None
        self.clipboard: str | None = "user's own text"
        self.sequence = 41
        self.reads = 0
        self.busy = 0          # the next N reads find the clipboard open elsewhere
        self.game_running = False   # the PoE2 window open behind other windows
        self.send_result: int | None = None   # SendInput's answer (None: all events sent)
        self.pauses: list[float] = []   # the copy's waits before its release (1.0.0.41)

    def foreground_window(self):
        return self.window

    def find_window(self, window_class, title):
        return (title, window_class) == GAME and (self.game_running or self.window == GAME)

    def register_hotkey(self, hotkey_id, modifiers, vk):
        if self.refuse:
            return False
        self.registered[hotkey_id] = (modifiers, vk)
        return True

    def unregister_hotkey(self, hotkey_id):
        del self.registered[hotkey_id]

    def send_inputs(self, events):
        """Our SendInput: every event is injected (and carries our marker)."""
        self.sent.append(list(events))
        injected = 0
        for e in events:
            down = not e.flags & KEYEVENTF_KEYUP
            if e.vk in _MOD_OF_VK:
                flag = _MOD_OF_VK[e.vk]
                injected = injected | flag if down else injected & ~flag
                continue
            if e.flags & KEYEVENTF_UNICODE:
                continue   # VK_PACKET: no hotkey can name it, the game types it
            self.deliver(e.vk, down, True, (self.held or 0) | injected)
        return self.send_result if self.send_result is not None else len(events)

    def pause(self, seconds):
        """The copy's wait before it lets go of the modifiers it pressed: recorded, not
        slept (1.0.0.41)."""
        self.pauses.append(seconds)

    def modifiers_held(self):
        """(Ctrl, Alt) held right now, or None when the test doesn't model the keyboard."""
        if self.held is None:
            return None
        return bool(self.held & MOD_CONTROL), bool(self.held & MOD_ALT)

    def deliver(self, vk, down, injected, mods):
        """One key event, in Windows' order: hook, RegisterHotKey, the game."""
        matcher = getattr(self.hook, "matcher", None)
        if matcher is not None:
            swallow, action = matcher.decide(vk, down, injected, lambda: mods)
            if swallow:
                if action:
                    self.hits.append(action)
                return
        if not down:
            return
        for hotkey_id, (m, v) in sorted(self.registered.items()):
            if v == vk and m & ~MOD_NOREPEAT == mods:
                self.posted.append((hotkey_id, vk, mods))   # the game never sees it
                return
        self.game_keys.append((mods, vk))
        if vk == VK_C and self.hovered and (self.held is None or mods & MOD_CONTROL):
            self.clipboard, self.sequence = self.hovered, self.sequence + 1

    def press(self, manager, text):
        """The user presses `text` on the real keyboard (down, the app's turn, up); returns
        [(action or hotkey id, ran)] for every hook hit and WM_HOTKEY the app handled."""
        key = parse_hotkey(text)
        self.held = key.modifiers
        try:
            self.deliver(key.vk, True, False, key.modifiers)
            ran = self.pump(manager)
            self.deliver(key.vk, False, False, key.modifiers)
            return ran + self.pump(manager)
        finally:
            self.held = None

    def pump(self, manager):
        """The app's message loop: the hook's hits, then the WM_HOTKEYs Windows posted (each
        may send keys again, which may post more)."""
        ran = []
        while self.hits or self.posted:
            if self.hits:
                action = self.hits.pop(0)
                ran.append((action, manager.on_hook_hit(action)))
            else:
                hotkey_id, vk, mods = self.posted.pop(0)
                ran.append((hotkey_id, manager.on_hotkey(hotkey_id, vk, mods)))
        return ran


    def clipboard_sequence(self):
        return self.sequence

    def read_clipboard_text(self):
        if self.busy:
            self.busy -= 1
            raise ClipboardBusy()
        self.reads += 1
        return self.clipboard


class FakeHook:
    """The keyboard hook helper's stand-in: the real HotkeyMatcher, made from the keys the
    manager hands it through the real protocol line (a new matcher only when the line
    changes, as the helper does), wired into FakeBackend.deliver."""

    def __init__(self, backend=None):
        self.keys: list = []
        self.matcher = None
        self._line = None
        self.starts = 0
        if backend is not None:
            backend.hook = self

    def set_keys(self, keys):
        from windhover.system.windows.keyboard_hook import HotkeyMatcher, format_on, parse_on
        self.keys.append(keys)
        line = format_on(keys) if keys else "off"
        if line != self._line:
            self._line = line
            self.matcher = HotkeyMatcher(parse_on(line)) if keys else None

    def start(self):
        self.starts += 1

    def close(self):
        pass


class LootKeyTests(unittest.TestCase):
    """v0.51.0: loot mode's Ctrl+Alt+C is an optional key, active only while enabled;
    outside loot mode nothing of this tool takes Ctrl+Alt+C (the game alone gets it).
    v0.51.7: it is never registered with Windows, only caught by the keyboard hook."""

    def setUp(self):
        from windhover.hotkeys.manager import LOOT_KEY
        self.backend = FakeBackend()
        self.hook = FakeHook(self.backend)
        self.now = 100.0
        self.actions = []
        self.manager = HotkeyManager(
            self.backend, GameWindowMatcher(frozenset({GAME[0]}), frozenset({GAME[1]})),
            {"hideout": "F5", "price_check": "Ctrl+Alt+D"}, clock=lambda: self.now,
            on_action=lambda a, r: self.actions.append((a, r)), hook=self.hook,
            optional={"loot_copy": LOOT_KEY})
        self.loot_id = next(i for i, (a, _) in self.manager._hotkeys.items() if a == "loot_copy")

    def ctrl_alt_c(self):
        return (MOD_CONTROL | MOD_ALT, ord("C"))

    def registered(self):
        return [(m & ~MOD_NOREPEAT, v) for m, v in self.backend.registered.values()]

    def test_ids_of_the_other_keys_do_not_move(self):
        ids = {a: i for i, (a, _) in self.manager._hotkeys.items()}
        self.assertEqual(ids, {"hideout": 1, "price_check": 2, "loot_copy": 3})

    def test_never_registered_hooked_only_while_enabled(self):
        self.backend.window = GAME
        self.manager.update_focus()
        self.assertNotIn(self.ctrl_alt_c(), self.registered())
        self.assertNotIn("loot_copy", self.manager.hook_keys())
        self.assertFalse(self.manager.on_hotkey(self.loot_id, ord("C"), MOD_CONTROL | MOD_ALT))
        self.assertEqual(self.backend.sent, [])
        self.assertTrue(self.manager.set_enabled("loot_copy", True))
        self.assertNotIn(self.ctrl_alt_c(), self.registered())     # Windows never has it
        self.assertEqual(self.manager.hook_keys()["loot_copy"], self.ctrl_alt_c())
        self.assertEqual(self.hook.keys[-1]["loot_copy"], self.ctrl_alt_c())
        # a WM_HOTKEY can't run it either (none can come: it isn't registered)
        self.assertFalse(self.manager.on_hotkey(self.loot_id, ord("C"), MOD_CONTROL | MOD_ALT))
        self.manager.set_enabled("loot_copy", False)
        self.assertNotIn("loot_copy", self.manager.hook_keys())
        self.assertNotIn("loot_copy", self.hook.keys[-1])

    def test_enabled_away_from_the_game_hooked_when_it_comes_back(self):
        self.manager.set_enabled("loot_copy", True)
        self.assertEqual(self.backend.registered, {})     # nothing outside the game
        self.assertEqual(self.manager.hook_keys(), {})
        self.backend.window = GAME
        self.manager.update_focus()
        self.assertIn("loot_copy", self.manager.hook_keys())
        self.assertNotIn(self.loot_id, self.backend.registered)
        self.backend.window = OTHER
        self.manager.update_focus()
        self.assertEqual(self.backend.registered, {})
        self.assertIsNone(self.hook.keys[-1])

    def test_without_the_keyboard_hook_the_key_stays_off(self):
        """Registering it with Windows instead would catch our own copy: it isn't done."""
        from windhover.hotkeys.manager import LOOT_KEY
        manager = HotkeyManager(
            self.backend, GameWindowMatcher(frozenset({GAME[0]}), frozenset({GAME[1]})),
            {"price_check": "Ctrl+Alt+D"}, clock=lambda: self.now,
            optional={"loot_copy": LOOT_KEY})
        self.backend.window = GAME
        manager.update_focus()
        self.assertFalse(manager.set_enabled("loot_copy", True))
        self.assertFalse(manager.enabled("loot_copy"))
        self.assertNotIn(self.ctrl_alt_c(), self.registered())
        self.assertNotIn("loot_copy", manager.hook_keys())

    def test_a_press_sends_one_copy_only_c_since_ctrl_alt_are_held(self):
        from windhover.hotkeys.copy import item_copy_events
        self.backend.window = GAME
        self.manager.update_focus()
        self.manager.set_enabled("loot_copy", True)
        self.backend.hovered = "Rarity: Currency\nChaos Orb\n"
        self.assertEqual(self.backend.press(self.manager, "Ctrl+Alt+C"), [("loot_copy", True)])
        self.assertEqual(self.backend.sent, [item_copy_events(ctrl_held=True, alt_held=True)])
        self.assertEqual(len(self.backend.sent[0]), 2)     # C down, C up
        # the user's own C was swallowed; the game got exactly our one copy
        self.assertEqual(self.backend.game_keys, [self.ctrl_alt_c()])
        self.assertEqual(self.backend.clipboard, "Rarity: Currency\nChaos Orb\n")
        self.assertEqual(self.actions[0][0], "loot_copy")
        self.assertEqual(self.backend.reads, 0)             # the app's waiter reads once
        self.now += 0.5
        self.assertEqual(self.backend.press(self.manager, "Ctrl+Alt+C"), [("loot_copy", False)])
        self.assertEqual(len(self.backend.sent), 1)         # the 1 s guard
        self.assertEqual(len(self.backend.game_keys), 1)    # and the user's C still swallowed

    def test_only_optional_keys_can_be_enabled(self):
        with self.assertRaises(ValueError):
            self.manager.set_enabled("price_check", True)


DEFAULT_KEYS = {"hideout": "F5", "price_check": "Ctrl+D", "build_compare": "Ctrl+Alt+B",
                "toggle_overlay": "Ctrl+Alt+O", "regex_picker": "Ctrl+Alt+R",
                "exchange": "Ctrl+Alt+E"}


class OwnKeystrokeTests(unittest.TestCase):
    """v0.51.7 (the maintainer's bug report of 2026-12-09): with loot mode on, Ctrl+Alt+D and
    Ctrl+Alt+C both said "Nothing copied". RegisterHotKey also takes injected keys, and loot
    mode had registered Ctrl+Alt+C, so the C of our own copy came back to us as a WM_HOTKEY
    and never reached the game. Our own keystrokes must never trigger any of our hotkeys."""

    def manager(self, bindings=None, loot=True, hook=True):
        from windhover.hotkeys.manager import LOOT_KEY
        self.now = 100.0
        self.backend = FakeBackend()
        self.actions = []
        manager = HotkeyManager(
            self.backend, GameWindowMatcher(frozenset({GAME[0]}), frozenset({GAME[1]})),
            dict(bindings or DEFAULT_KEYS), clock=lambda: self.now,
            on_action=lambda a, r: self.actions.append(a),
            hook=FakeHook(self.backend) if hook else None, optional={"loot_copy": LOOT_KEY})
        self.backend.window = GAME
        manager.update_focus()
        if loot:
            self.assertTrue(manager.set_enabled("loot_copy", True))
        return manager

    def test_price_check_and_build_comparison_copy_the_same_with_loot_mode_on_or_off(self):
        ctrl_alt_c = (MOD_CONTROL | MOD_ALT, VK_C)
        for loot in (False, True):
            manager = self.manager(loot=loot)
            for key, action in (("Ctrl+D", "price_check"), ("Ctrl+Alt+B", "build_compare")):
                with self.subTest(loot=loot, key=key):
                    self.now += 2
                    self.backend.game_keys.clear()
                    self.backend.hovered = f"item for {key}"
                    self.assertEqual(self.backend.press(manager, key), [(action, True)])
                    # the game got our one Ctrl+Alt+C and nothing of the hotkey itself
                    self.assertEqual(self.backend.game_keys, [ctrl_alt_c])
                    self.assertEqual(self.backend.clipboard, f"item for {key}")
                    self.assertEqual(self.backend.posted, [])
            self.assertEqual(self.actions, ["price_check", "build_compare"])

    def test_the_loot_key_copies_once_in_game(self):
        manager = self.manager()
        self.backend.hovered = "Rarity: Unique\nThe Item\n"
        self.assertEqual(self.backend.press(manager, "Ctrl+Alt+C"), [("loot_copy", True)])
        self.assertEqual(self.backend.game_keys, [(MOD_CONTROL | MOD_ALT, VK_C)])
        self.assertEqual(self.actions, ["loot_copy"])
        self.assertEqual(self.backend.clipboard, "Rarity: Unique\nThe Item\n")

    def test_the_hideout_command_triggers_nothing(self):
        manager = self.manager()
        self.assertEqual(self.backend.press(manager, "F5"), [("hideout", True)])
        self.assertEqual(self.backend.game_keys, [(0, VK_RETURN), (0, VK_RETURN)])
        self.assertEqual(self.actions, ["hideout"])

    def test_no_binding_ever_matches_a_keystroke_we_send(self):
        """Every key a user may bind to every action (as Settings allows it), with loot mode
        on: the keys our sending actions send, even when the user has let go of some of the
        hotkey's modifiers already, never reach a hotkey of ours."""
        from itertools import combinations
        mods = [""] + [m + "+" for m in ("Ctrl", "Alt", "Shift", "Ctrl+Alt", "Ctrl+Shift",
                                          "Alt+Shift", "Ctrl+Alt+Shift")]
        keys = [chr(c) for c in range(ord("A"), ord("Z") + 1)] + list("0123456789") \
            + [f"F{n}" for n in range(1, 25)]
        sending = ("hideout", "price_check", "build_compare", "loot_copy")
        checked = 0
        for action in DEFAULT_KEYS:
            for text in (m + k for m in mods for k in keys):
                if check_binding(text, action, DEFAULT_KEYS):
                    continue
                bindings = dict(DEFAULT_KEYS, **{action: text})
                manager = self.manager(bindings)
                for hotkey_id, (name, key) in manager._hotkeys.items():
                    if name not in sending:
                        continue
                    flags = [f for f in (MOD_CONTROL, MOD_ALT, MOD_SHIFT) if key.modifiers & f]
                    for n in range(len(flags) + 1):
                        for kept in combinations(flags, n):
                            self.backend.held = sum(kept)
                            ACTIONS[name](self.backend, key)
                            self.assertEqual((self.backend.posted, self.backend.hits), ([], []),
                                             f"{name} on {key.text}, {text} for {action}")
                            checked += 1
                self.backend.held = 0
        self.assertGreater(checked, 5000)

    def test_a_c_binding_is_hook_only_too(self):
        """A key we send (C) on any binding is never registered with Windows: Alt+C would
        otherwise take the copy's C when the user lets go of Ctrl early."""
        manager = self.manager(dict(DEFAULT_KEYS, exchange="Alt+C"))
        self.assertNotIn((MOD_ALT, VK_C),
                         [(m & ~MOD_NOREPEAT, v) for m, v in self.backend.registered.values()])
        self.assertIn("exchange", manager.hook_keys())
        self.assertEqual(self.backend.press(manager, "Alt+C"), [("exchange", True)])
        self.backend.held = MOD_ALT            # Ctrl let go before the copy went out
        self.now += 2
        self.backend.hovered = "x"
        price_id = next(i for i, (a, _) in manager._hotkeys.items() if a == "price_check")
        self.assertTrue(manager._run(price_id))
        self.assertEqual(self.backend.posted, [])
        # reached the game, with the Ctrl the user had let go of pressed for them (v0.76.12;
        # before, the game got Alt+C and copied nothing)
        self.assertEqual(self.backend.game_keys[-1], (MOD_CONTROL | MOD_ALT, VK_C))
        self.assertEqual(self.backend.clipboard, "x")

    def test_the_old_way_would_have_failed(self):
        """The fake really is Windows-like: a registered Ctrl+Alt+C takes our own C."""
        self.manager(loot=False)
        self.backend.registered[99] = (MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, VK_C)
        self.backend.held = MOD_CONTROL | MOD_ALT
        copy_item(self.backend, parse_hotkey("Ctrl+Alt+D"))
        self.assertEqual(self.backend.posted, [(99, VK_C, MOD_CONTROL | MOD_ALT)])
        self.assertEqual(self.backend.game_keys, [])


class ChatEventTests(unittest.TestCase):
    def test_enter_then_unicode_text_then_enter(self):
        events = chat_command_events("/hideout")
        enter = [KeyEvent(VK_RETURN, 0x1C, 0), KeyEvent(VK_RETURN, 0x1C, KEYEVENTF_KEYUP)]
        self.assertEqual(events[:2], enter)
        self.assertEqual(events[-2:], enter)
        text = events[2:-2]
        self.assertEqual(len(text), 2 * len("/hideout"))
        # Characters go as Unicode (VK_PACKET), never as virtual keys that could hit keybinds.
        self.assertTrue(all(e.vk == 0 and e.flags & KEYEVENTF_UNICODE for e in text))
        self.assertEqual("".join(chr(e.scan) for e in text[::2]), "/hideout")
        self.assertEqual([e.flags & KEYEVENTF_KEYUP for e in text], [0, KEYEVENTF_KEYUP] * 8)

    def test_rejects_anything_but_one_printable_command(self):
        for bad in ("hideout", "/hideout\n/kick x", "/hide\tout", "/" + "x" * 200, "/héllo", ""):
            with self.assertRaises(ValueError, msg=bad):
                chat_command_events(bad)


class ParseHotkeyTests(unittest.TestCase):
    def test_parse(self):
        self.assertEqual((parse_hotkey("F5").modifiers, parse_hotkey("F5").vk), (0, F5))
        key = parse_hotkey("Ctrl+Alt+D")
        self.assertEqual((key.modifiers, key.vk), (MOD_CONTROL | MOD_ALT, ord("D")))
        self.assertEqual(parse_hotkey("f24").vk, 0x87)
        for bad in ("F25", "Win+D", "Ctrl+", "Enter"):
            with self.assertRaises(ValueError, msg=bad):
                parse_hotkey(bad)


class ManagerTests(unittest.TestCase):
    def setUp(self):
        self.backend = FakeBackend()
        self.now = 100.0
        self.manager = HotkeyManager(self.backend, GameWindowMatcher(frozenset({GAME[0]}),
                                                                     frozenset({GAME[1]})),
                                     {"hideout": "F5"}, clock=lambda: self.now)

    def focus(self, window):
        self.backend.window = window
        self.manager.update_focus()

    def press(self, hotkey_id=1, vk=F5, modifiers=0):
        return self.manager.on_hotkey(hotkey_id, vk=vk, modifiers=modifiers)

    def test_registered_only_while_game_is_in_front(self):
        self.manager.update_focus()
        self.assertEqual(self.backend.registered, {})
        self.focus(GAME)
        self.assertEqual(self.backend.registered, {1: (MOD_NOREPEAT, F5)})
        self.assertEqual(self.manager.error, "")
        self.assertIn("Active", self.manager.describe())
        self.focus(OTHER)
        self.assertEqual(self.backend.registered, {})
        self.assertIn("Ready", self.manager.describe())

    def test_press_in_game_sends_exactly_one_hideout_command(self):
        self.focus(GAME)
        self.assertTrue(self.press())
        self.assertEqual(self.backend.sent, [chat_command_events("/hideout")])

    def test_nothing_sent_if_another_window_is_in_front_when_pressed(self):
        self.focus(GAME)
        self.backend.window = OTHER          # focus moved, poll hasn't run yet
        self.assertFalse(self.press())
        self.backend.window = ("Path of Exile 2", "Chrome_WidgetWin_1")   # same title, other app
        self.assertFalse(self.press())
        self.assertEqual(self.backend.sent, [])

    def test_nothing_sent_when_not_registered_or_wrong_message(self):
        self.backend.window = GAME           # in front, but the poll never registered
        self.assertFalse(self.press())
        self.focus(OTHER)
        self.focus(GAME)
        self.assertFalse(self.press(hotkey_id=2))
        self.assertFalse(self.press(vk=F5 + 1))
        self.assertFalse(self.press(modifiers=MOD_CONTROL))
        self.assertEqual(self.backend.sent, [])

    def test_every_press_of_our_keys_is_told_also_one_too_soon_to_run(self):
        """1.0.15.49: the Runeshape prices tell our keys from any other press."""
        told = []
        self.manager.on_own_press = lambda: told.append(1)
        self.focus(GAME)
        self.assertTrue(self.press())
        self.now += 0.5
        self.assertFalse(self.press())
        self.assertEqual(len(told), 2)

    def test_presses_within_one_second_are_ignored(self):
        self.focus(GAME)
        self.assertTrue(self.press())
        self.now += 0.5
        self.assertFalse(self.press())
        self.now += 0.6
        self.assertTrue(self.press())
        self.assertEqual(len(self.backend.sent), 2)

    def test_key_taken_by_another_app_is_reported(self):
        self.backend.refuse = True
        self.focus(GAME)
        self.assertEqual(self.manager.error, "F5 in use by another app")
        self.assertFalse(self.press())
        self.focus(OTHER)                    # overlay error only while in game; main window remembers
        self.assertEqual(self.manager.error, "")
        self.assertIn("F5 was refused", self.manager.describe())

    def test_is_key_free_probes_windows_and_releases_the_key(self):
        self.assertTrue(self.manager.is_key_free("F6"))
        self.assertEqual(self.backend.registered, {})      # probe released at once
        self.assertTrue(self.manager.is_key_free("F5"))    # our own key counts as free
        self.backend.refuse = True
        self.assertFalse(self.manager.is_key_free("F7"))

    def test_shutdown_unregisters(self):
        self.focus(GAME)
        self.manager.shutdown()
        self.assertEqual(self.backend.registered, {})

    def test_only_fixed_actions(self):
        with self.assertRaises(ValueError):
            HotkeyManager(self.backend, GameWindowMatcher(frozenset(), frozenset()), {"spam": "F6"})


D = ord("D")
DOWN, UP = 0, KEYEVENTF_KEYUP


class CopyEventTests(unittest.TestCase):
    def test_default_key_holds_ctrl_alt_so_only_c_is_sent(self):
        self.assertEqual(item_copy_events(ctrl_held=True, alt_held=True),
                         [KeyEvent(VK_C, SCAN_C, DOWN), KeyEvent(VK_C, SCAN_C, UP)])

    def test_missing_modifiers_are_pressed_and_released_around_c(self):
        self.assertEqual(item_copy_events(ctrl_held=False, alt_held=False), [
            KeyEvent(VK_CONTROL, SCAN_CONTROL, DOWN), KeyEvent(VK_MENU, SCAN_MENU, DOWN),
            KeyEvent(VK_C, SCAN_C, DOWN), KeyEvent(VK_C, SCAN_C, UP),
            KeyEvent(VK_MENU, SCAN_MENU, UP), KeyEvent(VK_CONTROL, SCAN_CONTROL, UP)])
        self.assertEqual([e.vk for e in item_copy_events(ctrl_held=True, alt_held=False)],
                         [VK_MENU, VK_C, VK_C, VK_MENU])   # held keys are never released


class PriceCheckHotkeyTests(unittest.TestCase):
    def setUp(self):
        self.backend = FakeBackend()
        self.now = 100.0
        self.done = []
        self.manager = HotkeyManager(
            self.backend, GameWindowMatcher(frozenset({GAME[0]}), frozenset({GAME[1]})),
            {"hideout": "F5", "price_check": "Ctrl+Alt+D"}, clock=lambda: self.now,
            on_action=lambda action, result: self.done.append((action, result)))

    def press(self):
        return self.manager.on_hotkey(2, vk=D, modifiers=MOD_CONTROL | MOD_ALT)

    def test_one_press_sends_exactly_one_copy_and_reports_the_sequence_before(self):
        self.backend.window = GAME
        self.manager.update_focus()
        self.assertEqual(self.backend.registered[2], (MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, D))
        self.backend.hovered = "Item Class: Rings\nRarity: Rare\n..."
        self.assertTrue(self.press())
        self.assertEqual(self.backend.sent, [item_copy_events(True, True)])
        self.assertEqual(self.done, [("price_check", CopyStarted(41))])
        self.assertEqual(self.backend.reads, 0)   # the manager never reads the clipboard
        self.now += 0.3
        self.assertFalse(self.press())             # held / double press: still one copy
        self.assertEqual(len(self.backend.sent), 1)

    def test_nothing_when_the_game_is_not_in_front(self):
        self.backend.window = GAME
        self.manager.update_focus()
        self.backend.window = OTHER
        self.assertFalse(self.press())
        self.assertEqual((self.backend.sent, self.done), ([], []))
        self.manager.update_focus()
        self.assertEqual(self.backend.registered, {})


class OverlayToggleHotkeyTests(unittest.TestCase):
    def setUp(self):
        self.backend = FakeBackend()
        self.now = 100.0
        self.done = []
        self.manager = HotkeyManager(
            self.backend, GameWindowMatcher(frozenset({GAME[0]}), frozenset({GAME[1]})),
            {"hideout": "F5", "toggle_overlay": "Ctrl+Alt+O"}, clock=lambda: self.now,
            on_action=lambda action, result: self.done.append(action))

    def test_sends_nothing_to_the_game_and_only_while_it_is_in_front(self):
        self.backend.window = GAME
        self.manager.update_focus()
        self.assertIn("toggle_overlay", self.manager.hook_keys())   # swallowed by the hook
        self.assertEqual(self.manager.hook_keys()["toggle_overlay"],
                         (MOD_CONTROL | MOD_ALT, ord("O")))
        self.assertTrue(self.manager.on_hook_hit("toggle_overlay"))
        self.assertEqual((self.backend.sent, self.backend.reads, self.done),
                         ([], 0, ["toggle_overlay"]))
        self.now += 0.3
        self.assertFalse(self.manager.on_hook_hit("toggle_overlay"))   # 1 s guard
        self.now += 2
        self.backend.window = OTHER
        self.manager.update_focus()
        self.assertFalse(self.manager.on_hook_hit("toggle_overlay"))
        self.assertEqual(self.done, ["toggle_overlay"])


V = ord("V")


class NoCompareClipboardKeyTests(unittest.TestCase):
    """v0.79.22 (the maintainer's retest): Ctrl+Alt+V's Compare copied item is gone; Ctrl+Alt+B's
    clipboard fallback (v0.79.17) does its work. Ctrl+Alt+V goes to the game again."""

    def setUp(self):
        self.backend = FakeBackend()
        self.now = 100.0
        self.done = []
        self.manager = HotkeyManager(
            self.backend, GameWindowMatcher(frozenset({GAME[0]}), frozenset({GAME[1]})),
            dict(DEFAULT_KEYS), clock=lambda: self.now,
            on_action=lambda action, result: self.done.append((action, result)))

    def test_no_such_action_and_ctrl_alt_v_passes_to_the_game(self):
        from windhover.system.windows.keyboard_hook import HotkeyMatcher
        self.assertNotIn("compare_clipboard", ACTIONS)
        self.assertNotIn("Ctrl+Alt+V", TOOL_KEYS)
        self.backend.window = GAME
        self.manager.update_focus()
        self.assertNotIn((MOD_CONTROL | MOD_ALT, V), set(self.manager.hook_keys().values()))
        self.assertNotIn((MOD_CONTROL | MOD_ALT, V),
                         {(m & ~MOD_NOREPEAT, vk) for m, vk in self.backend.registered.values()})
        keys = {key: action for action, key in self.manager.hook_keys().items()}
        m = HotkeyMatcher(keys)
        for mods in (MOD_CONTROL | MOD_ALT, MOD_CONTROL, 0):
            self.assertEqual(m.decide(V, True, False, lambda: mods), (False, None), mods)
        self.assertEqual((self.backend.reads, self.backend.sent, self.done), (0, [], []))

    def test_ctrl_alt_v_may_be_bound_again(self):
        self.assertIsNone(check_binding("Ctrl+Alt+V", "hideout", dict(DEFAULT_KEYS)))
        self.assertIn("reserved", check_binding("Ctrl+V", "hideout", dict(DEFAULT_KEYS)))

    def test_build_compare_is_unchanged(self):
        """Ctrl+Alt+B still sends one copy and never reads in the manager (the fallback's
        one read is the copy waiter's, after the wait)."""
        self.assertIs(ACTIONS["build_compare"], copy_item)
        self.backend.window = GAME
        self.manager.update_focus()
        self.assertTrue(self.manager.on_hook_hit("build_compare"))
        self.assertEqual(self.backend.sent, [item_copy_events(True, True)])
        self.assertEqual(self.backend.reads, 0)
        self.assertEqual(self.done, [("build_compare", CopyStarted(41))])


class ClipboardWaitTests(unittest.TestCase):
    def setUp(self):
        self.backend = FakeBackend()
        self.now = 0.0

    def wait(self):
        started = CopyStarted(self.backend.sequence)
        return ClipboardWait(started, self.backend.clipboard_sequence,
                             self.backend.read_clipboard_text, lambda: self.now)

    def test_reads_once_after_the_change(self):
        w = self.wait()
        self.assertEqual(w.poll(), ("waiting", None))
        self.assertEqual(self.backend.reads, 0)            # no change yet: nothing read
        self.backend.sequence += 1
        self.backend.clipboard = "item text"
        self.assertEqual(w.poll(), ("text", "item text"))
        self.assertEqual(w.poll()[0], "failed")            # finished: never reads again
        self.assertEqual(self.backend.reads, 1)

    def test_clipboard_busy_is_retried_without_reading(self):
        w = self.wait()
        self.backend.sequence += 1
        self.backend.busy = 2
        self.assertEqual(w.poll(), ("waiting", None))
        self.assertEqual(w.poll(), ("waiting", None))
        self.assertEqual(w.poll()[0], "text")
        self.assertEqual(self.backend.reads, 1)

    def test_no_change_in_time_fails_without_reading(self):
        w = self.wait()
        self.now += 0.74
        self.assertEqual(w.poll(), ("waiting", None))
        self.now += 0.02
        state, reason = w.poll()
        self.assertEqual(state, "failed")
        self.assertEqual(reason, "Nothing was copied (the game didn't respond in time)")
        self.assertEqual(self.backend.reads, 0)

    def test_change_without_text_fails(self):
        w = self.wait()
        self.backend.sequence += 1
        self.backend.clipboard = None
        self.assertEqual(w.poll(), ("failed", "the clipboard doesn't hold text"))

    def test_a_slow_game_is_still_waited_for(self):
        """Cause 1 of "Ctrl+Alt+D sometimes does nothing" (v0.76.12): a busy game answered
        after the 0.5 s the wait used to give up at. 0.7 s now still arrives."""
        w = self.wait()
        self.now += 0.7
        self.assertEqual(w.poll(), ("waiting", None))
        self.backend.sequence += 1
        self.backend.clipboard = "item text"
        self.assertEqual(w.poll(), ("text", "item text"))
        self.assertEqual(self.backend.reads, 1)

    def test_the_wait_is_short_and_checks_often(self):
        """One constant for the wait (about 750 ms), checked about every 15 ms: at most
        WAIT_SECONDS / POLL_MS checks, each one counter compare; the text is read once."""
        from windhover.hotkeys.clipboard import POLL_MS, WAIT_SECONDS
        self.assertEqual((POLL_MS, WAIT_SECONDS), (15, 0.75))
        w = self.wait()
        checks = 0
        while w.poll() == ("waiting", None):
            checks += 1
            self.now += POLL_MS / 1000
        self.assertLessEqual(checks, 51)
        self.assertEqual(self.backend.reads, 0)

    def fallback_wait(self):
        return ClipboardWait(CopyStarted(self.backend.sequence), self.backend.clipboard_sequence,
                             self.backend.read_clipboard_text, lambda: self.now,
                             fallback=True)

    def test_the_fallback_reads_once_when_nothing_new_came(self):
        """v0.79.17 (Ctrl+Alt+B only): no change within the wait: one read anyway, its text
        as "fallback"; nothing read before the deadline, nothing after."""
        w = self.fallback_wait()
        self.backend.clipboard = "item already there"
        self.now += 0.7
        self.assertEqual(w.poll(), ("waiting", None))
        self.assertEqual(self.backend.reads, 0)
        self.now += 0.1
        self.assertEqual(w.poll(), ("fallback", "item already there"))
        self.assertEqual(self.backend.reads, 1)
        self.assertEqual(w.poll()[0], "failed")            # finished: never reads again
        self.assertEqual(self.backend.reads, 1)

    def test_the_fallback_never_makes_a_second_read(self):
        w = self.fallback_wait()
        self.backend.sequence += 1
        self.backend.clipboard = "the new copy"
        self.assertEqual(w.poll(), ("text", "the new copy"))
        self.now += 1
        self.assertEqual(w.poll()[0], "failed")
        self.assertEqual(self.backend.reads, 1)

    def test_the_fallback_with_nothing_or_a_busy_clipboard_is_nothing_copied(self):
        from windhover.hotkeys.clipboard import NOTHING_COPIED
        for clip, busy, reads in ((None, 0, 1), ("", 0, 1), ("text", 1, 0)):
            self.backend.reads = 0
            w = self.fallback_wait()
            self.backend.clipboard, self.backend.busy = clip, busy
            self.now += 1
            self.assertEqual(w.poll(), ("failed", NOTHING_COPIED), (clip, busy))
            self.assertEqual(self.backend.reads, reads)
            self.backend.busy = 0
            self.assertEqual(w.poll()[0], "failed")         # never retried
            self.assertEqual(self.backend.reads, reads)

    def test_a_refused_send_fails_at_once_without_reading(self):
        w = ClipboardWait(CopyStarted(self.backend.sequence, error="Windows refused it"),
                          self.backend.clipboard_sequence, self.backend.read_clipboard_text,
                          lambda: self.now)
        self.backend.sequence += 1
        self.assertEqual(w.poll(), ("failed", "Windows refused it"))
        self.assertEqual(self.backend.reads, 0)


def copy_sends(ctrl_held, alt_held):
    """The SendInputs of one copy (1.0.0.41): the press, then the release if any."""
    return [batch for batch in item_copy_batches(ctrl_held, alt_held) if batch]


class QuickTapTests(unittest.TestCase):
    """Cause 2 of "Ctrl+Alt+D sometimes does nothing" (v0.76.12): the copy assumed the user
    still held Ctrl+Alt; a quick tap was already released, so the game got a bare C."""

    def setUp(self):
        self.backend = FakeBackend()
        self.backend.window = GAME
        self.backend.hovered = "item text"
        self.now = 100.0
        self.done = []
        self.manager = HotkeyManager(self.backend, GameWindowMatcher({GAME[0]}, {GAME[1]}),
                                     {"price_check": "Ctrl+Alt+D"}, clock=lambda: self.now,
                                     on_action=lambda a, r: self.done.append((a, r)))
        self.manager.update_focus()
        self.price_id = next(iter(self.manager._hotkeys))

    def test_released_before_the_send_still_copies(self):
        self.backend.held = 0                      # Ctrl and Alt already let go
        self.assertTrue(self.manager._run(self.price_id))
        self.assertEqual(self.backend.sent, copy_sends(ctrl_held=False, alt_held=False))
        self.assertEqual(self.backend.game_keys, [(MOD_CONTROL | MOD_ALT, VK_C)])
        self.assertEqual(self.backend.clipboard, "item text")   # the game copied

    def test_only_the_missing_modifier_is_pressed(self):
        self.backend.held = MOD_CONTROL            # Alt let go, Ctrl still down
        self.manager._run(self.price_id)
        self.assertEqual(self.backend.sent, copy_sends(ctrl_held=True, alt_held=False))
        sent = [e for batch in self.backend.sent for e in batch]
        self.assertNotIn(KeyEvent(VK_CONTROL, SCAN_CONTROL, KEYEVENTF_KEYUP), sent)   # never released for the user
        self.assertEqual(self.backend.game_keys, [(MOD_CONTROL | MOD_ALT, VK_C)])

    def test_both_held_sends_only_c(self):
        self.backend.held = MOD_CONTROL | MOD_ALT
        self.manager._run(self.price_id)
        self.assertEqual(self.backend.sent, [item_copy_events(ctrl_held=True, alt_held=True)])
        self.assertEqual(len(self.backend.sent[0]), 2)

    def test_the_build_comparison_key_copies_on_a_quick_tap_too(self):
        """v0.79.7: Ctrl+Alt+B goes through the same copy (real Ctrl/Alt state, one send)."""
        done = []
        manager = HotkeyManager(self.backend, GameWindowMatcher({GAME[0]}, {GAME[1]}),
                                {"build_compare": "Ctrl+Alt+B"}, clock=lambda: self.now,
                                on_action=lambda a, r: done.append((a, r)))
        manager.update_focus()
        self.backend.held = 0
        self.assertTrue(manager._run(next(iter(manager._hotkeys))))
        self.assertEqual(self.backend.sent, copy_sends(ctrl_held=False, alt_held=False))
        self.assertEqual(self.backend.game_keys, [(MOD_CONTROL | MOD_ALT, VK_C)])
        self.assertEqual(self.backend.clipboard, "item text")

    def test_one_game_action_per_press(self):
        self.backend.held = 0
        self.manager._run(self.price_id)
        # one copy: the press, and a moment later the release of what it pressed (1.0.0.41)
        self.assertEqual(len(self.backend.sent), 2)
        self.assertEqual(self.backend.pauses, [0.03])
        self.assertEqual([vk for _, vk in self.backend.game_keys], [VK_C])
        self.assertEqual(self.backend.reads, 0)                     # the manager never reads

    def test_a_refused_send_still_reaches_the_app(self):
        """SendInput refused: the press still ends in the window, with the reason."""
        self.backend.held = MOD_CONTROL | MOD_ALT
        self.backend.send_result = 0
        self.assertTrue(self.manager._run(self.price_id))
        (action, started), = self.done
        self.assertEqual(action, "price_check")
        self.assertTrue(started.error)


class BindingRuleTests(unittest.TestCase):
    def check(self, text, bindings=None):
        return check_binding(text, "hideout", bindings or {"hideout": "F5"})

    def test_allowed(self):
        for text in ("F5", "F12", "Ctrl+F1", "Ctrl+H", "Alt+7", "Ctrl+Shift+H", ""):
            self.assertIsNone(self.check(text), text)

    def test_refused_game_and_tool_keys(self):
        for text in ("Ctrl+C", "Ctrl+Alt+C", "Ctrl+V", "Ctrl+F", "Alt+F4",
                     "Ctrl+D", "Ctrl+Alt+L", "ctrl+d", "ctrl+alt+l"):
            self.assertIn("reserved", self.check(text), text)
        for text in ("Return", "Enter", "Esc", "Ctrl+Return"):
            self.assertIn("Enter and Esc", self.check(text), text)

    def test_refused_typing_keys_and_unsupported(self):
        for text in ("H", "7", "Shift+H"):
            self.assertIn("block typing", self.check(text), text)
        for text in ("Space", "Meta+F5", "Ctrl+Tab", "Num+5"):
            self.assertIn("can't be used", self.check(text), text)

    def test_price_check_keys(self):
        bindings = {"hideout": "F5", "price_check": "Ctrl+D"}
        self.assertIsNone(check_binding("Ctrl+D", "price_check", bindings))
        self.assertIsNone(check_binding("Ctrl+Alt+D", "price_check", bindings))   # a kept key
        self.assertIsNone(check_binding("F6", "price_check", bindings))
        self.assertIn("reserved", check_binding("Ctrl+Alt+L", "price_check", bindings))
        self.assertIn("reserved", check_binding("Ctrl+Alt+C", "price_check", bindings))
        self.assertIn("Shift", check_binding("Ctrl+Shift+D", "price_check", bindings))
        self.assertIsNone(check_binding("Ctrl+Shift+H", "hideout", bindings))   # Shift fine there
        self.assertIn("already used", check_binding("F5", "price_check", bindings))
        self.assertIn("reserved", check_binding("Ctrl+D", "hideout", bindings))

    def test_overlay_toggle_key_rules(self):
        bindings = {"hideout": "F5", "price_check": "Ctrl+D", "toggle_overlay": "Ctrl+Alt+O"}
        self.assertIsNone(check_binding("Ctrl+Alt+O", "toggle_overlay", bindings))
        self.assertIsNone(check_binding("F7", "toggle_overlay", bindings))
        self.assertIn("reserved", check_binding("Ctrl+Alt+O", "hideout", bindings))
        self.assertIn("reserved", check_binding("Ctrl+Alt+R", "toggle_overlay", bindings))
        self.assertIn("reserved", check_binding("Ctrl+D", "toggle_overlay", bindings))
        self.assertIn("reserved", check_binding("Ctrl+C", "toggle_overlay", bindings))
        self.assertIn("chat", check_binding("O", "toggle_overlay", bindings))
        self.assertIn("chat", check_binding("7", "toggle_overlay", bindings))
        self.assertIn("already used", check_binding("F5", "toggle_overlay", bindings))

    def test_refused_when_another_action_of_this_tool_uses_it(self):
        problem = check_binding("F6", "hideout", {"hideout": "F5", "other": "F6"})
        self.assertIn("already used by this tool", problem)
        self.assertIsNone(check_binding("F5", "hideout", {"hideout": "F5"}))   # its own key

    def test_another_fields_unusable_key_is_that_fields_problem(self):
        """Settings checks every field against all of them: a Win (macOS: Command) key typed
        into one must not break the check of the others."""
        bindings = {"hideout": "F5", "price_check": "Meta+K"}
        self.assertIsNone(check_binding("F5", "hideout", bindings))
        self.assertIn("can't be used", check_binding("Meta+K", "price_check", bindings))


class GameWindowFileTests(unittest.TestCase):
    def test_data_file_loads(self):
        matcher = GameWindowMatcher.from_file()
        self.assertTrue(matcher.matches(GAME))
        self.assertFalse(matcher.matches(None))
        self.assertFalse(matcher.matches(("Path of Exile 2 - Wiki - Mozilla Firefox", "MozillaWindowClass")))

    def test_macos_by_the_bundle_id_alone(self):
        matcher = GameWindowMatcher.from_file()
        self.assertTrue(matcher.matches(("", "com.GGG.PathOfExile2")))
        self.assertFalse(matcher.matches(("", "com.GGG.PathOfExile")))   # Path of Exile 1


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class GameWindowOpenTests(unittest.TestCase):
    """v0.46.12: the "isn't writing to Client.txt" note asks whether the PoE2 window is
    open, by title and class only (no process is opened)."""

    def test_open_in_front_or_behind(self):
        backend = FakeBackend()
        manager = HotkeyManager(backend, GameWindowMatcher(frozenset({GAME[0]}),
                                                           frozenset({GAME[1]})), {})
        self.assertFalse(manager.game_window_open())
        backend.game_running = True
        self.assertTrue(manager.game_window_open())
        backend.game_running, backend.window = False, GAME
        self.assertTrue(manager.game_window_open())

    def test_backend_without_lookup_cannot_tell(self):
        class Old:
            def foreground_window(self):
                return GAME
        manager = HotkeyManager(Old(), GameWindowMatcher(frozenset(), frozenset()), {})
        self.assertIsNone(manager.game_window_open())

    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_real_lookup_of_a_window_that_doesnt_exist(self):
        from windhover.system.windows.keys import Win32Backend
        self.assertFalse(Win32Backend().find_window("NoSuchClass-0x5a17", "No such window"))


@unittest.skipUnless(sys.platform == "win32", "Windows only")
class Win32StructTests(unittest.TestCase):
    def test_input_array_matches_events(self):
        import ctypes
        from windhover.hotkeys.own_input import OWN_INPUT_MARKER
        from windhover.system.windows.keys import INPUT, INPUT_KEYBOARD, to_inputs
        self.assertEqual(ctypes.sizeof(INPUT), 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28)
        events = chat_command_events("/hideout")
        array = to_inputs(events)
        self.assertEqual(len(array), len(events))
        for slot, e in zip(array, events):
            self.assertEqual((slot.type, slot.ki.wVk, slot.ki.wScan, slot.ki.dwFlags),
                             (INPUT_KEYBOARD, e.vk, e.scan, e.flags))
            # v0.51.7: every key we send carries our marker, for the keyboard hook
            self.assertEqual(slot.ki.dwExtraInfo, OWN_INPUT_MARKER)

    def test_clipboard_sequence_number_is_a_number(self):
        """The counter only (no content is read by this test)."""
        from windhover.hotkeys.clipboard import sequence_number
        self.assertIsInstance(sequence_number(), int)


class IsolationTests(unittest.TestCase):
    """A log event must never be able to cause input: log handling never imports hotkeys."""

    def imports(self, path):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names |= {a.name for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                names.add("." * node.level + (node.module or ""))
        return names

    def test_log_side_never_imports_hotkeys(self):
        log_side = [*(SRC / "logparser").glob("*.py"), *(SRC / "tracker").glob("*.py"),
                    *(SRC / "storage").glob("*.py"), SRC / "live.py", SRC / "ui" / "view_model.py",
                    SRC / "history_import.py", SRC / "rebuild.py", SRC / "ui" / "rebuild_job.py"]
        for path in log_side:
            self.assertFalse([n for n in self.imports(path) if "hotkeys" in n], path)

    def test_input_is_sent_only_from_the_hotkeys_package(self):
        for path in SRC.rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            if path.parent.name != "hotkeys" and path.relative_to(SRC).as_posix() not in (
                    "system/windows/keys.py", "system/macos/keys.py", "system/linux/keys.py",
                    "system/missing.py"):
                for word in ("SendInput", "send_inputs", "send_chat_command", "ACTIONS",
                             "item_copy_events", "copy_item"):
                    self.assertNotIn(word, text, f"{word} used in {path}")

    @staticmethod
    def code_only(path):
        """The module's code without docstrings and comments (docs may name the calls)."""
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            body = getattr(node, "body", None)
            if (isinstance(body, list) and body and isinstance(body[0], ast.Expr)
                    and isinstance(body[0].value, ast.Constant)
                    and isinstance(body[0].value.value, str)):
                body[0] = ast.Pass()
        return ast.unparse(tree)

    def test_clipboard_is_touched_only_in_clipboard_py(self):
        """One read per press, nothing in the background: the Windows clipboard calls live
        only in system/windows/clipboard.py, used only by hotkeys/clipboard.py, Qt's clipboard only by Linux' part for the write, and only the hotkeys
        package calls the read. Writing (v0.10.0): only the regex picker and (v0.12.0) the Regex
        page's builder Copy call write_clipboard_text; neither reads the clipboard or sends input.
        (v0.25.4) Settings' Copy of the unknown areas list does the same.
        (feature/trade-site-compare) The browser extension's Copy for PoB: only the app's
        copy_listing_for_pob, which writes once per click and reads nothing."""
        import ast
        for path in SRC.rglob("*.py"):
            text = self.code_only(path)
            for word in ("QClipboard", ".clipboard()", "AddClipboardFormatListener",
                         "SetClipboardViewer"):
                if word != ".clipboard()" or path != SRC / "system" / "linux" / "clipboard.py":
                    self.assertNotIn(word, text, f"{word} used in {path}")
            if path != SRC / "hotkeys" / "clipboard.py":   # the rules' one way to the system's part
                self.assertNotIn("system.clipboard", text, path)
            if path != SRC / "system" / "windows" / "clipboard.py":
                for word in ("OpenClipboard", "GetClipboardData", "GetClipboardSequenceNumber",
                             "SetClipboardData", "EmptyClipboard"):
                    self.assertNotIn(word, text, f"{word} used in {path}")
            if path.parent.name != "hotkeys" and path.relative_to(SRC).as_posix() not in (
                    "system/windows/keys.py", "system/macos/keys.py", "system/linux/keys.py",
                    "system/missing.py"):
                self.assertNotIn("read_clipboard_text", text, path)
            if path == SRC / "ui" / "app.py":
                tree = ast.parse(path.read_text(encoding="utf-8"))
                writers = {node.name for node in ast.walk(tree)
                           if isinstance(node, ast.FunctionDef)
                           and "write_clipboard_text" in ast.unparse(node)
                           and not any(isinstance(inner, ast.FunctionDef) and inner is not node
                                       and "write_clipboard_text" in ast.unparse(inner)
                                       for inner in ast.walk(node))}
                self.assertEqual(writers, {"copy_listing_for_pob"})
                self.assertNotIn("read_clipboard_text", text)
            elif (path.name not in ("clipboard.py", "regex_picker.py", "regex.py")
                    and path != SRC / "ui" / "pages" / "settings.py"):
                self.assertNotIn("write_clipboard_text", text, f"write_clipboard_text used in {path}")

    def test_the_picker_only_writes(self):
        """The regex picker writes one text per click; it never reads the clipboard, never
        waits for a copy and never sends a key (CLAUDE.md section 3)."""
        text = self.code_only(SRC / "ui" / "regex_picker.py")
        self.assertIn("write_clipboard_text", text)
        for word in ("read_text", "sequence_number", "read_clipboard_text", "CopyWaiter",
                     "SendInput", "send_inputs", "keybd_event", "hotkeys.copy", "chat"):
            self.assertNotIn(word, text, word)
        self.assertEqual(text.count("self.write("), 1)   # the one write, in choose()

    def test_the_builders_copy_only_writes(self):
        """The Regex page's copy_text (the builders' Copy button, v0.12.0) writes one text
        per click; it never reads the clipboard, never waits for a copy, never sends a key.
        The builders themselves don't touch the clipboard (they call copy_text)."""
        text = self.code_only(SRC / "ui" / "pages" / "regex.py")
        self.assertIn("write_clipboard_text", text)
        for word in ("read_text", "sequence_number", "read_clipboard_text", "CopyWaiter",
                     "SendInput", "send_inputs", "keybd_event", "hotkeys.copy", "chat"):
            self.assertNotIn(word, text, word)
        self.assertEqual(text.count("self.write("), 1)   # the one write, in copy_text()
        for path in (SRC / "ui" / "pages").glob("regex_*.py"):
            code = self.code_only(path)
            for word in ("write_clipboard_text", "hotkeys", "QClipboard", "OpenClipboard"):
                self.assertNotIn(word, code, (path, word))

    def test_the_settings_copy_only_writes(self):
        """Settings' Copy (the unknown areas list, v0.25.4): one write per click, never a
        read, a wait for a copy or a key."""
        text = self.code_only(SRC / "ui" / "pages" / "settings.py")
        self.assertIn("write_clipboard_text", text)
        for word in ("read_text", "sequence_number", "read_clipboard_text", "CopyWaiter",
                     "SendInput", "send_inputs", "keybd_event", "hotkeys.copy",
                     "hotkeys.chat", "send_chat"):
            self.assertNotIn(word, text, word)
        self.assertEqual(text.count("self.write("), 1)   # the one write, in _copy_unknown_areas

    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_write_clipboard_text_writes_once_and_never_reads(self):
        """The Windows calls replaced: open (retried while busy), empty, set, close; never
        GetClipboardData."""
        from windhover.system.windows import clipboard
        calls = []

        class FakeUser32:
            busy = 1

            def OpenClipboard(self, hwnd):
                calls.append(("open", hwnd))
                if FakeUser32.busy:
                    FakeUser32.busy -= 1
                    return False
                return True

            def EmptyClipboard(self):
                calls.append(("empty",))
                return True

            def SetClipboardData(self, fmt, handle):
                calls.append(("set", fmt))
                return handle

            def CloseClipboard(self):
                calls.append(("close",))
                return True

            def GetClipboardData(self, fmt):   # pragma: no cover - must never be called
                raise AssertionError("read")

        class FakeKernel32:
            def GlobalAlloc(self, flags, size):
                calls.append(("alloc", size))
                return 99

            def GlobalLock(self, handle):
                return ctypes.addressof(buffer)

            def GlobalUnlock(self, handle):
                return True

            def GlobalFree(self, handle):   # pragma: no cover
                raise AssertionError("freed a handed-over handle")

        import ctypes
        buffer = ctypes.create_string_buffer(64)
        saved = clipboard._user32, clipboard._kernel32
        clipboard._user32, clipboard._kernel32 = FakeUser32(), FakeKernel32()
        try:
            self.assertTrue(clipboard.write_text(7, '"pack siz"', sleep=lambda s: None))
        finally:
            clipboard._user32, clipboard._kernel32 = saved
        self.assertEqual([c[0] for c in calls],
                         ["open", "open", "empty", "alloc", "set", "close"])
        self.assertEqual(calls[0], ("open", 7))            # our own window owns the text
        self.assertEqual(buffer.raw[:22].decode("utf-16-le"), '"pack siz"\0')

    def test_log_side_never_imports_items_or_the_price_window(self):
        for path in [*(SRC / "logparser").glob("*.py"), *(SRC / "tracker").glob("*.py"),
                     SRC / "live.py"]:
            names = self.imports(path)
            self.assertFalse([n for n in names if "items" in n or "price" in n], path)


if __name__ == "__main__":
    unittest.main()
