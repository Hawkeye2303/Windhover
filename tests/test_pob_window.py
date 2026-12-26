"""The build comparison window, Ctrl+Alt+B (CLAUDE.md section 4g), with the fake PoB worker
(tests/fake_pob_worker.py): one copy and one clipboard read per press, never mixed up with a
price check's; a short message without a build or for things nobody wears; it opens at once
and the comparison runs on its own thread; a new press drops the old comparison; a hang,
crash or Lua error gives a message; the worker stops after the idle time and with the app;
a price check never starts it and a comparison sends no request; it opens next to the price
window without touching it, never takes focus and remembers its position."""
import dataclasses
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

import tests  # noqa: F401  (adds src/ to sys.path)
try:
    from PySide6.QtCore import QTimer
except ImportError:   # pragma: no cover
    QTimer = None
from tests.real_screen import on_a_normal_screen
from tests.test_ui import QApplication, UiTestCase, _wait_for, item_text, overlapping_widgets

FAKE = Path(__file__).with_name("fake_pob_worker.py")
SMALL_BUILD = tests.FIXTURES / "pob" / "small_build.xml"


def fake_pob_folder(root: Path, tree: str = "0_5") -> Path:
    """Just enough for check_pob_folder (and the outdated check); nothing of PoB itself."""
    folder = root / "PoB"
    for name in ("Launch.lua", "lua51.dll", "Modules/Main.lua", "Modules/Build.lua",
                 "Classes/Item.lua"):
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text("-- test\n", encoding="utf-8")
    (folder / "manifest.xml").write_text(
        '<?xml version="1.0"?><PoBVersion><Version number="0.23.1" platform="win32" '
        'branch="master"/><Source url="https://raw.githubusercontent.com/'
        'PathOfBuildingCommunity/PathOfBuilding-PoE2/{branch}/"/></PoBVersion>',
        encoding="utf-8")
    (folder / "changelog.txt").write_text("VERSION[0.23.1][2026/07/28]\n", encoding="utf-8")
    (folder / "GameVersions.lua").write_text(
        f'treeVersionList = {{ "0_4", "{tree}", }}\n', encoding="utf-8")
    return folder


@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class PobWindowBase(UiTestCase):
    """The app with a fake PoB folder, a copy of the small build and the fake worker."""

    def setUp(self):
        super().setUp()
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.folder = fake_pob_folder(self.tmp)
        self.build = self.tmp / "Twister.xml"
        shutil.copy(SMALL_BUILD, self.build)
        self.workers = []

    def make(self, mode="build", build=True, timeout=None):
        from windhover.config.settings import Settings
        from windhover.pob.client import PobWorker
        s = Settings.load(self.settings_path)
        s.pob_folder = str(self.folder)
        s.pob_build = str(self.build) if build else ""
        s.save(self.settings_path)
        app = self.make_app()

        def factory():
            worker = PobWorker(command=[sys.executable, str(FAKE), mode])
            self.workers.append(worker)
            return worker
        app.pob_worker_factory = factory
        if timeout is not None:   # a short request timeout for the hang test
            comparer, problem = app.pob_comparer()
            self.assertEqual(problem, "")
            comparer.rules = dataclasses.replace(
                comparer.rules, worker={**comparer.rules.worker, "compare_timeout_s": timeout,
                                        "load_timeout_s": timeout})
        return app

    def check(self, app, name="rare_ring"):
        """What the Ctrl+Alt+B press hands over: the copied text, read once."""
        self.assertTrue(app.show_build_compare(item_text(name)))
        return app.compare_window.build

    def texts(self, panel):
        return [w.text() for w in panel.body.findChildren(type(panel.heading))]

    def slot_buttons(self, panel):
        from windhover.ui.build_panel import SlotButton
        return [b.text() for b in panel.body.findChildren(SlotButton)]

    def wait_result(self, app, panel, states=("result", "message"), seconds=15):
        _wait_for(lambda: panel.state in states and app._pob_job is None, seconds)
        self.assertIn(panel.state, states)



