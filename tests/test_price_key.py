"""The price key Ctrl+D (1.0.0.41, the maintainer's report of 2026-12-15): holding Ctrl+Alt over a
small item (a currency, a rune) makes the game show its own "ALT Inspect / Use" prompt under
the cursor, so the copy arrived over the prompt and nothing was copied. The default is now
Ctrl+D, like Exiled Exchange 2; the app presses Alt itself, only around its one C. Saved
settings still on the old default Ctrl+Alt+D move to Ctrl+D once, with a one-time note in
the first price window; a key the user chose stays, and a key with Alt gets a warning in
Settings → Hotkeys. No real key is ever sent: everything goes to the fake backend."""
import json
import tempfile
import unittest
from pathlib import Path

import tests  # noqa: F401  (adds src/ to sys.path)
from tests.test_hotkeys import GAME, FakeBackend
from windhover.config.settings import (
    PRICE_KEY, PRICE_KEY_NOTE, PRICE_KEY_OLD, Settings, price_key_alt_warning,
)
from windhover.hotkeys.bindings import TOOL_KEYS, check_binding
from windhover.hotkeys import copy as copy_keys
from windhover.hotkeys.copy import (
    SCAN_C, SCAN_CONTROL, SCAN_MENU, VK_C, VK_CONTROL, VK_MENU, item_copy_batches,
    item_copy_events,
)
from windhover.hotkeys.game_window import GameWindowMatcher
from windhover.hotkeys.manager import (
    MOD_ALT, MOD_CONTROL, HotkeyManager, copy_item, parse_hotkey,
)
from windhover.hotkeys.chat import KEYEVENTF_KEYUP, KeyEvent

DOWN, UP = 0, KEYEVENTF_KEYUP


class DefaultTests(unittest.TestCase):

    def test_the_default_is_ctrl_d_and_reserved_for_the_price_check(self):
        self.assertEqual((PRICE_KEY, PRICE_KEY_OLD), ("Ctrl+D", "Ctrl+Alt+D"))
        self.assertEqual(Settings().hotkey_price_check, "Ctrl+D")
        self.assertEqual(Settings().price_key_moved, "done")   # a new install: no note
        self.assertEqual(TOOL_KEYS["Ctrl+D"][0], "price_check")
        self.assertNotIn("Ctrl+Alt+D", TOOL_KEYS)
        keys = {"hideout": "F5", "price_check": "Ctrl+D"}
        self.assertIsNone(check_binding("Ctrl+D", "price_check", keys))
        self.assertIn("reserved", check_binding("Ctrl+D", "hideout", keys))
        # the old key is anyone's now (and still the price check's, for those who keep it)
        self.assertIsNone(check_binding("Ctrl+Alt+D", "price_check", keys))
        self.assertIsNone(check_binding("Ctrl+Alt+D", "hideout", keys))


