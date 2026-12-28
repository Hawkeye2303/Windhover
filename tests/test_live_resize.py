"""Dragging a window's edge (1.0.17.2, docs/ui.md "Resizing by dragging"): a step of a drag
does none of the expensive work (the hand-drawn decorations, hidden pages, rows out of view,
the saved window size), and the end of a drag draws everything once for the final size. The
work is counted, never timed, so a busy PC can't fail it. Offscreen; sends nothing."""
import unittest
from collections import Counter
from unittest import mock

import tests
from tests.test_ui import QApplication, UiTestCase

if QApplication is not None:
    from PySide6.QtCore import QEvent, QObject, QSize
    from PySide6.QtGui import QPixmapCache, QResizeEvent
    from PySide6.QtWidgets import QWidget
    from windhover.ui import breach, festive, kit, live_resize, themes

STEPS = [(1110, 700), (1155, 716), (1201, 733), (1260, 760), (1190, 741), (1130, 705)]


class Paints(QObject if QApplication is not None else object):
    """How often each watched widget is painted."""

    def __init__(self):
        super().__init__()
        self.count = Counter()

    def eventFilter(self, obj, event) -> bool:   # noqa: N802
        if event.type() == QEvent.Type.Paint:
            self.count[obj.objectName() or type(obj).__name__] += 1
        return False