@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class PobWindowTests(PobWindowBase):
    # ---- when it shows ----

    def test_no_build_says_so_and_starts_nothing(self):
        app = self.make(build=False)
        panel = self.check(app)
        w = app.compare_window
        self.assertTrue(w.isVisible())
        self.assertEqual(w.title.text(), "Plague Whorl")
        self.assertEqual(panel.state, "message")
        self.assertEqual(self.texts(panel), ["No build chosen: pick your Path of Building "
                                             "build on the Build page."])
        self.assertEqual(self.workers, [])
        self.assertIsNone(app._pob_job)

    def test_the_games_icon_character_is_never_compared(self):   # 1.0.15.34
        app = self.make(build=False)
        text = item_text("rare_ring")
        with_icon = text.replace(" to ", " to \u200b")
        self.assertNotEqual(with_icon, text)
        self.assertTrue(app.show_build_compare(with_icon))
        self.assertEqual(app.compare_window.item_text, text)

    def test_things_nobody_wears_say_so_and_start_nothing(self):
        app = self.make()
        seen = 0
        for name in ("chaos", "rare_t15_waystone", "rare_irradiated_tablet"):
            path = tests.FIXTURES / "items" / "advanced" / f"{name}.txt"
            if not path.exists():
                continue
            seen += 1
            with self.subTest(name):
                panel = self.check(app, name)
                self.assertEqual(panel.state, "message")
                self.assertIn("can't be worn", self.texts(panel)[0])
        self.assertGreater(seen, 0)
        self.assertEqual(self.workers, [])

    def test_text_that_is_not_an_item_says_so(self):
        """v0.79.7: the window opens with "Not recognised: <first line>" (it closed before)."""
        app = self.make()
        self.check(app)
        self.assertFalse(app.show_build_compare("just some text\nmore"))
        self.assertTrue(app.compare_window.isVisible())
        self.assertEqual(app.compare_window.title.text(), "No item")
        self.assertIn("Not recognised: just some text", " ".join(self.texts(app.compare_window.build)))

    def test_a_ring_is_compared_by_itself_best_slot_first(self):
        app = self.make()
        panel = self.check(app)
        self.assertTrue(panel.isVisible())
        self.assertEqual(panel.state, "running")    # open at once, filled in later
        self.assertIn("Loading Path of Building", self.texts(panel)[0])   # the first start
        self.wait_result(app, panel)
        self.assertEqual(panel.state, "result")
        best = panel.result.best
        self.assertEqual(best.slot, "Ring 2")       # the fake makes the second slot better
        texts = self.texts(panel)
        self.assertIn("replaces Old Ring 2", texts)
        buttons = self.slot_buttons(panel)
        self.assertEqual(buttons, ["★ Ring 2  +5.0 % DPS · res below cap",
                                   "Ring 1  +2.0 % DPS · res below cap"])
        self.assertIn("⚠ Fire resistance 5 % below cap", texts)
        self.assertTrue(any("Not counted by PoB: Can roll Chronomancy modifiers" in t
                            for t in texts), texts)
        self.assertIn("Twister", panel.heading.text())
        self.assertIn("level 88", panel.heading.text())
        for caption in ("DPS", "EHP", "LIFE", "ES"):   # the four tiles
            self.assertIn(caption, texts)
        # gains green, losses red; numbers in their own right-aligned cells
        t = panel.window_theme   # the in-game theme's own good and bad
        cells = {w.text(): w.styleSheet() for w in panel.body.findChildren(type(panel.heading))
                 if w.objectName() == "figure"}
        self.assertIn(t.good, cells["+50.0k"])   # 1.00M → 1.05M: short, like its values
        self.assertIn(t.bad, cells["−40"])
        self.assertIn("75% → 70%", cells)
        self.assertIn(t.bad, cells["−5%"])
        # the next comparison: the worker is running, so just "Calculating…"
        panel = self.check(app, "rare_helmet")
        self.assertEqual(self.texts(panel), ["Calculating…"])
        self.wait_result(app, panel)

    def test_a_click_on_another_slot_shows_it(self):
        app = self.make()
        panel = self.check(app)
        self.wait_result(app, panel)
        from windhover.ui.build_panel import SlotButton
        w = app.compare_window
        height = w.height()
        button = next(b for b in panel.body.findChildren(SlotButton)
                      if b.text().startswith("Ring 1"))
        button.click()
        self.assertEqual(panel.result.slots[panel.selected].slot, "Ring 1")
        self.assertIn("replaces Old Ring 1", self.texts(panel))
        # v0.38.1: the height is the shown slot's, without unused space (was the tallest
        # slot's); the top edge stays
        self.assertEqual(w.height(), w._needed())
        selected = next(b for b in panel.body.findChildren(SlotButton) if b.property("selected"))
        self.assertTrue(selected.text().startswith("Ring 1"))

    @on_a_normal_screen   # the tall slot doesn't fit below its place on an 800 px one
    def test_the_height_follows_the_slot_shown_without_unused_space(self):
        """v0.38.1, the maintainer's report: the best ring (shown first) had a large empty area
        because another ring slot had many more changes; the window took the tallest slot."""
        app = self.make()
        panel = self.check(app)
        self.wait_result(app, panel)
        w = app.compare_window
        result = panel.result
        tall = dataclasses.replace(result.slots[1], warnings=[
            f"Requirement {n}: {n * 10} Strength" for n in range(1, 9)])
        w.show_result(dataclasses.replace(result, slots=[result.slots[0], tall]),
                      panel.heading_text)
        short_height = w.height()
        top = w.y()
        self.assertEqual(short_height, w._needed())          # the best slot: nothing unused
        panel.select(1)
        self.assertGreater(w.height(), short_height + 60)    # the tall slot: its own height
        self.assertEqual((w.height(), w.y()), (w._needed(), top))
        panel.select(0)
        self.assertEqual(w.height(), short_height)

    def test_unknown_base_says_so_instead_of_numbers(self):
        app = self.make("unknown")
        panel = self.check(app)
        self.wait_result(app, panel)
        self.assertEqual(panel.state, "message")
        texts = [w.text() for w in panel.body.findChildren(type(panel.heading))]
        self.assertEqual(texts, ["Path of Building doesn't know this item's base type"])

    def test_a_missing_pob_folder_is_a_message(self):
        app = self.make()
        shutil.rmtree(self.folder)
        panel = self.check(app)
        self.assertEqual(panel.state, "message")
        self.assertIn("Build page", panel.body.findChildren(type(panel.heading))[0].text())
        self.assertEqual(self.workers, [])

    # ---- the window never waits; a new press drops the old comparison ----

    def test_the_window_opens_at_once_while_pob_works(self):
        app = self.make("hang", timeout=30)
        started = time.perf_counter()
        panel = self.check(app)
        self.assertLess(time.perf_counter() - started, 1.0)
        self.assertTrue(app.compare_window.isVisible())
        self.assertEqual(panel.state, "running")
        self.assertIsNotNone(app._pob_job)
        app.quit()                                   # at once, maybe before PoB started
        self.app = None
        self.assertTrue(app._pob_job is None or app._pob_job.isFinished())
        self.assertFalse(any(w.alive for w in self.workers))

    def test_a_new_press_cancels_the_old_comparison(self):
        app = self.make("slowbuild")
        panel = self.check(app, "rare_ring")
        first = app._compare_generation
        panel = self.check(app, "rare_helmet")       # before the first one answered
        self.assertGreater(app._compare_generation, first)
        self.assertEqual(app.compare_window.title.text(), "Viper Salvation")
        self.assertEqual(panel.state, "running")
        self.assertEqual([t[0] for t in app._pob_tasks], ["compare"])   # one waits
        panel = self.check(app, "rare_helmet")       # a third press replaces the waiting one
        self.assertEqual([t[0] for t in app._pob_tasks], ["compare"])
        self.wait_result(app, panel, seconds=20)
        _wait_for(lambda: app._pob_job is None and not app._pob_tasks, 10)
        self.assertEqual(panel.state, "result")
        # the shown comparison is the helmet's (slots of a helmet), not the ring's
        self.assertEqual([s.slot for s in panel.result.slots], ["Helmet"])
        self.assertEqual(len(self.workers), 1)       # one worker for both

    # ---- failures never block or crash the overlay ----

    def test_a_hang_times_out_with_a_message_and_try_again(self):
        app = self.make("hang", timeout=0.5)
        panel = self.check(app)
        self.wait_result(app, panel, seconds=20)
        self.assertEqual(panel.state, "message")
        text = panel.body.findChildren(type(panel.heading))[0].text()
        self.assertIn("took longer than", text)
        self.assertTrue(panel.button.isVisible())
        self.assertEqual(panel.button.text(), "Try again")
        self.assertFalse(self.workers[0].alive)      # the hung worker was stopped

    def test_a_crash_gives_a_message_and_try_again_starts_it_anew(self):
        app = self.make("crash")
        panel = self.check(app)
        self.wait_result(app, panel)
        self.assertEqual(panel.state, "message")
        self.assertIn("stopped unexpectedly", panel.body.findChildren(type(panel.heading))[0].text())
        panel.button.click()
        self.wait_result(app, panel)
        self.assertEqual(len(self.workers), 2)       # a fresh worker for the retry

    def test_a_lua_error_is_a_message(self):
        app = self.make("error")
        panel = self.check(app)
        self.wait_result(app, panel)
        self.assertEqual(panel.state, "message")
        self.assertIn("attempt to index nil", panel.body.findChildren(type(panel.heading))[0].text())

    # ---- the worker's life ----

    def test_idle_time_and_quitting_end_the_worker(self):
        app = self.make()
        panel = self.check(app)
        self.wait_result(app, panel)
        worker = self.workers[0]
        self.assertTrue(worker.alive)
        self.assertTrue(app._pob_idle.isActive())
        self.assertGreater(app._pob_idle.interval(), 5 * 60_000 - 5_000)   # 5 min by default
        self.assertLessEqual(app._pob_idle.interval(), 5 * 60_000)
        app._pob_idle.timeout.emit()                  # 5 minutes later
        self.assertFalse(worker.alive)
        panel = self.check(app)                       # the next comparison starts it again
        self.wait_result(app, panel)
        self.assertEqual(len(self.workers), 2)
        second = self.workers[1]
        self.assertTrue(second.alive)
        app.quit()
        self.app = None
        self.assertFalse(second.alive)

    def test_quitting_during_a_comparison_ends_it(self):
        app = self.make("hang", timeout=30)
        self.check(app)
        _wait_for(lambda: bool(self.workers) and self.workers[0].alive, 10)
        started = time.perf_counter()
        app.quit()
        self.app = None
        self.assertLess(time.perf_counter() - started, 8)
        self.assertFalse(self.workers[0].alive)

    def test_changing_the_build_ends_the_worker(self):
        app = self.make()
        panel = self.check(app)
        self.wait_result(app, panel)
        worker = self.workers[0]
        other = self.tmp / "Other.xml"
        shutil.copy(SMALL_BUILD, other)
        app.set_pob(pob_build=str(other))
        self.assertFalse(worker.alive)
        self.assertIsNone(app._pob)
        self.assertEqual(self.saved().pob_build, str(other))

    # ---- the price check never involves PoB; a comparison sends nothing ----

    def test_a_price_check_never_starts_the_pob_worker(self):
        app = self.make()
        self.assertTrue(app.show_price_check(item_text("rare_ring")))
        _wait_for(lambda: not app._jobs, 5)
        self.assertEqual(self.workers, [])
        self.assertIsNone(app._pob)
        self.assertIsNone(app._pob_job)
        self.assertIsNone(app.compare_window)
        self.assertFalse(hasattr(app.price_window, "build"))   # no "Your build" section

    def test_a_comparison_sends_no_request(self):
        class NoNetwork:
            requests = []

            def request(self, *args, **kwargs):   # pragma: no cover - must never run
                NoNetwork.requests.append(args)
                raise AssertionError("a comparison sent a request")
        app = self.make()
        app._http = NoNetwork()
        panel = self.check(app)
        self.wait_result(app, panel)
        self.assertEqual(panel.state, "result")
        self.assertEqual(NoNetwork.requests, [])
        self.assertIsNone(app._trade)               # no pricing client was even built
        self.assertIsNone(app._prices)
        self.assertIsNone(app.price_window)

    # ---- next to the price window; focus, position, layout ----

    def test_both_windows_open_together_and_never_touch_each_other(self):
        from PySide6.QtCore import QPoint
        app = self.make()
        self.assertTrue(app.show_price_check(item_text("rare_ring")))
        price = app.price_window
        price.move(QPoint(900, 150))
        price_state = (price.pos(), price.size(), price.title.text(), price.isVisible())
        panel = self.check(app, "rare_helmet")
        self.wait_result(app, panel)
        compare = app.compare_window
        self.assertTrue(compare.isVisible())
        self.assertEqual((price.pos(), price.size(), price.title.text(), price.isVisible()),
                         price_state)               # opening the comparison left it alone
        self.assertEqual(compare.title.text(), "Viper Salvation")
        compare_state = (compare.pos(), compare.size(), compare.title.text(),
                         panel.state, [s.slot for s in panel.result.slots])
        self.assertTrue(app.show_price_check(item_text("rare_helmet")))   # a new price check
        self.assertEqual((compare.pos(), compare.size(), compare.title.text(),
                          panel.state, [s.slot for s in panel.result.slots]), compare_state)
        self.assertTrue(compare.isVisible())
        self.assertTrue(price.isVisible())
        compare.close_window()                      # closing one leaves the other open
        self.assertTrue(price.isVisible())
        self.check(app)
        price.close_window()
        self.assertTrue(app.compare_window.isVisible())
        self.assertIsNot(app.compare_window, app.price_window)
        self.wait_result(app, app.compare_window.build)

    def test_every_theme_and_a_switch_while_open_keep_the_contents_rings(self):
        """C5 (v0.35.2): rings, weapons and jewels in each in-game theme with nothing cut
        off or overlapping; a theme switch while open keeps the slot shown and the texts,
        and draws it in the new theme's colours."""
        self.themes_while_open("build", "rare_ring")

    def test_every_theme_and_a_switch_while_open_keep_the_contents_weapons(self):
        self.themes_while_open("weapon", "rare_wand")

    def test_every_theme_and_a_switch_while_open_keep_the_contents_jewels(self):
        self.themes_while_open("radius", "rare_diamond")

    def test_every_theme_state_and_scale_with_the_windows_fonts(self):
        """C5 with the real Windows fonts at 100, 125 and 150 % display scaling (a
        subprocess: tests/compare_fit.py): three rings with fifteen changed stats and More
        open, a weapon in both sets, loading and an error; nothing overlaps or is cut; at
        100 % on 1920 x 1080 with a 48 px taskbar nothing scrolls (above, it may scroll:
        the window is never taller than the screen)."""
        import json
        import os
        import subprocess
        script = Path(__file__).resolve().parent / "compare_fit.py"
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "screen.json").write_text(json.dumps({"screens": [{
                "name": "s", "x": 0, "y": 0, "width": 1920, "height": 1080,
                "logicalDpi": 96, "physicalDpi": 96}]}), encoding="utf-8")
            for factor in ("1", "1.25", "1.5"):
                env = dict(os.environ, QT_QPA_PLATFORM="offscreen:configfile=screen.json",
                           QT_SCALE_FACTOR=factor, QT_QPA_FONTDIR="C:/Windows/Fonts")
                done = subprocess.run([sys.executable, str(script)], capture_output=True,
                                      text=True, env=env, timeout=120, cwd=d)
                self.assertEqual(done.returncode, 0, done.stderr[-2000:])
                result = json.loads(done.stdout.strip().splitlines()[-1])
                screen = result.pop("screen")
                for case, found in result.items():
                    with self.subTest(factor=factor, case=case):
                        self.assertEqual(found["overlap"], [])
                        self.assertEqual(found["squeezed"], [])
                        self.assertLessEqual(found["height"], screen - 40)
                        if factor == "1":
                            self.assertLessEqual(found["needed"], 1080 - 48 - 40)
                            self.assertGreaterEqual(found["height"], found["needed"])

    def themes_while_open(self, mode, item):
        from tests.layout_check import squeezed
        from windhover.ui import themes
        from windhover.ui.build_panel import SlotButton
        app = self.make(mode)
        panel = self.check(app, item)
        self.wait_result(app, panel)
        w = app.compare_window
        buttons = panel.body.findChildren(SlotButton)
        if buttons:   # show another slot than the best: the switch must keep it
            buttons[-1].click()
        selected, texts = panel.selected, self.texts(panel)
        for key in ("gold", "blue", "violet"):
            with self.subTest(mode=mode, theme=key):
                app.set_theme("ingame", key)
                QApplication.processEvents()
                t = themes.get(key)
                self.assertIs(w.window_theme, t)
                self.assertIs(panel.window_theme, t)
                self.assertEqual(panel.selected, selected)
                self.assertEqual(self.texts(panel), texts)
                self.assertEqual(overlapping_widgets(w), [])
                self.assertEqual(squeezed(w), [])
                self.assertGreaterEqual(w.height(), w._needed())
                colours = " ".join(f.styleSheet() for f in
                                   panel.body.findChildren(type(panel.heading))
                                   if f.objectName() == "figure")
                self.assertTrue(t.good in colours or t.bad in colours, colours)

    def test_focus_rules_and_layout(self):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QWidget
        app = self.make()
        panel = self.check(app)
        self.wait_result(app, panel)
        w = app.compare_window
        for flag in (Qt.WindowType.WindowStaysOnTopHint, Qt.WindowType.FramelessWindowHint,
                     Qt.WindowType.Tool, Qt.WindowType.WindowDoesNotAcceptFocus):
            self.assertTrue(w.windowFlags() & flag, flag)
        self.assertTrue(w.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating))
        self.assertTrue(w.windowHandle().flags() & Qt.WindowType.WindowDoesNotAcceptFocus)
        # (offscreen Qt activates any shown window on its own event pass, so isActiveWindow()
        # says nothing here; the no-activate flag does)
        for widget in w.findChildren(QWidget):
            self.assertNotEqual(widget.focusPolicy(), Qt.FocusPolicy.StrongFocus, widget)
        self.assertEqual(overlapping_widgets(w), [])
        self.assertGreaterEqual(w.height(), w._needed())
        from windhover.ui.price_window import WIDTH
        from windhover.ui.compare_window import MAX_WIDTH
        # v0.56.1: as wide as the content needs (the tests' fallback font is wider than
        # Windows' fonts), never narrower than the price window, never wider than MAX_WIDTH
        self.assertGreaterEqual(w.width(), WIDTH)
        self.assertLessEqual(w.width(), MAX_WIDTH)
        from tests.layout_check import squeezed
        from tests.cut_check import cut_widgets
        QApplication.processEvents()   # the scroll area lays its content out on the next pass
        self.assertEqual(squeezed(w), [])
        self.assertEqual(cut_widgets(w), [])
        # a shorter content shrinks the window again
        height = w.height()
        self.check(app, "chaos")
        self.assertLess(w.height(), height)
        self.assertEqual(overlapping_widgets(w), [])
        # ✕ closes it
        close = next(b for b in w.findChildren(type(panel.button)) if b.text() == "✕")
        close.click()
        self.assertFalse(w.isVisible())

    # ---- weapon sets, jewels, the best-slot rule (v0.30.0) ----

    def test_weapons_show_both_weapon_sets_and_equip_into_the_chosen_hand(self):
        app = self.make("weapon")
        panel = self.check(app, "rare_wand")
        self.wait_result(app, panel)
        buttons = self.slot_buttons(panel)
        self.assertEqual(len(buttons), 4, (panel.state, self.texts(panel)))
        self.assertEqual(buttons[0].split("  ")[0], "I · Main hand")   # set I first, main hand first
        best = [b for b in buttons if b.startswith("★")]
        self.assertEqual(best, ["★ II · Main hand  +30.0 % DPS"])
        self.assertEqual({b.split("  ")[0].lstrip("★ ") for b in buttons},
                         {"I · Main hand", "I · Off-hand", "II · Main hand", "II · Off-hand"})
        texts = self.texts(panel)
        self.assertIn("Weapon set II · Main hand", texts)   # the chip
        # each set is compared with the build using that set: set I's DPS from its own base
        set_one = next(s for s in panel.result.slots if s.slot == "Weapon 1")
        self.assertAlmostEqual(set_one.dps.pct, 10.0, places=3)
        # "Equip" goes into the shown set and hand
        from windhover.ui.build_panel import SlotButton
        next(b for b in panel.body.findChildren(SlotButton)
             if b.slot.slot == "Weapon 2").click()
        sent = []
        app.pob_equip = sent.append
        panel.equip_clicked.disconnect()
        panel.equip_clicked.connect(app.pob_equip)
        next(b for b in panel.body.findChildren(type(panel.button))
             if b.text() == "Equip").click()
        self.assertEqual(sent, ["Weapon 2"])

    def test_an_empty_weapon_set_shows_no_dps_and_no_star(self):
        """1.0.2.12, the user's report: with a staff, set II (empty in their PoB build) showed
        "★ II · Main hand +128.9 % DPS"; Essence Drain is never cast from it. Now its DPS is
        "—" with the reason, the ★ is on set I, and set II keeps its defence numbers."""
        from windhover.ui.build_panel import SlotButton
        app = self.make("staff")
        panel = self.check(app, "rare_wand")
        self.wait_result(app, panel)
        buttons = self.slot_buttons(panel)
        self.assertEqual([b for b in buttons if b.startswith("★")], ["★ I · Main hand  −52.9 % DPS"])
        self.assertFalse(any("128.9" in b for b in buttons), buttons)
        next(b for b in panel.body.findChildren(SlotButton)
             if b.slot.slot == "Weapon 1 Swap").click()
        texts = self.texts(panel)
        reason = ("Weapon set II is empty in your Path of Building build: Essence Drain is "
                  "played with set I")
        self.assertIn(reason, texts)
        self.assertIn("—", texts)
        self.assertIn("+28", texts)                     # Life stays
        self.assertFalse(any("128.9" in t for t in texts), texts)

    def test_a_removed_off_hand_is_named(self):
        """Part 1 of 2026-12-08: when the new main hand can't be held with the off-hand (PoB's
        own rule), the window says so; a bow keeps its quiver and says nothing."""
        from windhover.ui.build_panel import SlotButton
        app = self.make("bow")
        panel = self.check(app, "rare_bow")
        self.wait_result(app, panel)
        buttons = {b.slot.slot: b for b in panel.body.findChildren(SlotButton)}
        buttons["Weapon 1"].click()
        texts = self.texts(panel)
        self.assertIn("replaces Old Bow", texts)
        self.assertFalse(any(t.startswith("also removes") for t in texts))
        buttons = {b.slot.slot: b for b in panel.body.findChildren(SlotButton)}
        buttons["Weapon 1 Swap"].click()
        texts = self.texts(panel)
        self.assertIn("replaces Old Club", texts)
        self.assertIn("also removes Old Shield", texts)
        self.assertIn("also removes Old Shield", buttons["Weapon 1 Swap"].toolTip())

    def test_a_weapon_that_changes_no_dps_points_to_the_build_page(self):
        from windhover.pob.view import from_raw
        from windhover.ui.build_panel import DPS_HINT
        app = self.make("weapon")
        panel = self.check(app, "rare_wand")
        self.wait_result(app, panel)
        self.assertNotIn(DPS_HINT, self.texts(panel))
        result = panel.result
        for slot in result.slots:     # as if the DPS skill used no weapon
            slot.dps.after = slot.dps.before
        app.compare_window.show_result(result, "YOUR BUILD")
        self.assertIn(DPS_HINT, self.texts(panel))

    def test_a_skill_without_dps_shows_pick_a_skill(self):
        app = self.make()
        panel = self.check(app)
        self.wait_result(app, panel)
        result = panel.result
        for slot in result.slots:     # as if the DPS skill did no damage (a trigger skill)
            slot.dps.before = slot.dps.after = 0.0
        app.compare_window.show_result(result, "YOUR BUILD")
        label = next(w for w in panel.body.findChildren(type(panel.heading))
                     if w.text() == "Pick a skill")
        self.assertIn("Build page", label.toolTip())
        self.assertNotIn("—", [w.text() for w in label.parent().findChildren(type(panel.heading))])

    def test_jewels_are_a_table_special_ones_apart_and_never_best(self):
        from windhover.ui.build_panel import ClickRow, JEWELS_SHOWN
        app = self.make("jewel")
        panel = self.check(app, "rare_diamond")
        self.wait_result(app, panel)
        result = panel.result
        self.assertEqual(result.best.slot, "Jewel 6")          # the biggest EHP of the normal ones
        self.assertTrue(result.slots[-1].unreliable)           # the Timeless jewel: last
        rows = panel.body.findChildren(ClickRow)
        self.assertEqual(len(rows), JEWELS_SHOWN)              # five, then "Show all"
        buttons = {b.text(): b for b in panel.body.findChildren(type(panel.button))}
        self.assertIn("▸ Show all (6)", buttons)
        self.assertIn("▸ Unique and special jewels (1)", buttons)
        buttons["▸ Unique and special jewels (1)"].click()
        rows = panel.body.findChildren(ClickRow)
        self.assertEqual(len(rows), JEWELS_SHOWN + 1)
        timeless = rows[-1]
        self.assertIn("can't be compared reliably", [w.text() for w in
                                                     timeless.findChildren(type(panel.heading))])
        timeless.click = lambda: timeless._on_click()
        timeless.click()                                       # its details
        self.assertTrue(panel.result.slots[panel.selected].unreliable)
        self.assertTrue(any("can't be compared reliably" in t for t in self.texts(panel)))

    def test_jewel_base_types_radius_tag_and_numbers_never_cut(self):
        """Part 2 of 2026-12-08: 'Rapture Shine · Time-Lost Emerald', a Radius tag, a note
        under the tiles, a plain jewel within 1 % suggested instead, numbers never cut."""
        from PySide6.QtGui import QFontMetrics
        from windhover.ui.build_panel import ClickRow, NameBaseLabel, RADIUS_MARK, RADIUS_TIP
        app = self.make("radius")
        panel = self.check(app, "rare_diamond")
        self.wait_result(app, panel)
        app.compare_window.repaint()
        self.assertEqual(panel.result.best.slot, "Jewel 2")    # +0.3 % beats the Time-Lost +1.1 %
        texts = self.texts(panel)
        self.assertIn("★ Plague Dream · Diamond", texts)   # the label's text: the full line
        self.assertIn("Rapture Shine · Time-Lost Emerald", texts)
        self.assertIn("replaces Plague Dream · Diamond", texts)
        tags = [w for w in panel.body.findChildren(type(panel.heading))
                if w.objectName() == "radiusTag"]
        self.assertEqual(len(tags), 1)                         # Rapture Shine's row (Timeless: closed)
        self.assertEqual(tags[0].toolTip(), RADIUS_TIP)
        self.assertEqual(tags[0].text(), RADIUS_MARK)          # a small symbol (v0.43.0)
        for row in panel.body.findChildren(ClickRow):          # numbers are never cut
            for label in row.findChildren(type(panel.heading)):
                if label.objectName() == "figure" and label.text():
                    need = QFontMetrics(label.font()).horizontalAdvance(label.text())
                    self.assertGreaterEqual(label.width(), need, label.text())
        rapture = next(r for r in panel.body.findChildren(ClickRow)
                       if any(w.text().startswith("Rapture") for w in
                              r.findChildren(type(panel.heading))))
        rapture._on_click()
        texts = self.texts(panel)
        self.assertIn("replaces Rapture Shine · Time-Lost Emerald", texts)
        self.assertIn("Replaces a Time-Lost jewel: check its radius bonuses", texts)
        # a row's jewel name is shortened only once its base is gone (v0.43.0: "Rapt…" was
        # cut while the base showed in full; this fake's huge numbers leave little room)
        for row in panel.body.findChildren(ClickRow):
            for label in row.findChildren(NameBaseLabel):
                name, base = label.parts(label.width())
                if name != label._prefix + label._name:
                    self.assertEqual(base, "", name)
        # short of room the base gives way first (shortened, then left out), then the name
        label = NameBaseLabel("Armageddon Glisten of the Endless Night", "Time-Lost Emerald")
        fm = QFontMetrics(label.font())
        full = fm.horizontalAdvance("Armageddon Glisten of the Endless Night")
        small = QFontMetrics(label._small)
        name, base = label.parts(full + small.horizontalAdvance(" · Time-Lo…") + 2)
        self.assertEqual(name, "Armageddon Glisten of the Endless Night")
        self.assertTrue(base.startswith(" · Time") and base.endswith("…"), base)
        self.assertEqual(label.parts(full + 5), ("Armageddon Glisten of the Endless Night", ""))
        name, base = label.parts(full - 40)
        self.assertTrue(name.startswith("Armageddon") and name.endswith("…"))
        self.assertEqual(base, "")

    def starred(self, panel):
        from windhover.ui.build_panel import ClickRow
        return [w.text() for row in panel.body.findChildren(ClickRow)
                for w in row.findChildren(type(panel.heading)) if w.text().startswith("★")]

    def test_a_unique_jewel_that_only_ties_is_not_suggested(self):
        """Part 1 of 2026-12-08 (second round): Heart of the Well only tied with Rapture
        Shine and sat starred in the collapsed group."""
        app = self.make("unique_tie")
        panel = self.check(app, "rare_diamond")
        self.wait_result(app, panel)
        self.assertEqual(panel.result.best.slot, "Jewel 3")     # the plain Diamond (radius rule)
        self.assertEqual(self.starred(panel), ["★ Plague Dream · Diamond"])
        self.assertFalse(panel.special_open)

    def test_a_suggested_unique_jewel_opens_its_group(self):
        app = self.make("unique_lead")
        panel = self.check(app, "rare_diamond")
        self.wait_result(app, panel)
        self.assertEqual(panel.result.best.slot, "Jewel 1")
        self.assertTrue(panel.special_open)
        self.assertEqual(self.starred(panel), ["★ Heart of the Well · Diamond"])
        buttons = [b.text() for b in panel.body.findChildren(type(panel.button))]
        self.assertIn("▾ Unique and special jewels (2)", buttons)
        panel.rerank("dps")                 # no DPS lead: the plain socket, group stays open
        self.assertEqual(panel.result.best.slot, "Jewel 3")
        self.assertEqual(self.starred(panel), ["★ Plague Dream · Diamond"])

    def test_the_best_slot_rule_reranks_without_recalculating(self):
        app = self.make("weapon")
        panel = self.check(app, "rare_wand")
        self.wait_result(app, panel)
        workers = len(self.workers)
        app.set_pob(pob_rank_mode="ehp")
        self.assertEqual(self.saved().pob_rank_mode, "ehp")
        self.assertEqual(panel.result.rank_mode, "ehp")
        self.assertIsNone(app._pob_job)                        # nothing recalculated
        self.assertEqual(len(self.workers), workers)

    # ---- how long PoB stays loaded (the Build page) ----

    def test_keep_loaded_default_and_a_change_applies_to_the_running_worker(self):
        app = self.make()
        self.assertEqual(app.settings.pob_idle_minutes, 5)
        panel = self.check(app)
        self.wait_result(app, panel)
        worker = self.workers[0]
        self.assertLessEqual(app._pob_idle.interval(), 5 * 60_000)
        app.set_pob(pob_idle_minutes=30)                       # longer: re-armed, still running
        self.assertTrue(app._pob_idle.isActive())
        self.assertGreater(app._pob_idle.interval(), 29 * 60_000)
        self.assertTrue(worker.alive)
        app._pob.last_used -= 60                               # used a minute ago
        app.set_pob(pob_idle_minutes=0.5)                      # 30 s: already passed
        self.assertFalse(worker.alive)                         # closed right away
        self.assertFalse(app._pob_idle.isActive())
        # the result stays visible and slots still switch without PoB
        self.assertEqual(panel.state, "result")
        panel.select(1)
        self.assertEqual(panel.result.slots[panel.selected].slot, "Ring 1")
        self.assertEqual(len(self.workers), 1)

    def test_keep_loaded_unlimited_until_the_app_quits(self):
        app = self.make()
        app.set_pob(pob_idle_minutes=0)
        self.assertEqual(self.workers, [])                      # starts only on a comparison
        panel = self.check(app)
        self.wait_result(app, panel)
        worker = self.workers[0]
        self.assertFalse(app._pob_idle.isActive())              # no timer at all
        app._pob.last_used -= 24 * 3600
        app.set_pob(pob_idle_minutes=0)
        app._pob_arm_idle()
        self.assertTrue(worker.alive)
        app.quit()                                             # always ends with the app
        self.app = None
        self.assertFalse(worker.alive)

    def test_keep_loaded_never_closes_during_a_calculation(self):
        app = self.make("slowbuild")
        panel = self.check(app)
        self.wait_result(app, panel)
        worker = self.workers[0]
        self.check(app, "rare_helmet")                         # a comparison running now
        self.assertIsNotNone(app._pob_job)
        app._pob.last_used -= 3600
        app.set_pob(pob_idle_minutes=0.5)
        app._pob_idle_stop()                                   # as if the timer fired now
        self.assertTrue(worker.alive)
        self.wait_result(app, panel)
        _wait_for(lambda: app._pob_job is None and not app._pob_tasks, 10)
        self.assertTrue(app._pob_idle.isActive())               # armed again afterwards
        self.assertTrue(worker.alive)

    def test_its_position_is_remembered(self):
        from PySide6.QtCore import QPoint
        app = self.make(build=False)
        self.check(app)
        w = app.compare_window
        w.move(QPoint(321, 234))
        w.moved.emit(w.pos())                       # the end of a drag
        self.assertEqual((self.saved().compare_window_x, self.saved().compare_window_y),
                         (321, 234))
        app.quit()
        self.app = None
        app = self.make(build=False)
        self.check(app)
        self.assertEqual(app.compare_window.pos(), QPoint(321, 234))