class MigrationTests(unittest.TestCase):

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.path = Path(self._dir.name) / "settings.json"

    def tearDown(self):
        self._dir.cleanup()

    def load(self, saved: dict) -> Settings:
        self.path.write_text(json.dumps(saved), encoding="utf-8")
        return Settings.load(self.path)

    def test_the_old_default_moves_to_ctrl_d_with_a_note(self):
        for old in ("Ctrl+Alt+D", "Alt+Ctrl+D", "ctrl+alt+d"):
            s = self.load({"hotkey_price_check": old, "hotkey_hideout": "F5"})
            self.assertEqual((s.hotkey_price_check, s.price_key_moved), ("Ctrl+D", "note"), old)

    def test_a_file_without_the_key_moves_too(self):
        """An older version's file that never saved the key had the default, Ctrl+Alt+D."""
        s = self.load({"hotkey_hideout": "F5"})
        self.assertEqual((s.hotkey_price_check, s.price_key_moved), ("Ctrl+D", "note"))

    def test_a_chosen_key_is_kept_without_a_note(self):
        for own in ("F6", "Ctrl+Alt+P", "Alt+Q", ""):
            s = self.load({"hotkey_price_check": own})
            self.assertEqual((s.hotkey_price_check, s.price_key_moved), (own, "done"), own)

    def test_ctrl_d_taken_by_another_hotkey_keeps_the_old_key(self):
        s = self.load({"hotkey_price_check": "Ctrl+Alt+D", "hotkey_exchange": "Ctrl+D"})
        self.assertEqual((s.hotkey_price_check, s.price_key_moved), ("Ctrl+Alt+D", "done"))

    def test_once_only(self):
        """After the move the file says so: a later Ctrl+Alt+D is the user's own choice."""
        s = self.load({"hotkey_price_check": "Ctrl+Alt+D"})
        s.price_key_moved = "done"
        s.save(self.path)
        saved = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual((saved["hotkey_price_check"], saved["price_key_moved"]),
                         ("Ctrl+D", "done"))
        saved["hotkey_price_check"] = "Ctrl+Alt+D"   # chosen again in Settings
        s = self.load(saved)
        self.assertEqual((s.hotkey_price_check, s.price_key_moved), ("Ctrl+Alt+D", "done"))

    def test_the_note_waits_for_the_first_price_window(self):
        s = self.load({"hotkey_price_check": "Ctrl+Alt+D"})
        s.save(self.path)   # a save before any price check keeps the note due
        self.assertEqual(Settings.load(self.path).price_key_moved, "note")

    def test_the_first_save_backs_up_the_old_files(self):
        self.path.write_text(json.dumps({"hotkey_price_check": "Ctrl+Alt+D",
                                         "hotkeys_off": []}), encoding="utf-8")
        Settings.load(self.path).save(self.path)
        copies = sorted(p.name for p in (self.path.parent / "backups").iterdir())
        self.assertTrue(any("before-1.0.0.41" in name for name in copies), copies)

    def test_the_note_text(self):
        self.assertEqual(PRICE_KEY_NOTE, "The price key is now Ctrl+D (Ctrl+Alt+D made the "
                                         "game's Inspect prompt cover small items).")


class AltWarningTests(unittest.TestCase):

    def test_keys_with_alt_are_warned_about(self):
        for key in ("Ctrl+Alt+D", "Alt+Q", "Alt+Ctrl+P", "Ctrl+Alt+F6"):
            self.assertIn("Inspect", price_key_alt_warning(key), key)
        for key in ("Ctrl+D", "F6", "Ctrl+F7", ""):
            self.assertEqual(price_key_alt_warning(key), "", key)


