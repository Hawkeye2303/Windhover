"""1.0.6.5: the price window never shows the previous item (the user's report for 1.0.7).

Two ways it could: (1) a hidden layered window keeps its last picture and Windows shows it
at once on ShowWindow, before Qt paints the new item: `ui/fresh_show.show_fresh` shows it
transparent until the new content is painted; (2) a press of the price key while the window
shows an item left that item there during the copy's wait: it now says "Reading the item…"
in place, and an answer still on its way for the previous item is dropped. The build
comparison, exchange and loot windows show the same way through `show_fresh`. Position,
size and the no-focus behaviour are unchanged. Nothing is sent (fake transport)."""
import contextlib
import io
import time
from unittest import mock

from PySide6.QtCore import QEvent, QObject, QPoint, Qt
from PySide6.QtWidgets import QWidget

from tests import test_ui as ui   # the module, so its test classes don't run here again
from tests.test_ui import RoutingTransport, UiTestCase, item_text
from windhover.hotkeys.clipboard import CopyStarted
from windhover.ui.fresh_show import FALLBACK_MS, revealing, show_fresh
from windhover.ui.price_window import READING_TITLE


def translucent():
    w = QWidget(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                | Qt.WindowType.WindowDoesNotAcceptFocus)
    w.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    w.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    w.resize(200, 100)
    return w


class AtShow(QObject):
    """What the window holds at the moment it is shown (its Show event)."""

    def __init__(self, window, read):
        super().__init__(window)
        self.window, self.read, self.seen = window, read, []
        window.installEventFilter(self)

    def eventFilter(self, watched, event):   # noqa: N802
        if watched is self.window and event.type() == QEvent.Type.Show:
            self.seen.append((self.read(), self.window.windowOpacity()))
        return False


class FreshShowTests(UiTestCase):
    def settle(self, window, seconds=1.0):
        end = time.monotonic() + seconds
        while revealing(window) and time.monotonic() < end:
            self.qt.processEvents()
            time.sleep(0.005)
        self.qt.processEvents()

    def test_a_hidden_window_shows_transparent_until_its_first_paint(self):
        w = translucent()
        show_fresh(w)
        self.assertTrue(w.isVisible())
        self.assertEqual(w.windowOpacity(), 0.0)   # the old picture, if any, unseen
        self.assertTrue(revealing(w))
        started = time.monotonic()
        self.settle(w)
        self.assertFalse(revealing(w))
        self.assertEqual(w.windowOpacity(), 1.0)
        self.assertLess(time.monotonic() - started, FALLBACK_MS / 1000)   # by its paint
        w.hide()
        show_fresh(w)                               # every opening from hidden, again
        self.assertEqual(w.windowOpacity(), 0.0)
        self.settle(w)
        self.assertEqual(w.windowOpacity(), 1.0)
        w.deleteLater()

    def test_a_visible_window_never_blinks(self):
        w = translucent()
        show_fresh(w)
        self.settle(w)
        show_fresh(w)
        self.assertEqual(w.windowOpacity(), 1.0)
        self.assertFalse(revealing(w))
        w.deleteLater()

    def test_without_a_paint_the_fallback_still_shows_it(self):
        w = translucent()
        w.setUpdatesEnabled(False)                  # no paint event will come
        show_fresh(w)
        self.assertEqual(w.windowOpacity(), 0.0)
        self.settle(w, seconds=FALLBACK_MS / 1000 * 3)
        self.assertEqual(w.windowOpacity(), 1.0)
        w.deleteLater()

    def test_the_other_in_game_windows_show_fresh_too(self):
        from windhover.ui.compare_window import CompareWindow
        from windhover.ui.exchange_window import ExchangeWindow
        from windhover.ui.loot_window import SmallWindow
        compare, exchange, small = CompareWindow(), ExchangeWindow(), SmallWindow()
        for window, show in ((compare, lambda: compare.show_item("Plague Whorl", "Ring")),
                             (exchange, lambda: exchange.open_window(None)),
                             (small, lambda: small.open_at(QPoint(200, 200)))):
            with self.subTest(type(window).__name__):
                show()
                self.assertTrue(window.isVisible())
                self.assertEqual(window.windowOpacity(), 0.0)
                self.settle(window)
                self.assertEqual(window.windowOpacity(), 1.0)
                window.hide()
                window.deleteLater()