@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class BuildCompareHotkeyTests(PobWindowBase):
    """Ctrl+Alt+B: like the price check, one Ctrl+Alt+C and one clipboard read per press,
    only while PoE2 is in front, with the same 1 s guard; the two keys never share a read."""

    def setUp(self):
        super().setUp()
        self.now = 1000.0

    def ready(self, hovered="rare_ring", build=True):
        from tests.test_hotkeys import GAME
        app = self.make(build=build)
        app.copy_waiter()._clock = lambda: self.now
        app.hotkeys.manager._clock = lambda: self.now
        self.backend.window = GAME
        self.backend.hovered = item_text(hovered) if hovered else None
        app.hotkeys.manager.update_focus()
        return app

    def press(self, app, key="B"):
        """A real WM_HOTKEY (its id from the manager: ids follow the sorted action names)."""
        import ctypes
        from ctypes import wintypes
        from PySide6.QtCore import QByteArray
        from tests.test_ui import hotkey_id as id_of
        hotkey_id = id_of(app, {"B": "build_compare", "D": "price_check"}[key])
        msg = wintypes.MSG(hWnd=None, message=0x0312, wParam=hotkey_id,
                           lParam=(ord(key) << 16) | {"B": 0x3, "D": 0x2}[key])   # Ctrl+D
        return app.hotkeys.nativeEventFilter(QByteArray(b"windows_dispatcher_MSG"),
                                             ctypes.addressof(msg))

    def test_default_binding_and_its_checks(self):
        from windhover.hotkeys.bindings import COPY_ACTIONS, TOOL_KEYS, check_binding
        app = self.ready(build=False)
        self.assertEqual(app.hotkey_bindings()["build_compare"], "Ctrl+Alt+B")
        self.assertEqual(TOOL_KEYS["Ctrl+Alt+B"][0], "build_compare")
        self.assertIn("build_compare", COPY_ACTIONS)
        bindings = app.hotkey_bindings()
        self.assertIsNone(check_binding("Ctrl+Alt+B", "build_compare", bindings))
        self.assertIn("Shift can't be part", check_binding("Ctrl+Shift+F7", "build_compare",
                                                           bindings) or "")
        self.assertIn("reserved", check_binding("Ctrl+D", "build_compare", bindings) or "")
        self.assertIn("reserved", check_binding("Ctrl+Alt+B", "price_check", bindings) or "")
        self.assertIsNone(check_binding("Ctrl+F7", "build_compare", bindings))
        self.assertIn(1, self.backend.registered)   # registered while the game is in front

    def test_one_press_sends_one_copy_reads_once_and_opens_the_compare_window(self):
        from windhover.hotkeys.copy import item_copy_events
        app = self.ready(build=False)
        self.assertEqual(self.press(app), (True, 0))
        self.assertEqual(self.backend.sent, [item_copy_events(ctrl_held=True, alt_held=True)])
        self.assertEqual(self.backend.reads, 0)
        app.copy_waiter().check()
        self.assertEqual(self.backend.reads, 1)
        for _ in range(3):
            app.copy_waiter().check()
        self.assertEqual(self.backend.reads, 1)           # exactly one read per press
        self.assertTrue(app.compare_window.isVisible())
        self.assertEqual(app.compare_window.title.text(), "Plague Whorl")
        self.assertIsNone(app.price_window)               # never priced
        self.press(app)                                   # within 1 s: the guard
        self.assertEqual(len(self.backend.sent), 1)
        self.now += 2
        self.backend.window = ("Notes - Editor", "Notepad")
        self.press(app)                                   # the game isn't in front
        self.assertEqual(len(self.backend.sent), 1)
        self.assertEqual(self.backend.reads, 1)

    def test_the_two_keys_in_quick_succession_never_share_a_read(self):
        app = self.ready(build=False)
        # Ctrl+D, then Ctrl+Alt+B before the price check's copy arrived: the waiting read
        # is replaced, so the one read goes to the compare window only.
        self.press(app, "D")
        self.backend.hovered = item_text("rare_helmet")
        self.press(app, "B")
        copies = [e for batch in self.backend.sent for e in batch if e.vk == ord("C")]
        self.assertEqual(len(copies), 4)       # one copy per press: C down and up
        app.copy_waiter().check()
        for _ in range(3):
            app.copy_waiter().check()
        self.assertEqual(self.backend.reads, 1)
        self.assertIsNone(app.price_window)
        self.assertEqual(app.compare_window.title.text(), "Viper Salvation")
        # the other way round, later: the text goes to the price window only
        self.now += 2
        self.backend.hovered = item_text("rare_ring")
        self.press(app, "B")
        self.press(app, "D")
        app.copy_waiter().check()
        app.copy_waiter().check()
        self.assertEqual(self.backend.reads, 2)
        self.assertEqual(app.price_window.title.text(), "Plague Whorl")
        self.assertEqual(app.compare_window.title.text(), "Viper Salvation")   # unchanged
        # each key with its copy finished first: each window gets its own item
        self.now += 2
        self.backend.hovered = item_text("rare_helmet")
        self.press(app, "D")
        app.copy_waiter().check()
        self.backend.hovered = item_text("rare_ring")
        self.press(app, "B")
        app.copy_waiter().check()
        self.assertEqual(self.backend.reads, 4)
        self.assertEqual(app.price_window.title.text(), "Viper Salvation")
        self.assertEqual(app.compare_window.title.text(), "Plague Whorl")
        self.assertTrue(app.price_window.isVisible())
        self.assertTrue(app.compare_window.isVisible())

    def test_a_failed_copy_says_so_in_the_compare_window_only(self):
        """v0.79.7 (the maintainer's request: as Ctrl+Alt+D): never closed silently."""
        app = self.ready(build=False)
        self.press(app, "D")
        app.copy_waiter().check()
        self.now += 2
        self.press(app, "B")
        app.copy_waiter().check()
        self.assertTrue(app.compare_window.isVisible())
        self.now += 2
        self.backend.hovered = None
        self.backend.clipboard = "user's own text"   # not an item: no fallback (v0.79.17)
        self.press(app, "B")
        self.now += 0.8   # past the 0.75 s wait (v0.76.12)
        app.copy_waiter().check()
        self.assertFalse(app.copy_waiter().waiting)
        self.assertTrue(app.compare_window.isVisible())
        self.assertEqual(app.compare_window.title.text(), "No item")
        self.assertIn("Nothing was copied (the game didn't respond in time)",
                      " ".join(self.texts(app.compare_window.build)))
        self.assertTrue(app.price_window.isVisible())     # left alone
        # the next press compares normally
        self.now += 2
        self.backend.hovered = item_text("rare_ring")
        self.press(app, "B")
        app.copy_waiter().check()
        self.assertEqual(app.compare_window.title.text(), "Plague Whorl")


