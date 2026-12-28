"""Loot mode (v0.51.0, docs/loot.md): switched on only by the user's click, off by itself at
a new map or when the game closes; no map yet: stays off; only Ctrl+Alt+C changes."""
import unittest
from datetime import datetime

from tests.test_ui import UiTestCase, item_text

CTRL_ALT_C = (0x0002 | 0x0001, ord("C"))


def line(message: str, when: datetime | None = None, level: str = "DEBUG") -> bytes:
    t = when or datetime.now()
    return f"{t:%Y/%m/%d %H:%M:%S} 1 a [{level} Client 1] {message}\r\n".encode()


def enter(area: str, seed: int, level: int = 80) -> bytes:
    return line(f'Generating level {level} area "{area}" with seed {seed}')


class LootModeTests(UiTestCase):
    def ready(self):
        from tests.test_hotkeys import GAME
        app = self.make_app()
        self.backend.window = GAME
        app.hotkeys.manager.update_focus()
        return app

    def registered(self):
        from windhover.hotkeys.manager import MOD_NOREPEAT
        return {(m & ~MOD_NOREPEAT, v) for m, v in self.backend.registered.values()}

    def play(self, app, *lines):
        with self.log.open("ab") as fh:
            for l in lines:
                fh.write(l)
        app.refresh()

    def test_off_at_start_and_ctrl_alt_c_untouched(self):
        app = self.ready()
        self.assertFalse(app.loot.on)
        self.assertNotIn(CTRL_ALT_C, self.registered())      # the game alone gets it
        self.assertNotIn("loot_copy", app.hotkeys.manager.hook_keys())
        self.assertEqual(app.window.loot_button.text(), "Loot")

    def test_on_by_a_click_on_the_running_map(self):
        app = self.ready()
        app.window.loot_button.click()
        self.assertTrue(app.loot.on)
        self.assertEqual(app.loot.run.name, "Crypt")
        self.assertEqual(app.store.run_row(app.loot.run.run_id)["area_id"], "MapCrypt")
        self.assertEqual(app.hotkeys.manager.hook_keys()["loot_copy"], CTRL_ALT_C)
        self.assertNotIn(CTRL_ALT_C, self.registered())        # never with Windows (v0.51.7)
        self.assertTrue(app.window.loot)                       # outline and "● Loot"
        self.assertEqual(app.window.loot_button.text(), "● Loot")
        self.assertTrue(app.window.note_line.notes[0].short.startswith("Loot → Crypt"))
        app.window.loot_button.click()                         # and off again
        self.assertFalse(app.loot.on)
        self.assertNotIn("loot_copy", app.hotkeys.manager.hook_keys())
        self.assertFalse(app.window.loot)

    def test_the_click_never_takes_focus(self):
        from PySide6.QtCore import Qt
        app = self.make_app()
        self.assertEqual(app.window.loot_button.focusPolicy(), Qt.FocusPolicy.NoFocus)
        self.assertTrue(app.window.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus)

    def test_no_map_yet_says_so_and_stays_off(self):
        self.log.write_bytes(enter("HideoutCanal", 1))
        app = self.ready()
        app.toggle_loot()
        self.assertFalse(app.loot.on)
        self.assertEqual(app.window.note_line.notes[0].full,
                         "No map yet in this session: loot mode stays off.")
        self.assertNotIn(CTRL_ALT_C, self.registered())

    def test_in_the_hideout_it_takes_the_last_map(self):
        app = self.ready()
        self.play(app, enter("HideoutCanal", 1))
        app.toggle_loot()
        self.assertTrue(app.loot.on)
        self.assertEqual(app.loot.run.name, "Crypt")
        self.play(app, enter("MapCrypt", 7))                   # back into the same map
        self.assertTrue(app.loot.on)

    def test_off_by_itself_at_a_new_map(self):
        app = self.ready()
        app.toggle_loot()
        self.play(app, enter("HideoutCanal", 1), enter("MapBluff", 9))
        self.assertFalse(app.loot.on)
        self.assertNotIn(CTRL_ALT_C, self.registered())
        self.assertEqual(app.window.note_line.notes[0].short, "Loot off: new map")

    def test_off_by_itself_when_the_game_closes(self):
        from tests.test_hotkeys import OTHER
        app = self.ready()
        app.toggle_loot()
        self.backend.game_running = True
        self.backend.window = OTHER                            # alt-tabbed: stays on
        app.refresh()
        self.assertTrue(app.loot.on)
        self.backend.game_running = False                      # the window is gone
        app.refresh()
        self.assertFalse(app.loot.on)
        self.assertEqual(app.window.note_line.notes[0].short, "Loot off: game closed")

    def test_never_on_by_itself(self):
        app = self.ready()
        app.toggle_loot()
        self.play(app, enter("MapBluff", 9))                   # off at the new map
        for _ in range(3):
            app.refresh()
        self.assertFalse(app.loot.on)
        app.start_hotkeys()                                    # a changed binding
        self.assertFalse(app.loot.on)
        self.assertNotIn(CTRL_ALT_C, self.registered())

    def test_a_restarted_hotkey_manager_keeps_the_loot_key(self):
        app = self.ready()
        app.toggle_loot()
        app.start_hotkeys()
        app.hotkeys.manager.update_focus()
        self.assertTrue(app.loot.on)
        self.assertIn("loot_copy", app.hotkeys.manager.hook_keys())
        self.assertNotIn(CTRL_ALT_C, self.registered())       # never with Windows (v0.51.7)

    def test_price_check_works_as_always_in_loot_mode(self):
        """Ctrl+Alt+D in loot mode: its own copy, its own read, the price window; the loot
        flow never sees it. v0.51.7 (the maintainer's report): pressed through the keyboard hook
        and a Windows-like fake, the copy's C reaches the game; before, loot mode's
        registered Ctrl+Alt+C took it and the window said "Nothing copied"."""
        app = self.ready()
        app.toggle_loot()
        self.assertTrue(app.loot.on)
        self.backend.hovered = item_text("rare_ring")
        self.assertEqual(self.backend.press(app.hotkeys.manager, "Ctrl+D"),
                         [("price_check", True)])
        self.assertEqual(self.backend.game_keys, [CTRL_ALT_C])   # our copy, not the D
        app.copy_waiter().check()
        self.assertEqual(self.backend.reads, 1)
        self.assertEqual(app.price_window.title.text(), "Plague Whorl")
        self.assertIsNone(app.loot_flow)
        self.assertTrue(app.loot.on)

    def test_build_comparison_copies_the_same_in_loot_mode(self):
        app = self.ready()
        for on in (False, True):
            if on:
                app.toggle_loot()
            self.assertEqual(app.loot.on, on)
            app.hotkeys.manager._clock = lambda t=1000.0 + 10 * on: t
            self.backend.game_keys.clear()
            self.backend.hovered = item_text("rare_ring")
            self.assertEqual(self.backend.press(app.hotkeys.manager, "Ctrl+Alt+B"),
                             [("build_compare", True)])
            self.assertEqual(self.backend.game_keys, [CTRL_ALT_C])
            self.assertEqual(self.backend.posted, [])
            self.assertEqual(app.copy_waiter().target, "build_compare")
            app.copy_waiter().stop()

    def test_off_by_itself_when_the_keyboard_helper_stops_for_good(self):
        from windhover.ui.loot_mode import HELPER_STOPPED_SHORT
        app = self.ready()
        app.toggle_loot()
        self.assertTrue(app.loot.on)
        app._hook_clock = lambda: 500.0
        app._hook_restarts = [490.0]       # restarted 10 s ago, and ended again
        app._key_hook_stopped()
        self.assertTrue(app.key_hook_stopped)
        self.assertFalse(app.loot.on)
        self.assertNotIn("loot_copy", app.hotkeys.manager.hook_keys())
        self.assertIn(HELPER_STOPPED_SHORT, [n.short for n in app._overlay_notes()])

    def test_without_the_keyboard_helper_loot_mode_stays_off(self):
        from windhover.ui.loot_mode import KEY_TAKEN_SHORT
        app = self.ready()
        app.key_hook_stopped = True        # it stopped for good
        app.toggle_loot()
        self.assertFalse(app.loot.on)
        self.assertIn(KEY_TAKEN_SHORT, [n.short for n in app.window.note_line.notes])
        self.assertNotIn(CTRL_ALT_C, self.registered())
        self.assertNotIn("loot_copy", app.hotkeys.manager.hook_keys())

    def test_a_disabled_loot_key_keeps_loot_mode_off(self):
        """v0.79.15: the loot key's pill on Disabled: Ctrl+Alt+C is never taken, loot mode
        says why it stays off; switching the key off while loot mode is on ends it."""
        from dataclasses import replace
        from windhover.ui.loot_mode import KEY_OFF, KEY_OFF_SHORT
        app = self.ready()
        app.toggle_loot()
        self.assertTrue(app.loot.on)
        app.apply_settings(replace(app.settings, hotkeys_off=["loot_copy"]))
        app.hotkeys.manager.update_focus()
        self.assertFalse(app.loot.on)
        self.assertNotIn("loot_copy", app.hotkeys.manager.hook_keys())
        self.assertNotIn("loot_copy", {a for a, _k in app.hotkeys.manager._hotkeys.values()})
        app.toggle_loot()
        self.assertFalse(app.loot.on)
        self.assertIn(KEY_OFF_SHORT, [n.short for n in app.window.note_line.notes])
        self.assertEqual(app.loot.message, KEY_OFF)
        self.assertNotIn(CTRL_ALT_C, self.registered())
        self.assertIn("price_check", app.hotkeys.manager.hook_keys())   # the rest as before

    def test_other_hotkeys_keep_their_ids(self):
        app = self.ready()
        ids = {a: i for i, (a, _k) in app.hotkeys.manager._hotkeys.items()}
        self.assertEqual(max(ids.values()), ids["loot_copy"])   # appended, nothing moved


if __name__ == "__main__":
    unittest.main()