@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class LiveResizeTests(UiTestCase):
    def setUp(self):
        super().setUp()
        self.held = True   # what Windows would say while the edge is held
        patch = mock.patch.object(live_resize, "edge_held", lambda: self.held)
        patch.start()
        self.addCleanup(patch.stop)

    def open(self, theme: str, page: str = "Session"):
        app = self.app or self.make_app(overlay=False)
        app.settings.reduce_motion = True   # Yule's lights blink otherwise
        app.set_theme("main", theme)
        app.open_main_window()
        window = app.main_window
        window.timer.stop()
        window.resize(1100, 690)
        window.show_page(page)
        self.pump()
        return window

    def pump(self, n: int = 6):
        for _ in range(n):
            self.qt.processEvents()

    def step(self, window, w: int, h: int):
        """A new size as Windows gives it while the edge is dragged: from the native window."""
        window.windowHandle().resize(w, h)
        self.pump(2)
        self.assertEqual(window.size(), QSize(w, h))

    def release(self, window):
        self.held = False
        window.live_resize._look()   # what the one-shot timer calls
        self.held = True

    def counted(self, *places):
        """Counts the calls of (module or class, name) while they work as always."""
        calls = Counter()

        def counting(owner, name):
            real = getattr(owner, name)

            def call(*args, **kwargs):
                calls[name] += 1
                return real(*args, **kwargs)
            patch = mock.patch.object(owner, name, call)
            patch.start()
            self.addCleanup(patch.stop)
        for owner, name in places:
            counting(owner, name)
        return calls

    def drawings(self):
        return self.counted((breach, "flesh_image"), (breach, "paint_chitin"),
                            (breach, "fit_chitin"), (breach, "keep_out"),
                            (breach, "paint_border"), (kit, "paint_plate"))

    def test_a_step_draws_no_decoration_and_the_end_draws_them_once(self):
        window = self.open("breach")
        self.step(window, *STEPS[0])   # the first step may take what a full cache let go
        calls = self.drawings()
        for size in STEPS[1:]:
            self.step(window, *size)
        self.assertEqual(calls, {}, "expensive drawing on a step of the drag")
        self.assertTrue(window.live_resize.on)
        self.release(window)
        self.pump()
        self.assertFalse(window.live_resize.on)
        for name in ("flesh_image", "paint_chitin", "fit_chitin"):
            self.assertEqual(calls[name], 1, name)
        self.assertGreater(calls["paint_border"], 0)
        before = Counter(calls)
        window.repaint()   # everything is there already
        self.pump()
        self.assertEqual({n: calls[n] - before[n] for n in calls if n != "keep_out"
                          and calls[n] != before[n]}, {})

    def test_yules_garland_is_drawn_once_after_the_drag(self):
        window = self.open("yule")
        self.step(window, *STEPS[0])
        calls = self.counted((festive.GarlandPicture, "paint"))
        for size in STEPS[1:]:
            self.step(window, *size)
        self.assertEqual(calls, {}, "the garland drawn on a step of the drag")
        self.release(window)
        self.pump()
        self.assertEqual(calls["paint"], 1)

    def test_every_step_paints_the_window_once(self):
        """A second paint of the whole page per step doubled the Runs and Build pages' cost
        (a layout or a table's columns settled only after the first one)."""
        for page in ("Session", "Runs", "Build"):
            window = self.open("breach", page)
            self.step(window, 1104, 692)   # what showing the page left to do
            paints = Paints()
            window.installEventFilter(paints)
            for size in STEPS:
                self.step(window, *size)
            self.assertEqual(paints.count["mainRoot"], len(STEPS), page)
            window.removeEventFilter(paints)
            self.release(window)

    def test_after_the_drag_the_window_looks_as_if_it_was_opened_at_that_size(self):
        for theme in themes.THEMES:
            window = self.open(theme)
            window.resize(*STEPS[-1])
            self.pump()
            wanted = window.grab().toImage()
            window.resize(1100, 690)
            self.pump()
            for size in STEPS:
                self.step(window, *size)
            self.release(window)
            self.pump()
            self.assertTrue(window.grab().toImage() == wanted, theme)

    def test_nothing_is_kept_and_no_timer_runs_after_the_drag(self):
        window = self.open("breach")
        drag = window.live_resize
        for size in STEPS:
            self.step(window, *size)
        self.assertTrue(drag.kept)
        self.assertTrue(drag.timer.isSingleShot())
        drag._look()   # the edge is still held, the mouse rests: looked at again later
        self.assertTrue(drag.on)
        self.assertGreaterEqual(drag.timer.interval(), 250)
        self.release(window)
        self.assertFalse(drag.on)
        self.assertFalse(drag.timer.isActive())
        self.assertEqual((drag.kept, drag._later), ({}, {}))

    def test_a_theme_switch_during_a_drag_uses_no_picture_of_the_old_theme(self):
        window = self.open("breach")
        self.step(window, *STEPS[0])
        self.app.set_theme("main", "gold")
        self.step(window, *STEPS[1])
        self.assertFalse([k for k, _ in window.live_resize.kept if k.endswith("gold")
                          and k.startswith("breach")])
        self.release(window)
        self.pump()
        self.assertEqual(window.live_resize.kept, {})

    def test_the_apps_own_resize_is_drawn_in_full_at_once(self):
        window = self.open("breach")
        QPixmapCache.clear()
        calls = self.drawings()
        window.resize(1300, 800)
        self.pump()
        self.assertFalse(window.live_resize.on)
        self.assertEqual(calls["flesh_image"], 1)

    def test_the_size_is_saved_after_the_drag_not_on_its_steps(self):
        from windhover.config.settings import Settings
        window = self.open("breach")
        calls = self.counted((Settings, "save"))
        for size in STEPS:
            self.step(window, *size)
        self.release(window)
        self.assertEqual(calls["save"], 0)
        window.hide()
        self.assertEqual((self.app.settings.main_width, self.app.settings.main_height),
                         STEPS[-1])

    def test_a_hidden_page_is_not_measured(self):
        window = self.open("breach")
        asked = Counter()

        class Hidden(QWidget):
            def hasHeightForWidth(self):   # noqa: N802
                return True

            def heightForWidth(self, width):   # noqa: N802
                asked["height"] += 1
                return 100
        window.stack.addWidget(Hidden())
        self.pump()
        asked.clear()
        for size in STEPS:
            self.step(window, *size)
        self.assertEqual(asked["height"], 0)

    @tests.needs_regex_data
    def test_only_the_mods_in_view_are_laid_out(self):
        window = self.open("breach", "Regex")
        window.regex_page.show_view("tablet")
        self.pump(12)
        rows = [r for r in window.regex_page.builders["tablet"].mods.rows.values()
                if not r.isHidden()]
        self.assertGreater(len(rows), 60)
        self.step(window, *STEPS[0])
        view = rows[0].parentWidget().parentWidget()
        for size in STEPS[1:]:
            old = {id(r): r.geometry() for r in rows}
            self.step(window, *size)
            moved = [r for r in rows if r.geometry() != old[id(r)]]
            self.assertLess(len(moved), 30)
            width = rows[0].width()   # the ones in view: the new width, none over another
            shown = [r for r in rows if r.y() < view.height()]
            self.assertEqual({r.width() for r in shown}, {width})
            for a, b in zip(shown, shown[1:]):
                self.assertGreaterEqual(b.y(), a.geometry().bottom())
        self.release(window)
        self.pump()
        self.assertEqual(len({r.width() for r in rows}), 1)   # all of them, at the end

    def test_the_first_start_setup_drags_the_same_way(self):
        from windhover.ui.first_setup import SetupWindow
        app = self.make_app(overlay=False)
        app.settings.theme_main = "breach"
        window = SetupWindow(app)
        self.addCleanup(window.deleteLater)
        window.show()
        self.pump()
        w, h = window.width(), window.height()
        self.step(window, w + 10, h + 10)
        calls = self.drawings()
        for i in range(2, 6):
            self.step(window, w + 10 * i, h + 8 * i)
        self.assertEqual(calls, {})
        self.release(window)
        self.pump()
        self.assertFalse(window.live_resize.on)
        window.hide()

    def test_a_size_nobody_took_still_ends_the_drag(self):
        """The native window's size seen first starts the end's timer too."""
        window = self.open("breach")
        handle, size = window.windowHandle(), window.size()
        window.live_resize.eventFilter(handle, QResizeEvent(QSize(1, 1), size))
        self.assertFalse(window.live_resize.on, "a late message about an older size")
        handle.blockSignals(True)
        handle.resize(size.width() + 9, size.height())
        window.live_resize.eventFilter(handle, QResizeEvent(handle.size(), size))
        self.assertTrue(window.live_resize.on)
        self.assertTrue(window.live_resize.timer.isActive())
        self.release(window)


if __name__ == "__main__":
    unittest.main()