@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class CompareWindowPinTests(PobWindowBase):
    """v0.45.0: several comparison windows. One current (unpinned) window; pinning keeps a
    window with its item as a small card and the next item opens in a new window; up to five
    pinned; unpinning makes a window the current one; ✕ closes one, Esc only the current one,
    "Close all" from two pinned on; a changed build marks pinned cards "Older build"; one
    shared click-outside watcher; closed windows are freed; never takes focus."""

    def setUp(self):
        super().setUp()
        from windhover.ui import outside_click
        outside_click._open.clear()
        self.addCleanup(outside_click._open.clear)

    def manager(self, app, rect=(0, 0, 100, 100)):
        """The app's windows with a fake shared watcher (started off Windows too); each
        window's rectangle comes from its geometry."""
        from tests.test_outside_click import FakeClicks
        manager = app.compare_windows_widget()
        clicks = FakeClicks(cursor=(5000, 5000), rect=rect, group="item windows")
        manager.set_watcher(clicks)
        manager.watch_always = True
        manager.rect_of = lambda w: (w.x(), w.y(), w.x() + w.width(), w.y() + w.height())
        return manager, clicks

    def show(self, app, name="rare_ring"):
        """One item into the current window (its own Ctrl+Alt+B press)."""
        self.assertTrue(app.show_build_compare(item_text(name)))
        self.qt.processEvents()
        return app.compare_window

    def pin_new(self, app, name="rare_ring"):
        w = self.show(app, name)
        w.pin.click()
        self.qt.processEvents()
        return w

    def press(self, window, clicks, where):
        """A raw left press at `where` (screen pixels), seen by the window holding the
        shared watcher."""
        from PySide6.QtCore import QByteArray
        from tests.test_outside_click import message
        clicks.cursor = where
        _msg, address = message()
        result = window.nativeEvent(QByteArray(b"windows_generic_MSG"), address)
        self.qt.processEvents()
        return result

    def flush_deletes(self):
        from PySide6.QtCore import QCoreApplication, QEvent
        for _ in range(3):
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            self.qt.processEvents()

    def compare_windows_alive(self):
        from windhover.ui.compare_window import CompareWindow
        return [w for w in QApplication.topLevelWidgets() if isinstance(w, CompareWindow)]

    def test_the_limit_of_five_and_nothing_closes_to_make_room(self):
        from windhover.ui.compare_window import MAX_PINNED, PIN_TIP_FULL
        app = self.make(build=False)
        manager, _clicks = self.manager(app)
        pinned = [self.pin_new(app) for _ in range(MAX_PINNED)]
        self.assertEqual(manager.pinned, pinned)
        self.assertTrue(all(w.isVisible() and w.pinned and w.card for w in pinned))
        current = self.show(app)
        self.assertNotIn(current, pinned)
        self.assertFalse(current.pin.isEnabled())                 # greyed out, with the reason
        self.assertEqual(current.pin.toolTip(), PIN_TIP_FULL)
        current.pin.click()                                       # a disabled button: nothing
        manager.pin(current)                                      # and the manager refuses too
        self.assertFalse(current.pinned)
        self.assertEqual(len(manager.pinned), MAX_PINNED)
        self.assertTrue(all(w.isVisible() for w in pinned))       # none closed to make room
        self.assertTrue(all(w.pin.isEnabled() for w in pinned))   # pinned ones can be unpinned
        pinned[0].close_button.click()                            # one closed: room again
        self.qt.processEvents()
        self.assertTrue(current.pin.isEnabled())
        self.assertNotEqual(current.pin.toolTip(), PIN_TIP_FULL)

    def test_pinned_items_never_change(self):
        from PySide6.QtWidgets import QLabel
        app = self.make()
        manager, _clicks = self.manager(app)
        first = self.show(app, "rare_ring")
        self.wait_result(app, first.build)
        first.pin.click()
        text, title = first.item_text, first.card_name._full
        tiles_before = [w.text() for w in first.card_box.findChildren(QLabel)]
        second = self.show(app, "rare_helmet")                    # the next press: a new window
        self.assertIsNot(second, first)
        self.assertIs(app.compare_window, second)
        self.wait_result(app, second.build)
        self.assertEqual(first.item_text, text)                   # the pinned card kept its item
        self.assertEqual(first.card_name._full, title)
        self.assertEqual([w.text() for w in first.card_box.findChildren(QLabel)], tiles_before)
        self.assertNotEqual(second.title.text(), title)
        # the next item from every other source goes to the current window too
        app.compare_pasted(item_text("rare_ring"))
        self.assertIs(app.compare_window, second)
        self.assertEqual(first.item_text, text)
        self.assertEqual(first.card_name._full, title)
        # v0.46.1: the user's own item keeps Equip in a pinned window's full view
        self.assertTrue(first.build.equip_allowed)

    def test_a_pinned_own_item_can_be_equipped_from_its_full_view(self):
        """v0.46.1 (the maintainer's report: a pinned quiver already owned had no Equip): items from
        Ctrl+Alt+B (its clipboard fallback too) and the paste field keep Equip when pinned; the other pinned
        cards say "Older build", the equipping one says where its item went."""
        from PySide6.QtWidgets import QPushButton
        app = self.make()
        self.manager(app)
        other = self.show(app, "rare_helmet")
        self.wait_result(app, other.build)
        other.pin.click()
        first = self.show(app, "rare_ring")
        self.wait_result(app, first.build)
        first.pin.click()
        self.qt.processEvents()
        self.assertTrue(first.card)
        first.arrow.click()                                       # the full view
        self.qt.processEvents()
        self.assertFalse(first.card)
        equip = [b for b in first.build.body.findChildren(QPushButton) if b.text() == "Equip"]
        self.assertEqual(len(equip), 1)
        equip[0].click()
        _wait_for(lambda: app._pob_job is None and not app._pob_tasks, 15)
        self.assertTrue(app._pob.working.has_changes)
        self.assertTrue(first.build.equipped_mark.isVisible())
        self.assertFalse(first.stale)                             # it says where its item went
        self.assertTrue(other.stale)                              # the others: "Older build"

    def test_unpinning_with_a_current_window_open(self):
        import weakref
        app = self.make(build=False)
        manager, clicks = self.manager(app)
        card = self.pin_new(app, "rare_ring")
        current = self.show(app, "rare_helmet")
        self.assertEqual(clicks.hwnd, current.watch_hwnd)          # the watcher on the current one
        gone = weakref.ref(current)
        card.pin.click()                                          # unpinned
        self.qt.processEvents()
        self.assertIs(manager.current, card)                      # the current window now
        self.assertEqual(manager.pinned, [])
        self.assertFalse(card.pinned)
        self.assertFalse(card.card)                               # the full view
        self.assertFalse(card.arrow.isVisible())
        self.assertTrue(current.gone)                             # the old current one closed
        self.assertFalse(current.isVisible())
        current = None
        self.flush_deletes()
        self.assertIsNone(gone())                                 # and freed
        self.assertEqual(clicks.hwnd, card.watch_hwnd)            # the watcher moved to it

    def test_card_and_full_view_with_the_price(self):
        from windhover.ui.compare_window import CARD_WIDTH, WIDTH
        app = self.make(build=False)
        self.manager(app)
        text = item_text("rare_ring").rstrip("\n") + "\n--------\nNote: ~b/o 3 exalted\n"
        self.assertTrue(app.show_build_compare(text, source="fallback"))
        w = app.compare_window
        self.assertEqual(w.price_label.text(), "~b/o 3 exalted")  # in the full view
        self.assertTrue(w.price_label.isVisible())
        w.pin.click()
        self.qt.processEvents()
        self.assertEqual((w.width(), w.card), (CARD_WIDTH, True))
        self.assertTrue(w.card_price.isVisible())                 # and on the card, right of
        self.assertEqual(w.card_price.text(), "~b/o 3 exalted")   # base · slot
        self.assertFalse(w.price_label.isVisible())
        self.assertFalse(w.scroll.isVisible())
        self.assertTrue(w.card_name.isVisible())
        place = w.pos()
        w.arrow.click()                                           # the full view
        self.qt.processEvents()
        self.assertEqual((w.width(), w.card), (WIDTH, False))
        self.assertTrue(w.scroll.isVisible())
        w.arrow.click()                                           # the card again, in its place
        self.qt.processEvents()
        self.assertEqual((w.width(), w.card, w.pos()), (CARD_WIDTH, True, place))
        # no price in the text: none shown (never looked up)
        w2 = self.show(app, "rare_helmet")
        self.assertFalse(w2.price_label.isVisible())

    def test_a_listing_price_and_no_equip(self):
        from windhover.ui.compare_window import price_of_listing, price_of_text
        from windhover.pricing.trade import Listing
        listing = Listing(id="x", amount=1.5, currency="divine", price_type="~price",
                          indexed=None, online=True, afk=False, instant=False, item_name="",
                          item_type="Ring", ilvl=80, stack_size=1, corrupted=False, item={})
        self.assertEqual(price_of_listing(listing), "~price 1.5 divine")
        self.assertEqual(price_of_text("Rarity: Rare\nNote: ~price 2 chaos\n"), "~price 2 chaos")
        self.assertEqual(price_of_text("Rarity: Rare\nRing\n"), "")
        self.assertEqual(price_of_text("Note: ~b/o 1.5 Divine Orb  \r\nx"), "~b/o 1.5 Divine Orb")

    def test_a_note_of_many_spaces_is_read_at_once(self):
        """Review finding AH: every further space made it slower by the square, so 30,000 of
        them (invisible in a copied text) froze the app for many seconds."""
        import time
        from windhover.ui.compare_window import price_of_text
        gap = " " * 30_000
        start = time.process_time()
        for text in (f"Note: ~b/o 1 x{gap}y", f"Note: ~b/o 1{gap}", f"Note:{gap}~b/o",
                     f"Note: ~b/o{gap}", "Note: ~b/o " + "1" * 30_000):
            price_of_text(text)
        self.assertLess(time.process_time() - start, 0.5)   # several seconds before
        self.assertEqual(price_of_text(f"Note: ~b/o 1 divine{gap}"), "~b/o 1 divine")

    def test_a_paste_is_cut_to_the_length_of_a_copied_item(self):
        from PySide6.QtCore import QMimeData
        from windhover.hotkeys.clipboard import MAX_TEXT_CHARS
        from windhover.ui.pages.build import PasteField
        field, got = PasteField(), []
        field.pasted.connect(got.append)
        data = QMimeData()
        data.setText("x" * (MAX_TEXT_CHARS + 5))
        field.insertFromMimeData(data)
        self.assertEqual([len(t) for t in got], [MAX_TEXT_CHARS])

    def test_close_esc_and_close_all(self):
        from PySide6.QtCore import QEvent, Qt
        from PySide6.QtGui import QKeyEvent
        app = self.make(build=False)
        manager, _clicks = self.manager(app)
        a = self.pin_new(app)
        self.assertFalse(a.close_all.isVisible())                 # one pinned: no Close all
        b = self.pin_new(app)
        self.assertTrue(a.close_all.isVisible())                  # once, on the first card
        self.assertFalse(b.close_all.isVisible())
        current = self.show(app)
        self.assertFalse(current.close_all.isVisible())
        esc = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
        a.keyPressEvent(esc)                                      # Esc: never a pinned one
        self.assertTrue(a.isVisible())
        current.keyPressEvent(esc)                                # only the current one
        self.assertFalse(current.isVisible())
        self.assertTrue(a.isVisible() and b.isVisible())
        b.close_button.click()                                    # ✕: that one only
        self.qt.processEvents()
        self.assertEqual(manager.pinned, [a])
        self.assertFalse(a.close_all.isVisible())                 # one left
        c = self.pin_new(app)
        self.show(app)
        a.close_all.click()                                       # everything
        self.qt.processEvents()
        self.assertEqual(manager.pinned, [])
        self.assertFalse(any(w.isVisible() for w in (a, c, app.compare_window)))

    def test_clicks_outside_with_several_windows(self):
        from windhover.ui import outside_click
        from tests.test_outside_click import FakeClicks
        app = self.make(build=False)
        manager, clicks = self.manager(app)
        cards = [self.pin_new(app) for _ in range(3)]
        self.assertIsNone(clicks.hwnd)                            # only cards: nothing registered
        self.assertEqual(outside_click._open, [])
        current = self.show(app)
        clicks.rect = (current.x(), current.y(), current.x() + current.width(),
                       current.y() + current.height())
        self.assertEqual(outside_click._open, [clicks])           # one watcher for all of them
        for card in cards:                                        # a press on a card: inside
            self.assertEqual(self.press(current, clicks, (card.x() + 5, card.y() + 5)), (False, 0))
            self.assertTrue(current.isVisible())
        self.press(current, clicks, (current.x() + 5, current.y() + 5))   # on itself
        self.assertTrue(current.isVisible())
        self.assertEqual(self.press(current, clicks, (5000, 5000)), (False, 0))   # outside all
        self.assertFalse(current.isVisible())                     # the current one closes
        self.assertTrue(all(c.isVisible() for c in cards))        # the cards stay
        self.assertIsNone(clicks.hwnd)
        # with the price window as the raw mouse target (opened last): a press on a card
        # closes nothing; outside everything both item windows close, the cards stay
        current = self.show(app)
        clicks.rect = (current.x(), current.y(), current.x() + current.width(),
                       current.y() + current.height())
        price = FakeClicks(rect=(0, 0, 10, 10), group="item windows")
        price.extra = manager.card_rects
        closed = []
        price.on_outside = lambda: closed.append("price")
        price.start(99)
        _msg, address = __import__("tests.test_outside_click",
                                   fromlist=["message"]).message()
        price.cursor = (cards[0].x() + 5, cards[0].y() + 5)
        self.assertFalse(price.is_outside_press(address))
        self.qt.processEvents()
        self.assertTrue(current.isVisible())
        price.cursor = (5000, 5000)
        self.assertTrue(price.is_outside_press(address))
        _wait_for(lambda: not current.isVisible(), 2)
        self.assertFalse(current.isVisible())
        self.assertTrue(all(c.isVisible() for c in cards))
        price.stop()

    def test_older_build_marking_never_recalculates_by_itself(self):
        app = self.make()
        manager, _clicks = self.manager(app)
        card = self.show(app, "rare_ring")
        self.wait_result(app, card.build)
        card.pin.click()
        self.qt.processEvents()
        self.assertFalse(card.stale_box.isVisible())
        current = self.show(app, "rare_helmet")
        self.wait_result(app, current.build)
        submitted = []
        real = app._pob_submit
        app._pob_submit = lambda kind, *a, **k: (submitted.append((kind, k.get("key"))),
                                                 real(kind, *a, **k))
        app.set_pob_sets({"item_set": "1"})                       # the build changed
        self.qt.processEvents()
        self.assertTrue(card.stale)
        self.assertTrue(card.stale_box.isVisible())
        self.assertEqual(card.stale_label.text(), "Older build")
        self.assertTrue(card.recalc_button.isVisible())
        self.assertNotIn(("compare", id(card)), submitted)       # never by itself
        self.assertIn(("compare", id(current)), submitted)       # the current one, as before
        self.wait_result(app, current.build)
        self.assertEqual(card.build.state, "result")
        card.recalc_button.click()                                # only on its click
        self.assertIn(("compare", id(card)), submitted)
        self.assertFalse(card.stale_box.isVisible())
        self.wait_result(app, card.build)
        # Equip in the current window and the Build page's Recalculate mark it again
        for change in (lambda: app._pob_working_changed(None, compare=False),
                       lambda: app.pob_recalculate()):
            card.set_stale(False)
            change()
            _wait_for(lambda: app._pob_job is None and not app._pob_tasks, 10)
            self.assertTrue(card.stale, change)

    def test_dragged_cards_stay_and_new_ones_fit_around_them(self):
        from PySide6.QtCore import QPoint
        app = self.make(build=False)
        manager, _clicks = self.manager(app)
        a = self.pin_new(app)
        b = self.pin_new(app)
        self.assertFalse(a.geometry().intersects(b.geometry()))
        a.move(QPoint(40, 600))                                   # the user drags a card
        a.placed, a.card_pos = True, QPoint(40, 600)
        b_pos = b.pos()
        cards = [self.pin_new(app) for _ in range(3)]
        self.assertEqual(a.pos(), QPoint(40, 600))                # new ones never move them
        self.assertEqual(b.pos(), b_pos)
        every = [a, b] + cards
        current = self.show(app)
        area = current.screen().availableGeometry()
        for i, w in enumerate(every):
            self.assertTrue(area.contains(w.geometry()), w.geometry())
            for other in every[i + 1:]:
                self.assertFalse(w.geometry().intersects(other.geometry()))
            self.assertFalse(w.geometry().intersects(current.geometry()))

    def test_a_hundred_windows_leave_nothing_behind(self):
        import gc
        import tracemalloc
        import weakref
        app = self.make(build=False)
        manager, _clicks = self.manager(app)
        self.show(app)
        self.flush_deletes()
        base = len(self.compare_windows_alive())
        refs = []

        def round_trip():
            for _ in range(5):
                refs.append(weakref.ref(self.pin_new(app)))
            manager.close_all()
            self.qt.processEvents()
            self.flush_deletes()

        round_trip()   # warm-up (fonts, styles)
        gc.collect()
        tracemalloc.start()
        before = tracemalloc.get_traced_memory()[0]
        for _ in range(19):
            round_trip()
        gc.collect()
        after = tracemalloc.get_traced_memory()[0]
        tracemalloc.stop()
        self.assertEqual(len(refs), 100)
        self.assertEqual(manager.pinned, [])
        self.assertLessEqual(len(self.compare_windows_alive()), base + 1)
        self.assertEqual([r for r in refs if r() is not None], [])   # every one freed
        self.assertLess(after - before, 2_000_000, "Python memory grew")

    def test_every_theme_and_never_takes_focus(self):
        from PySide6.QtWidgets import QLabel
        from PySide6.QtCore import Qt
        from windhover.pob.view import tiles
        from windhover.ui import themes
        app = self.make()
        manager, _clicks = self.manager(app)
        card = self.show(app, "rare_ring")
        self.wait_result(app, card.build)
        card.pin.click()
        self.qt.processEvents()
        for key in ("gold", "blue", "violet"):
            app.set_theme("ingame", key)
            self.qt.processEvents()
            t = themes.get(key)
            self.assertIs(card.window_theme, t)
            want = [tile.value for tile in tiles(card._slot(), card.build.result)]
            figures = [w for w in card.card_box.findChildren(QLabel)
                       if w.objectName() == "cardFigure" and not w.parentWidget().isHidden()]
            self.assertEqual([f.text() for f in figures], want)
            tones = {tile.tone for tile in tiles(card._slot(), card.build.result)}
            sheet = " ".join(f.styleSheet() for f in figures)
            for tone, colour in (("good", t.good), ("bad", t.bad)):
                if tone in tones:
                    self.assertIn(colour, sheet)
            self.assertEqual(overlapping_widgets(card), [])
        for w in (card, self.show(app)):
            self.assertTrue(w.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus)
            self.assertTrue(w.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating))
            for button in (w.pin, w.arrow, w.close_all, w.close_button, w.recalc_button):
                self.assertEqual(button.focusPolicy(), Qt.FocusPolicy.NoFocus)

    def test_the_pin_is_no_longer_remembered(self):
        from windhover.config.settings import Settings
        s = Settings.load(self.settings_path)
        s.compare_window_pinned = True      # an old settings file
        s.save(self.settings_path)
        app = self.make(build=False)
        self.manager(app)
        w = self.show(app)
        self.assertFalse(w.pinned)          # a new comparison always opens unpinned
        w.pin.click()
        self.assertTrue(w.pinned)
        self.assertIsNot(self.show(app), w)