class KeySequenceTests(unittest.TestCase):
    """What reaches the game for one press (fake backend, no real keys). The maintainer's report
    (2026-12-15): after Ctrl+D the game kept Alt "held" until they pressed Alt. Every key the
    copy presses comes up again with the same key, scan code and flags; the modifiers the app
    pressed itself come up in a second SendInput, `copy.RELEASE_SECONDS` after the C."""

    def setUp(self):
        self.backend = FakeBackend()
        self.backend.window = GAME
        self.now = 100.0
        self.manager = HotkeyManager(
            self.backend, GameWindowMatcher(frozenset({GAME[0]}), frozenset({GAME[1]})),
            {"price_check": "Ctrl+D", "build_compare": "Ctrl+Alt+B"}, clock=lambda: self.now,
            on_action=lambda action, result: None)
        self.manager.update_focus()
        self.backend.hovered = "Rarity: Currency\nPreserved Rib\n"

    def ran(self, key):
        """Press `key` on the fake keyboard: whether each handled hit ran its action."""
        return [ran for _hit, ran in self.backend.press(self.manager, key)]

    def assert_balanced(self, press, release):
        """Every key down has exactly one up, same vk, scan and flags (plus KEYUP), and a
        modifier comes up only after the C (in the release, when the app pressed it)."""
        events = press + release
        downs = [e for e in events if not e.flags & KEYEVENTF_KEYUP]
        ups = [e for e in events if e.flags & KEYEVENTF_KEYUP]
        self.assertEqual(sorted((e.vk, e.scan, e.flags | UP) for e in downs),
                         sorted((e.vk, e.scan, e.flags) for e in ups))
        self.assertTrue(all(e.vk in (VK_CONTROL, VK_MENU) for e in release))
        self.assertTrue(all(e.flags & KEYEVENTF_KEYUP for e in release))

    def test_every_combination_is_balanced(self):
        for ctrl in (True, False):
            for alt in (True, False):
                press, release = item_copy_batches(ctrl_held=ctrl, alt_held=alt)
                self.assert_balanced(press, release)
                self.assertEqual(len(release), (not ctrl) + (not alt))

    def test_ctrl_d_presses_alt_and_lets_go_of_it_after_the_c(self):
        self.assertEqual(self.ran("Ctrl+D"), [True])
        # two SendInputs: Alt down, C down, C up; a moment later Alt up (the user holds Ctrl)
        self.assertEqual(self.backend.sent, [
            [KeyEvent(VK_MENU, SCAN_MENU, DOWN), KeyEvent(VK_C, SCAN_C, DOWN),
             KeyEvent(VK_C, SCAN_C, UP)],
            [KeyEvent(VK_MENU, SCAN_MENU, UP)]])
        self.assertEqual(self.backend.pauses, [copy_keys.RELEASE_SECONDS])
        self.assertEqual(copy_keys.RELEASE_SECONDS, 0.03)
        self.assert_balanced(*self.backend.sent)
        # the game got exactly one key-down of C, as Ctrl+Alt+C, and never the user's D
        self.assertEqual(self.backend.game_keys, [(MOD_CONTROL | MOD_ALT, VK_C)])
        self.assertEqual(self.backend.clipboard, "Rarity: Currency\nPreserved Rib\n")
        self.assertEqual(self.backend.reads, 0)   # the app's waiter reads once, later

    def test_ctrl_alt_b_with_alt_really_held_sends_only_c(self):
        self.assertEqual(self.ran("Ctrl+Alt+B"), [True])
        self.assertEqual(self.backend.sent, [[KeyEvent(VK_C, SCAN_C, DOWN),
                                              KeyEvent(VK_C, SCAN_C, UP)]])
        self.assertEqual(self.backend.pauses, [])   # nothing pressed, nothing to let go of
        self.assertEqual(self.backend.game_keys, [(MOD_CONTROL | MOD_ALT, VK_C)])

    def test_a_quick_tap_presses_and_lets_go_of_both(self):
        """The user let go of Ctrl+D before the app's turn: it presses Ctrl and Alt itself."""
        self.backend.held = 0
        started = copy_item(self.backend, parse_hotkey("Ctrl+D"))
        self.assertEqual(started.error, "")
        self.assertEqual(self.backend.sent, [
            [KeyEvent(VK_CONTROL, SCAN_CONTROL, DOWN), KeyEvent(VK_MENU, SCAN_MENU, DOWN),
             KeyEvent(VK_C, SCAN_C, DOWN), KeyEvent(VK_C, SCAN_C, UP)],
            [KeyEvent(VK_MENU, SCAN_MENU, UP), KeyEvent(VK_CONTROL, SCAN_CONTROL, UP)]])
        self.assert_balanced(*self.backend.sent)
        self.assertEqual(self.backend.game_keys, [(MOD_CONTROL | MOD_ALT, VK_C)])

    def test_a_refused_press_sends_no_release(self):
        self.backend.held = MOD_CONTROL
        self.backend.send_result = 0
        started = copy_item(self.backend, parse_hotkey("Ctrl+D"))
        self.assertTrue(started.error)
        self.assertEqual(len(self.backend.sent), 1)   # nothing went down: nothing to lift

    def test_a_short_send_still_lets_go(self):
        """Windows took only part of the press (Alt down, not the C): Alt still comes up."""
        self.backend.held = MOD_CONTROL
        self.backend.send_result = 1
        started = copy_item(self.backend, parse_hotkey("Ctrl+D"))
        self.assertTrue(started.error)
        self.assertEqual(self.backend.sent[-1], [KeyEvent(VK_MENU, SCAN_MENU, UP)])

    def test_the_test_switch_at_once_is_one_sendinput_as_before(self):
        old = copy_keys.RELEASE_SECONDS
        copy_keys.RELEASE_SECONDS = 0
        try:
            self.backend.press(self.manager, "Ctrl+D")
        finally:
            copy_keys.RELEASE_SECONDS = old
        self.assertEqual(self.backend.sent, [item_copy_events(ctrl_held=True, alt_held=False)])
        self.assertEqual(self.backend.pauses, [])
        self.assertEqual(self.backend.clipboard, "Rarity: Currency\nPreserved Rib\n")

    def test_the_1_s_guard_holds_for_ctrl_d(self):
        self.backend.press(self.manager, "Ctrl+D")
        self.now += 0.5
        self.assertEqual(self.ran("Ctrl+D"), [False])
        self.assertEqual(len(self.backend.sent), 2)   # the first press's two only


if __name__ == "__main__":
    unittest.main()