class PriceKeyTests(UiTestCase):
    """The press, as test_ui.PriceCheckTests does it: a real WM_HOTKEY, the copy waiter's
    check standing in for the clipboard's change."""
    ready = ui.PriceCheckTests.ready
    press = ui.PriceCheckTests.press
    wait_jobs = ui.PriceResultsTests.wait_jobs
    digest = ui.PriceResultsTests.digest
    market = ui.PriceResultsTests.market
    CX, REF = ui.PriceResultsTests.CX, ui.PriceResultsTests.REF

    def setUp(self):
        super().setUp()
        self.now = 1000.0

    def press_for(self, app, hovered, read=True):
        self.now += 2                               # past the 1 s repeat guard
        self.backend.hovered = item_text(hovered)
        self.press(app)
        if read:
            app.copy_waiter().check()

    def settle(self, window):
        FreshShowTests.settle(self, window)

    def assert_no_focus(self, w):
        """As test_ui checks it (offscreen activates any shown window, so the flags are
        what counts): opens without taking focus, the game keeps it."""
        self.assertTrue(w.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating))
        self.assertTrue(w.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus)
        self.assertTrue(w.windowHandle().flags() & Qt.WindowType.WindowDoesNotAcceptFocus)

    def test_the_next_item_is_in_place_before_the_window_shows(self):
        app = self.ready()
        self.press_for(app, "rare_ring")
        w = app.price_window
        self.assertEqual(w.title.text(), "Plague Whorl")
        self.settle(w)
        pos = w.pos()
        w.close_window()                            # a click outside, then the next item
        at_show = AtShow(w, lambda: w.title.text())
        self.press_for(app, "rare_boots")
        new_title = w.title.text()
        self.assertNotEqual(new_title, "Plague Whorl")
        self.assertEqual(at_show.seen, [(new_title, 0.0)])   # filled first, shown unseen
        self.settle(w)
        self.assertEqual(w.windowOpacity(), 1.0)
        self.assertEqual(w.pos(), pos)              # where it was
        self.assert_no_focus(w)

    def test_a_press_while_it_shows_an_item_says_reading_in_place(self):
        app = self.ready()
        self.press_for(app, "rare_ring")
        w = app.price_window
        self.settle(w)
        geometry = w.geometry()
        self.press_for(app, "rare_boots", read=False)   # the copy's wait has begun
        self.assertEqual(w.title.text(), READING_TITLE)
        self.assertIsNone(w.view)
        self.assertTrue(w.reading)
        self.assertFalse(w.search_button.isVisible())
        self.assertFalse(w.subtitle.isVisible())
        self.assertEqual(w.chip_widgets, {})
        self.assertEqual(w.counter.text(), "")         # no stale stats count
        self.assertFalse(w.collapse_button.isVisible())
        self.qt.processEvents()
        self.assertEqual(w.geometry(), geometry)    # same place, same size
        self.assertEqual(w.windowOpacity(), 1.0)    # no blink
        self.assert_no_focus(w)
        app.copy_waiter().check()                   # the text arrives
        self.assertFalse(w.reading)
        self.assertNotIn(w.title.text(), (READING_TITLE, "Plague Whorl"))
        self.assertIsNotNone(w.view)

    def test_a_press_that_copies_nothing_leaves_the_reason_not_the_old_item(self):
        app = self.ready()
        self.press_for(app, "rare_ring")
        w = app.price_window
        self.now += 2
        self.backend.hovered = None                 # nothing under the mouse
        self.press(app)
        self.assertEqual(w.title.text(), READING_TITLE)
        for _ in range(60):                          # the copy's whole wait
            app.copy_waiter().check()
            if not app.copy_waiter().waiting:
                break
            self.now += 0.02
        self.assertEqual(w.title.text(), "No item")
        self.assertFalse(w.reading)

    def test_another_hotkey_during_the_copy_ends_reading(self):
        """Review finding J: the build comparison's press takes over the wait, and the price
        window said "Reading the item…" until the next press."""
        app = self.ready()
        self.press_for(app, "rare_ring")
        w = app.price_window
        self.press_for(app, "rare_boots", read=False)
        self.assertTrue(w.reading)
        app._hotkey_action_done("build_compare", CopyStarted(self.backend.sequence))
        self.assertFalse(w.reading)
        self.assertEqual(w.title.text(), "No item")
        self.assertIn("another hotkey", w.subtitle.text())
        self.assertEqual(app.copy_waiter().target, "build_compare")
        app.copy_waiter().stop()
        w.close_window()                            # a closed window stays closed
        app._hotkey_action_done("build_compare", CopyStarted(self.backend.sequence))
        self.assertFalse(w.isVisible())
        app.copy_waiter().stop()

    def test_an_error_while_reading_the_item_is_said(self):
        """Review finding J: e.g. an item list the app can't use. Shown window or hidden."""
        app = self.ready()
        self.press_for(app, "rare_ring")
        w = app.price_window
        for shown in (True, False):
            with self.subTest(shown=shown):
                if not shown:
                    w.close_window()
                with mock.patch.object(app, "exchange_ids", side_effect=TypeError("odd list")), \
                        contextlib.redirect_stderr(io.StringIO()) as err:
                    self.press_for(app, "rare_boots")
                self.assertTrue(w.isVisible())
                self.assertFalse(w.reading)
                self.assertEqual(w.title.text(), "No item")
                self.assertIn("error.log", w.subtitle.text())
                self.assertIn("odd list", err.getvalue())
                self.assertIsNone(app.price_item)

    def test_a_late_search_answer_never_reaches_the_next_item(self):
        from tests.pricing_fakes import fixture, ok
        app = self.ready()
        transport = RoutingTransport(ok(fixture("trade_search.json")),
                                     ok(fixture("trade_fetch.json")), ok(self.digest()))
        app._http = transport
        self.press_for(app, "rare_ring")
        w = app.price_window
        w.search_button.click()                     # its answer comes on a later pass
        self.assertIsNotNone(app._search_job)
        self.press_for(app, "rare_boots", read=False)
        self.assertEqual(w.title.text(), READING_TITLE)
        app.copy_waiter().check()                   # the boots, before the ring's answer
        self.assertIsNotNone(app._search_job)       # still on its way
        self.wait_jobs(app)                         # the ring's answer arrives now
        self.assertNotIn(w.title.text(), (READING_TITLE, "Plague Whorl"))
        self.assertFalse(w.results.has_results)    # the ring's listings never shown here
        self.assertIsNone(app._price_check)
        self.assertEqual(transport.count("/search/"), 1)   # nothing re-sent for the boots