@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class CardPlacementTests(unittest.TestCase):
    """place_card: beside the current window's place, nearest column first, top-down, no
    overlap, on the screen; at 1920×1080 and 2560×1600."""

    def place_five(self, area, current):
        from PySide6.QtCore import QRect, QSize
        from windhover.ui.compare_window import CARD_WIDTH, place_card
        taken = []
        for height in (150, 170, 150, 190, 150):
            pos = place_card(QSize(CARD_WIDTH, height), taken, area, current)
            taken.append(QRect(pos, QSize(CARD_WIDTH, height)))
        return taken

    def check(self, width, height):
        from PySide6.QtCore import QRect, QSize
        from windhover.ui.compare_window import GAP, WIDTH
        area = QRect(0, 0, width, height - 48)          # a taskbar
        here = (width - 2 * WIDTH - 80, 120)            # default_position
        current = QRect(here[0], here[1], WIDTH, area.bottom() + 1 - here[1])
        cards = self.place_five(area, current)
        for i, card in enumerate(cards):
            self.assertTrue(area.contains(card), card)
            self.assertFalse(card.intersects(current), card)
            for other in cards[i + 1:]:
                self.assertFalse(card.adjusted(-GAP + 1, -GAP + 1, GAP - 1, GAP - 1)
                                 .intersects(other), (card, other))
        # nearest first: the first column touches the current window's left side
        self.assertEqual(cards[0].right() + 1 + GAP, current.left())
        self.assertEqual(cards[0].top(), current.top())         # lined up with its top
        return cards

    def test_1920x1080(self):
        cards = self.check(1920, 1080)
        self.assertEqual(len({c.left() for c in cards}), 1)   # five fit in one column

    def test_2560x1600(self):
        cards = self.check(2560, 1600)
        self.assertEqual(len({c.left() for c in cards}), 1)

    def test_no_room_cascades_on_the_screen(self):
        from PySide6.QtCore import QRect, QSize
        from windhover.ui.compare_window import CARD_WIDTH, place_card
        area = QRect(0, 0, 800, 400)
        current = QRect(0, 0, 790, 400)                 # nothing beside it
        taken = []
        for _ in range(5):
            pos = place_card(QSize(CARD_WIDTH, 200), taken, area, current)
            rect = QRect(pos, QSize(CARD_WIDTH, 200))
            self.assertTrue(area.contains(rect), rect)
            taken.append(rect)

    def test_around_a_dragged_card(self):
        from PySide6.QtCore import QRect, QSize
        from windhover.ui.compare_window import CARD_WIDTH, place_card
        area = QRect(0, 0, 1920, 1032)
        current = QRect(900, 120, 470, 912)
        dragged = QRect(580, 0, CARD_WIDTH, 300)        # right where the first would go
        pos = place_card(QSize(CARD_WIDTH, 150), [dragged], area, current)
        rect = QRect(pos, QSize(CARD_WIDTH, 150))
        self.assertFalse(rect.intersects(dragged))
        self.assertFalse(rect.intersects(current))
        self.assertTrue(area.contains(rect))


@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class CopiedItemTests(PobWindowBase):
    """An item copied elsewhere (the game's trade window, the trade site): Ctrl+Alt+B's
    clipboard fallback (v0.79.17) and the Build page's paste field. Ctrl+Alt+V's Compare
    copied item (v0.42.0) was removed in v0.79.22: the fallback does its work."""

    def setUp(self):
        super().setUp()
        self.now = 1000.0

    ready = BuildCompareHotkeyTests.ready
    press = BuildCompareHotkeyTests.press

    def labels(self, window) -> str:
        from PySide6.QtWidgets import QLabel
        return " ".join(label.text() for label in window.findChildren(QLabel))

    def test_ctrl_alt_b_falls_back_to_the_item_on_the_clipboard(self):
        """v0.79.17 (the first-install test): Ctrl+Alt+B sends its one copy; when nothing
        new arrives within the wait it reads the clipboard once and compares the item
        already there, saying so plainly. Still one game action and one read per press;
        text that isn't an item is the usual "Nothing was copied", neither shown nor kept.
        Ctrl+Alt+D is unchanged: no fallback."""
        from windhover.ui.compare_window import FROM_CLIPBOARD
        app = self.ready(hovered=None, build=False)
        self.backend.clipboard = item_text("rare_ring")   # copied with the trade window
        self.press(app, "B")
        self.assertEqual(len(self.backend.sent), 1)       # its one copy, as usual
        app.copy_waiter().check()
        self.assertEqual(self.backend.reads, 0)           # still waiting: nothing read
        self.now += 0.8
        app.copy_waiter().check()
        self.assertFalse(app.copy_waiter().waiting)
        self.assertEqual(self.backend.reads, 1)           # the one read of this press
        w = app.compare_window
        self.assertEqual(w.title.text(), "Plague Whorl")
        self.assertEqual(app.compare_source, "fallback")
        self.assertTrue(w.source_label.isVisibleTo(w))
        self.assertEqual(w.source_label.text(), FROM_CLIPBOARD)
        self.assertEqual(FROM_CLIPBOARD, "From your clipboard (not the item under the mouse)")
        self.assertEqual(len(self.backend.sent), 1)       # nothing more sent
        for _ in range(3):
            app.copy_waiter().check()
        self.assertEqual(self.backend.reads, 1)           # never a second read
        # text that isn't an item: the usual message, the text neither shown nor kept
        self.now += 2
        self.backend.clipboard = "my password is hunter2"
        self.press(app, "B")
        self.now += 0.8
        app.copy_waiter().check()
        self.assertEqual(self.backend.reads, 2)
        self.assertEqual(w.title.text(), "No item")
        self.assertIn("Nothing was copied", " ".join(self.texts(w.build)))
        self.assertNotIn("hunter2", self.labels(w))
        self.assertNotIn("hunter2", repr(vars(app)))
        self.assertFalse(w.source_label.isVisibleTo(w))
        # an empty clipboard or a busy one: nothing was copied, nothing retried
        for clip, busy in ((None, 0), ("", 0), (item_text("rare_ring"), 1)):
            self.now += 2
            self.backend.clipboard, self.backend.busy = clip, busy
            reads = self.backend.reads
            self.press(app, "B")
            self.now += 0.8
            app.copy_waiter().check()
            self.assertEqual(w.title.text(), "No item", (clip, busy))
            self.assertLessEqual(self.backend.reads, reads + 1)
        # Ctrl+Alt+D keeps its nothing-copied case: no fallback
        self.now += 2
        self.backend.busy = 0
        self.backend.clipboard = item_text("rare_ring")
        reads = self.backend.reads
        self.press(app, "D")
        self.now += 0.8
        app.copy_waiter().check()
        self.assertEqual(self.backend.reads, reads)                # nothing read
        self.assertNotEqual(app.price_window.title.text(), "Plague Whorl")
        # a normal press: the item under the mouse, no note
        self.now += 2
        self.backend.hovered = item_text("rare_ring")
        self.press(app, "B")
        app.copy_waiter().check()
        self.assertEqual(app.compare_source, "copy")
        self.assertEqual(w.title.text(), "Plague Whorl")
        self.assertFalse(w.source_label.isVisibleTo(w))

    def test_ctrl_alt_v_is_gone_and_an_old_setting_is_dropped(self):
        """v0.79.22: no Ctrl+Alt+V. A settings file that still holds its key (and its
        Disabled pill) loads and listens for nothing on it; since 1.0.0.36 the next save
        leaves the key out (`REMOVED_KEYS`)."""
        import json
        from windhover.config.settings import Settings
        from windhover.hotkeys.bindings import TOOL_KEYS
        data = json.loads(self.settings_path.read_text(encoding="utf-8"))
        data.update(hotkey_compare_clipboard="Ctrl+Alt+V", hotkeys_off=["compare_clipboard"])
        self.settings_path.write_text(json.dumps(data), encoding="utf-8")
        app = self.ready(build=False)
        self.assertNotIn("compare_clipboard", app.hotkey_bindings())
        self.assertNotIn("Ctrl+Alt+V", app.active_hotkey_bindings().values())
        self.assertNotIn("Ctrl+Alt+V", TOOL_KEYS)
        self.assertIsNone(app.check_hotkey("price_check", "Ctrl+Alt+V"))
        self.assertFalse(hasattr(app, "compare_clipboard"))
        app.settings.save(self.settings_path)
        kept = json.loads(self.settings_path.read_text(encoding="utf-8"))
        self.assertNotIn("hotkey_compare_clipboard", kept)
        self.assertFalse(hasattr(Settings(), "hotkey_compare_clipboard"))

    def test_plain_and_trade_site_texts_open_the_comparison(self):
        """The plain-format texts we have (trade-site exports, unverified: no real plain
        copy or trade-site copy exists yet) open the comparison through Ctrl+Alt+B's
        fallback like the advanced copy."""
        from windhover.pob.rules import item_class_of, load_rules, wearable
        app = self.ready()
        folder = tests.FIXTURES / "items" / "trade_export_unverified"
        opened = 0
        for path in sorted(folder.glob("*.txt")):
            text = path.read_text(encoding="utf-8")
            if not wearable(item_class_of(text), load_rules()):
                continue
            app.compare_fallback(text)
            self.assertEqual(app.compare_source, "fallback", path.name)
            self.assertNotEqual(app.compare_window.title.text(), "No item", path.name)
            self.wait_result(app, app.compare_window.build)
            opened += 1
        self.assertGreaterEqual(opened, 6)

    def test_the_build_page_paste_field(self):
        from PySide6.QtCore import QMimeData, Qt
        from PySide6.QtGui import QKeyEvent
        from PySide6.QtCore import QEvent
        from windhover.ui.pages.build import PASTE_NOT_ITEM, PASTE_OK
        app = self.make()
        app.open_main_window()
        app.main_window.show_page("Build")
        page = app.main_window.build_page
        field = page.paste_field
        self.assertEqual(field.contextMenuPolicy(), Qt.ContextMenuPolicy.NoContextMenu)
        reads = self.backend.reads
        # typing does nothing
        field.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_A,
                                      Qt.KeyboardModifier.NoModifier, "a"))
        self.assertEqual(field.toPlainText(), "")
        # the user's paste: the field hands it on and keeps nothing
        data = QMimeData()
        data.setText("a shopping list")
        field.insertFromMimeData(data)
        self.assertEqual(field.toPlainText(), "")
        self.assertEqual(page.paste_state.text(), PASTE_NOT_ITEM)
        self.assertIsNone(app.compare_window)
        data.setText(item_text("rare_ring"))
        field.insertFromMimeData(data)
        self.assertEqual(field.toPlainText(), "")
        self.assertEqual(page.paste_state.text(), PASTE_OK)
        self.assertEqual(app.compare_source, "paste")
        self.assertEqual(app.compare_window.title.text(), "Plague Whorl")
        self.assertEqual(self.backend.reads, reads)       # our clipboard code never ran
        self.wait_result(app, app.compare_window.build)


@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class WorkingCopyWindowTests(PobWindowBase):
    """Step 3: 'Equip' into the overlay's working copy (userdata/pob), Undo, Reset,
    and the question when the PoB file was saved again. The PoB file is never written."""

    def setUp(self):
        super().setUp()
        import hashlib
        self.build_hash = hashlib.sha1(self.build.read_bytes()).hexdigest()

    def tearDown(self):
        import hashlib
        self.assertEqual(hashlib.sha1(self.build.read_bytes()).hexdigest(), self.build_hash)
        super().tearDown()

    def working_file(self):
        from windhover.pob.build_file import WorkingCopy
        return WorkingCopy(self.settings_path.parent / "pob", self.build).path

    def equip(self, app):
        panel = self.check(app)
        self.wait_result(app, panel)
        button = next(b for b in panel.body.findChildren(type(panel.button))
                      if b.text() == "Equip")
        self.assertEqual(button.toolTip(),          # the maintainer's wording (v0.38.3)
                         "Puts the item into the overlay's copy of your build. Nothing "
                         "happens in the game, and your PoB file isn't changed.")
        self.assertFalse(panel.equipped_mark.isVisible())
        button.click()
        _wait_for(lambda: app._pob_job is None and not app._pob_tasks, 15)
        return panel

    def test_equip_goes_into_the_working_copy(self):
        app = self.make()
        panel = self.equip(app)
        self.assertEqual(panel.state, "message")
        # "✓ Equipped" beside Undo, not clickable; no Equip button left to press twice
        mark = panel.equipped_mark
        self.assertTrue(mark.isVisible())
        self.assertEqual(mark.text(), "✓ Equipped")
        self.assertFalse(mark.isEnabled())
        self.assertIs(mark.parentWidget(), panel.undo_button.parentWidget())
        self.assertFalse(any(b.text() == "Equip"
                             for b in panel.body.findChildren(type(panel.button))))
        texts = [w.text() for w in panel.body.findChildren(type(panel.heading))]
        self.assertTrue(texts[0].startswith("Equipped in Ring 2 of this tool's copy"), texts)
        self.assertTrue(panel.working_box.isVisible())
        self.assertEqual(panel.working_label.text(),
                         "Working copy: Ring 2 (Test Item) differ from the PoB file.")
        self.assertTrue(self.working_file().is_file())
        # the next comparison loads the working copy
        panel = self.check(app)
        self.wait_result(app, panel)
        self.assertTrue(app._pob.loaded.from_working_copy)
        self.assertIn("Test Item", app._pob.working.xml())
        self.assertTrue(panel.working_box.isVisible())   # still shown with the result
        self.assertFalse(panel.equipped_mark.isVisible())  # a new comparison: Equip again

    def test_undo_and_reset_take_it_back(self):
        app = self.make()
        panel = self.equip(app)
        panel.undo_button.click()
        _wait_for(lambda: app._pob_job is None and not app._pob_tasks, 15)
        self.assertFalse(self.working_file().exists())   # nothing left: the copy is gone
        self.assertFalse(panel.working_box.isVisible())
        self.assertEqual(panel.state, "result")          # compared again with the PoB file
        self.assertFalse(app._pob.loaded.from_working_copy)
        self.assertFalse(panel.equipped_mark.isVisible())
        panel = self.equip(app)
        panel.reset_button.click()
        _wait_for(lambda: app._pob_job is None and not app._pob_tasks, 15)
        self.assertFalse(self.working_file().exists())
        self.assertFalse(panel.working_box.isVisible())

    def test_a_newer_pob_file_asks_which_to_use(self):
        import os
        app = self.make()
        self.equip(app)
        later = time.time() + 120
        os.utime(self.build, (later, later))              # saved again in PoB
        self.build_hash = __import__("hashlib").sha1(self.build.read_bytes()).hexdigest()
        panel = self.check(app)
        self.assertEqual(panel.state, "question")
        buttons = {b.text(): b for b in panel.body.findChildren(type(panel.button))}
        self.assertEqual(set(buttons), {"The PoB file", "My working copy"})
        buttons["My working copy"].click()
        self.wait_result(app, panel)
        self.assertEqual(panel.state, "result")
        self.assertTrue(app._pob.loaded.from_working_copy)
        self.assertFalse(app._pob.newer_file())
        # saved again: this time the PoB file wins and the copy is forgotten
        later += 120
        os.utime(self.build, (later, later))
        panel = self.check(app)
        self.assertEqual(panel.state, "question")
        next(b for b in panel.body.findChildren(type(panel.button))
             if b.text() == "The PoB file").click()
        self.wait_result(app, panel)
        self.assertEqual(panel.state, "result")
        self.assertFalse(self.working_file().exists())
        self.assertFalse(app._pob.loaded.from_working_copy)

    def build_page(self, app):
        """The main window's Build page (the one the app refreshes after a change)."""
        app.open_main_window()
        app.main_window.show_page("Build")
        return app.main_window.build_page

    def test_the_build_page_marks_changed_slots_with_undo_and_reset(self):
        app = self.make()
        page = self.build_page(app)
        self.assertEqual(page.working_summary, "Comparisons use the PoB file as saved.")
        self.assertFalse(page.pob_working_state.isVisibleTo(page))
        self.assertFalse(page.pob_reset.isVisibleTo(page))
        self.assertFalse(any(row["changed"] for row in page.gear_rows.values()))
        self.assertFalse(page.undo_box.isVisibleTo(page))
        self.equip(app)
        page.refresh()
        self.assertTrue(page.working_summary.startswith("1 slot differs"))
        self.assertEqual(page.pob_working_state.text(), "1 change")   # above the inventory
        self.assertTrue(page.pob_working_state.isVisibleTo(page))
        self.assertTrue(page.gear_rows["Ring 2"]["changed"])
        self.assertTrue(page.gear_rows["Ring 2"]["name"].changed)      # the slot's marker
        self.assertEqual(page.gear_rows["Ring 2"]["name"].text(), "Test Item")
        # v0.32.4: the old undo buttons (waiting for deleteLater) are never shown again
        page.refresh()
        from PySide6.QtWidgets import QPushButton
        shown = [b for b in page.undo_box.findChildren(QPushButton) if b.isVisibleTo(page)]
        self.assertEqual([b.text() for b in shown], ["↶ Undo Ring 2"])
        self.assertFalse(page.gear_rows["Ring 1"]["changed"])
        self.assertTrue(page.pob_reset.isVisibleTo(page))
        self.assertFalse(page.pob_keep.isVisibleTo(page))
        # the stored numbers are the PoB file's: said so, with Recalculate
        self.assertIn("From the PoB file", page.numbers_source.text())
        self.assertIn("your equipped items", page.numbers_source.text())
        self.assertTrue(page.recalculate.isVisibleTo(page))
        page.pob_reset.click()
        _wait_for(lambda: app._pob_job is None and not app._pob_tasks, 15)
        self.assertEqual(page.working_summary, "Comparisons use the PoB file as saved.")
        self.assertFalse(self.working_file().exists())
        self.assertFalse(page.gear_rows["Ring 2"]["changed"])

    def test_undo_per_slot_on_the_build_page(self):
        app = self.make()
        page = self.build_page(app)
        self.equip(app)
        page.refresh()
        page.gear_rows["Ring 2"]["undo"].click()
        _wait_for(lambda: app._pob_job is None and not app._pob_tasks, 15)
        self.assertFalse(self.working_file().exists())   # nothing left: the copy is gone
        self.assertFalse(page.gear_rows["Ring 2"]["changed"])
        self.assertEqual(page.gear_rows["Ring 2"]["name"].text(), "Test Grip")

    def test_undo_per_slot_without_a_running_pob(self):
        app = self.make()
        page = self.build_page(app)
        self.equip(app)
        app.stop_pob()                       # e.g. the keep-loaded time passed
        app.settings.pob_folder = str(self.tmp / "nothing")   # and PoB isn't usable
        page.refresh()
        self.assertTrue(page.gear_rows["Ring 2"]["changed"])
        page.gear_rows["Ring 2"]["undo"].click()
        self.assertFalse(self.working_file().exists())
        self.assertFalse(page.gear_rows["Ring 2"]["changed"])
        self.assertIsNone(app._pob)          # nothing started

    def test_recalculate_shows_pobs_own_numbers(self):
        app = self.make()
        page = self.build_page(app)
        self.equip(app)
        page.refresh()
        self.assertEqual(page.tiles["life"].value.text(), "2,000")   # the file's
        page.recalculate.click()
        _wait_for(lambda: app._pob_job is None and not app._pob_tasks, 15)
        self.assertEqual(page.tiles["life"].value.text(), "2,222")   # PoB's, as compared
        self.assertIn("Calculated by Path of Building", page.numbers_source.text())
        self.assertEqual(page.recalculate.text(), "Recalculate")
        self.assertTrue(page.recalculate.isEnabled())
        page.gear_rows["Ring 2"]["undo"].click()          # the copy changed: the file's again
        _wait_for(lambda: app._pob_job is None and not app._pob_tasks, 15)
        self.assertEqual(page.tiles["life"].value.text(), "2,000")
        self.assertIn("From the PoB file", page.numbers_source.text())

    def test_each_build_keeps_its_own_working_copy(self):
        app = self.make()
        self.equip(app)
        first = self.working_file()
        other = self.tmp / "Other.xml"
        shutil.copy(SMALL_BUILD, other)
        app.set_pob(pob_build=str(other))
        page = self.build_page(app)
        self.assertFalse(page.gear_rows["Ring 2"]["changed"])   # the other build: untouched
        self.assertTrue(first.is_file())
        app.set_pob(pob_build=str(self.build))
        page.refresh()
        self.assertTrue(page.gear_rows["Ring 2"]["changed"])    # back: still there


@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class BuildPanelTests(UiTestCase):
    def test_jewel_sockets_get_no_equip_button(self):
        from windhover.pob.view import from_raw
        from windhover.ui.build_panel import BuildPanel
        base = {"CombinedDPS": 100.0, "Life": 100.0}
        raw = {"known": True, "name": "J", "base": "Ruby", "base_metrics": base,
               "results": [{"slot": "Jewel 61834", "socket": True, "replaces": {"name": "Old"},
                            "metrics": {"CombinedDPS": 110.0, "Life": 100.0}}]}
        panel = BuildPanel()
        self.addCleanup(panel.deleteLater)
        panel.show_result(from_raw(raw))
        texts = [w.text() for w in panel.body.findChildren(type(panel.heading))]
        self.assertIn("Jewels in the passive tree: change them in Path of Building.", texts)
        self.assertFalse(any(b.text() == "Equip"
                             for b in panel.body.findChildren(type(panel.button))))

    def test_the_old_button_name_is_gone_everywhere(self):
        """The button is "Equip" since v0.38.3 (the maintainer's wish): no window, page, help
        text or doc (the changelog's history aside) names the old "I equipped this"."""
        root = Path(__file__).resolve().parent.parent
        files = [p for folder in ("src", "docs") for p in (root / folder).rglob("*")
                 if p.suffix in (".py", ".md") and p.name != "changelog.md"]
        if (root / "CLAUDE.md").exists():   # not in the public source copy
            files.append(root / "CLAUDE.md")
        old = "I equipped" + " this"
        found = [f"{p.relative_to(root)}: {line.strip()[:80]}" for p in files
                 for line in p.read_text(encoding="utf-8").splitlines()
                 if old in line and "v0.38.3" not in line]   # the rename's own record
        self.assertEqual(found, [])


@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class CompareWidthTests(UiTestCase):
    """Nothing in the build comparison window is cut (v0.56.1, the maintainer's report of
    2026-12-09: a ring compared with a Ritualist, who has three ring slots, cut the
    summary sentence, the third slot, ES and the change column of every row)."""

    def window(self, raw, theme="blue"):
        from windhover.pob.view import from_raw
        from windhover.ui.compare_window import CompareWindow
        from tests.compare_cases import HEADING
        w = CompareWindow(theme)
        self.addCleanup(w.deleteLater)
        self.addCleanup(w.close_window)
        w.move(40, 10)
        w.show_item(raw["name"], raw["base"], "Rare")
        w.build.set_more_open(True)
        w.show_result(from_raw(raw), HEADING)
        for _ in range(4):
            QApplication.processEvents()
        w._fit()
        QApplication.processEvents()
        return w

    def test_lines_pob_does_not_count_are_listed_once_with_a_count(self):
        from windhover.ui.build_panel import counted_lines
        from tests.compare_cases import RITUALIST
        self.assertEqual(counted_lines(["a", "b", "a", "c", "a"]), ["a ×3", "b", "c"])
        self.assertEqual(counted_lines([]), [])
        w = self.window(RITUALIST)
        texts = [label.text() for label in w.build.body.findChildren(type(w.build.heading))]
        note = next(t for t in texts if t.startswith("Not counted by PoB"))
        self.assertEqual(note, "Not counted by PoB: +20% to Maximum Quality ×2")

    def test_the_summary_sentence_wraps_under_the_verdict(self):
        from tests.compare_cases import RITUALIST
        from tests.cut_check import cut_widgets
        w = self.window(RITUALIST)
        note = next(label for label in w.build.body.findChildren(type(w.build.heading))
                    if label.objectName() == "verdictNote")
        self.assertIn("resistances fall below their cap", note.text())
        self.assertTrue(note.wordWrap())                       # too long for one line here
        # (the tests' fallback font is far wider than Windows' fonts: a stat name may be
        # shortened past the maximum here; tests/compare_cut.py checks the real fonts)
        self.assertEqual([p for p in cut_widgets(w) if not p.startswith("ElidedLabel#statName")],
                         [])

    def test_beyond_the_maximum_slots_wrap_tiles_stack_and_no_number_is_cut(self):
        """A screen too narrow for the content: the window stays inside it, the slot buttons
        take fewer columns, the tiles go two by two; stat names may be shortened (their full
        name is the tooltip), never a number, a slot's text or a tile."""
        from PySide6.QtWidgets import QGridLayout
        from windhover.ui.build_panel import ElidedLabel, SlotButton
        from windhover.ui.compare_window import CompareWindow
        from tests.compare_cases import EVERY_SLOT
        from tests.cut_check import cut_widgets
        original = CompareWindow.content_limit
        CompareWindow.content_limit = lambda self: 300   # as on a very narrow screen
        self.addCleanup(setattr, CompareWindow, "content_limit", original)
        w = self.window(EVERY_SLOT)
        panel = w.build
        from windhover.ui.build_panel import DEFAULT_CONTENT, SLOT_SPACING, TILE_SPACING
        self.assertGreaterEqual(panel.content_width, DEFAULT_CONTENT)
        self.assertGreaterEqual(panel.content_width, panel.least_width())   # numbers whole
        self.assertLess(panel.content_width, panel.wanted_width())          # but not all
        buttons = panel.body.findChildren(SlotButton)
        self.assertEqual(len(buttons), len(panel.result.slots))   # every slot is there
        columns, compact = panel._slot_columns(panel.content_width)
        widest = max(b.needed_width(b.parts, compact, panel.t) for b in buttons)
        self.assertTrue(columns == 1 or columns * widest + (columns - 1) * SLOT_SPACING
                        <= panel.content_width)                   # the row wraps to fit
        self.assertLess(columns, 3)
        grids = [g for g in panel.body.findChildren(QGridLayout)
                 if g.itemAt(0) is not None and g.itemAt(0).widget() is not None
                 and g.itemAt(0).widget().objectName() == "tile"]
        self.assertEqual(len(grids), 1)
        tile = panel._tile_width()
        per_row = grids[0].columnCount()
        self.assertEqual(per_row, 4 if 4 * tile + 3 * TILE_SPACING <= panel.content_width
                         else 2)
        problems = [p for p in cut_widgets(w)
                    if not (p.startswith("ElidedLabel#statName") and "shortened" in p)]
        self.assertEqual(problems, [])
        for label in panel.body.findChildren(ElidedLabel):        # slot texts and tiles whole
            if label.parent() is not None and isinstance(label.parent(), SlotButton):
                self.assertNotIn("shortened", " ".join(cut_widgets(label.parent())))

    def test_a_wider_window_never_takes_focus_or_leaves_the_screen(self):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QWidget
        from windhover.ui.compare_window import MAX_WIDTH
        from tests.compare_cases import RINGS
        from tests.cut_check import inside_screen
        w = self.window(RINGS)
        w.move(QApplication.primaryScreen().availableGeometry().right() - 100, 10)
        w._fit()
        self.assertGreater(w.width(), 470)
        area = QApplication.primaryScreen().availableGeometry()
        # MAX_WIDTH, or more only for numbers the tests' wide fallback font needs; never
        # wider than the screen (tests/compare_cut.py checks MAX_WIDTH with Windows' fonts)
        self.assertLessEqual(w.width(), max(MAX_WIDTH + 20, w.build.least_width() + 48))
        self.assertLessEqual(w.width(), area.width())
        self.assertTrue(inside_screen(w))                         # moved back onto the screen
        self.assertTrue(w.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus)
        self.assertTrue(w.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating))
        for widget in w.findChildren(QWidget):
            self.assertNotEqual(widget.focusPolicy(), Qt.FocusPolicy.StrongFocus, widget)

    def test_nothing_is_cut_in_any_slot_type_theme_scale_or_pinned_state(self):
        """With the real Windows fonts at 100, 125 and 150 % (subprocesses, side by side:
        tests/compare_cut.py): three rings, a weapon in both sets, two flasks, three charms,
        twenty jewel sockets and an item offered to every slot, with the longest names we
        have, in every theme, as the current window, a pinned card and a pinned full view,
        every slot shown in turn: nothing cut, on the screen, at most MAX_WIDTH (plus the
        scroll bar); the maintainer's Ritualist ring keeps the normal width."""
        import json
        import os
        import subprocess
        from windhover.ui.compare_window import CARD_WIDTH, MAX_WIDTH
        from windhover.ui.price_window import WIDTH
        script = Path(__file__).resolve().parent / "compare_cut.py"
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "screen.json").write_text(json.dumps({"screens": [{
                "name": "s", "x": 0, "y": 0, "width": 1920, "height": 1080,
                "logicalDpi": 96, "physicalDpi": 96}]}), encoding="utf-8")
            runs = {}
            for factor in ("1", "1.25", "1.5"):
                env = dict(os.environ, QT_QPA_PLATFORM="offscreen:configfile=screen.json",
                           QT_SCALE_FACTOR=factor, QT_QPA_FONTDIR="C:/Windows/Fonts")
                runs[factor] = subprocess.Popen([sys.executable, str(script)], env=env,
                                                cwd=d, stdout=subprocess.PIPE,
                                                stderr=subprocess.PIPE, text=True)
            for factor, run in runs.items():
                out, err = run.communicate(timeout=240)
                self.assertEqual(run.returncode, 0, err[-2000:])
                result = json.loads(out.strip().splitlines()[-1])
                result.pop("screen")
                self.assertEqual(len(result), 3 * 7 * 3)
                for case, found in result.items():
                    with self.subTest(factor=factor, case=case):
                        self.assertEqual(found["cut"], [])
                        if case.endswith("/card"):
                            self.assertEqual(found["widths"], [CARD_WIDTH])
                        else:
                            self.assertLessEqual(max(found["widths"]), MAX_WIDTH + 20)
                        if "/ritualist/" in case and not case.endswith("/card"):
                            # the normal width; at 125 and 150 % the screen is shorter, the
                            # content scrolls and the window is wider by the scroll bar only
                            self.assertEqual(len(found["widths"]), 1)
                            self.assertLessEqual(found["widths"][0], WIDTH + 20)
                            if factor == "1":
                                self.assertEqual(found["widths"], [WIDTH])


@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class BuildPageTests(UiTestCase):
    """The Build page: PoB folder and build, the DPS skill, the best-slot rule and how long
    PoB stays loaded; everything applies at once and nothing starts PoB."""

    def setUp(self):
        super().setUp()
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def page(self):
        from windhover.ui.pages.build import BuildPage
        page = BuildPage(self.app)
        self.addCleanup(page.deleteLater)
        page.refresh()
        return page

    def pob_settings(self):
        """Settings → Path of Building (the Build page's Comparison settings until
        v0.60.0)."""
        from windhover.ui.pages.settings import SettingsPage
        page = SettingsPage(self.app)
        self.addCleanup(page.deleteLater)
        page.refresh()
        return page

    def put(self, name, fixture=SMALL_BUILD, age=0.0):
        """A build in the builds folder (subfolders allowed), `age` seconds old."""
        import os
        path = self.builds_dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(fixture, (str, bytes)):
            path.write_bytes(fixture.encode("utf-8") if isinstance(fixture, str) else fixture)
        else:
            shutil.copy(fixture, path)
        when = time.time() - age
        os.utime(path, (when, when))
        return path

    def listed(self, page, visible_only=True):
        items = [page.builds.topLevelItem(i) for i in range(page.builds.topLevelItemCount())]
        return [[it.text(c) for c in range(4)] for it in items
                if not (visible_only and it.isHidden())]

    def test_folder_and_build_are_described_and_saved(self):
        folder = fake_pob_folder(self.tmp)
        build = self.put("Twister.xml")
        self.make_app()
        page = self.page()
        self.assertEqual(page.overview_title.text(), "No build chosen")
        self.assertFalse(page.gear_card.isVisibleTo(page))
        settings = self.pob_settings()
        settings.pob_folder.setText(str(folder))
        settings.pob_folder.editingFinished.emit()
        self.assertEqual(self.saved().pob_folder, str(folder))
        self.assertIn("Path of Building 0.23.1 (2026-07-28)", settings.pob_folder_state.text())
        self.assertEqual(settings.pob_folder_state.property("role"), "hint")
        page.refresh()
        page._build_clicked(page.builds.topLevelItem(0))   # one click chooses it
        self.assertEqual(self.saved().pob_build, str(build))
        self.assertEqual(page.overview_title.text(), "Twister")
        self.assertIn("level 88 · Witchhunter (Mercenary)", page.overview_who.text())
        self.assertEqual(page.item_set_text.text(), "Main")
        self.assertEqual(page.skill_set_text.text(), "Mapping")
        self.assertTrue(page.tree.isVisibleTo(page))          # two trees: a choice
        self.assertIn("Endgame", page.tree.currentText())
        self.assertIn("(active in PoB)", page.tree.currentText())
        self.assertTrue(self.listed(page)[0][0].startswith("✓ "))
        self.assertFalse(hasattr(page, "pob_auto"))   # no "compare each price check" switch
        self.assertIsNone(self.app._pob_job)          # reading the build started nothing
        self.assertIsNone(self.app._pob)

    def test_the_build_list_newest_first_with_subfolders_and_bad_files(self):
        self.put("Old.xml", age=86400 * 30)
        self.put("Leagues/Newer.xml", age=60)
        self.put("Weapons.xml", tests.FIXTURES / "pob" / "weapons_build.xml", age=3600)
        self.put("Broken.xml", "<PathOfBuilding2><Build", age=10)
        self.put("Empty.xml", "", age=20)
        self.put("PoE1.xml", '<?xml version="1.0"?><PathOfBuilding><Build level="90"/>'
                             '</PathOfBuilding>', age=30)
        self.put("notes.txt", "not a build")
        self.make_app()
        page = self.page()
        rows = self.listed(page)
        names = [r[0] for r in rows]
        self.assertEqual(names, ["Broken", "Empty", "PoE1", "Leagues / Newer", "Weapons", "Old"])
        self.assertIn("damaged", rows[0][1])
        self.assertIn("empty", rows[1][1])
        self.assertIn("for PoE1", rows[2][1])
        self.assertEqual(rows[3][1:3], ["Witchhunter", "88"])
        self.assertIn("3 PoE2 builds", page.builds_state.text())
        self.assertIn("3 files that can't be used", page.builds_state.text())
        page.filter.setText("witch")                     # the filter: name, class or folder
        self.assertEqual([r[0] for r in self.listed(page)], ["Leagues / Newer", "Old"])
        page.filter.setText("leagues")
        self.assertEqual([r[0] for r in self.listed(page)], ["Leagues / Newer"])
        page.filter.clear()
        # a new file appears only on Refresh (the folder isn't watched)
        self.put("Later.xml")
        self.assertNotIn("Later", [r[0] for r in self.listed(page)])
        page.refresh_button.click()
        self.assertIn("Later", [r[0] for r in self.listed(page)])

    def test_a_bad_build_file_shows_a_message_and_never_crashes(self):
        cases = {"Broken.xml": ("<PathOfBuilding2><Build", "damaged"),
                 "Empty.xml": ("", "empty"),
                 "PoE1.xml": ('<PathOfBuilding><Build level="90"/></PathOfBuilding>',
                              "for PoE1"),
                 "Other.xml": ("<html><body/></html>", "isn't a Path of Building build")}
        self.make_app()
        page = self.page()
        for name, (text, words) in cases.items():
            with self.subTest(name):
                path = self.put(name, text)
                self.app.set_pob(pob_build=str(path))
                page.refresh()
                self.assertTrue(page.build_problem.isVisibleTo(page))
                self.assertIn(words, page.build_problem.text())
                self.assertFalse(page.tiles_box.isVisibleTo(page))
                self.assertFalse(page.gear_card.isVisibleTo(page))
                comparer, problem = self.app.pob_comparer()   # Ctrl+Alt+B says the same
                self.assertIsNone(comparer)
        missing = self.builds_dir / "Gone.xml"
        self.app.set_pob(pob_build=str(missing))
        page.refresh()
        self.assertIn("isn't there", page.build_problem.text())

    def test_overview_and_gear_from_the_build_file(self):
        path = self.put("Infernalist.xml", tests.FIXTURES / "pob" / "page_build.xml")
        before = path.read_bytes()
        self.make_app()
        self.app.set_pob(pob_build=str(path))
        page = self.page()
        tiles = {k: (t.value.text(), t.note.text()) for k, t in page.tiles.items()}
        self.assertEqual(tiles["dps"], ("1.92M", "Fireball"))
        self.assertEqual(tiles["life"][0], "2,079")
        self.assertEqual(tiles["es"][0], "3,120")
        self.assertEqual(tiles["mana"][0], "845")
        self.assertEqual(tiles["ehp"][0], "189.2k")
        self.assertEqual(page.res_text(), "75 / 75 / 74 / 12 %")
        self.assertEqual(page.res_values["Chaos"].property("role"), "")   # at or above 0
        self.assertEqual(page.res_values["Lightning"].property("role"), "bad")   # below 75
        self.assertIn("Infernalist (Witch)", page.overview_who.text())
        self.assertEqual(page.numbers_source.text(),
                         "From the PoB file, as Path of Building stored them when it was saved.")
        self.assertFalse(page.recalculate.isVisibleTo(page))   # nothing differs
        rows = page.gear_rows
        labels = [rows[s]["label"].text() for s in rows]
        self.assertEqual(labels[:4], ["Weapon I · main hand", "Weapon I · off-hand",
                                      "Weapon II · main hand", "Weapon II · off-hand"])
        self.assertIn("Flask 1", labels)
        self.assertIn("Charm 3", labels)
        self.assertEqual(rows["Weapon 1 Swap"]["name"].text(), "empty")
        self.assertEqual(rows["Belt"]["name"].colour, "#d08a4f")       # unique
        self.assertEqual(rows["Weapon 1"]["name"].colour, "#8fa6d9")   # magic
        ring = rows["Ring 1"]["name"]
        self.assertEqual(ring.text(), "Doom Loop")                       # no base for rings
        page.resize(1280, 800)
        page.show()
        self.qt.processEvents()
        page._hovered(ring)                                              # our item tooltip
        tip = "\n".join(page.tip.lines())
        self.assertTrue(page.tip.isVisible())
        self.assertEqual(page.tip.lines()[0], "Doom Loop")
        self.assertIn("Requires: Level 40", tip)
        self.assertIn("+30 to maximum Life", tip)
        self.assertNotIn("Unique ID", tip)
        self.assertNotIn("{crafted}", tip)
        from PySide6.QtCore import QPoint, QRect
        on_screen = QRect(ring.mapToGlobal(QPoint(0, 0)), ring.size())
        self.assertFalse(page.tip.geometry().intersects(on_screen))      # never covers it
        self.assertTrue(page.tip.screen().availableGeometry().contains(
            page.tip.geometry()))                                        # on the screen
        page._hovered(None)
        self.assertFalse(page.tip.isVisible())
        jewel = rows["Jewel 61834"]["name"]
        self.assertEqual(rows["Jewel 61834"]["label"].text(), "Jewel 1")
        self.assertEqual(jewel.text(), "Rapture Shine · Time-Lost Emerald")
        self.assertNotIn("Jewel 26725", rows)                            # not allocated
        self.assertIsNone(self.app._pob)                                 # PoB never started
        self.assertEqual(path.read_bytes(), before)

    def test_choosing_another_item_set_skill_set_or_tree(self):
        path = self.put("Infernalist.xml", tests.FIXTURES / "pob" / "page_build.xml")
        before = path.read_bytes()
        self.make_app()
        self.app.set_pob(pob_build=str(path))
        page = self.page()
        for box in (page.item_set, page.skill_set, page.tree):
            self.assertTrue(box.isVisibleTo(page))
        self.assertTrue(page.sets_hint.isVisibleTo(page))
        page.item_set.setCurrentIndex(1)
        page.item_set.activated.emit(1)
        self.assertEqual(self.saved().pob_build_sets[str(path)]["item_set"], "2")
        self.assertEqual(self.app.pob_sets()["item_set"], "2")
        self.assertEqual(page.item_set.currentData(), "2")
        self.assertEqual(page.gear_rows["Ring 1"]["name"].text(), "Other Loop")
        self.assertNotIn("Belt", [s for s, r in page.gear_rows.items()
                                  if r["name"].text() != "empty"])
        self.assertIn("the sets chosen here", page.numbers_source.text())
        self.assertTrue(page.recalculate.isVisibleTo(page))
        comparer, _problem = self.app.pob_comparer()
        self.assertEqual(comparer.sets["item_set"], "2")                # used by comparisons
        page.item_set.setCurrentIndex(0)                                # back to the file's
        page.item_set.activated.emit(0)
        self.assertNotIn(str(path), self.saved().pob_build_sets)
        self.assertEqual(path.read_bytes(), before)                     # never written

    def test_choosing_one_set_leaves_the_others_to_the_file(self):
        """Review finding BA-3: one choice saved all three sets, so another tree or skill set
        made active in Path of Building later wasn't used."""
        path = self.put("Infernalist.xml", tests.FIXTURES / "pob" / "page_build.xml")
        self.make_app()
        self.app.set_pob(pob_build=str(path))
        page = self.page()
        page.item_set.setCurrentIndex(1)
        page.item_set.activated.emit(1)
        self.assertEqual(self.saved().pob_build_sets[str(path)], {"item_set": "2"})
        text = path.read_text(encoding="utf-8")
        path.write_text(text.replace('activeSpec="1"', 'activeSpec="2"').replace(
            'activeSkillSet="1"', 'activeSkillSet="2"'), encoding="utf-8")   # saved in PoB
        page.refresh_pob()
        self.assertEqual(self.app.pob_details()[0].sets,
                         {"item_set": "2", "skill_set": "2", "spec": "2"})
        self.assertEqual((page.tree.currentData(), page.skill_set.currentData()), ("2", "2"))
        page.tree.setCurrentIndex(0)                                      # a second choice
        page.tree.activated.emit(0)
        self.assertEqual(self.saved().pob_build_sets[str(path)], {"item_set": "2", "spec": "1"})

    def test_the_page_never_resizes_the_window_and_fits(self):
        from tests.layout_check import squeezed
        path = self.put("A build with a rather long name that has to be cut somewhere.xml",
                        tests.FIXTURES / "pob" / "page_build.xml")
        for i in range(15):
            self.put(f"Build {i}.xml", age=i * 100)
        self.make_app()
        self.app.set_pob(pob_build=str(path))
        self.app.open_main_window()
        window = self.app.main_window
        window.resize(window.minimumSize())
        size = window.size()
        window.show_page("Build")
        self.qt.processEvents()
        self.assertEqual(window.size(), size)
        self.maxDiff = None
        self.assertEqual(squeezed(window.build_page), [])

    def test_keep_loaded_choices_default_and_an_old_value(self):
        from windhover.config.settings import Settings
        from windhover.ui.widgets import DropDown
        self.make_app()
        page = self.pob_settings()
        self.assertIsInstance(page.keep_loaded, DropDown)
        texts = [page.keep_loaded.itemText(i) for i in range(page.keep_loaded.count())]
        self.assertEqual(texts, ["30 seconds", "1 minute", "2 minutes", "5 minutes (default)",
                                 "10 minutes", "30 minutes", "Unlimited"])
        self.assertEqual(page.keep_loaded.currentText(), "5 minutes (default)")
        self.assertEqual(Settings().pob_idle_minutes, 5)
        page.keep_loaded.setCurrentIndex(6)
        page.keep_loaded.activated.emit(6)
        self.assertEqual(self.saved().pob_idle_minutes, 0)   # Unlimited
        # a free number from an older version isn't one of the choices: 5 minutes
        s = self.saved()
        s.pob_idle_minutes = 25
        s.save(self.settings_path)
        self.assertEqual(Settings.load(self.settings_path).pob_idle_minutes, 5)
        # the old default 10, saved but never picked, becomes 5; picked, it stays
        s.pob_idle_minutes, s.pob_keep_chosen = 10, False
        s.save(self.settings_path)
        self.assertEqual(Settings.load(self.settings_path).pob_idle_minutes, 5)
        page.keep_loaded.setCurrentIndex(4)
        page.keep_loaded.activated.emit(4)
        self.assertEqual(Settings.load(self.settings_path).pob_idle_minutes, 10)

    def test_dps_skill_list_from_the_build_file_saved_per_build(self):
        folder = fake_pob_folder(self.tmp)
        build = self.tmp / "Twister.xml"
        shutil.copy(SMALL_BUILD, build)
        self.make_app()
        self.app.set_pob(pob_folder=str(folder), pob_build=str(build))
        page = self.page()
        items = [page.dps_skill.itemText(i) for i in range(page.dps_skill.count())]
        self.assertEqual(items[0], "PoB's main skill (Twister)")
        self.assertIn("Twister", items)
        index = items.index("Twister")
        page.dps_skill.setCurrentIndex(index)
        page.dps_skill.activated.emit(index)
        saved = self.saved().pob_dps_skills
        self.assertEqual(saved[str(build)]["skill"], "Twister")
        self.assertEqual(self.app.pob_dps_choice()["skill"], "Twister")
        page.dps_skill.activated.emit(0)                  # back to PoB's main skill
        self.assertNotIn(str(build), self.saved().pob_dps_skills)
        self.assertIsNone(self.app._pob_job)              # nothing started PoB
        self.assertEqual(build.read_bytes(), SMALL_BUILD.read_bytes())   # never written

    def test_best_slot_rule(self):
        self.make_app()
        page = self.pob_settings()
        items = [page.rank_mode.itemData(i) for i in range(page.rank_mode.count())]
        self.assertEqual(items, ["balanced", "dps", "ehp"])
        self.assertEqual(page.rank_mode.currentData(), "balanced")
        page.rank_mode.setCurrentIndex(2)
        page.rank_mode.activated.emit(2)
        self.assertEqual(self.saved().pob_rank_mode, "ehp")
        self.assertIn("EHP", page.rank_hint.text())

    def test_comparison_settings_moved_to_settings(self):
        """v0.61.0 (the maintainer's prompt, Part 5): the Build page's Comparison settings are
        Settings → Path of Building; the button there opens that section."""
        from windhover.ui.pages.settings import POB, SECTIONS
        self.make_app()
        self.assertIn(POB, [name for name, _s, _h in SECTIONS])
        page = self.page()
        for name in ("pob_folder", "keep_loaded", "rank_mode", "settings_sheet"):
            self.assertFalse(hasattr(page, name), name)      # moved, not copied
        self.app.open_main_window()
        window = self.app.main_window
        window.build_page.settings_button.click()
        self.assertIs(window.current_page(), window.settings_page)
        self.assertEqual(window.settings_page.current_section(), POB)
        settings = window.settings_page
        self.assertIn(str(self.app.pob_builds_folder()).replace("\\", ""),
                      settings.builds_folder_text.text().replace("\u200b", "").replace("\\", ""))

    def test_a_wrong_folder_is_shown_in_red(self):
        self.make_app()
        page = self.pob_settings()
        page.pob_folder.setText(str(self.tmp))
        page.pob_folder.editingFinished.emit()
        self.assertIn("Not a Path of Building folder", page.pob_folder_state.text())
        self.assertEqual(page.pob_folder_state.property("role"), "error")

    def test_an_outdated_pob_is_warned_about_after_the_launch(self):
        from unittest import mock
        folder = fake_pob_folder(self.tmp)
        self.make_app()
        self.app.set_pob(pob_folder=str(folder))
        launch = 1797015600.0 + 3600   # 2026-12-11 20:00 UTC
        with mock.patch("windhover.pob.engine.time.time", return_value=launch):
            page = self.page()
        self.assertTrue(page.pob_outdated.isVisibleTo(page))
        self.assertIn("only knows the game up to 0.5; the game is on 1.0",
                      page.pob_outdated.text())


if __name__ == "__main__":
    unittest.main()


@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class ListingCompareTests(PobWindowBase):
    """v0.41.0: search results compared with the build: a right-click on a row, "Compare
    all" with its column and sort order; only listings already fetched, nothing sent, no
    clipboard; a new item or search stops it; no Equip for a listing."""

    def results(self, app, item="rare_ring"):
        import json
        from datetime import datetime, timezone
        from windhover.pricing.trade import parse_fetch
        from windhover.ui.result_view import result_rows
        self.assertTrue(app.show_price_check(item_text(item)))
        data = json.loads((tests.FIXTURES / "pricing" / "trade_fetch_wearable.json")
                          .read_text(encoding="utf-8"))
        listings = [l for l in parse_fetch(data) if l.item.get("baseType") == "Breach Ring"]
        rows = result_rows(listings, datetime(2026, 12, 8, tzinfo=timezone.utc))
        results = app.price_window.results
        results.show_results(len(rows), rows)
        results.set_compare_available(app.listings_comparable())
        return results, listings

    def no_network(self, app):
        class NoNetwork:
            requests = []

            def request(self, *args, **kwargs):   # pragma: no cover - must never run
                NoNetwork.requests.append(args)
                raise AssertionError("Compare all sent a request")
        app._http = NoNetwork()
        return NoNetwork.requests

    def test_compare_all_fills_every_row_without_a_request_or_the_clipboard(self):
        app = self.make()
        requests = self.no_network(app)
        results, listings = self.results(app)
        reads, sent = self.backend.reads, len(self.backend.sent)
        self.assertTrue(results.compare_all.isVisibleTo(app.price_window))
        self.assertFalse(results.heads[2].isVisibleTo(app.price_window))   # no column yet
        results.compare_all.click()
        self.assertTrue(results.compare_all.text().startswith("Stop"))
        _wait_for(lambda: app._compare_all is None and app._pob_job is None, 15)
        self.assertEqual(results.compare_all.text(), "Compare all")
        self.assertEqual(set(results.cells), {l.id for l in listings})
        for cell in results.cells.values():
            self.assertEqual(cell.problem, "")
            self.assertAlmostEqual(cell.dps, 5.0, places=3)   # the fake: Ring 2 is best
            self.assertIn("Ring 2", cell.slot)
        self.assertTrue(results.heads[2].isVisibleTo(app.price_window))
        widget = results.row_widgets()[0]
        self.assertIn("Best slot: Ring 2", widget.cell.toolTip())
        self.assertEqual(requests, [])
        self.assertIsNone(app._trade)
        self.assertEqual((self.backend.reads, len(self.backend.sent)), (reads, sent))
        self.assertEqual(len(app._listing_compares), len(listings))

    def test_a_click_on_a_value_opens_the_full_comparison_without_calculating(self):
        app = self.make()
        results, listings = self.results(app)
        results.compare_all.click()
        _wait_for(lambda: app._compare_all is None and app._pob_job is None, 15)
        widget = results.row_widgets()[1]
        from PySide6.QtCore import QPointF, Qt
        from PySide6.QtGui import QMouseEvent
        from PySide6.QtCore import QEvent
        press = QMouseEvent(QEvent.Type.MouseButtonPress, QPointF(5, 5), QPointF(5, 5),
                            Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                            Qt.KeyboardModifier.NoModifier)
        widget.cell.mousePressEvent(press)
        self.assertIsNone(app._pob_job)            # shown from Compare all's result
        self.assertFalse(app._pob_tasks)
        window = app.compare_window
        self.assertTrue(window.isVisible())
        self.assertEqual(window.build.state, "result")
        self.assertEqual(window.title.text(), listings[1].item_name)
        self.assertFalse(window.build.equip_allowed)
        buttons = [b.text() for b in window.build.body.findChildren(type(window.build.button))]
        self.assertNotIn("Equip", buttons)        # not the user's item

    def test_kept_values_are_only_for_the_build_they_were_worked_out_with(self):
        """Review findings XC-2 and U: another DPS skill, item set or a build saved again in
        PoB kept Compare all's old numbers for the next Compare."""
        app = self.make()
        results, listings = self.results(app)

        def calculated() -> bool:
            """Whether a Compare of the first listing works it out again."""
            app.compare_listing(listings[0])
            again = app._pob_job is not None or bool(app._pob_tasks)
            _wait_for(lambda: app._pob_job is None and not app._pob_tasks, 15)
            self.assertEqual(app.compare_window.build.state, "result")
            return again

        def compare_all():
            results.compare_all.click()
            _wait_for(lambda: app._compare_all is None and app._pob_job is None, 15)
            self.assertFalse(calculated())            # nothing changed: the kept result

        compare_all()
        comparer, _ = app.pob_comparer()
        comparer.set_sets({"item_set": 2})
        self.assertTrue(calculated())
        compare_all()
        comparer.set_dps_choice({"index": 2, "group": 2, "skill": "Twister"})
        self.assertTrue(calculated())
        compare_all()
        path = comparer.build_path                    # saved again in Path of Building
        path.write_bytes(path.read_bytes() + b"\n")
        self.assertTrue(calculated())

    def test_a_new_item_or_a_new_search_stops_it(self):
        app = self.make(mode="slowbuild")
        results, listings = self.results(app)
        results.compare_all.click()
        self.assertIsNotNone(app._compare_all)
        self.assertTrue(app.show_price_check(item_text("rare_ring")))   # a new item
        self.assertIsNone(app._compare_all)
        self.assertEqual(results.cells, {})
        _wait_for(lambda: app._pob_job is None, 15)
        self.assertEqual(results.cells, {})       # the old listings' answers are dropped
        results, listings = self.results(app)
        results.compare_all.click()
        self.assertIsNotNone(app._compare_all)
        rows = list(results.result_rows)
        results.show_results(len(rows), rows)     # a new search's results
        self.assertIsNone(app._compare_all)
        _wait_for(lambda: app._pob_job is None, 15)
        self.assertEqual(results.cells, {})
        results.compare_all.click()               # and "Stop" stops it
        results.compare_all.click()
        self.assertIsNone(app._compare_all)
        self.assertEqual(results.compare_all.text(), "Compare all")

    def test_it_never_starts_by_itself(self):
        app = self.make()
        results, _listings = self.results(app)
        _wait_for(lambda: False, 0.3)
        self.assertIsNone(app._compare_all)
        self.assertEqual(self.workers, [])
        self.assertEqual(results.cells, {})

    def test_sorting_by_price_dps_and_ehp(self):
        from windhover.ui.result_view import BuildCell
        app = self.make()
        results, listings = self.results(app)
        ids = [l.id for l in listings]
        results.set_cell(ids[0], BuildCell(dps=1.0, ehp=9.0, slot="Ring 1"))
        results.set_cell(ids[1], BuildCell(dps=7.0, ehp=-2.0, slot="Ring 2"))
        results.set_cell(ids[2], BuildCell(problem="failed"))
        shown = lambda: [l.id for l in results.shown_listings()]   # noqa: E731
        self.assertEqual(shown(), ids)
        self.assertTrue(results.sort_button.isVisibleTo(app.price_window))
        results.sort_button.click()
        self.assertEqual(results.sort, "dps")
        self.assertEqual(shown(), [ids[1], ids[0], ids[2]])
        results.sort_button.click()
        self.assertEqual(results.sort, "ehp")
        self.assertEqual(shown(), [ids[0], ids[1], ids[2]])
        results.sort_button.click()
        self.assertEqual(results.sort, "price")
        self.assertEqual(shown(), ids)

    def test_right_click_compare_with_build_opens_it_without_focus(self):
        from PySide6.QtCore import QPoint
        from PySide6.QtGui import QContextMenuEvent
        app = self.make()
        results, listings = self.results(app)
        widget = results.row_widgets()[0]
        pos = widget.mapToGlobal(QPoint(20, 5))
        widget.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Reason.Mouse,
                                                  QPoint(20, 5), pos))
        menu = results.menu
        self.assertTrue(menu.isVisible())
        self.assertIs(menu.parentWidget(), app.price_window)   # inside the window, no popup
        menu.entry.click()
        self.assertFalse(menu.isVisible())
        window = app.compare_window
        self.assertTrue(window.isVisible())
        self.assertTrue(window.testAttribute(
            __import__("PySide6.QtCore", fromlist=["Qt"]).Qt.WidgetAttribute.WA_ShowWithoutActivating))
        self.assertEqual(app.compare_source, "listing")
        self.wait_result(app, window.build)
        self.assertEqual(window.build.state, "result")
        buttons = [b.text() for b in window.build.body.findChildren(type(window.build.button))]
        self.assertNotIn("Equip", buttons)

    def test_neither_is_offered_without_a_build_or_for_things_nobody_wears(self):
        from PySide6.QtCore import QPoint
        from PySide6.QtGui import QContextMenuEvent
        app = self.make(build=False)
        results, _ = self.results(app)
        self.assertFalse(results.compare_all.isVisibleTo(app.price_window))
        widget = results.row_widgets()[0]
        widget.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Reason.Mouse,
                                                  QPoint(5, 5), widget.mapToGlobal(QPoint(5, 5))))
        self.assertTrue(results.menu is None or not results.menu.isVisible())

    def test_not_offered_for_things_nobody_wears(self):
        from tests.pricing_fakes import OfflineTransport
        app = self.make()
        app._http = OfflineTransport()   # the Chaos Orb's exchange price: offline
        self.assertTrue(app.show_price_check(item_text("chaos")))
        self.assertFalse(app.listings_comparable())

    def test_an_unidentified_listing_says_it_cant_be_compared(self):
        import json
        from windhover.pricing.trade import parse_fetch
        app = self.make()
        data = json.loads((tests.FIXTURES / "pricing" / "trade_fetch_wearable.json")
                          .read_text(encoding="utf-8"))
        tablet = next(l for l in parse_fetch(data) if l.item.get("identified") is False)
        app.compare_listing(tablet)
        panel = app.compare_window.build
        self.assertEqual(panel.state, "message")
        self.assertIn("can't be compared", self.texts(panel)[0])
        self.assertEqual(self.workers, [])
