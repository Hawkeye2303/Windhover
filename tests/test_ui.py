"""Offscreen tests for the Qt parts. Skipped where PySide6 isn't installed."""
import itertools
import os
import sys
import tempfile
import time
import types
import unittest
import uuid
from pathlib import Path

import tests  # noqa: F401  (adds src/ to sys.path)
from tests import system_fakes

try:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QPoint, QRect, QSize, Qt
    from PySide6.QtWidgets import QWidget
    from PySide6.QtWidgets import QApplication
except ImportError:  # pragma: no cover
    QApplication = None

def recent_log() -> bytes:
    """A map entered a minute ago (the app runs on the real clock; an old log would be stale)."""
    from datetime import datetime, timedelta
    t = datetime.now() - timedelta(minutes=1)
    return (f"{t:%Y/%m/%d %H:%M:%S} 1 a [DEBUG Client 1] Generating level 80 area \"MapCrypt\" "
            f"with seed 7\r\n{t:%Y/%m/%d %H:%M:%S} 2 a [INFO Client 1] [LOADING SCREEN] (Crypt) "
            f"Duration = 5.0 seconds\r\n").encode()


_SECOND_COPY = """
import sys
from pathlib import Path
import tests  # adds src/ to sys.path
from PySide6.QtCore import QCoreApplication
from windhover.single_instance import SingleInstance
app = QCoreApplication([])
s = SingleInstance(Path(sys.argv[1]), sys.argv[2])
print("acquired=%s" % s.acquire())
print("notified=%s" % s.notify_running(timeout_ms=3000))
"""

# The first copy receives a second copy's "show", releases at once (its connection still
# open) and is destroyed, then the event loop goes on with a worker thread. Before v0.32.1
# this crashed the process (access violation) on Windows: a run of test_ui then
# test_exchange_window died that way.
_RELEASE_WITH_A_CONNECTION_OPEN = """
import gc, subprocess, sys, tempfile, time, uuid
from pathlib import Path
import tests  # adds src/ to sys.path
from PySide6.QtCore import QCoreApplication, QThread
from windhover.single_instance import SingleInstance
app = QCoreApplication([])
d = Path(tempfile.mkdtemp())
name = "PipeTest-" + uuid.uuid4().hex
first = SingleInstance(d / "app.lock", name)
shown = []
first.activated.connect(lambda: shown.append(1))
assert first.acquire()
second = subprocess.Popen([sys.executable, "-c", sys.argv[1], str(d / "other.lock"), name],
                          stdout=subprocess.DEVNULL)
end = time.monotonic() + 15
while (not shown or second.poll() is None) and time.monotonic() < end:
    app.processEvents()
    time.sleep(0.01)
print("shown=%s" % bool(shown), flush=True)
first.release()
del first
gc.collect()
class Worker(QThread):
    def run(self):
        time.sleep(0.2)
worker = Worker()
worker.start()
end = time.monotonic() + 1.0
while time.monotonic() < end:
    app.processEvents()
    time.sleep(0.01)
worker.wait()
print("survived", flush=True)
"""


def _wait_for(condition, seconds: float) -> None:
    """Process Qt events until condition() is true or the time is up."""
    import time
    end = time.monotonic() + seconds
    while not condition() and time.monotonic() < end:
        QApplication.processEvents()
        time.sleep(0.02)


def typed(key: str):
    """A hotkey as Settings' key field holds it once typed (macOS: Qt's names differ)."""
    from PySide6.QtGui import QKeySequence
    from windhover.ui.pages.settings import key_field_text
    return QKeySequence(key_field_text(key))


class FakeRunKey:
    """The HKCU Run key: value name -> command (other apps' entries included)."""

    def __init__(self, entries=None):
        self.entries = dict(entries or {})

    @property
    def value(self):
        from windhover import APP_NAME
        return self.entries.get(APP_NAME)

    def values(self):
        return dict(self.entries)

    def set(self, name, command):
        self.entries[name] = command

    def delete(self, name):
        self.entries.pop(name, None)


class VirtualClock:
    """Monotonic time that a sleep advances instead of waiting (thread-safe enough: the
    sleeps come from one request worker at a time)."""

    def __init__(self):
        import threading
        self.offset = 0.0
        self._lock = threading.Lock()

    def __call__(self) -> float:
        return time.monotonic() + self.offset

    def sleep(self, seconds: float) -> None:
        with self._lock:
            self.offset += max(0.0, seconds)


def virtual_pacing(app) -> VirtualClock:
    """The app's request pacing (one exchange download every 2 s, the trade site's spacing,
    icons one at a time) on a virtual clock: a wait is decided and reported exactly as in
    the app, then skipped instead of slept. Applied when a client is built (they are built
    lazily); a limiter a test already gave its own clock keeps it."""
    clock = VirtualClock()
    for name in ("trade_client", "price_cache", "icon_loader"):
        build = getattr(app, name)

        def patched(build=build):
            client = build()
            if not getattr(client, "_virtual_pacing", False):
                if client.limiter._clock is time.monotonic:
                    client.limiter._clock = clock
                if getattr(client, "clock", None) is time.monotonic:   # the picture pause
                    client.clock = clock
                client.sleep = clock.sleep
                client._virtual_pacing = True
            return client
        setattr(app, name, patched)
    return clock


def hotkey_id(app, action: str) -> int:
    """The id Windows knows `action`'s hotkey by (ids follow the sorted action names, so
    they move when an action is added)."""
    return next(i for i, (name, _key) in app.hotkeys.manager._hotkeys.items()
                if name == action)


def press_hotkey(app, action: str, vk: int, modifiers: int) -> tuple[bool, int]:
    """One press of `action`'s hotkey, reported as this system does it: on Windows a real
    WM_HOTKEY among the app's native messages, elsewhere its id given to the manager, as the
    macOS part does (`listen`). What the message filter answers: (taken, 0)."""
    if sys.platform != "win32":
        app.hotkeys.manager.on_hotkey(hotkey_id(app, action), vk=vk, modifiers=modifiers)
        return True, 0
    import ctypes
    from ctypes import wintypes
    from PySide6.QtCore import QByteArray
    msg = wintypes.MSG(hWnd=None, message=0x0312, wParam=hotkey_id(app, action),
                       lParam=(vk << 16) | modifiers)
    return app.hotkeys.nativeEventFilter(QByteArray(b"windows_dispatcher_MSG"),
                                         ctypes.addressof(msg))


def _end_app(app) -> None:
    """An app of the test has quit and every thread of it has ended."""
    import traceback
    import shiboken6
    if getattr(app, "_collector_on", False):   # an app the test left running (a second
        try:                                   # make_app): quit as the user would
            app.quit()
        except Exception:   # its folder is gone already: only the ending matters here
            traceback.print_exc()
    threads = getattr(app, "threads", None)
    if threads is not None:
        if not threads.closed:
            threads.shutdown(20000)
        for job in list(threads._ending):
            if shiboken6.isValid(job) and not job.wait(20000):
                raise AssertionError(f"a worker thread of the test still runs: {job!r}")
    # Its windows go the Qt way: their signals hold lambdas that refer to the app, so
    # Python alone could never free a quit app while its windows exist.
    for obj in _top_level_objects(app):
        obj.deleteLater()


def _top_level_objects(app) -> list:
    """The app's own parentless Qt objects (windows, tray, timers, tasks), also those of its
    loot flow, comparison windows and Build page tooltip."""
    from PySide6.QtCore import QObject
    import shiboken6
    holders = [app, getattr(app, "loot_flow", None), getattr(app, "compare_windows", None),
               getattr(app, "_upgrade", None), getattr(app, "loot", None)]
    found, seen = [], set()
    for holder in holders:
        if holder is None:
            continue
        values = list(vars(holder).values())
        values += list(getattr(holder, "pinned", None) or ())
        for v in values:
            if (isinstance(v, QObject) and id(v) not in seen and shiboken6.isValid(v)
                    and v.parent() is None and v is not app.qt_app):
                seen.add(id(v))
                found.append(v)
    return found


def settle_qt(qt, apps: list | None = None) -> None:
    """After each UI test (v0.62.3, the crash of 2026-12-09, docs/status-notes.md "Crash
    note"): nothing the test made is left for a later moment of the shared process. Every
    app's threads have ended (quit waited for them; one that outlived the wait is waited for
    here), the test's windows are hidden, Qt's pending deletions are carried out and the
    garbage collector runs here, on the UI thread, between tests: a later test's thread or
    constructor never meets this test's leftovers."""
    import gc
    from PySide6.QtCore import QCoreApplication, QEvent
    if apps:
        for i in range(len(apps)):
            _end_app(apps[i])
        apps.clear()   # the test's own references go before the collection
    for w in QApplication.topLevelWidgets():
        if w.isVisible():
            w.hide()
    for _ in range(3):
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        qt.processEvents()
    gc.collect()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@unittest.skipIf(QApplication is None, "PySide6 not installed (use the .venv interpreter)")
class UiTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def setUp(self):
        from windhover.config.settings import Settings
        self._apps = []   # every app make_app built, settled after the test
        self.addCleanup(self._settle)   # first in, so last out
        self._dir = tempfile.TemporaryDirectory()
        d = Path(self._dir.name)
        self.log = d / "Client.txt"
        self.log.write_bytes(recent_log())
        self.settings_path = d / "settings.json"
        self.builds_dir = d / "PoB builds"   # never the user's own Documents folder
        self.builds_dir.mkdir()
        Settings(client_txt=str(self.log), league="Standard",
                 pob_builds_folder=str(self.builds_dir)).save(self.settings_path)
        self.db = d / "test.db"
        self.app = None

    def tearDown(self):
        if self.app is not None:
            self.app.quit()
        self._dir.cleanup()

    def _settle(self):
        apps, self._apps, self.app = self._apps, [], None
        for name in ("backend", "key_hook"):   # they refer to the app's hotkey manager
            self.__dict__.pop(name, None)
        settle_qt(self.qt, apps)   # empties the list before it collects

    def make_app(self, overlay=True):
        """`overlay`: shown after the start, as Ctrl+Alt+O does (v0.79.14: hidden at start)."""
        from tests.test_hotkeys import FakeBackend, FakeHook
        from windhover.config.startup import StartWithWindows
        from windhover.ui.app import OverlayApp
        self.backend = FakeBackend()
        # the keyboard hook helper, as in the real app (v0.51.7: loot mode's key needs it);
        # a key press through it: self.backend.press(app.hotkeys.manager, "Ctrl+Alt+C")
        self.key_hook = FakeHook(self.backend)
        self.run_key = FakeRunKey()
        self.app = OverlayApp(self.qt, settings_path=self.settings_path, db_path=self.db,
                              hotkey_backend=self.backend, key_hook=self.key_hook,
                              startup=StartWithWindows(self.run_key, command='"C:\\x y\\pythonw.exe" -m windhover'))
        self._apps.append(self.app)
        # never the real samples/ (the Build page reads trade_fetch there once for links)
        self.app.samples_dir = self.settings_path.parent / "samples"
        self.app.show()
        if overlay:
            self.show_overlay(self.app)
        self.app.timer.stop()   # tests drive refresh() themselves
        self.app.regex_ahead = False   # the Regex tabs built on their click (test_regex_speed: ahead)
        virtual_pacing(self.app)
        return self.app

    def saved(self):
        from windhover.config.settings import Settings
        return Settings.load(self.settings_path)

    @staticmethod
    def show_overlay(app):
        """The overlay shown as a press of Ctrl+Alt+O shows it (v0.79.14: it is hidden at
        every start), without saving the settings, so the tests see it as before."""
        app.settings.overlay_visible = True
        app.window.show()
        app.refresh()


class OverlayTests(UiTestCase):
    def check_hidden_at_start(self):
        app = self.make_app(overlay=False)
        self.assertFalse(app.window.isVisible())
        self.assertFalse(app.overlay_visible)
        app.refresh()                                   # a refresh never opens it
        self.assertFalse(app.window.isVisible())
        app._hotkey_action_done("toggle_overlay", True)   # Ctrl+Alt+O does
        self.assertTrue(app.window.isVisible())
        self.assertTrue(self.saved().overlay_visible)

    def test_the_overlay_stays_hidden_at_the_first_start(self):
        """v0.79.14 (the first-install test): hidden at every start, a fresh install too;
        nothing opens it by itself; Ctrl+Alt+O shows it."""
        self.check_hidden_at_start()

    def test_the_overlay_stays_hidden_at_start_even_when_shown_at_the_last_quit(self):
        from windhover.config.settings import Settings
        s = Settings.load(self.settings_path)
        s.overlay_visible = True
        s.save(self.settings_path)
        self.check_hidden_at_start()

    def test_toggle_hotkey_shows_and_hides_the_overlay(self):
        app = self.make_app()
        self.assertEqual(app.hotkey_bindings()["toggle_overlay"], "Ctrl+Alt+O")
        self.assertTrue(app.window.isVisible())
        app._hotkey_action_done("toggle_overlay", True)
        self.assertFalse(app.window.isVisible())
        self.assertFalse(self.saved().overlay_visible)
        app._hotkey_action_done("toggle_overlay", True)
        self.assertTrue(app.window.isVisible())
        self.assertTrue(self.saved().overlay_visible)

    def test_tray_menu_has_only_open_and_quit(self):
        app = self.make_app()
        texts = [a.text() for a in app.tray.menu.actions()
                 if not a.isSeparator() and a.isVisible()]   # "Playing as": only for Discord
        self.assertEqual(texts, ["Open main window", "Quit"])

    def test_opacity_fades_only_the_background(self):
        from windhover.ui import overlay, theme
        app = self.make_app()
        w = app.window
        inner = w._panel.geometry().adjusted(theme.RADIUS, theme.RADIUS,
                                             -theme.RADIUS, -theme.RADIUS)
        self.assertEqual(min_alpha(render_transparent(w), inner), 255)   # 100 %: truly solid
        self.assertEqual(w.styleSheet(), w.base_style)                   # and the 100 % look
        self.assertIsNone(w._panel.graphicsEffect())
        app.set_overlay_opacity(90)
        self.assertEqual(w.styleSheet(), w.base_style)                   # no backing at >= 90 %
        app.set_overlay_opacity(30)
        self.assertEqual(self.saved().overlay_opacity, 30)
        self.assertIsNone(w._panel.graphicsEffect())                     # no halo on the text
        faded = render_transparent(w)
        corner = QPoint(w._panel.width() - 8, w._panel.height() // 2)   # plain background (right
        # margin, inside a plate's inner edge)
        self.assertAlmostEqual(faded.pixelColor(corner).alpha(), round(255 * 0.3), delta=1)
        # behind the text rows the panel plus backing still cover at least 90 %
        labels = [l for l in (w.run_title, w.run_detail, w.location, w.session) if l.isVisible()]
        self.assertGreaterEqual(len(labels), 2)
        ring = w.timer.text_rect().toRect().translated(w.timer.mapTo(w, QPoint(0, 0)))
        self.assertGreaterEqual(min_alpha(faded, ring), int(255 * theme.TEXT_BACKING_MIN))
        for label in labels:
            rect = label.geometry().translated(w._panel.pos()).adjusted(3, 3, -3, -3)  # 3 px corners
            self.assertGreaterEqual(min_alpha(faded, rect), int(255 * theme.TEXT_BACKING_MIN))
        app.set_overlay_opacity(5)                               # clamped to the range
        self.assertEqual(self.saved().overlay_opacity, 30)
        app.set_overlay_opacity(100, save=False)                 # while dragging: not saved
        self.assertEqual(w.styleSheet(), w.base_style)
        self.assertEqual(min_alpha(render_transparent(w), inner), 255)
        self.assertEqual(self.saved().overlay_opacity, 30)
        w.set_collapsed(True)
        app.set_overlay_opacity(50)
        from windhover.ui.overlay import MINI_SIZE
        mini = render_transparent(w._mini)                       # the round timer's rim fades
        self.assertLess(mini.pixelColor(3, MINI_SIZE // 2).alpha(), 200)
        centre = QRect(MINI_SIZE // 2 - 6, MINI_SIZE // 2 - 6, 12, 12)
        self.assertGreaterEqual(min_alpha(mini, centre), int(255 * theme.TEXT_BACKING_MIN))
        w.set_collapsed(False)

    def test_overlay_shows_current_run_and_never_takes_focus(self):
        w = self.make_app().window
        self.assertEqual(w.run_title.text(), "Crypt")
        self.assertTrue(w.end_run.isEnabled())
        for flag in (Qt.WindowType.WindowStaysOnTopHint, Qt.WindowType.FramelessWindowHint,
                     Qt.WindowType.WindowDoesNotAcceptFocus):
            self.assertTrue(w.windowFlags() & flag, flag)

    def test_redraws_only_when_the_view_changes(self):
        from windhover.ui.view_model import OverlayView
        w = self.make_app().window
        view = OverlayView(run_title="No active run", location="Hideout")
        self.assertTrue(w.show_view(view))
        self.assertFalse(w.show_view(OverlayView(run_title="No active run", location="Hideout")))
        self.assertTrue(w.show_view(OverlayView(run_title="No active run", location="Town")))

    def test_c6_layout_in_every_theme_state_and_switch(self):
        """v0.35.0: ring timer, the map's name (long ones wrap), the session's figures, End
        map; without a run, with a hotkey error; collapsed: the round timer. Nothing
        overlaps or leaves the window in any theme, and a theme switch keeps the contents."""
        from windhover.ui.overlay import MINI_SIZE, PANEL_WIDTH, OverlayWindow
        from windhover.ui.view_model import OverlayNote, OverlayView
        in_use = OverlayNote("Hotkey in use", "F5, Ctrl+Alt+D in use by another app")
        stats = (("1:42:18", "session", ""), ("14", "maps", ""), ("8.2", "per hour", ""),
                 ("5:33", "median", ""), ("2", "deaths", "bad"))
        views = [OverlayView("Untainted Paradise of the Abyssal Depths",
                             "Map · level 82 · +1 level run", "12:41",
                             "incl. 1:05 in league areas", "", "Session …", True, stats=stats,
                             progress=1.3),
                 OverlayView("No active run", location="Hideout: Canal Hideout",
                             stats=stats[:2]),
                 OverlayView("Not tracking", notes=(in_use,))]
        w = OverlayWindow("violet")
        self.addCleanup(w.deleteLater)
        w.show()
        for key in ("gold", "blue", "violet", "breach", "cyberpunk"):
            w.set_theme(key)
            for view in views:
                w.show_view(view)
                self.qt.processEvents()
                self.assertEqual(w.width(), PANEL_WIDTH)
                self.assertEqual(overlapping_widgets(w), [], (key, view.run_title))
                for child in w._panel.findChildren(QWidget):
                    if child.isVisibleTo(w):
                        box = QRect(child.mapTo(w, QPoint(0, 0)), child.size())
                        self.assertTrue(w.rect().contains(box), (key, child.objectName()))
            self.assertEqual(w.run_title.text(), "Not tracking")      # kept over the switch
            self.assertEqual(w.note_line.notes[0].short, "Hotkey in use")
            self.assertEqual(w.note_line.notes[0].full, "F5, Ctrl+Alt+D in use by another app")
        w.show_view(views[0])
        self.assertEqual(w.session.texts()[-1], "2 deaths")
        self.assertEqual(w.session.cells[-1][0].property("tone"), "bad")
        w.set_collapsed(True)
        self.assertEqual((w._mini.text(), w._mini.progress), ("12:41", 1.3))
        self.assertEqual(w.size(), QSize(MINI_SIZE, MINI_SIZE))
        # a tick with the same view repaints nothing; a new second changes only the time
        self.assertFalse(w.show_view(views[0]))
        import dataclasses
        self.assertTrue(w.show_view(dataclasses.replace(views[0], run_timer="12:42")))
        self.assertEqual(w._mini.text(), "12:42")

    def test_end_map_button_ends_and_stores_the_run(self):
        app = self.make_app()
        app.window.end_run.click()
        self.assertEqual(app.window.run_title.text(), "No active run")
        self.assertFalse(app.window.end_run.isEnabled())          # nothing left to end
        self.assertEqual(app.window.end_run.toolTip(), "No active run")
        self.assertEqual(app.store.runs(app.store.sessions()[0]["id"])[0]["end_reason"], "manual")

    def test_end_map_is_disabled_until_a_run_is_shown(self):
        from windhover.ui.overlay import OverlayWindow
        w = OverlayWindow()
        self.assertFalse(w.end_run.isEnabled())
        w.deleteLater()

    def test_missing_client_txt_shows_status(self):
        from windhover.config.settings import Settings
        Settings(client_txt=str(self.log.with_name("missing.txt"))).save(self.settings_path)
        app = self.make_app()
        self.assertEqual(app.window.note_line.notes[0].short, "Client.txt not found")
        self.assertIn("Settings → Tracking", app.window.note_line.notes[0].full)
        self.assertFalse(app.window.end_run.isEnabled())

    def test_the_client_txt_note_opens_its_setting(self):
        """1.0.0.1 (a player's overlay said "Client.txt not found" and nothing more): its
        link "Set it", and a click on its text, open Settings → Tracking at the field."""
        from PySide6.QtTest import QTest
        from windhover.config.settings import Settings
        from windhover.ui.pages.settings import TRACKING
        Settings(client_txt=str(self.log.with_name("missing.txt"))).save(self.settings_path)
        app = self.make_app()
        app.set_overlay_visible(True)
        line = app.window.note_line
        self.assertEqual((line.notes[0].action, line.details.text()), ("client_txt", "Set it"))
        self.assertTrue(line.details.isVisibleTo(app.window))
        self.assertIn("Click:", line.text.toolTip())
        QTest.mouseClick(line.text, Qt.MouseButton.LeftButton)
        window = app.main_window
        self.assertIsNotNone(window)
        self.assertTrue(window.isVisible())
        self.assertIs(window.current_page(), window.settings_page)
        page = window.settings_page
        self.assertIs(page.stack.currentWidget(), page.sections[TRACKING])
        window.show_page("Runs")
        line.details.click()
        self.assertIs(window.current_page(), window.settings_page)

    def test_buttons_hide_overlay_and_open_main_window(self):
        app = self.make_app()
        note = app.window.note_line   # the catch-up note's own Details and ✕ (v0.50.0)
        buttons = {b.text(): b for b in app.window.findChildren(type(app.window.end_run))
                   if not note.isAncestorOf(b)}
        self.assertEqual(set(buttons), {"Loot", "Costs", "–", "☰", "✕", "End map"})
        self.assertFalse(buttons["Costs"].isVisibleTo(app.window))   # loot mode only (v0.54.0)
        self.assertEqual([b.text() for b in note.findChildren(type(app.window.end_run))],
                         ["Details", "✕"])
        buttons["✕"].click()
        self.assertFalse(app.window.isVisible())
        self.assertFalse(self.saved().overlay_visible)
        app.set_overlay_visible(True)                # Settings / hotkey bring it back
        self.assertTrue(app.window.isVisible())
        self.assertTrue(self.saved().overlay_visible)
        self.assertIsNone(app.main_window)
        buttons["☰"].click()
        self.assertTrue(app.main_window.isVisible())

    def test_collapse_to_square_click_expands_drag_moves_and_state_is_saved(self):
        from PySide6.QtTest import QTest
        from windhover.ui.overlay import MINI_SIZE, PANEL_WIDTH
        w = self.make_app().window
        [b for b in w.findChildren(type(w.end_run)) if b.text() == "–"][0].click()
        self.assertTrue(w.collapsed)
        self.assertEqual((w.width(), w.height()), (MINI_SIZE, MINI_SIZE))
        self.assertTrue(self.saved().overlay_collapsed)
        start = w.pos()
        centre = QPoint(MINI_SIZE // 2, MINI_SIZE // 2)
        QTest.mousePress(w, Qt.MouseButton.LeftButton, pos=centre)
        QTest.mouseMove(w, centre + QPoint(30, 0))
        QTest.mouseRelease(w, Qt.MouseButton.LeftButton, pos=centre + QPoint(30, 0))
        self.assertTrue(w.collapsed)
        self.assertNotEqual(w.pos(), start)
        QTest.mouseClick(w, Qt.MouseButton.LeftButton, pos=centre)
        self.assertFalse(w.collapsed)
        self.assertEqual(w.width(), PANEL_WIDTH)
        self.assertFalse(self.saved().overlay_collapsed)

    def test_no_title_and_the_header_still_moves_the_overlay(self):
        """1.0.0.1 (the maintainer's request): no "Run" at the top left; the header's empty part
        still drags the overlay and its buttons stay."""
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QLabel
        app = self.make_app()
        app.set_overlay_visible(True)
        w = app.window
        self.assertEqual([l for l in w.findChildren(QLabel) if l.text() == "Run"], [])
        self.assertIsNone(w.findChild(QLabel, "windowTitle"))
        buttons = {b.text() for b in w.findChildren(type(w.end_run)) if b.isVisibleTo(w)}
        self.assertLessEqual({"Loot", "–", "☰", "✕"}, buttons)
        point = QPoint(30, 22)                              # where "Run" was
        target = w.childAt(point)
        self.assertNotIsInstance(target, type(w.end_run))   # no button there
        start = w.pos()
        target = target or w
        local = target.mapFrom(w, point)
        QTest.mousePress(target, Qt.MouseButton.LeftButton, pos=local)
        QTest.mouseMove(target, local + QPoint(40, 0))
        QTest.mouseRelease(target, Qt.MouseButton.LeftButton, pos=local + QPoint(40, 0))
        self.assertNotEqual(w.pos(), start)
        self.assertEqual(self.saved().overlay_x, w.pos().x())

    def test_hotkey_error_shows_on_overlay_only_while_in_game(self):
        from tests.test_hotkeys import GAME
        app = self.make_app()
        self.backend.refuse = True
        self.backend.window = GAME
        app.hotkeys.manager.update_focus()
        app.refresh()
        self.assertEqual(app.window.note_line.notes[0].short, "Hotkey in use")
        self.assertEqual(app.window.note_line.notes[0].full, "Ctrl+Alt+B, Ctrl+Alt+E, F5, Ctrl+D, Ctrl+Alt+R, Ctrl+Alt+O in use "
                         "by another app")
        self.backend.window = ("x", "y")
        app.hotkeys.manager.update_focus()
        app.refresh()
        self.assertFalse(app.window.note_line.isVisibleTo(app.window))

    def test_wm_hotkey_reaches_the_manager_and_quit_unregisters(self):
        from tests.test_hotkeys import GAME
        from windhover.hotkeys.chat import chat_command_events
        app = self.make_app()
        self.backend.window = GAME
        app.hotkeys.manager.update_focus()
        self.assertEqual(press_hotkey(app, "hideout", 0x74, 0), (True, 0))   # F5
        self.assertEqual(self.backend.sent, [chat_command_events("/hideout")])
        app.quit()
        self.app = None
        self.assertEqual(self.backend.registered, {})

    def test_invalid_hotkey_setting_shows_error_and_keeps_tracking(self):
        from windhover.config.settings import Settings
        Settings(client_txt=str(self.log), hotkey_hideout="Hyper+F5").save(self.settings_path)
        app = self.make_app()
        self.assertIsNone(app.hotkeys)
        self.assertEqual(app.window.note_line.notes[0].short, "Hotkeys off")
        self.assertEqual(app.window.run_title.text(), "Crypt")


ITEM_FIXTURES = Path(tests.__file__).resolve().parent / "fixtures" / "items" / "advanced"


def item_text(name: str) -> str:
    return (ITEM_FIXTURES / f"{name}.txt").read_text(encoding="utf-8")


class PriceCheckTests(UiTestCase):
    """Ctrl+Alt+D: one copy keystroke, one clipboard read, the price window (no network)."""

    def setUp(self):
        super().setUp()
        self.now = 1000.0

    def ready(self, hovered="rare_ring"):
        from tests.test_hotkeys import GAME
        app = self.make_app()
        # the two screen readers off (on in a new install since 1.0.16.26: a press that copies
        # nothing goes on to the picture first; tests/test_ritual.py, test_runeshape_ui.py)
        app.settings.ritual_read = app.settings.runeshape_read = False
        waiter = app.copy_waiter()
        waiter._clock = lambda: self.now
        app.hotkeys.manager._clock = lambda: self.now     # the 1 s repeat guard, too
        self.backend.window = GAME
        self.backend.hovered = item_text(hovered) if hovered else None
        app.hotkeys.manager.update_focus()
        return app

    def press(self, app):
        """A real WM_HOTKEY for the price-check binding (Ctrl+D; its id from the
        manager: ids follow the sorted action names)."""
        return press_hotkey(app, "price_check", ord("D"), 0x2)

    def test_one_press_sends_one_copy_reads_once_and_shows_the_item(self):
        from windhover.hotkeys.copy import item_copy_batches
        app = self.ready()
        self.assertIsNone(app.price_window)               # built on the first press only
        self.assertEqual(self.press(app), (True, 0))
        # Ctrl is held for Ctrl+D: Alt, C down and up; a moment later Alt up (1.0.0.41)
        self.assertEqual(self.backend.sent,
                         list(item_copy_batches(ctrl_held=True, alt_held=False)))
        self.assertEqual([len(batch) for batch in self.backend.sent], [3, 1])
        self.assertTrue(app.copy_waiter().waiting)
        self.assertEqual(self.backend.reads, 0)           # nothing read before it changed
        app.copy_waiter().check()
        self.assertEqual(self.backend.reads, 1)
        self.assertFalse(app.copy_waiter().waiting)       # no timer left running
        for _ in range(3):
            app.copy_waiter().check()
        self.assertEqual(self.backend.reads, 1)           # exactly one read per press
        self.assertEqual(self.backend.clipboard, item_text("rare_ring"))   # not restored
        w = app.price_window
        self.assertTrue(w.isVisible())
        self.assertEqual(w.title.text(), "Plague Whorl")
        self.assertIn("Standard", w.window_title.text())  # the league in the title bar
        for flag in (Qt.WindowType.WindowStaysOnTopHint, Qt.WindowType.FramelessWindowHint,
                     Qt.WindowType.Tool):
            self.assertTrue(w.windowFlags() & flag, flag)
        # Focus model, second version (2026-12-05): opens without taking focus, so the game
        # stays in front and the hotkeys keep working.
        self.assertTrue(w.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus)
        self.assertTrue(w.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating))
        self.assertTrue(w.windowHandle().flags() & Qt.WindowType.WindowDoesNotAcceptFocus)

    def test_second_press_while_the_window_is_open_replaces_its_content(self):
        app = self.ready()
        self.press(app)
        app.copy_waiter().check()
        w = app.price_window
        self.assertEqual(w.title.text(), "Plague Whorl")
        self.now += 2                                     # past the 1 s repeat guard
        self.backend.hovered = item_text("rare_helmet")   # the game is still in front
        self.assertEqual(self.press(app), (True, 0))
        app.copy_waiter().check()
        copies = [e for batch in self.backend.sent for e in batch if e.vk == ord("C")]
        self.assertEqual(len(copies), 4)       # one copy per press: C down and up
        self.assertIs(app.price_window, w)
        self.assertTrue(w.isVisible())                    # never closed in between
        self.assertEqual(w.title.text(), "Viper Salvation")

    def test_nothing_happens_when_another_window_is_in_front(self):
        from tests.test_hotkeys import OTHER
        app = self.ready()
        self.backend.window = OTHER                       # focus moved; poll hasn't run yet
        self.press(app)
        self.assertEqual(self.backend.sent, [])
        self.assertFalse(app.copy_waiter().waiting)
        self.assertEqual(self.backend.reads, 0)
        self.assertIsNone(app.price_window)

    def test_failed_copy_reads_nothing_and_says_so(self):
        """v0.76.12: a copy that never arrives opens the window with the plain reason (it
        closed before, so the press looked as if nothing happened)."""
        app = self.ready()
        self.press(app)
        app.copy_waiter().check()
        self.assertTrue(app.price_window.isVisible())
        self.now += 2                                     # past the 1 s repeat guard
        self.backend.hovered = None                       # nothing under the mouse
        self.press(app)
        app.copy_waiter().check()
        self.assertTrue(app.copy_waiter().waiting)        # still within the 0.75 s
        self.now += 0.6
        app.copy_waiter().check()
        self.assertTrue(app.copy_waiter().waiting)        # 0.6 s: a slow game still counts
        self.now += 0.2
        app.copy_waiter().check()
        self.assertFalse(app.copy_waiter().waiting)
        self.assertEqual(self.backend.reads, 1)           # only the first press read
        w = app.price_window
        self.assertTrue(w.isVisible())
        self.assertEqual(w.title.text(), "No item")
        self.assertEqual(w.subtitle.text(),
                         "Nothing was copied (the game didn't respond in time).\n"
                         "Ritual and Runeshape prices are off: Settings → Hotkeys.")
        self.assertIsNone(w.view)
        self.assertFalse(w.search_button.isVisible())
        self.assertFalse(w.trade_button.isVisible())
        self.assertIsNone(app.price_item)

    def test_the_window_opens_even_on_the_first_failed_press(self):
        app = self.ready(hovered=None)
        self.press(app)
        self.now += 1
        app.copy_waiter().check()
        self.assertTrue(app.price_window.isVisible())
        self.assertEqual(app.price_window.title.text(), "No item")

    def test_text_that_is_not_an_item_names_its_first_line(self):
        app = self.ready()
        self.press(app)
        app.copy_waiter().check()
        self.assertFalse(app.show_price_check("\n just some text \nmore"))
        w = app.price_window
        self.assertTrue(w.isVisible())
        self.assertEqual(w.subtitle.text(), "Not recognised: just some text")

    def test_after_a_failure_the_next_item_shows_normally(self):
        app = self.ready(hovered=None)
        self.press(app)
        self.now += 1
        app.copy_waiter().check()
        self.now += 2
        self.backend.hovered = item_text("rare_helmet")
        self.press(app)
        app.copy_waiter().check()
        w = app.price_window
        self.assertEqual(w.title.text(), "Viper Salvation")
        self.assertTrue(w.search_button.isVisible())
        self.assertTrue(w.trade_button.isVisible())

    def test_a_refused_send_opens_the_window_with_the_reason(self):
        app = self.ready()
        self.backend.send_result = 0
        self.press(app)
        app.copy_waiter().check()
        self.assertEqual(self.backend.reads, 0)
        self.assertIn("Windows refused the copy key", app.price_window.subtitle.text())

    @tests.needs_item_names
    def test_rune_and_idol_go_to_the_exchange(self):
        """The maintainer's finding (2026-12-14): the Greater Body Rune and Idols match exchange
        ids, so they are priced on the Currency Exchange, never with a trade search."""
        from tests.pricing_fakes import OfflineTransport
        app = self.ready()
        app._http = OfflineTransport()
        for name in ("rune", "idol"):
            self.assertTrue(app.show_price_check(item_text(name)), name)
            w = app.price_window
            self.assertIsNotNone(w.view.exchange, name)
            self.assertFalse(w.search_button.isVisible(), name)
            self.assertEqual(w.trade_button.text(), "Exchange ↗")

    def test_next_press_replaces_the_item(self):
        from tests.pricing_fakes import OfflineTransport
        app = self.ready()
        app._http = OfflineTransport()   # the Chaos Orb's exchange price: offline
        self.press(app)
        app.copy_waiter().check()
        self.now += 2
        self.backend.hovered = item_text("chaos")
        self.press(app)
        app.copy_waiter().check()
        self.assertEqual(app.price_window.title.text(), "Chaos Orb")
        self.assertEqual(self.backend.reads, 2)

    def test_quit_stops_the_wait_and_closes_the_window(self):
        app = self.ready()
        self.press(app)
        waiter = app.copy_waiter()
        app.quit()
        self.app = None
        self.assertFalse(waiter.waiting)
        self.assertEqual(self.backend.reads, 0)


class KeyHookStoppedTests(UiTestCase):
    """v0.46.7 (review C-1): the keyboard helper ending by itself is noticed; v0.46.8: it is
    started again once after a short pause; ending again within a minute of that restart
    leaves it stopped, with the warning on the overlay, in the tray tooltip and on the main
    window's status line. Never restarted while quitting."""

    def make_app_with_hook(self, helper=None):
        from PySide6.QtCore import QObject, Signal
        from tests.test_hotkeys import FakeBackend
        from windhover.config.startup import StartWithWindows
        from windhover.ui.app import OverlayApp

        class FakeHelper(QObject):
            hit = Signal(str)
            stopped = Signal()

            def __init__(self):
                super().__init__()
                self.keys, self.starts = [], 0

            def set_keys(self, keys):
                self.keys.append(keys)

            def start(self):
                self.starts += 1

            def close(self):
                pass
        self.helper = helper or FakeHelper()
        self.backend = FakeBackend()
        self.app = OverlayApp(self.qt, settings_path=self.settings_path, db_path=self.db,
                              hotkey_backend=self.backend, key_hook=self.helper,
                              startup=StartWithWindows(FakeRunKey(), command='"x" -m y'))
        self._apps.append(self.app)
        self.app.samples_dir = self.settings_path.parent / "samples"
        self.app.show()
        self.show_overlay(self.app)
        self.app.timer.stop()
        self.now = 1000.0
        self.app._hook_clock = lambda: self.now
        return self.app

    def app_without_a_helper_given(self, platform):
        """The app as the real start builds it (no backend, no helper given), on the
        screen `platform` names; returns how many helpers it made (none are real)."""
        from unittest import mock
        from PySide6.QtWidgets import QApplication
        from tests.test_hotkeys import FakeBackend
        from windhover.config.startup import StartWithWindows
        from windhover.ui.app import OverlayApp
        made = []

        class RecordedHelper:
            def __init__(self):
                made.append(self)

            def start(self):
                pass

            def set_keys(self, keys):
                pass

            def close(self):
                pass
        from PySide6.QtGui import QGuiApplication
        with mock.patch("windhover.system.windows.hook_client.KeyboardHookProcess", RecordedHelper), \
                mock.patch("windhover.system.windows.keys.Win32Backend", FakeBackend), \
                mock.patch.object(QGuiApplication, "platformName", lambda *a: platform):
            self.app = OverlayApp(self.qt, settings_path=self.settings_path, db_path=self.db,
                                  startup=StartWithWindows(FakeRunKey(), command='"x" -m y'))
        self.app.timer.stop()
        self.app.quit()
        self.app = None
        return len(made)

    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_an_offscreen_app_never_starts_a_keyboard_helper(self):
        # v0.56.3: test and picture copies run offscreen; before, such a copy built without
        # a backend started a real helper that hooked the keyboard
        self.assertEqual(self.app_without_a_helper_given("offscreen"), 0)
        self.assertEqual(self.app_without_a_helper_given("windows"), 1)   # the real start

    def pause_over(self, app):
        self.assertTrue(app._hook_restart.isActive())   # waiting the short pause
        app._hook_restart.stop()
        app._restart_key_hook()                          # what the pause's end calls

    def test_restarted_once_then_left_stopped_with_the_warning(self):
        from windhover.ui.app import HOOK_RESTART_PAUSE_MS, KEY_HOOK_STOPPED
        app = self.make_app_with_hook()
        self.assertEqual(app._hook_restart.interval(), HOOK_RESTART_PAUSE_MS)
        app.open_main_window()
        app.refresh()
        self.assertEqual(app.main_window.tracking_status.text.text(), "Log tracked")
        self.helper.stopped.emit()                       # ended by itself
        self.assertNotIn(KEY_HOOK_STOPPED, app._overlay_status())   # it is being restarted
        self.pause_over(app)
        self.assertEqual(self.helper.starts, 1)
        self.now += 30                                   # ends again within a minute
        self.helper.stopped.emit()
        self.assertFalse(app._hook_restart.isActive())  # no second try
        self.assertEqual(self.helper.starts, 1)
        self.assertIn(KEY_HOOK_STOPPED, app._overlay_status())
        self.assertIn(KEY_HOOK_STOPPED, app.tray.icon.toolTip())
        self.assertIn("Crypt", app.tray.icon.toolTip())          # the run is still named
        status = app.main_window.tracking_status
        self.assertEqual(status.text.text(), "Keyboard helper stopped")
        self.assertIn("may also reach the game", status.toolTip())
        self.now += 600
        self.helper.stopped.emit()                       # given up for good
        self.assertFalse(app._hook_restart.isActive())
        app.refresh()
        self.assertIn(KEY_HOOK_STOPPED, app._overlay_status())

    def test_an_end_long_after_a_restart_is_restarted_again_up_to_three_times(self):
        from windhover.ui.app import HOOK_RESTARTS_MAX, KEY_HOOK_STOPPED
        app = self.make_app_with_hook()
        for n in range(HOOK_RESTARTS_MAX):
            self.helper.stopped.emit()
            self.pause_over(app)
            self.now += 120                              # ran fine for two minutes
        self.assertEqual(self.helper.starts, HOOK_RESTARTS_MAX)
        self.helper.stopped.emit()
        self.assertFalse(app._hook_restart.isActive())
        self.assertIn(KEY_HOOK_STOPPED, app._overlay_status())

    def test_never_restarted_while_quitting(self):
        app = self.make_app_with_hook()
        self.helper.stopped.emit()                       # pause running ...
        app.quit()                                       # ... when the user quits
        self.app = None
        self.assertFalse(app._hook_restart.isActive())
        app._restart_key_hook()
        self.helper.stopped.emit()
        self.assertEqual(self.helper.starts, 0)

    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_a_real_helper_ended_from_outside_is_restarted_with_its_keys(self):
        # the proof: a test copy of the app with the real helper, ended as in Task Manager.
        # 1.0.0.4: its own lock (the app's would collide with a running Windhover's helper:
        # refused after 3 s, `_sent` None) and waits for the helper's signals, not 10 s
        import time as _time
        import uuid
        from windhover.system.windows.hook_client import KeyboardHookProcess
        from tests.hook_wait import wait_ready, wait_signal
        from tests.test_hotkeys import GAME

        helper = KeyboardHookProcess(lock_name=f"windhover-test-{uuid.uuid4().hex}")
        self.addCleanup(helper.close)
        helper.start()
        app = self.make_app_with_hook(helper)
        app._hook_clock = _time.monotonic
        app._hook_restart.setInterval(100)               # the pause, shortened for the test
        wait_ready(self, self.qt, helper)
        self.backend.window = GAME                       # PoE2 in front: the hook is on
        app.hotkeys.manager.update_focus()
        on_line = helper._sent
        self.assertTrue(on_line and on_line.startswith("on "), on_line)
        first = helper._proc
        first.kill()                                     # ended from outside
        restarted = lambda: helper._proc is not None and helper._proc is not first
        self.assertTrue(wait_signal(self.qt, restarted,              # noticed, the pause,
                                    [helper.stopped, app._hook_restart.timeout]),  # started
                        "not restarted")
        wait_ready(self, self.qt, helper)
        self.assertTrue(helper.ready)                    # a new helper runs ...
        self.assertEqual(helper._sent, on_line)          # ... with the keys at once
        self.assertFalse(app.key_hook_stopped)
        second = helper._proc
        second.kill()                                    # again, within a minute
        self.assertTrue(wait_signal(self.qt, lambda: app.key_hook_stopped, [helper.stopped]))
        self.assertFalse(app._hook_restart.isActive())   # no third start is planned ...
        for _ in range(30):                              # ... and none comes after the pause
            self.qt.processEvents()
            _time.sleep(0.01)
        self.assertTrue(app.key_hook_stopped)
        self.assertIsNone(helper._proc)                  # not started a third time
        self.assertEqual(len(app._hook_restarts), 1)


class LogQuietTests(UiTestCase):
    """v0.46.12 (replaces v0.46.9's 2 minutes in front): the PoE2 window open for 3
    minutes while Client.txt hasn't grown at all since it appeared: the game isn't writing
    to the file chosen in Settings. Never in normal play: logging in writes to it."""

    def start(self, game_open_at_start=False):
        app = self.make_app()
        self.now = 5000.0
        app._log_clock = lambda: self.now
        app._game_was_closed = False   # as a new app: make_app's own tick saw no game
        self.backend.game_running = game_open_at_start
        app.refresh()
        return app

    def tick(self, app, seconds=0, running=None):
        self.now += seconds
        if running is not None:
            self.backend.game_running = running
        app.refresh()
        return app.log_quiet_note

    def write(self):
        with self.log.open("ab") as fh:
            fh.write(b"2026/12/11 21:00:00 1 a [INFO Client 1] something\r\n")

    def test_a_log_that_never_grows_shows_the_note(self):
        from unittest import mock
        from windhover.ui.app import LOG_SILENT_NOTE
        app = self.start()
        self.assertEqual(self.tick(app, 0, running=True), "")    # the game starts
        self.assertEqual(self.tick(app, 179), "")
        with mock.patch("builtins.open", side_effect=AssertionError("file opened")):
            note = self.tick(app, 2)                              # 3 minutes, no growth
        self.assertEqual(note, LOG_SILENT_NOTE)
        self.assertIn("Client.txt chosen in Settings", note)
        self.assertIn(note, app._overlay_status())
        self.assertIn(note, app.tray.icon.toolTip())
        self.assertEqual(self.tick(app, 600), LOG_SILENT_NOTE)   # stays
        self.write()
        self.assertEqual(self.tick(app, 1), "")                  # it writes after all
        self.assertNotIn(LOG_SILENT_NOTE, app.tray.icon.toolTip())

    def test_a_growing_log_shows_nothing(self):
        app = self.start()
        self.tick(app, 0, running=True)
        self.tick(app, 20)
        self.write()                                             # logging in writes
        for _ in range(10):
            self.assertEqual(self.tick(app, 60), "")
            self.write()

    def test_long_idle_after_login_shows_nothing(self):
        app = self.start()
        self.tick(app, 0, running=True)
        self.write()                                             # the login, then silence
        self.assertEqual(self.tick(app, 30), "")
        for _ in range(60):                                      # an hour in the hideout
            self.assertEqual(self.tick(app, 60), "")

    def test_closing_the_game_clears_it_and_the_next_start_counts_again(self):
        from windhover.ui.app import LOG_SILENT_NOTE
        app = self.start()
        self.tick(app, 0, running=True)
        self.assertEqual(self.tick(app, 200), LOG_SILENT_NOTE)
        self.assertEqual(self.tick(app, 1, running=False), "")   # closed
        self.assertEqual(self.tick(app, 1, running=True), "")    # started again
        self.write()
        self.assertEqual(self.tick(app, 300), "")

    def test_a_game_open_before_the_app_has_an_unknown_start(self):
        from windhover.ui.app import LOG_SILENT_NOTE
        app = self.start(game_open_at_start=True)
        self.assertEqual(self.tick(app, 3600), "")               # no false alarm
        self.tick(app, 1, running=False)
        self.tick(app, 1, running=True)
        self.assertEqual(self.tick(app, 181), LOG_SILENT_NOTE)   # its next start counts

    def test_no_note_without_a_tracked_log(self):
        app = self.start()
        app.live.close(close_store=False)
        app.live = None
        self.tick(app, 0, running=True)
        for _ in range(5):
            self.assertEqual(self.tick(app, 100), "")


class BuildersKeptTests(UiTestCase):
    """v0.71.5: the regex builders open fast (regex_engine/cache.py), so the main window no
    longer frees them after 10 minutes hidden (v0.46.10 to v0.71.4); no timer for it."""

    def test_a_hidden_window_keeps_its_builders_and_has_no_idle_timer(self):
        from windhover.ui import main_window
        app = self.make_app()
        app.open_main_window()
        w = app.main_window
        w.show_page("Regex")
        w.regex_page.show_view("tablet")
        builder = w.regex_page.builders["tablet"]
        self.assertFalse(hasattr(main_window, "IDLE_FREE_MS"))
        self.assertFalse(hasattr(w, "idle_free"))
        w.hide()
        app.open_main_window()
        self.assertIs(w.regex_page.builders["tablet"], builder)
        self.assertIs(w.regex_page.views.currentWidget(), builder)


class SessionEndingTests(UiTestCase):
    """v0.46.6 (review D-1): when Windows ends the session the app saves what a normal quit
    saves (the session's time counters, the settings) without quitting."""

    def receivers(self):
        from PySide6.QtCore import SIGNAL
        return self.qt.receivers(SIGNAL("commitDataRequest(QSessionManager&)"))

    def test_windows_ending_the_session_saves_counters_and_settings(self):
        from datetime import datetime, timedelta
        before = self.receivers()
        app = self.make_app()
        self.assertEqual(self.receivers(), before + 1)    # Windows' notice reaches the app
        app.refresh()
        app.flush()
        sid = app.current_session_id()
        stored = sum(app.store.session_time(sid).values())
        later = datetime.now() + timedelta(seconds=20)     # within the 30 s save interval
        app.live._clock = lambda: later
        app.refresh()                                      # not saved yet: not due
        self.assertEqual(sum(app.store.session_time(sid).values()), stored)
        app.settings.overlay_opacity = 55                  # changed, not saved yet
        app._session_ending(None)                          # what the signal calls
        self.assertGreaterEqual(sum(app.store.session_time(sid).values()), stored + 19)
        self.assertEqual(self.saved().overlay_opacity, 55)
        self.assertTrue(app.timer is not None and app.window is not None)   # still running
        app.quit()
        self.app = None
        self.assertEqual(self.receivers(), before)        # a quit app hears it no more


class PriceCheckMemoryTests(UiTestCase):
    """v0.46.3 (review M-1): each price check left its number fields' validators behind
    (about 94 KB each, 19–24 per rare ring); 200 checks must not grow the object count."""

    def qt_objects(self):
        import gc
        from PySide6.QtCore import QCoreApplication, QEvent, QObject
        from PySide6.QtGui import QRegularExpressionValidator
        for _ in range(3):
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            self.qt.processEvents()
        gc.collect()
        objects = [o for o in gc.get_objects() if isinstance(o, QObject)]
        return (len(objects),
                sum(1 for o in objects if isinstance(o, QRegularExpressionValidator)))

    def test_200_price_checks_dont_grow_the_object_count(self):
        from tests.pricing_fakes import OfflineTransport
        app = self.make_app()
        app._http = OfflineTransport()
        items = [item_text(n) for n in ("rare_ring", "rare_boots", "rare_bow", "rare_amulet")]
        for i in range(8):                         # warm up: every window and cache built
            app.show_price_check(items[i % 4])
        app.price_window.close_window()
        before = self.qt_objects()
        for i in range(200):
            app.show_price_check(items[i % 4])
        app.price_window.close_window()
        after = self.qt_objects()
        self.assertEqual(after[1], before[1])      # no validator left behind
        self.assertLessEqual(after[0] - before[0], 20, (before, after))


class PriceWindowTests(UiTestCase):
    STATS = None

    def window(self, name="rare_ring", replace=None, text=None, **kw):
        from windhover.items import parse_item
        from windhover.pricing.exchange_ids import ExchangeIds
        from windhover.pricing.stat_match import TradeStats
        from windhover.ui.price_view import build_price_view
        from windhover.ui.price_window import PriceWindow
        if PriceWindowTests.STATS is None:
            PriceWindowTests.STATS = TradeStats.from_file(
                tests.FIXTURES / "pricing" / "trade_stats_subset.json")
        text = text or item_text(name)
        if replace:
            text = text.replace(*replace)
        item = parse_item(text)
        w = PriceWindow()
        self.addCleanup(w.deleteLater)
        w.show_view(build_price_view(item, ExchangeIds.from_file().match(item.base_type),
                                     PriceWindowTests.STATS, **kw), "Standard")
        return w

    def row(self, w, text):
        return next(r for r in w.row_widgets.values() if r.row.text == text)

    def test_toggles_and_typed_bounds_change_the_rows(self):
        w = self.window()
        changes = []
        w.changed.connect(lambda: changes.append(True))
        life = self.row(w, "+117 total maximum Life")
        self.assertTrue(life.box.isChecked())               # starts ticked (like the mods)
        self.assertEqual((life.min.text(), life.max.text()), ("105", ""))
        self.assertEqual(w.counter.text(), "7 of 9 stats")
        life.box.click()
        self.assertFalse(life.row.enabled)
        self.assertEqual(w.counter.text(), "6 of 9 stats")
        life.max.setText("130")
        life.max.textEdited.emit("130")                     # as if typed
        self.assertEqual((life.row.max, life.row.enabled), (130, True))   # typing ticks it
        life.min.setText("")
        life.min.textEdited.emit("")
        self.assertIsNone(life.row.min)                     # empty = no bound
        self.assertEqual(len(changes), 3)

    def test_mouse_wheel_steps_and_decimals(self):
        from PySide6.QtCore import QPoint, QPointF
        from PySide6.QtGui import QWheelEvent
        w = self.window()

        def wheel(edit, up=True):
            ev = QWheelEvent(QPointF(5, 5), QPointF(5, 5), QPoint(0, 0),
                             QPoint(0, 120 if up else -120), Qt.MouseButton.NoButton,
                             Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
            edit.wheelEvent(ev)

        leech = self.row(w, "Leech 6.51% of Physical Attack Damage as Mana")
        wheel(leech.min)
        self.assertEqual(leech.row.min, 5.9)                 # 0.1 steps for decimals
        life = self.row(w, "+117 to maximum Life")
        wheel(life.max)                                     # empty: starts at the value
        self.assertEqual(life.row.max, 117)
        wheel(life.max, up=False)
        self.assertEqual(life.row.max, 116)

    def test_chips_cycle_toggle_and_edit(self):
        from PySide6.QtCore import QPointF
        from PySide6.QtGui import QMouseEvent
        from PySide6.QtCore import QEvent
        w = self.window()

        def click(widget):
            ev = QMouseEvent(QEvent.Type.MouseButtonPress, QPointF(3, 3), QPointF(3, 3),
                             Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                             Qt.KeyboardModifier.NoModifier)
            widget.mousePressEvent(ev)

        corrupted = w.chip_widgets["flag:corrupted"]
        self.assertEqual(corrupted.label.text(), "Not corrupted")
        click(corrupted)
        self.assertEqual((corrupted.label.text(), corrupted.property("state")),
                         ("Corrupted: any", "off"))
        click(corrupted)
        self.assertEqual((corrupted.label.text(), corrupted.chip.choice), ("Corrupted", 0))
        self.assertEqual(corrupted.property("state"), "on")
        cls = w.chip_widgets["class"]
        click(cls)
        self.assertEqual(cls.label.text(), "Ring")
        ilvl = w.chip_widgets["ilvl"]   # 1.0.3.1: a tick box, and a click opens its panel
        self.assertFalse(ilvl.chip.enabled)
        self.assertIsNone(ilvl.edit)
        ilvl.tick.setChecked(True)
        self.assertTrue(ilvl.chip.enabled)
        click(ilvl)
        self.assertTrue(w.range_panel.is_open)
        self.assertTrue(ilvl.chip.enabled)   # opening the panel changes nothing
        ilvl.tick.setChecked(False)
        self.assertFalse(ilvl.chip.enabled)
        self.assertNotIn("rarity", w.chip_widgets)   # a rare: no Magic only / Normal only

    def test_magic_only_chip_toggles_like_the_others(self):
        """v0.79.27: a magic item's "Magic only" chip, on by default, off on a click."""
        from PySide6.QtCore import QEvent, QPointF
        from PySide6.QtGui import QMouseEvent
        w = self.window("magic_two_hand_mace")
        chip = w.chip_widgets["rarity"]
        self.assertEqual((chip.label.text(), chip.chip.enabled, chip.property("state")),
                         ("Magic only", True, "on"))
        chip.mousePressEvent(QMouseEvent(
            QEvent.Type.MouseButtonPress, QPointF(3, 3), QPointF(3, 3),
            Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier))
        self.assertEqual((chip.chip.enabled, chip.property("state")), (False, "off"))

    def test_collapse_shows_only_ticked_rows(self):
        w = self.window()
        pseudo = self.row(w, "+26% total to Chaos Resistance")
        life = self.row(w, "+117 total maximum Life")
        w.set_collapsed(True)
        self.assertEqual((pseudo.isHidden(), life.isHidden()), (True, False))
        self.assertEqual(w.collapse_button.text(), "Expand ▾")
        w.set_collapsed(False)
        self.assertFalse(pseudo.isHidden())

    def test_window_height_follows_its_content(self):
        from unittest import mock
        from PySide6.QtCore import QRect
        from PySide6.QtGui import QGuiApplication
        screen = QGuiApplication.primaryScreen()   # room to grow (v0.54.1: no 430 px cap,
        patch = mock.patch.object(type(screen), "availableGeometry",   # the 800 px test
                                  lambda _self: QRect(0, 0, 1920, 1080))   # screen is full)
        patch.start()
        self.addCleanup(patch.stop)
        w = self.window("rare_helmet")
        expanded = w.height()
        w.set_collapsed(True)
        collapsed = w.height()
        self.assertLess(collapsed, expanded - 100)          # shrinks, no leftover space
        self.assertEqual(collapsed, w._content_height())
        w.set_collapsed(False)
        self.assertEqual(w.height(), expanded)               # and grows back
        w.results.show_notice("Rate limited: retry in 42 s.")
        self.assertGreater(w.height(), expanded)             # results content refits too
        # chips are measured styled: a line wraps only when the next chip really doesn't fit
        flow = w.chips_layout
        lines = [flow.col.itemAt(i).layout() for i in range(flow.col.count())]
        widths = [[line.itemAt(j).widget().sizeHint().width() + 4   # centred: stretch both sides
                   for j in range(line.count()) if line.itemAt(j).widget()] for line in lines]
        for used, nxt in zip(widths, widths[1:]):
            self.assertLessEqual(sum(used), flow.width)
            self.assertGreater(sum(used) + nxt[0], flow.width)

    def test_a_total_with_an_attribute_says_where_it_comes_from(self):   # 1.0.15.30
        from tests.test_pseudo_totals import GLOVES
        w = self.window(text=GLOVES, runes=True)
        total = self.row(w, "+262 total maximum Life")
        self.assertEqual(total.min.text(), "235")
        self.assertIn("168 from life, 94 from 47 Strength", total.text.toolTip())
        plain = self.row(self.window(), "+117 total maximum Life")
        self.assertNotIn("from life", plain.text.toolTip())

    def runes_switch(self, w):
        """The Runes switch beside Collapse (since 1.0.15.35), None when it isn't shown."""
        return w.runes_switch if w.runes_switch.isVisibleTo(w) else None

    def test_the_runes_switch_updates_the_totals_in_place(self):   # 1.0.15.32, .51
        from tests.test_pseudo_totals import GLOVES
        w = self.window(text=GLOVES)
        searched = []
        w.search_clicked.connect(lambda *_: searched.append(True))
        switch = self.runes_switch(w)
        self.assertTrue(switch.isChecked())     # every new check counts runes
        total = self.row(w, "+262 total maximum Life")
        self.assertEqual((total.min.text(), total.box.isChecked()), ("235", True))
        order = [r.text for r in w.view.rows if r.section != "Pseudo"]
        counter = w.counter.text()
        switch.click()
        total = self.row(w, "+232 total maximum Life")
        self.assertEqual((total.min.text(), total.box.isChecked()), ("208", True))
        self.assertIn("168 from life, 64 from 32 Strength; runes left out: 30",
                      total.text.toolTip())
        self.assertEqual([r.text for r in w.view.rows if r.section != "Pseudo"], order)
        layout = w.scroll.widget().layout()   # drawn in the view's order
        drawn = [layout.itemAt(i).widget() for i in range(layout.count())]
        self.assertEqual([x.row.text for x in drawn if hasattr(x, "row")],
                         [r.text for r in w.view.rows])
        self.assertEqual((w.counter.text(), searched), (counter, []))

    def test_the_runes_switch_leaves_a_typed_number_alone(self):   # 1.0.15.32
        from tests.test_pseudo_totals import GLOVES
        w = self.window(text=GLOVES)
        total = self.row(w, "+262 total maximum Life")
        total.min.setText("220")
        total.min.textEdited.emit("220")
        total.box.click()                       # and unticked
        self.runes_switch(w).click()
        total = self.row(w, "+232 total maximum Life")
        self.assertEqual((total.min.text(), total.row.min, total.box.isChecked()),
                         ("220", 220, False))
        self.assertEqual(self.row(w, "+32 total to Strength").min.text(), "28")

    def test_the_runes_switch_shows_only_when_a_rune_changes_a_total(self):   # 1.0.15.32
        from tests.test_pseudo_totals import rare, with_runes
        self.assertIsNone(self.runes_switch(self.window(text=rare("+50 to maximum Life"))))
        w = self.window(text=with_runes(rare("+30 to Dexterity"), "+40 to maximum Life"))
        switch = self.runes_switch(w)
        self.assertTrue(self.row(w, "+40 total maximum Life").box.isChecked())
        w.set_collapsed(True)                   # collapsed too: it changes the search
        self.assertTrue(switch.isVisibleTo(w))
        w.set_collapsed(False)
        switch.click()                          # no total without the rune, still a switch
        self.assertNotIn("+40 total maximum Life", [r.row.text for r in w.row_widgets.values()])
        self.assertTrue(switch.isVisibleTo(w))
        switch.click()
        self.assertTrue(self.row(w, "+40 total maximum Life").box.isChecked())
        w.show_problem("Nothing copied")
        self.assertIsNone(self.runes_switch(w))

    def test_one_runes_switch_for_defences_damage_and_totals(self):   # 1.0.15.35
        from tests.test_without_runes import GAUNTLETS, MACE
        w = self.window(text=GAUNTLETS)
        armour = self.row(w, "Armour: 285")
        self.assertEqual((armour.min.text(), armour.box.isChecked()), ("256", True))
        self.assertNotIn("without runes", armour.text.toolTip())
        w.set_collapsed(True)
        self.runes_switch(w).click()
        self.assertTrue(w.collapsed)
        armour = self.row(w, "Armour: 255")
        self.assertEqual(armour.min.text(), "229")
        self.assertIn("255 without runes, 285 with them", armour.text.toolTip())
        w = self.window(text=MACE)
        self.assertEqual(self.row(w, "Total DPS: 60.2").min.text(), "54.1")
        self.runes_switch(w).click()
        self.assertEqual(self.row(w, "Total DPS: 39.9").min.text(), "35.8")

    def test_unsearchable_rows_cant_be_ticked(self):
        w = self.window("rare_irradiated_tablet", replace=("Gold found in Map", "Gold found while flying"))
        fly = self.row(w, "25% increased Gold found while flying")
        self.assertFalse(fly.box.isEnabled())
        self.assertIn("no&nbsp;match&nbsp;known", fly.text.text())

    def test_count_group_row(self):
        w = self.window("rare_helmet")
        rarity = self.row(w, "18% increased Rarity of Items found")
        self.assertTrue(rarity.box.isEnabled())
        # 1.0.16.42: three stats with the same text: nothing to tell the player
        self.assertNotIn("similar", rarity.text.text())
        self.assertNotIn("similar", rarity.text.toolTip())
        self.assertNotIn("nverified", rarity.text.text() + rarity.text.toolTip())
        # the tablets' gold line: saved listings pick the "(Gold Piles)" stat
        gold = self.row(self.window("rare_irradiated_tablet"), "25% increased Gold found in Map")
        self.assertNotIn("any of", gold.text.text())
        self.assertIn("Confirmed by", gold.text.toolTip())

    def test_count_family_row_explains_the_two_wordings(self):
        from tests.test_stat_rules import OVERSEER
        w = self.window(text=OVERSEER.replace("{count}", "2(1-2)"))
        row = self.row(w, "Map contains 2 additional Strongboxes")
        self.assertNotIn("similar", row.text.text())
        tip = row.text.toolTip()
        self.assertIn("separate entries for one", tip)
        self.assertNotIn("nverified", row.text.text() + tip)
        self.assertIn("Map contains an additional Strongbox", tip)

    def test_tier_and_kind_badges(self):
        w = self.window("rare_helmet")
        es = self.row(w, "140% increased Energy Shield")
        html = es.text.text()
        badges = es.badges.text()   # v0.38.1: their own column right of the text
        self.assertTrue(badges)
        self.assertEqual(badges.count("&nbsp;P1&nbsp;"), 2)   # both mods' tiers (prefix 1)
        self.assertIn("Fractured", badges)
        self.assertNotIn("P1", html)
        # the badges are one unit (non-breaking joins); the 'fractured only' pill stays in
        # the text's flow and may wrap on its own
        self.assertNotIn(" <span", badges)
        self.assertIn("Fractured&nbsp;Only", html)   # capitalised (user, 2026-12-06)
        self.assertNotIn("Explicit", html + badges)
        # too many badges for the column: they follow the text as before
        from windhover.ui import price_window
        from unittest import mock
        with mock.patch.object(price_window, "BADGES_MAX", 2):
            es.retheme(es.t)
        self.assertFalse(es.badges.text())
        self.assertEqual(es.text.text().count("&nbsp;P1&nbsp;"), 2)

    def test_fractured_only_toggle_only_on_fractured_rows_and_it_ticks_the_row(self):
        w = self.window("rare_helmet")
        es = self.row(w, "140% increased Energy Shield")
        others = [r for r in w.row_widgets.values() if r is not es]
        self.assertTrue(all(r.fractured_only is None for r in others))
        self.assertFalse(es.fractured_only.isChecked())
        es.box.setChecked(False)
        changes = []
        w.changed.connect(lambda: changes.append(True))
        es.fractured_only.click()
        self.assertTrue(es.row.fractured_only and es.row.enabled and es.box.isChecked())
        self.assertEqual(es.row.search_id, es.row.fractured_id)
        self.assertTrue(changes)
        es.fractured_only.click()
        self.assertEqual(es.row.search_id, es.row.stat_id)

    def test_no_enchant_or_augment_badges_on_rows(self):
        for name in ("rare_helmet", "rare_ring"):
            w = self.window(name)
            for r in w.row_widgets.values():
                self.assertNotIn("&nbsp;Enchant&nbsp;", r.text.text())
                self.assertNotIn("&nbsp;Augment&nbsp;", r.text.text())

    @tests.needs_item_names
    def test_exchange_layout_has_no_rows_and_no_search(self):
        from PySide6.QtWidgets import QLabel
        w = self.window("chaos")
        texts = [l.text() for l in w.findChildren(QLabel)]
        self.assertIn("Unit price", texts)
        self.assertIn("Stack of 20", texts)
        self.assertEqual(w.trade_button.text(), "Exchange ↗")
        self.assertTrue(w.search_button.isHidden())

    def test_search_waits_for_step_4_and_results_show_without_sellers(self):
        import json
        from datetime import datetime, timezone
        from windhover.pricing.trade import parse_fetch
        from windhover.ui.result_view import result_rows
        w = self.window()
        self.assertFalse(w.search_button.isEnabled())
        data = json.loads((tests.FIXTURES / "pricing" / "trade_fetch.json").read_text(encoding="utf-8"))
        rows = result_rows(parse_fetch(data), datetime(2026, 12, 5, tzinfo=timezone.utc))
        w.results.show_results(6458, rows)
        w.results.show_notice("Rate limited: retry in 42 s.")
        self.assertEqual(w.results.matched.text(), "Matched: 6,458")
        self.assertTrue(w.results.notice.isVisibleTo(w))
        from PySide6.QtWidgets import QLabel
        texts = " ".join(l.text() for l in w.results.findChildren(QLabel))
        self.assertIn("~2 ex", texts)
        self.assertNotIn("ExampleSeller", texts)
        w.results.mode.click()
        self.assertEqual(w.results.status, "available")

    def test_close_button_escape_and_clicking_outside(self):
        from PySide6.QtCore import QEvent
        from PySide6.QtGui import QKeyEvent
        w = self.window()
        closed, focus = [], []
        w.closed.connect(lambda: closed.append(True))
        w.focus_changed.connect(focus.append)
        w.typing = True                                   # a field was clicked
        w.event(QEvent(QEvent.Type.WindowActivate))
        w.event(QEvent(QEvent.Type.WindowDeactivate))     # then a click into the game
        self.assertFalse(w.isVisible())
        w.show_view(w.view)
        w.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape,
                                  Qt.KeyboardModifier.NoModifier))
        self.assertFalse(w.isVisible())
        w.show_view(w.view)
        from PySide6.QtWidgets import QPushButton
        [b for b in w.findChildren(QPushButton) if b.text() == "✕"][0].click()
        self.assertFalse(w.isVisible())
        self.assertEqual(closed, [True, True, True])
        self.assertEqual(focus, [True, False, False, False])

    def test_takes_keyboard_focus_only_when_a_number_field_is_clicked(self):
        from PySide6.QtCore import QPoint
        from PySide6.QtTest import QTest
        w = self.window("rare_helmet")
        no_focus = lambda: bool(w.windowHandle().flags() & Qt.WindowType.WindowDoesNotAcceptFocus)
        self.assertTrue(no_focus())
        row = self.row(w, "+42 to maximum Life")
        row.box.click()                                   # ticks, chips: no focus taken
        QTest.mouseClick(w.chip_widgets["class"], Qt.MouseButton.LeftButton, pos=QPoint(2, 2))
        self.assertTrue(no_focus())
        self.assertFalse(w.typing)
        QTest.mouseClick(row.min, Qt.MouseButton.LeftButton)   # into a field: may take focus
        self.assertTrue(w.typing)
        self.assertFalse(no_focus())
        w.close_window()                                  # the next opening doesn't
        self.assertFalse(w.typing)
        self.assertTrue(no_focus())

    def test_enter_or_search_gives_the_focus_up_and_the_window_stays(self):
        """Decided by the maintainer 2026-12-06: the window only gives the focus up (Windows picks
        the next window); after that losing focus doesn't close it."""
        from PySide6.QtCore import QEvent
        from PySide6.QtTest import QTest
        w = self.window("rare_helmet")
        no_focus = lambda: bool(w.windowHandle().flags() & Qt.WindowType.WindowDoesNotAcceptFocus)
        closed, focus, searched = [], [], []
        w.closed.connect(lambda: closed.append(True))
        w.focus_changed.connect(focus.append)
        w.search_clicked.connect(lambda: searched.append(True))
        row = self.row(w, "+42 to maximum Life")
        for finish in (lambda: QTest.keyClick(row.min, Qt.Key.Key_Return),
                       lambda: w._search_clicked()):
            QTest.mouseClick(row.min, Qt.MouseButton.LeftButton)
            self.assertTrue(w.typing)
            finish()
            self.assertFalse(w.typing)
            self.assertTrue(no_focus())
            w.event(QEvent(QEvent.Type.WindowDeactivate))   # Windows activated another window
            self.assertTrue(w.isVisible())
        self.assertEqual((closed, searched), ([], [True]))
        self.assertEqual(focus, [False, False])
        w._search_clicked()                                  # never typed: nothing to release
        self.assertTrue(w.isVisible())

    def test_outside_clicks_watched_only_while_open(self):
        from PySide6.QtCore import QByteArray
        from tests.test_outside_click import FakeClicks, message
        w = self.window()
        w.outside_clicks = clicks = FakeClicks(cursor=(50, 50))
        clicks.start(1)                                       # as show_view does on Windows
        _msg, address = message()
        kind = QByteArray(b"windows_generic_MSG")
        self.assertEqual(w.nativeEvent(kind, address), (False, 0))   # a press on the window
        self.qt.processEvents()
        self.assertTrue(w.isVisible())
        clicks.cursor = (500, 50)
        self.assertEqual(w.nativeEvent(kind, address), (False, 0))   # outside: passed on
        self.qt.processEvents()                                     # closes on the next pass
        self.assertFalse(w.isVisible())
        self.assertFalse(clicks.active)
        self.assertEqual(clicks.calls, [1, None])

    def test_opacity_fades_background_and_tooltip_and_keeps_text_opaque(self):
        import json
        from PySide6.QtGui import QColor
        from windhover.pricing.trade import parse_fetch
        from PySide6.QtWidgets import QCheckBox
        from windhover.ui import price_window, theme
        w = self.window("rare_helmet")
        inner = w.panel.geometry().adjusted(12, 12, -12, -12)
        self.assertEqual(min_alpha(render_transparent(w), inner), 255)   # 100 %: truly solid
        self.assertEqual(w.styleSheet(), w.base_style)
        self.assertEqual(w.base_style, price_window.style(w.window_theme))
        w.set_opacity(90)
        self.assertEqual(w.styleSheet(), w.base_style)                   # no backing at >= 90 %
        self.assertIsNone(w.panel.graphicsEffect())                      # nothing smears the text
        w.set_opacity(40)
        self.assertEqual((w.opacity, w.results.tooltip.opacity), (0.4, 0.4))
        self.assertIsNone(w.panel.graphicsEffect())
        faded = render_transparent(w)
        corner = QPoint(w.width() - 8, w.height() // 2)
        self.assertAlmostEqual(faded.pixelColor(corner).alpha(), round(255 * 0.4), delta=1)
        # text rows and checkboxes keep a near-solid backing behind them
        boxes = [b for b in w.findChildren(QCheckBox) if b.isVisible()]
        self.assertTrue(boxes)
        for box in boxes[:3]:
            rect = QRect(box.mapTo(w, QPoint()), box.size()).adjusted(3, 3, -3, -3)
            self.assertGreaterEqual(min_alpha(faded, rect), int(255 * theme.TEXT_BACKING_MIN))
        # the tooltip takes the same opacity: its fill fades, no outline effect
        data = json.loads((tests.FIXTURES / "pricing" / "trade_fetch.json").read_text(encoding="utf-8"))
        tip = w.results.tooltip
        tip.show_item(parse_fetch(data)[0].item, w)
        image = render_transparent(tip)
        edge = QPoint(tip.width() - 8, tip.height() // 2)
        self.assertAlmostEqual(image.pixelColor(edge).alpha(), round(255 * 0.4), delta=1)
        self.assertIsNone(tip.content.graphicsEffect())
        tip.hide()
        w.set_opacity(100)
        self.assertEqual(w.styleSheet(), w.base_style)
        self.assertEqual(min_alpha(render_transparent(w), inner), 255)

    def test_showing_an_item_opens_no_stray_windows(self):
        """A parentless child made visible becomes its own window: the flashing windows."""
        from PySide6.QtCore import QEvent, QObject
        shown = []

        class Spy(QObject):
            def eventFilter(self, obj, event):
                if event.type() == QEvent.Type.Show and obj.isWidgetType() and obj.isWindow():
                    shown.append(type(obj).__name__)
                return False
        spy = Spy()
        self.qt.installEventFilter(spy)
        try:
            w = self.window("rare_helmet")
            w.show_view(w.view, "Standard")
        finally:
            self.qt.removeEventFilter(spy)
        self.assertEqual(set(shown), {"PriceWindow"})

    def test_no_auto_close_timer(self):
        from PySide6.QtCore import QTimer
        w = self.window()
        self.assertEqual(w.findChildren(QTimer), [])
        self.assertFalse(hasattr(w, "set_auto_close"))


def render_transparent(widget):
    """The widget painted onto a transparent image (grab() puts an opaque base under it)."""
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtWidgets import QWidget
    image = QImage(widget.size(), QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(0)
    painter = QPainter(image)
    widget.render(painter, QPoint(), renderFlags=QWidget.RenderFlag.DrawChildren)
    painter.end()
    return image


def min_alpha(image, rect) -> int:
    """The lowest alpha of the image's pixels inside rect (clipped to the image)."""
    from PySide6.QtCore import QRect
    rect = QRect(rect).intersected(image.rect())
    return min(image.pixelColor(x, y).alpha()
               for y in range(rect.top(), rect.bottom() + 1)
               for x in range(rect.left(), rect.right() + 1))


def overlapping_widgets(window):
    """Pairs of visible sibling widgets (anywhere in the window) whose rectangles overlap."""
    from PySide6.QtWidgets import QWidget
    found = []

    def walk(parent):
        kids = [c for c in parent.findChildren(
            QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly)
            if c.isVisible() and not c.isWindow()]
        for i, a in enumerate(kids):
            for b in kids[i + 1:]:
                if not a.geometry().intersected(b.geometry()).isEmpty():
                    found.append((type(a).__name__, a.objectName(), a.geometry(),
                                  type(b).__name__, b.objectName(), b.geometry()))
        for kid in kids:
            walk(kid)
    walk(window)
    return found


class PriceResultsLayoutTests(UiTestCase):
    """User's in-game report 2026-12-05: the results were drawn over the mod rows, rows were
    cut off vertically, and the item tooltip appeared far from the row."""
    window = PriceWindowTests.window
    row = PriceWindowTests.row

    def ten_rows(self, mirror_rate=False):
        import dataclasses
        from datetime import datetime, timedelta, timezone
        from windhover.pricing.prices import PriceTable, PricingConfig
        from windhover.pricing.trade import parse_fetch
        from windhover.ui.result_view import converter, estimate_text, result_rows
        from tests.pricing_fakes import fixture
        now = datetime(2026, 12, 5, 21, 0, tzinfo=timezone.utc)
        config = PricingConfig.from_file()
        rates = PriceTable("currency-exchange", "L", "CurrencyExchange", "Divine Orb",
                           {"Chaos Orb": 11.4, "Exalted Orb": 420.0,
                            **({"Mirror of Kalandra": 1 / 11337} if mirror_rate else {})},
                           {}, 0.0, etag="0")
        base = [l for l in parse_fetch(fixture("trade_fetch.json")) if l.item]
        prices = [(3, "exalted"), (5, "exalted"), (8, "exalted"), (12, "exalted"),
                  (1, "chaos"), (25, "exalted"), (2, "chaos"), (60, "exalted"),
                  (1, "divine"), (2, "mirror")]
        listings = [dataclasses.replace(base[i % len(base)], id=f"x{i}", amount=a, currency=c,
                                        indexed=now - timedelta(minutes=17 * (i + 1) ** 2))
                    for i, (a, c) in enumerate(prices)]
        rows = result_rows(listings, now, converter(rates, config, {}))
        return rows, estimate_text(rows, rates, config)

    def with_results(self):
        w = self.window("rare_ring")
        rows, estimate = self.ten_rows()
        w.results.show_results(37, rows, estimate)   # no event pass before checking
        return w

    def result_widgets(self, w):
        return [w.results.rows.itemAt(i).widget() for i in range(w.results.rows.count())]

    def assert_laid_out(self, w):
        self.assertEqual(overlapping_widgets(w), [])
        # the window is exactly as tall as its content needs (nothing squeezed)
        panel = w.panel.layout()
        self.assertGreaterEqual(w.height(), panel.totalMinimumSize().height())
        # top to bottom: stat rows, buttons, results (estimate, then the rows)
        below = lambda a, b: a.mapTo(w, a.rect().bottomLeft()).y() <= b.mapTo(w, b.rect().topLeft()).y()
        self.assertTrue(below(w.scroll, w.search_button))
        self.assertTrue(below(w.search_button, w.results))
        self.assertTrue(below(w.results.estimate, w.results.list))

    def on_screen(self, width, height):
        """The tests' screen is 800 x 800; this one is the given size (logical pixels)."""
        from unittest import mock
        from PySide6.QtCore import QRect
        from PySide6.QtGui import QGuiApplication
        screen = QGuiApplication.primaryScreen()
        patch = mock.patch.object(type(screen), "availableGeometry",
                                  lambda _self: QRect(0, 0, width, height))
        patch.start()
        self.addCleanup(patch.stop)

    def test_rows_share_one_line_centre_and_badges_stay_on_the_mods_line(self):
        """v0.38.1, the maintainer's report (Bramble Mitts): the toggle, the text's first line, the
        badges and the number fields share one line centre in every theme; tier and kind
        badges sit right of the text on the mod's first line; rows have a little more room."""
        from PySide6.QtGui import QFontMetrics
        from windhover.ui import price_window
        self.assertGreater(price_window.ROW_GAP, 1)
        for key in ("gold", "blue", "violet", "breach", "cyberpunk"):
            w = self.window("rare_gloves")
            w.set_theme(key)
            w.show()
            QApplication.processEvents()
            self.assertEqual(w.title.text(), "Bramble Mitts")
            for text in ("35% increased Projectile Damage", "+2 to Level of all Projectile Skills",
                         "18% increased Rarity of Items found"):
                with self.subTest(theme=key, row=text):
                    r = self.row(w, text)
                    line = QFontMetrics(r.text.font()).height()
                    centre = lambda widget, h=None: (widget.mapTo(r, widget.rect().topLeft()).y()
                                                     + (h if h is not None else widget.height()) / 2)
                    text_centre = (r.text.mapTo(r, r.text.rect().topLeft()).y()
                                   + r.text.contentsMargins().top() + line / 2)
                    self.assertAlmostEqual(centre(r.box), text_centre, delta=1.5)
                    self.assertAlmostEqual(centre(r.min), text_centre, delta=1.5)
                    self.assertTrue(r.badges.isVisible())           # their own column …
                    self.assertNotIn("Fractured</span>", r.text.text())
                    badge_top = r.badges.mapTo(r, r.badges.rect().topLeft()).y()
                    self.assertEqual(badge_top + r.badges.contentsMargins().top(),
                                     r.text.mapTo(r, r.text.rect().topLeft()).y()
                                     + r.text.contentsMargins().top())   # … on the first line
                    self.assertLessEqual(r.text.geometry().right(), r.badges.geometry().left())
            fractured = self.row(w, "+2 to Level of all Projectile Skills")
            self.assertIn("Fractured", fractured.badges.text())
            self.assertIn("Fractured&nbsp;Only", fractured.text.text())   # the toggle: in the text
            w.hide()

    def test_few_listings_and_far_listings_are_marked(self):
        """v0.38.1: under 5 listings "few listings" beside the estimate; a listing far from
        the median stays off the strip's scale and is counted at its end."""
        import dataclasses
        w = self.window("rare_gloves")
        rows, estimate = self.ten_rows(mirror_rate=True)   # one listing at 2 mirrors
        w.results.show_results(37, rows, estimate)
        panel = w.results.panel
        self.assertFalse(panel.few.isVisibleTo(w))
        self.assertIn("1 far higher", panel.estimate.text())
        self.assertEqual(panel.dots.far, (0, 1))
        self.assertLess(max(panel.dots.values), 1.5)   # the mirrors aren't on the scale
        few = [dataclasses.replace(r) for r in rows[:3]]
        from windhover.pricing.prices import PriceTable, PricingConfig
        from windhover.ui.result_view import estimate_text
        rates = PriceTable("currency-exchange", "L", "CurrencyExchange", "Divine Orb",
                           {"Chaos Orb": 11.4, "Exalted Orb": 420.0}, {}, 0.0, etag="0")
        w.results.show_results(3, few, estimate_text(few, rates, PricingConfig.from_file()))
        self.assertTrue(panel.few.isVisibleTo(w))
        self.assertEqual(panel.few.text(), "few listings")
        self.assertNotIn("few listings", panel.estimate.text())   # beside the median only
        self.assertEqual(panel.dots.far, (0, 0))

    @unittest.skipUnless(Path("C:/Windows/Fonts").is_dir(), "needs the Windows fonts")
    def test_ten_mods_and_ten_results_fit_at_100_and_125_percent(self):
        """New look, part 3: on a 1920 x 1080 screen with a 48 px taskbar, at 100 % and 125 %
        display scaling, a rare's stat rows and ten results show without anything
        scrolling, in every theme. With the real Windows fonts and the scaling set before Qt
        starts, so in a subprocess (tests/price_fit.py)."""
        import json
        import subprocess
        script = Path(__file__).resolve().parent / "price_fit.py"
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "screen.json").write_text(json.dumps({"screens": [{
                "name": "s", "x": 0, "y": 0, "width": 1920, "height": 1080,
                "logicalDpi": 96, "physicalDpi": 96}]}), encoding="utf-8")
            for factor in ("1", "1.25"):
                env = dict(os.environ, QT_QPA_PLATFORM="offscreen:configfile=screen.json",
                           QT_SCALE_FACTOR=factor, QT_QPA_FONTDIR="C:/Windows/Fonts")
                done = subprocess.run([sys.executable, str(script)], capture_output=True,
                                      text=True, env=env, timeout=120, cwd=d)
                self.assertEqual(done.returncode, 0, done.stderr[-2000:])
                result = json.loads(done.stdout.strip().splitlines()[-1])
                self.assertGreaterEqual(result["rows"], 9)
                limit = (1080 - 48) / float(factor) - 40   # PriceWindow._fit keeps 40 px
                for key in ("gold", "blue", "violet", "breach", "cyberpunk"):
                    with self.subTest(factor=factor, theme=key):
                        found = result[key]
                        self.assertLessEqual(found["content"], limit)
                        self.assertFalse(found["rows_scroll"])
                        self.assertFalse(found["results_scroll"])

    def test_every_theme_and_a_switch_while_open_keep_the_contents(self):
        """New look, part 3: one layout in three looks; a switch while the window is open
        keeps the item, the ticks, the bounds and the results, and redraws in the new
        colours; at 30, 60 and 100 % only the fill fades and the text keeps its backing."""
        import json
        from PySide6.QtWidgets import QCheckBox, QLabel
        from windhover.pricing.trade import parse_fetch
        from windhover.ui import ingame, price_window, theme, themes
        self.on_screen(1920, 1080)
        w = self.with_results()
        row = next(iter(w.row_widgets.values()))
        row.box.click()                                  # unticked by the user
        row.min.set_value(77)
        w.results.show_results(37, *self.ten_rows())     # results after the change
        texts = lambda: [l.text() for l in w.findChildren(QLabel) if l.isVisible()]
        before = len(texts())
        data = json.loads((tests.FIXTURES / "pricing" / "trade_fetch.json").read_text(encoding="utf-8"))
        for key in ("gold", "blue", "violet", "gold"):
            with self.subTest(theme=key):
                w.set_theme(key)
                self.qt.processEvents()
                t = themes.THEMES[key]
                self.assertIs(w.window_theme, t)
                self.assertIs(w.results.tooltip.window_theme, t)
                self.assertEqual(w.styleSheet(), price_window.style(t))
                self.assertFalse(row.box.isChecked())
                self.assertEqual(row.min.value(), 77)
                self.assertEqual(len(self.result_widgets(w)), 10)
                self.assertEqual(w.results.matched.text(), "Matched: 37")
                self.assertEqual(len(texts()), before)
                self.assertIn(ingame.rarity_colour("Rare", t), w.title.styleSheet())
                self.assertIn(t.muted, self.result_widgets(w)[0].labels[0].text())
                self.assert_laid_out(w)
                for percent in (30, 60, 100):
                    w.set_opacity(percent)
                    image = render_transparent(w)
                    edge = QPoint(w.width() - 8, w.height() // 2)
                    self.assertAlmostEqual(image.pixelColor(edge).alpha(),
                                           round(255 * percent / 100), delta=1)
                    if percent < 100:
                        for box in [b for b in w.findChildren(QCheckBox) if b.isVisible()][:3]:
                            rect = QRect(box.mapTo(w, QPoint()), box.size()).adjusted(3, 3, -3, -3)
                            self.assertGreaterEqual(min_alpha(image, rect),
                                                    int(255 * theme.TEXT_BACKING_MIN))
                tip = w.results.tooltip
                tip.show_item(parse_fetch(data)[0].item, self.result_widgets(w)[0])
                self.assertEqual(overlapping_widgets(tip), [])
                self.assertIn(t.text, tip.styleSheet())
                tip.hide()

    def test_results_go_below_the_rows_without_overlap(self):
        self.on_screen(1920, 1080)   # the full height fits (the fallback font is wide)
        w = self.with_results()
        self.assertTrue(w.results.estimate.isVisible())
        self.assert_laid_out(w)
        self.assertEqual(len(self.result_widgets(w)), 10)
        self.assertTrue(all(r.isVisible() for r in self.result_widgets(w)))
        # all ten rows fit in the list (it scrolls only past MAX_RESULTS_HEIGHT)
        from windhover.ui.price_window import MAX_RESULTS_HEIGHT
        self.assertEqual(w.results.list.height(),
                         min(w.results.list_height(), MAX_RESULTS_HEIGHT))
        self.qt.processEvents()
        height = w.height()
        w.set_collapsed(True)
        self.assert_laid_out(w)
        self.assertLess(w.height(), height)   # two unticked rows hidden
        w.set_collapsed(False)
        self.assert_laid_out(w)
        self.assertEqual(w.height(), height)

    def test_replacing_the_item_in_the_open_unactivated_window_relays_out(self):
        """User's in-game report 2026-12-06: after a second Ctrl+Alt+D the buttons were drawn
        over the mod rows until the window was dragged. The window is shown without being
        activated; the new item's chips were shown only on Qt's next event pass, after the
        window had been sized without them."""
        from windhover.ui.price_view import build_price_view
        from windhover.items import parse_item
        from windhover.pricing.exchange_ids import ExchangeIds
        for first, second in (("rare_ring", "rare_helmet"), ("rare_helmet", "rare_ring"),
                              ("chaos", "rare_helmet"), ("rare_helmet", "chaos")):
            with self.subTest(f"{first} -> {second}"):
                w = self.window(first)
                self.assertTrue(w.windowHandle().flags() & Qt.WindowType.WindowDoesNotAcceptFocus)
                self.assertFalse(w.isActiveWindow())
                self.qt.processEvents()
                item = parse_item(item_text(second))
                w.show_view(build_price_view(item, ExchangeIds.from_file().match(item.base_type),
                                             PriceWindowTests.STATS), "Standard")
                self.assert_fits(w)                      # right away, before any event pass
                for _ in range(3):
                    self.qt.processEvents()              # and after Qt's own layout pass
                self.assert_fits(w)

    def assert_fits(self, w):
        self.assertEqual(overlapping_widgets(w), [])
        self.assertEqual(w.height(), w.panel.layout().totalMinimumSize().height())
        if w.search_button.isVisible():                  # rows above the buttons
            bottom = w.scroll.mapTo(w, w.scroll.rect().bottomLeft()).y()
            self.assertLessEqual(bottom, w.search_button.mapTo(w, QPoint(0, 0)).y())
        self.assertTrue(all(c.isVisible() for c in w.chip_widgets.values()))

    LONG_MODS = ("+{n} to maximum Life", "{n}% increased Armour", "+{n}% to Fire Resistance",
                 "+{n}% to Cold Resistance", "+{n}% to Lightning Resistance", "+{n} to Dexterity",
                 "{n}% increased Movement Speed", "+{n} to maximum Mana",
                 "{n}% increased Rarity of Items found", "+{n} to Accuracy Rating",
                 "{n}% increased Stun Threshold", "{n}% increased Mana Regeneration Rate",
                 "{n}% increased Energy Shield", "{n}% increased Evasion Rating",
                 "{n}% increased Attack Speed", "{n}% increased Cast Speed",
                 "{n}% increased Critical Hit Chance", "{n}% increased Global Defences",
                 "+{n} to all Attributes", "{n}% increased Life Regeneration rate",
                 "{n}% reduced Ignite Duration on you", "{n}% increased Freeze Threshold",
                 "{n}% of Damage taken Recouped as Mana",
                 "Adds {n} to {m} Physical Damage to Attacks")

    def long_unique(self, extra: int) -> str:
        """The longest item we have (Sacrosanctum, 20 rows) with `extra` more mod lines."""
        text = item_text("sacrosanctum")
        lines = "".join("{ Unique Modifier }\n"
                        + self.LONG_MODS[i % len(self.LONG_MODS)].format(n=10 + i, m=20 + i)
                        + "\n" for i in range(extra))
        return text.replace("--------\nThe Twilight Order",
                            lines + "--------\nThe Twilight Order")

    def test_long_items_never_run_under_the_buttons(self):
        """v0.54.1, the maintainer's test (Erian's Cobble, 21 stats: the list's bottom ran under
        Search, Trade and the buyout mode): the window grows up to the screen's height first,
        then only the stat list scrolls, fully above the buttons; the buttons, the estimate
        and the listings stay visible. The longest item we have and one with 30+ stats, three
        themes, 1080p and 1440p (their available heights), with and without results."""
        from windhover.ui.price_window import SCREEN_MARGIN
        texts = {"sacrosanctum": item_text("sacrosanctum"), "34 stats": self.long_unique(28)}
        for (width, height), theme, (name, text) in itertools.product(
                ((1920, 1040), (2560, 1400)), ("gold", "blue", "violet"), texts.items()):
            with self.subTest(f"{width}x{height} {theme} {name}"):
                self.on_screen(width, height)
                w = self.window(text=text)
                if name == "34 stats":
                    self.assertGreaterEqual(len(w.view.rows), 30)
                w.set_theme(theme)
                w.move(100, 300)
                w._fit()
                for results in (False, True):
                    if results:
                        rows, estimate = self.ten_rows()
                        w.results.show_results(37, rows, estimate)
                    for _ in range(3):
                        self.qt.processEvents()
                    self.assert_long_item_fits(w, height - SCREEN_MARGIN, results)
                w.close()

    def assert_long_item_fits(self, w, limit, results):
        self.assertEqual(overlapping_widgets(w), [])
        self.assertLessEqual(w.height(), limit)
        # sized to its content: at least the layout's minimum, exactly its height for the
        # width (the estimate's wrapped lines need more than their minimum)
        self.assertGreaterEqual(w.height(), w.panel.layout().totalMinimumSize().height())
        self.assertEqual(w.height(), w._content_height())
        area = w.screen().availableGeometry()
        self.assertTrue(area.contains(w.frameGeometry()), (w.frameGeometry(), area))
        bottom = w.scroll.mapTo(w, w.scroll.rect().bottomLeft()).y()
        for widget in (w.search_button, w.trade_button, w.results.mode):
            self.assertTrue(widget.isVisible())
            self.assertLessEqual(bottom, widget.mapTo(w, QPoint(0, 0)).y())
            self.assertTrue(w.rect().contains(widget.geometry().translated(
                widget.parentWidget().mapTo(w, QPoint(0, 0)))))
        body = w.scroll.widget()
        need = body.layout().totalHeightForWidth(body.width()) if body else 0
        if need > w.scroll.viewport().height():   # it scrolls only when the window is full
            self.assertGreaterEqual(w.height(), limit - 60)
            edge = w.scroll.viewport().height()    # and ends between two rows, not through one
            cut = [c for c in body.findChildren(QWidget, options=Qt.FindChildOption
                                                .FindDirectChildrenOnly)
                   if c.isVisible() and c.y() < edge < c.geometry().bottom()]
            self.assertEqual(cut, [])
        if results:
            self.assertTrue(w.results.estimate.isVisible())
            self.assertGreaterEqual(w.results.list.height(), 60)
            list_bottom = w.results.list.mapTo(w, w.results.list.rect().bottomLeft()).y()
            self.assertLessEqual(list_bottom, w.height())

    def test_result_rows_fit_their_text_and_columns_dont_overlap(self):
        from PySide6.QtGui import QFontMetrics
        w = self.with_results()
        self.qt.processEvents()
        for row in self.result_widgets(w):
            price, ilvl, age = row.labels
            for label in row.labels:
                self.assertGreaterEqual(label.height(), QFontMetrics(label.font()).height())
            self.assertLessEqual(price.geometry().right(), ilvl.geometry().left())
            self.assertLessEqual(ilvl.geometry().right(), age.geometry().left())

    def test_small_screen_rows_and_results_scroll_instead_of_overlapping(self):
        from unittest import mock
        from PySide6.QtCore import QRect
        w = self.window("rare_ring")
        screen = w.screen()
        small = QRect(0, 0, 1280, 600)
        with mock.patch.object(type(screen), "availableGeometry", lambda _self: small):
            rows, estimate = self.ten_rows()
            w.results.show_results(37, rows, estimate)
            self.assertLessEqual(w.height(), small.height() - 40)
            self.assert_laid_out(w)

    def test_tooltip_next_to_the_row_and_on_screen(self):
        w = self.with_results()
        self.qt.processEvents()
        area = w.screen().availableGeometry()
        tip = w.results.tooltip
        row = self.result_widgets(w)[2]
        item = dict(row.row.listing.item)
        # room on the left: left of the window, at the row's height
        w.move(area.right() - w.width() - 20, area.top() + 20)
        self.qt.processEvents()
        tip.show_item(item, row)
        beside = True
        if w.x() - area.left() >= tip.width() + 6:   # the test screen may be too narrow
            self.assertEqual(tip.geometry().right() + 1 + 6, w.x())
        elif area.right() - w.geometry().right() >= tip.width() + 6:
            self.assertEqual(tip.x(), w.geometry().right() + 1 + 6)
        else:   # neither side has room (item_card.place_beside): below or above the row
            beside = False
        if beside:
            self.assertEqual(tip.y(), row.mapToGlobal(QPoint(0, 0)).y() - 8)
        self.assertTrue(area.contains(tip.geometry()))
        # no room on the left: right of the window
        w.move(area.left() + 10, area.top() + 20)
        self.qt.processEvents()
        tip.show_item(item, row)
        if area.right() - w.geometry().right() >= tip.width() + 6:
            self.assertEqual(tip.x(), w.geometry().right() + 1 + 6)
        self.assertTrue(area.contains(tip.geometry()))
        # a row near the bottom of the screen: moved up, still fully on screen
        w.move(area.right() - w.width() - 20, area.bottom() - w.height() + 300)
        self.qt.processEvents()
        tip.show_item(item, self.result_widgets(w)[-1])
        self.assertTrue(area.contains(tip.geometry()))
        tip.hide()


class ItemTooltipTests(UiTestCase):
    """The result tooltip drawn by us (user's request 2026-12-05): frame and header in the
    rarity's colour, badges on special lines, sized right for every item it shows."""

    RARE = {"name": "Storm Grip", "typeLine": "Riveted Mitts", "rarity": "Rare", "ilvl": 82,
            "icon": "https://web.poecdn.com/gen/image/a/b/Gloves.png", "w": 2, "h": 2,
            # PoE2's real format (verified 2026-12-05): marked on the line itself
            "explicitMods": [{"description": "+38% to Lightning Resistance",
                              "flags": {"fractured": True}, "domain": "fractured",
                              "mods": [{"tier": "S1"}]},
                             {"description": "+79 to maximum Life", "domain": "explicit",
                              "mods": [{"tier": "P2"}]},
                             {"description": "+28 to maximum Mana", "domain": "crafted",
                              "flags": {"crafted": True}, "mods": [{"tier": "S3"}]}],
            "fractured": True, "corrupted": True, "doubleCorrupted": True}
    UNIQUE = {"name": "Mageblood", "typeLine": "Utility Belt", "rarity": "Unique", "ilvl": 79,
              "explicitMods": [f"Legacy of Gem {i}" for i in range(8)],
              "flavourText": ["Rivers of power coursed through their veins."],
              "corrupted": True}

    def tooltip(self):
        from PySide6.QtWidgets import QLabel, QWidget
        from windhover.ui.price_window import ItemTooltip
        tip = ItemTooltip()
        self.addCleanup(tip.deleteLater)
        anchor = QLabel("row")
        anchor.resize(400, 20)
        anchor.move(900, 400)
        anchor.show()
        self.addCleanup(anchor.deleteLater)
        return tip, anchor

    def labels(self, tip):
        from PySide6.QtWidgets import QLabel
        return [l for l in tip.content.findChildren(QLabel) if l.isVisible()]

    def test_a_shown_tooltip_does_no_more_layout_work(self):
        """v0.44.2: measuring on its own layout requests queued the next one (about 1,500
        a second while shown)."""
        from PySide6.QtCore import QEvent, QObject
        from PySide6.QtWidgets import QWidget
        tip, anchor = self.tooltip()

        class Count(QObject):
            n = 0

            def eventFilter(self, obj, event):   # noqa: N802
                if (event.type() in (QEvent.Type.LayoutRequest, QEvent.Type.Resize)
                        and isinstance(obj, QWidget) and (obj is tip or tip.isAncestorOf(obj))):
                    Count.n += 1
                return False
        count = Count()
        for item in (self.RARE, self.UNIQUE):
            tip.show_item(item, anchor)
            for _ in range(10):   # Qt hands requests up one level per pass
                self.qt.processEvents()
            self.qt.installEventFilter(count)
            try:
                Count.n = 0
                for _ in range(20):
                    self.qt.processEvents()
                self.assertEqual(Count.n, 0, item["name"])
            finally:
                self.qt.removeEventFilter(count)

    def test_every_item_is_measured_fully_also_the_second_one(self):
        tip, anchor = self.tooltip()
        sizes = []
        for item in (self.RARE, self.UNIQUE, self.RARE):
            tip.show_item(item, anchor)
            self.qt.processEvents()
            self.assertEqual(tip.size(), tip._measure())
            self.assertGreaterEqual(tip.frame.height(),
                                    tip.frame.layout().totalHeightForWidth(tip.frame.width()))
            self.assertEqual(overlapping_widgets(tip), [])
            for label in self.labels(tip):   # every line fully inside the item box
                bottom = label.mapTo(tip.frame, label.rect().bottomLeft()).y()
                self.assertLessEqual(bottom, tip.frame.height())
            sizes.append(tip.height())
        self.assertNotEqual(sizes[0], sizes[1])
        self.assertEqual(sizes[0], sizes[2])

    def card_labels(self, tip, name):
        from PySide6.QtWidgets import QLabel
        return [l for l in tip.content.findChildren(QLabel, name) if l.isVisible()]

    def test_kind_words_tiers_and_flags_like_the_game(self):
        tip, anchor = self.tooltip()
        tip.show_item(self.RARE, anchor)
        lines = {l.text(): l.property("kind") for l in tip.content.line_labels}
        fractured = next(t for t in lines if "Lightning" in t)
        self.assertEqual(lines[fractured], "fractured")
        kinds = [l.text() for l in self.card_labels(tip, "tipKind")]
        self.assertEqual(sorted(kinds), ["crafted", "fractured"])     # Life has no word
        tiers = [l.text() for l in self.card_labels(tip, "tipTier")]
        self.assertEqual(tiers, ["P2", "S1", "S3"])                  # prefixes first
        flags = [l.text() for l in self.card_labels(tip, "tipFlag")]
        self.assertEqual(flags, ["Twice Corrupted"])                # no "Fractured" flag
        self.assertEqual(tip._edge != "", True)                    # framed in the rarity

    def test_icon_box_only_with_an_icon_and_a_late_icon_for_another_item_is_dropped(self):
        tip, anchor = self.tooltip()
        asked = []
        tip.icon_source = lambda url, t: asked.append(url)
        tip.show_item(self.RARE, anchor)
        self.assertEqual(asked, [self.RARE["icon"]])
        self.assertTrue(tip.icon.isVisible())
        self.assertEqual(tip.icon.text(), "…")
        tip.show_item(self.UNIQUE, anchor)                  # no icon URL: no box, no request
        self.assertIsNone(tip.icon)
        self.assertEqual(asked, [self.RARE["icon"]])
        tip.set_icon(self.RARE["icon"], b"late")              # for the previous item: ignored
        self.assertIsNone(tip.icon)

    SOCKETED = dict(RARE, sockets=[{"group": 0, "type": "rune"}, {"group": 1, "type": "rune"},
                                   {"group": 2, "type": "rune"}],
                    socketedItems=[{"socket": 0, "typeLine": "Iron Rune",
                                    "icon": "https://web.poecdn.com/gen/image/r/1/Iron.png"},
                                   {"socket": 2, "typeLine": "Iron Rune",
                                    "icon": "https://web.poecdn.com/gen/image/r/1/Iron.png"}])

    def png(self, colour="#3a6"):
        from PySide6.QtCore import QBuffer, QIODevice
        from PySide6.QtGui import QColor, QPixmap
        pix = QPixmap(40, 40)
        pix.fill(QColor(colour))
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        pix.save(buf, "PNG")
        return bytes(buf.data())

    def test_sockets_as_rings_filled_ones_with_their_runes_picture(self):
        from windhover.ui.item_card import RuneRing
        tip, anchor = self.tooltip()
        asked = []
        tip.icon_source = lambda url, t: asked.append(url)
        tip.show_item(self.SOCKETED, anchor)
        rune = "https://web.poecdn.com/gen/image/r/1/Iron.png"
        self.assertEqual(asked, [self.RARE["icon"], rune])   # the same rune asked once
        rings = tip.content.findChildren(RuneRing)
        self.assertEqual([r.filled for r in rings], [True, False, True])
        tip.set_icon(rune, self.png())
        self.assertEqual([r.pixmap is not None for r in rings], [True, False, True])
        tip.set_icon(self.RARE["icon"], self.png("#654"))
        self.assertIsNotNone(tip.icon.pixmap)
        self.assertFalse(tip.icon.grab().toImage().isNull())
        # a failed item picture keeps the box, empty
        tip.show_item(self.SOCKETED, anchor)
        tip.set_icon(self.RARE["icon"], None)
        self.assertTrue(tip.icon.isVisible())
        self.assertEqual(tip.icon.text(), "")


class FlashingWindowTests(unittest.TestCase):
    """The user's "flashing windows" (v0.37.1): building every page, regex tab, settings
    section, sheet and in-game window for the first time shows no window but the app's own
    (tests/window_scan.py; a widget shown before it has a parent is a window for an instant:
    the tiny windows on a regex tab's first opening)."""

    def test_no_unexpected_top_level_window(self):
        from tests.window_scan import EXPECTED, scan, unexpected
        QApplication.instance() or QApplication([])
        shown = scan()
        self.assertEqual([(s["step"], s["class"], s["size"]) for s in unexpected(shown)], [])
        # the wreath shows only round the minimised overlay, which the scan never minimises
        self.assertLessEqual(EXPECTED - {"ItemTooltip", "Wreath"}, {s["class"] for s in shown})
        self.assertIn("ItemTooltip", {s["class"] for s in shown})


class MainWindowTests(UiTestCase):
    def open(self, page=None):
        app = self.make_app()
        app.open_main_window()
        if page:
            app.main_window.show_page(page)
        return app, app.main_window

    def test_built_only_on_first_open_and_close_hides_it(self):
        app = self.make_app()
        self.assertIsNone(app.main_window)
        self.assertNotIn("windhover.ui.main_window", sys.modules.keys() - self._modules_before)
        app.open_main_window()
        w = app.main_window
        self.assertEqual([n for n, _, _ in w.pages],
                         ["Session", "Runs", "Regex", "Build", "Settings",
                          "What this tool reads", "About"])
        self.assertTrue(w.timer.isActive())
        w.close()
        self.assertFalse(w.isVisible())
        self.assertFalse(w.timer.isActive())          # nothing runs while hidden
        app.open_main_window()
        self.assertIs(app.main_window, w)

    def setUp(self):
        super().setUp()
        self._modules_before = set(sys.modules)

    def _with_saved_regexes(self, app):
        store = app.regex_store()
        for i in range(3):
            store.add(f"Saved entry {i} with a long name that wraps in the list", "a note",
                      '"pack siz" "!ele weak"')

    def test_default_size_fits_the_screen_and_a_chosen_size_is_kept(self):
        """v0.33.1: 1280x800 where the screen has room, else as large as fits; a size the
        user chose is saved when the window hides and used the next time it is built."""
        from PySide6.QtCore import QRect
        from windhover.ui.main_window import DEFAULT_SIZE, MIN_SIZE, MainWindow, fit_to_screen

        class Screen:
            def __init__(self, w, h):
                self.rect = QRect(0, 0, w, h)

            def availableGeometry(self):   # noqa: N802
                return self.rect
        self.assertEqual(DEFAULT_SIZE, (1280, 800))
        self.assertEqual(fit_to_screen(DEFAULT_SIZE, Screen(1920, 1040)), (1280, 800))
        self.assertEqual(fit_to_screen(DEFAULT_SIZE, Screen(1366, 728)), (1280, 688))
        self.assertEqual(fit_to_screen(DEFAULT_SIZE, Screen(800, 500)), MIN_SIZE)
        app, w = self.open()
        self.assertEqual(w.size().toTuple(), fit_to_screen(DEFAULT_SIZE, self.qt.primaryScreen()))
        w.close()                                  # unchanged size: nothing saved
        self.assertIsNone(self.saved().main_width)
        app.open_main_window()
        w.resize(1100, 700)
        w.close()
        self.assertEqual((self.saved().main_width, self.saved().main_height), (1100, 700))
        again = MainWindow(app)
        self.addCleanup(again.deleteLater)
        self.assertEqual(again.size().toTuple(),                # the test screen is small
                         fit_to_screen((1100, 700), self.qt.primaryScreen()))
        self.assertEqual(again.height(), 700)

    def test_no_page_resizes_the_window(self):
        """v0.24.1, the maintainer's report of 2026-12-07: opening About or a Regex tab (built on
        its first click) grew the window to that page's minimum."""
        from windhover.ui.main_window import MIN_SIZE
        from windhover.ui.pages.regex import VIEWS
        app = self.make_app()
        self._with_saved_regexes(app)
        app.open_main_window()
        w = app.main_window
        self.qt.processEvents()
        start = w.size().toTuple()
        for name, _, page in w.pages:
            w.show_page(name)
            self.qt.processEvents()
            if name == "Regex":
                for key, _, _ in VIEWS:
                    page.show_view(key)
                    self.qt.processEvents()
                    self.assertEqual(w.size().toTuple(), start, key)
            self.assertEqual(w.size().toTuple(), start, name)
        self.assertEqual(w.minimumSize().toTuple(), MIN_SIZE)   # no page raised it
        w.resize(*MIN_SIZE)
        self.qt.processEvents()
        self.assertEqual(w.size().toTuple(), MIN_SIZE)

    @tests.needs_regex_data
    def test_a_move_or_drag_never_makes_the_window_taller(self):
        """v0.24.3, the maintainer's report of 2026-12-07 (reproduced on the real Windows
        platform): minimum size on About, then a Regex tab or Settings, then a small drag
        grew the window to 1024x1000. On Windows every WM_WINDOWPOSCHANGING that carries a
        size (a drag in the move loop, a move to a screen with another scale factor) goes
        through QLayout.closestAcceptableSize when the window has a height-for-width, which
        raised the height to the tallest page's preferred height. Qt asks the window's
        hasHeightForWidth() first (QWidgetWindowPrivate::closestAcceptableGeometry, not
        reachable from Python), so that answer is what this checks; the layout's own answer
        shows what it would do otherwise."""
        from PySide6.QtCore import QSize
        from PySide6.QtWidgets import QLayout
        from windhover.ui.main_window import MIN_SIZE
        from windhover.ui.pages.regex import VIEWS
        app = self.make_app()
        app.open_main_window()
        w = app.main_window
        w.resize(*MIN_SIZE)
        for name, _, page in w.pages:   # every page built, the builders included
            w.show_page(name)
            if name == "Regex":
                for key, _, _ in VIEWS:
                    page.show_view(key)
            self.qt.processEvents()
        for name, _, page in w.pages:
            w.show_page(name)
            self.qt.processEvents()
            self.assertFalse(w.hasHeightForWidth(), name)
            self.assertEqual(w.size().toTuple(), MIN_SIZE, name)
            # since 1.0.17.2 the layout doesn't ask for more either: the page stack has no
            # height-for-width (kit.PageStack; until then only the window's answer stopped it)
            self.assertEqual(QLayout.closestAcceptableSize(w, QSize(*MIN_SIZE)).height(),
                             MIN_SIZE[1], name)

    @unittest.skipUnless(Path("C:/Windows/Fonts").is_dir(), "needs the Windows fonts")
    def test_every_page_fits_at_the_default_and_minimum_size_at_100_125_150_percent(self):
        """Content wraps, shrinks or scrolls; nothing is squeezed below what it needs, at the
        default and the minimum window size (and 1280x800, 1920x1080), in every theme; the builders keep their one scroll area (the
        mod list). With the real Windows fonts (the test platform's fallback font is much
        wider) and Windows display scaling as QT_SCALE_FACTOR, both set before Qt starts, so
        in a subprocess. A 1920x1080 screen is 1280x720 at 150 %: the default size is made
        to fit it, and the minimum fits it too."""
        import json
        import subprocess
        script = (Path(__file__).resolve().parent / "layout_scaled.py")
        with tempfile.TemporaryDirectory() as d:
            # a 1920x1080 screen; the config path must be relative (a 'C:' breaks the
            # platform argument), so the subprocess runs in this folder
            (Path(d) / "screen.json").write_text(json.dumps({"screens": [{
                "name": "s", "x": 0, "y": 0, "width": 1920, "height": 1080,
                "logicalDpi": 96, "physicalDpi": 96}]}), encoding="utf-8")
            for factor in ("1", "1.25", "1.5"):
                env = dict(os.environ, QT_QPA_PLATFORM="offscreen:configfile=screen.json",
                           QT_SCALE_FACTOR=factor)
                env["QT_QPA_FONTDIR"] = "C:/Windows/Fonts"
                done = subprocess.run([sys.executable, str(script)], capture_output=True,
                                      text=True, env=env, timeout=120, cwd=d)
                self.assertEqual(done.returncode, 0, done.stderr[-2000:])
                result = json.loads(done.stdout.strip().splitlines()[-1])
                self.assertEqual(result["problems"], {}, factor)
                width, height = result["screen"]
                self.assertEqual(width, round(1920 / float(factor)))
                # the default size fits the screen (title bar included), and so does the minimum
                self.assertLessEqual(result["window"][1], height - 40, factor)
                self.assertLessEqual(result["minimum"][1], height - 40, factor)

    def test_settings_hints_under_checkboxes_wrap_in_full(self):
        # v0.10.3: the "Price window" and "Format check" hints were squeezed to the
        # checkbox's width and cut off.
        from PySide6.QtWidgets import QLabel
        app, w = self.open("Settings")
        page = w.settings_page
        # (until v0.24.1 a smaller resize did nothing: the pages' minimums held the window
        # at 1132 px and more, ~1300 px with the test platform's wide fallback font)
        for width in (1300, w.minimumWidth()):
            w.resize(width, 900)
            self.qt.processEvents()
            for section, box in (("League and price checks", page.mods_ticked),
                                 ("Diagnostics", page.save_samples)):
                page.show_section(section)
                self.qt.processEvents()
                body = page.sections[section].body
                top = box.mapTo(body, box.rect().bottomLeft()).y()
                below = [l for l in body.findChildren(QLabel)
                         if l.property("role") == "help" and l.wordWrap() and l.isVisible()
                         and l.mapTo(body, l.rect().topLeft()).y() >= top]
                hint = min(below, key=lambda l: l.mapTo(body, l.rect().topLeft()).y())
                # the full width of the field column, not the checkbox's text
                self.assertGreaterEqual(hint.width(), box.width())
                self.assertGreaterEqual(hint.height(), hint.heightForWidth(hint.width()))

    def test_settings_show_one_section_and_remember_it(self):
        app, w = self.open("Settings")
        page = w.settings_page
        self.assertEqual(list(page.section_buttons), [
            "Appearance", "Overlay", "Hotkeys", "League and price checks",
            "Path of Building", "Tracking", "Game data", "Browser extension",
            "Discord", "Diagnostics"])   # Discord: feature/discord-presence
        self.assertEqual(page.current_section(), "Appearance")      # the default
        self.assertEqual(page.section_how.text(), "Applies at once")
        self.assertFalse(page.save_bar.isVisibleTo(page))           # nothing to save here
        page.section_buttons["Hotkeys"].click()
        self.assertEqual(page.current_section(), "Hotkeys")
        self.assertEqual(page.section_how.text(), "Applies with Save")
        self.assertTrue(page.save_bar.isVisibleTo(page))
        self.assertFalse(page.save_button.isEnabled())              # nothing changed yet
        self.assertTrue(page.price_key.isVisibleTo(page))
        self.assertFalse(page.league.isVisibleTo(page))             # one section at a time
        self.assertEqual(self.saved().settings_section, "Hotkeys")
        from windhover.ui.main_window import MainWindow
        again = MainWindow(app)                                     # the next start
        self.addCleanup(again.deleteLater)
        self.assertEqual(again.settings_page.current_section(), "Hotkeys")

    def test_settings_keep_unsaved_changes_when_leaving_a_section(self):
        app, w = self.open("Settings")
        page = w.settings_page
        page.show_section("Hotkeys")
        page.price_key.setKeySequence(typed("Ctrl+Alt+K"))
        self.assertEqual(page.unsaved_sections(), ["Hotkeys"])
        self.assertEqual(page.section_buttons["Hotkeys"].note, "Unsaved changes")
        page.show_section("Appearance")                             # leave the section
        self.assertTrue(page.save_bar.isVisibleTo(page))            # Save stays in view
        self.assertIn("Unsaved changes: Hotkeys", page.unsaved.text())
        page.show_section("Tracking")
        page.client_txt.setText("D:/typed/not saved/Client.txt")
        self.assertEqual(page.unsaved_sections(), ["Hotkeys", "Tracking"])
        w.show_page("Session")                                      # leave the page
        w.show_page("Settings")                                     # (refreshes it)
        self.assertEqual(page.hotkey_text(page.price_key), "Ctrl+Alt+K")
        self.assertEqual(page.client_txt.text(), "D:/typed/not saved/Client.txt")
        self.assertEqual(self.saved().hotkey_price_check, "Ctrl+D")   # not saved
        page.revert()
        self.assertEqual(page.unsaved_sections(), [])
        self.assertEqual(page.hotkey_text(page.price_key), "Ctrl+D")
        self.assertEqual(page.section_buttons["Hotkeys"].note, "")
        page.show_section("Appearance")
        self.assertFalse(page.save_bar.isVisibleTo(page))
        page.show_section("Tracking")                               # Save saves both sections
        page.idle.setValue(45)
        page.show_section("Hotkeys")
        page.price_key.setKeySequence(typed("Ctrl+Alt+K"))
        self.assertTrue(page.save())
        self.assertEqual((self.saved().hotkey_price_check, self.saved().idle_timeout_minutes),
                         ("Ctrl+Alt+K", 45))
        self.assertEqual(page.unsaved_sections(), [])
        self.assertEqual(page.message.text(), "Saved.")

    def test_session_page(self):
        app, w = self.open("Session")
        page = w.session_page
        self.assertEqual(page.title.text(), "Current session")
        self.assertIn("Live", page.badge.text())
        self.assertIn("tracked since", page.when.text())   # game ran before the app
        self.assertEqual([t.label.text() for t in page.tiles],
                         ["Duration", "Maps", "Maps per hour", "Median map", "Deaths",
                          "Bosses & league"])
        self.assertEqual(page.tiles[1].value.text(), "1")
        self.assertEqual(page.body.currentIndex(), 0)
        w.update_status()
        self.assertEqual(w.tracking_status.text.text(), "Log tracked")
        self.assertFalse(hasattr(w, "hotkey_status"))   # removed at the maintainer's request

    def test_restart_session_asks_first_then_starts_a_new_session(self):
        """v0.78.0: the Session page's Restart session, only while a session is live; a
        short confirmation; the old session stays stored, the map in progress moves."""
        from windhover.ui.pages.session import RESTART_QUESTION
        app, w = self.open("Session")
        page = w.session_page
        self.assertTrue(page.restart.isVisibleTo(page))
        old = app.tracker.session
        run = app.tracker.current_run
        asked = []
        page.confirm = lambda text: asked.append(text) or False   # Cancel: nothing happens
        page.restart.click()
        self.assertEqual(asked, [RESTART_QUESTION])
        self.assertIs(app.tracker.session, old)
        page.confirm = lambda text: True
        page.restart.click()
        new = app.tracker.session
        self.assertIsNot(new, old)
        self.assertEqual(old.end_reason.value, "manual")
        if run is not None:
            self.assertEqual(new.runs, [run])
        self.assertEqual(len(app.store.sessions()), 2)
        self.assertIn("Live", page.badge.text())
        self.assertTrue(app.restart_session())   # pressed again: another split

    def test_map_time_axis_tops_at_the_first_fitting_step(self):
        """v0.33.1: the longest map 7:25 gives 0-8m (it was 10m), at most four steps."""
        from windhover.ui.charts import MapTimesChart
        minutes = lambda s: [t // 60 for t in MapTimesChart.ticks(s)]   # noqa: E731
        self.assertEqual(minutes(7 * 60 + 25), [0, 2, 4, 6, 8])
        self.assertEqual(minutes(8 * 60), [0, 2, 4, 6, 8])
        self.assertEqual(minutes(150), [0, 1, 2, 3])
        self.assertEqual(minutes(20), [0, 1])
        self.assertEqual(minutes(13 * 60), [0, 5, 10, 15])
        self.assertEqual(minutes(55 * 60), [0, 15, 30, 45, 60])
        for s in (61, 299, 445, 1000, 3000, 7000):
            ticks = MapTimesChart.ticks(s)
            self.assertGreaterEqual(ticks[-1], s)
            self.assertLessEqual(len(ticks), 5)

    def test_not_playing_parts_share_a_dim_grey_and_differ_by_pattern(self):
        from PySide6.QtGui import QColor, QImage
        from windhover.ui import charts, themes
        from windhover.ui.pages.session import Swatch
        keys = ("away", "loading", "menus")
        self.assertEqual({charts.TIME_PATTERNS[k] for k in keys}, {"solid", "stripes", "dots"})
        for t in themes.THEMES.values():   # in every theme (v0.33.0)
            self.assertEqual({charts.time_color(t, k) for k in keys}, {t.not_playing})
            ink, fill = QColor(t.pattern_ink), QColor(t.not_playing)

            def ink_pixels(key):
                swatch = Swatch(key)
                swatch.window_theme = t
                img = swatch.grab().toImage().convertToFormat(QImage.Format.Format_RGB32)
                return sum(1 for x in range(2, img.width() - 2) for y in range(2, img.height() - 2)
                           if QColor(img.pixel(x, y)).lightness()
                           < (ink.lightness() + fill.lightness()) / 2)
            self.assertEqual(ink_pixels("away"), 0)       # solid
            self.assertGreater(ink_pixels("loading"), 0)  # stripes
            self.assertGreater(ink_pixels("menus"), 0)    # dots

    def test_session_page_empty_state(self):
        from windhover.config.settings import Settings
        Settings(client_txt=str(self.log.with_name("missing.txt"))).save(self.settings_path)
        app, w = self.open("Session")
        page = w.session_page
        self.assertEqual((page.title.text(), page.body.currentIndex()), ("Session", 1))
        self.assertIn("Settings", page.empty_text.text())
        self.assertFalse(page.last_link.isVisibleTo(page))   # nothing stored yet
        self.assertEqual(w.tracking_status.text.text(), "Log not found")

    def test_empty_state_links_to_the_last_stored_session(self):
        from windhover.config.settings import Settings
        self._store_earlier_runs(3)
        Settings(client_txt=str(self.log.with_name("missing.txt"))).save(self.settings_path)
        app, w = self.open("Session")
        page = w.session_page
        self.assertEqual(page.last_link.text().count("Last session: Tuesday 22 September 2026"), 1)
        self.assertIn("1 map ·", page.last_link.text())
        page.last_link.linkActivated.emit("open")
        self.assertEqual((page.title.text(), page.body.currentIndex()), ("Last session", 0))
        self.assertTrue(page.back.isVisibleTo(page))
        self.assertEqual(page.tiles[1].value.text(), "1")
        page.back.linkActivated.emit("back")
        self.assertEqual(page.body.currentIndex(), 1)

    def _store_earlier_runs(self, n):
        """n finished maps from an earlier session (2026-09-22), stored before the app starts."""
        from windhover.storage import Store
        from tests.test_tracker import Script
        s = Script()
        s.start(0)
        for i in range(n):
            s.enter(3 * i, "HideoutCanal")
            s.enter(3 * i + 1, "MapBluff" if i % 2 else "Abyss_Depths1", seed=100 + i)
        s.close(3 * n)
        store = Store(self.db)
        store.save_session(s.tracker.last_session)
        store.close()

    def test_runs_page_shows_this_session_then_loads_earlier_runs_on_request(self):
        self._store_earlier_runs(15)               # 8 abyss + 7 map runs, older, no league
        app, w = self.open("Runs")
        page = w.runs_page
        self.assertEqual(page.league_filter.currentText(), "Standard (1)")   # current league
        page.league_filter.setCurrentIndex(0)        # All leagues
        self.assertEqual(page.row_count, 2)          # "This session" and its one run
        self.assertEqual(page.cell(0, 0), "This session")
        self.assertEqual(page.cell(1, 1), "Crypt")
        self.assertTrue(page.session_summary.startswith("1 run · "), page.session_summary)
        self.assertEqual(page.types.labels(), ["All types", "Abyss  8", "Map  8"])
        self.assertIsNone(page.divider_row)          # no earlier runs shown: no group
        page.load_step.click()                       # Load 10
        self.assertEqual(page.row_count, 14)         # group + 1 + group + day + 10
        self.assertEqual((page.divider_row, page.cell(2, 0)), (2, "Earlier runs"))
        self.assertEqual(page.table.columnSpan(2, 0), page.table.model().columnCount())
        self.assertFalse(page.table.model().flags(page.table.model().index(2, 0))
                         & Qt.ItemFlag.ItemIsSelectable)
        # v0.34.4: earlier runs grouped by day; a row shows only its start time
        self.assertEqual((page.day_rows, page.cell(3, 0)), ([3], "Tuesday 22 September"))
        self.assertEqual(page.table.columnSpan(3, 0), page.table.model().columnCount())
        summary = page.table.model().rows[3].summary
        self.assertTrue(summary.startswith("10 runs · "), summary)
        self.assertEqual(len(page.cell(4, 0)), 5)              # earlier runs: the time
        self.assertEqual(len(page.cell(1, 0)), 5)              # this session's: the time
        page.amount.setValue(3)
        page.load_amount.click()                     # 3 more
        self.assertEqual(page.row_count, 17)
        page.load_step.click()                       # only 2 left
        self.assertEqual(page.row_count, 19)
        self.assertIn("no more", page.earlier_line.text())
        self.assertFalse(page.load_step.isEnabled())
        page.types.choose("map")                     # the type applies to everything loaded
        self.assertEqual([page.cell(r, 2) for r in range(page.row_count)
                          if r not in (0, page.divider_row, *page.day_rows)], ["Map"] * 8)
        self.assertTrue(page.session_summary.startswith("1 map run · "))
        self.assertEqual(page.cell(1, 5), "0")       # deaths: 0, not blank

    def test_runs_page_stays_quick_with_2000_runs(self):
        """v0.34.0: a model with a painting delegate, no widget per cell: 2,000 loaded runs
        render and repaint quickly; the columns fit their text once per load."""
        import time
        from windhover.storage import Store
        from tests.test_tracker import Script
        s = Script()
        s.start(0)
        for i in range(2000):
            s.enter(3 * i, "HideoutCanal")
            s.enter(3 * i + 1, "MapBluff", seed=100 + i)
        s.close(3 * 2000)
        store = Store(self.db)
        store.save_session(s.tracker.last_session)
        store.close()
        app, w = self.open("Runs")
        page = w.runs_page
        page.league_filter.setCurrentIndex(0)        # All leagues
        w.resize(1280, 800)
        start = time.perf_counter()
        for _ in range(4):
            page.load_earlier(500)
        self.qt.processEvents()
        loaded = time.perf_counter() - start
        self.assertEqual(page.shown_earlier, 2000)
        start = time.perf_counter()
        for _ in range(5):
            page.table.viewport().repaint()
            page.table.verticalScrollBar().setValue(page.table.verticalScrollBar().maximum() // 2)
        painted = time.perf_counter() - start
        self.assertLess(loaded, 3.0)                 # four queries, four fills (~0.3 s here)
        self.assertLess(painted, 1.0)
        page.table.selectAll()
        # this session's run and the 2,000 earlier ones; the group rows aren't runs
        self.assertEqual(len(page.selected_run_ids()), 2001)

    def test_runs_page_shows_a_setup_and_its_follow_up_as_a_pair(self):
        from windhover.storage import Store
        from tests.test_tracker import Script
        s = Script()
        s.start(0)
        s.enter(0, "MapCrypt", seed=1, level=80)
        s.loading(0.1, "Crypt")
        s.enter(2, "HideoutCanal")
        s.enter(3, "MapCrypt", seed=2, level=81)
        s.close(13)
        store = Store(self.db)
        store.save_session(s.tracker.last_session)
        store.close()
        app, w = self.open("Runs")
        page = w.runs_page
        page.league_filter.setCurrentIndex(0)        # All leagues
        page.load_step.click()
        self.assertEqual(page.day_rows, [page.divider_row + 1])   # one day; the pair stays in it
        names = [page.cell(r, 1) for r in range(page.divider_row + 2, page.row_count)]
        self.assertEqual(names, ["Crypt · setup", "    ↳ +1 level run · pair 12:00"])
        self.assertEqual(page.cell(page.divider_row + 3, 4), "10:00")
        self.assertEqual([page.cell(page.divider_row + r, 3) for r in (2, 3)], ["80", "81"])

    def test_current_league_setting_applies_at_once(self):
        app, w = self.open("Settings")
        page = w.settings_page
        items = [page.league.itemText(i) for i in range(page.league.count())]
        self.assertIn("Standard", items)
        self.assertIn("Hardcore", items)
        self.assertEqual(page.league.currentText(), "Standard")
        page.league.setCurrentText("Hardcore")
        page.league.activated.emit(page.league.currentIndex())
        self.assertEqual((self.saved().league, app.tracker.league), ("Hardcore", "Hardcore"))
        self.assertEqual(app.pricing_league(), "Hardcore")   # price checks search it too

    def test_pricing_is_lazy_and_contact_applies_at_once(self):
        app, w = self.open("Settings")
        self.assertEqual((app._trade, app._prices, app._http), (None, None, None))   # built on first use
        page = w.settings_page
        from windhover import PROFILE_CONTACT
        self.assertEqual(page.contact.text(), PROFILE_CONTACT)   # the default: the profile
        page.contact.setText("x) Mozilla (")
        page.contact.editingFinished.emit()
        self.assertIn("parentheses", page.contact_message.text())
        self.assertEqual(self.saved().trade_contact, PROFILE_CONTACT)
        page.contact.setText("  someone@example.com ")
        page.contact.editingFinished.emit()
        self.assertEqual((self.saved().trade_contact, page.contact_message.text()),
                         ("someone@example.com", "Saved."))
        ua = app.trade_client().user_agent()
        self.assertTrue(ua.endswith("(contact: someone@example.com)"), ua)
        self.assertIs(app.price_cache().transport, app.trade_client().transport)
        self.assertEqual(app.price_cache().cache_dir, self.settings_path.parent / "price_cache")

    def test_runs_page_league_filter_and_set_league(self):
        from PySide6.QtCore import QItemSelectionModel
        from PySide6.QtWidgets import QPushButton
        self._store_earlier_runs(4)                  # untagged ("Older")
        app, w = self.open("Runs")
        page = w.runs_page
        leagues = [page.league_filter.itemText(i) for i in range(page.league_filter.count())]
        self.assertEqual(leagues[0], "All leagues")
        self.assertIn("Older (4)", leagues)
        from windhover.ui.run_table import LEAGUE
        self.assertEqual(page.cell(1, LEAGUE), "Standard")    # this session's run
        page.league_filter.setCurrentIndex(leagues.index("Older (4)"))
        page.load_step.click()
        self.assertEqual(page.row_count, 6)          # "Earlier runs" + its day + 4
        self.assertFalse(page.selected_text.isVisibleTo(page))
        # v0.37.5: no "Set league…" button; the right-click menu on the selected runs
        self.assertFalse(hasattr(page, "set_league_button"))
        self.assertNotIn("Set league", " ".join(b.text() for b in page.findChildren(QPushButton)))
        model = page.table.selectionModel()
        for r in (2, 3):
            model.select(page.table.model().index(r, 0), QItemSelectionModel.SelectionFlag.Select
                         | QItemSelectionModel.SelectionFlag.Rows)
        self.assertEqual(len(page.selected_run_ids()), 2)
        self.assertEqual(page.selected_text.text(), "2 runs selected")
        self.assertTrue(page.clear_button.isVisibleTo(page))
        table = page.table

        def at(row):
            return table.visualRect(table.model().index(row, 1)).center()
        self.assertIsNone(page.context_menu_at(at(0)))   # the "Earlier runs" row: no menu
        self.assertIsNone(page.context_menu_at(at(1)))   # its day row
        menu = page.context_menu_at(at(3))               # a selected run: the selection stays
        self.assertEqual(len(page.selected_run_ids()), 2)
        texts = [a.text() for a in menu.actions() if not a.isSeparator()]
        self.assertEqual(texts[0], "Set league (2 runs):")
        self.assertFalse(menu.actions()[0].isEnabled())
        self.assertEqual(texts[1:], [*app.league_choices(), "No league (Older)"])
        menu.deleteLater()
        page.table.selectRow(5)                          # another selection …
        page.context_menu_at(at(2))                      # … then right-click on run 2 alone
        self.assertEqual(page.selected_run_ids(), [table.run_id(2)])
        for r in (2, 3):
            model.select(table.model().index(r, 0), QItemSelectionModel.SelectionFlag.Select
                         | QItemSelectionModel.SelectionFlag.Rows)
        menu = page.context_menu_at(at(2))
        [hardcore] = [a for a in menu.actions() if a.text() == "Hardcore"]
        hardcore.trigger()                               # as a click on the menu entry
        menu.deleteLater()
        self.assertIn("2 runs moved to Hardcore", page.earlier_line.text())
        self.assertEqual(dict(app.store.run_leagues()), {"Standard": 1, "Hardcore": 2, None: 2})
        leagues = [page.league_filter.itemText(i) for i in range(page.league_filter.count())]
        self.assertIn("Older (2)", leagues)
        self.assertIn("Hardcore (2)", leagues)
        # the League column says where the menu is
        from windhover.ui.run_table import LEAGUE
        tip = table.model().headerData(LEAGUE, Qt.Orientation.Horizontal, Qt.ItemDataRole.ToolTipRole)
        self.assertIn("Right-click", tip)
        self.assertIn("Set league", tip)
        run_row = next(r for r in range(page.row_count) if table.run_id(r) is not None)
        self.assertEqual(table.model().data(table.model().index(run_row, LEAGUE),
                                            Qt.ItemDataRole.ToolTipRole), tip)

    def test_settings_save_rebinds_hotkey_and_refuses_reserved_or_taken_keys(self):
        app, w = self.open("Settings")
        page = w.settings_page
        self.assertEqual(page.hotkey_text(), "F5")
        page.hideout_key.setKeySequence(typed("Ctrl+D"))
        self.assertFalse(page.save())
        self.assertIn("reserved", page.message.text())
        page.hideout_key.setKeySequence(typed("H"))
        self.assertFalse(page.save())
        self.backend.refuse = True                      # Windows says another app owns it
        page.hideout_key.setKeySequence(typed("F6"))
        self.assertFalse(page.save())
        self.assertIn("another app", page.message.text())
        self.backend.refuse = False
        self.assertTrue(page.save())
        self.assertEqual(self.saved().hotkey_hideout, "F6")
        self.assertEqual(app.hotkeys.manager.is_key_free("F6"), True)
        self.assertEqual(self.backend.registered, {})   # probe released, game not in front

    def test_the_map_timer_switch_applies_at_once(self):
        """v0.79.18 (the first-install test, item 5): Settings → Tracking "Pause the map timer
        while in your hideout or a town", on by default; off, the timer runs on away from
        the map; saved at once (the backup before the new key: test_settings)."""
        from datetime import datetime, timedelta
        app, w = self.open("Settings")
        page = w.settings_page
        self.assertTrue(page.map_timer_pauses.isChecked())
        self.assertEqual(page.map_timer_pauses.text(),
                         "Pause the map timer while in your hideout or a town")
        t = datetime.now() - timedelta(seconds=30)
        with self.log.open("ab") as fh:   # the map since a minute ago, the hideout since 30 s
            fh.write(f"{t:%Y/%m/%d %H:%M:%S} 3 a [DEBUG Client 1] Generating level 1 area "
                     f"\"HideoutCanal\" with seed 1\r\n".encode())
        app.refresh()
        tracker = app.tracker
        self.assertTrue(tracker.pause_in_hubs)
        paused = tracker.current_run_seconds(datetime.now())
        self.assertLess(paused, 45)
        page.map_timer_pauses.setChecked(False)
        self.assertFalse(self.saved().map_timer_pauses)
        self.assertFalse(tracker.pause_in_hubs)
        self.assertGreater(tracker.current_run_seconds(datetime.now()), 50)
        page.map_timer_pauses.setChecked(True)
        self.assertTrue(self.saved().map_timer_pauses)
        self.assertLess(tracker.current_run_seconds(datetime.now()), 45)
        w.show_page("Runs")
        self.assertTrue(w.runs_page.pause)

    def test_a_disabled_hotkey_is_not_listened_for_and_keeps_its_key(self):
        """v0.79.15 (the first-install test, item 4): each row's pill, Enabled (green) or Disabled
        (red), flipped by a click and applied with Save; Disabled means neither registered
        nor hooked, the key stays chosen; the loot key has one too."""
        from tests.test_hotkeys import GAME
        from windhover.hotkeys.manager import MOD_NOREPEAT
        from windhover.ui.pages.settings import HOTKEY_ROWS, HOTKEYS
        app, w = self.open("Settings")
        page = w.settings_page
        self.assertEqual(set(page.key_pills), set(HOTKEY_ROWS))
        self.assertEqual(len(page.key_grid.pills), len(page.key_grid.rows))
        pill = page.key_pills["hideout"]
        self.assertTrue(pill.isChecked())
        self.assertEqual(pill.text(), "Enabled")
        self.assertEqual(pill.property("role"), "pill")
        width = pill.sizeHint().width()
        pill.click()                                      # one click flips it
        self.assertEqual(pill.text(), "Disabled")
        self.assertEqual(pill.sizeHint().width(), width)  # flipping it never moves anything
        self.assertIn(HOTKEYS, page.unsaved_sections())   # applied with Save only
        self.assertEqual(self.saved().hotkeys_off, [])
        self.backend.refuse = True       # another app holds F5: no problem while it's off
        self.assertTrue(page.save(), page.message.text())
        self.backend.refuse = False
        self.assertNotIn(HOTKEYS, page.unsaved_sections())
        saved = self.saved()
        self.assertEqual(saved.hotkeys_off, ["hideout"])
        self.assertEqual(saved.hotkey_hideout, "F5")      # the key is kept for later
        self.assertEqual(page.hotkey_text(), "F5")
        self.backend.window = GAME
        app.hotkeys.manager.update_focus()
        registered = {(m & ~MOD_NOREPEAT, v) for m, v in self.backend.registered.values()}
        self.assertNotIn((0, 0x74), registered)           # the game gets F5 untouched
        self.assertNotIn("hideout", app.hotkeys.manager.hook_keys())
        self.assertIn("price_check", app.hotkeys.manager.hook_keys())   # the rest as before
        self.backend.window = ("x", "y")
        app.hotkeys.manager.update_focus()
        page.key_pills["hideout"].click()                 # enabled again: F5 is back
        self.assertEqual(page.key_pills["hideout"].text(), "Enabled")
        self.assertTrue(page.save())
        self.assertEqual(self.saved().hotkeys_off, [])
        self.backend.window = GAME
        app.hotkeys.manager.update_focus()
        registered = {(m & ~MOD_NOREPEAT, v) for m, v in self.backend.registered.values()}
        self.assertIn((0, 0x74), registered)

    def test_a_hotkey_this_system_cant_do_is_shown_as_such_and_its_key_kept(self):
        """1.0.19.3 (/hideout on Linux): the keys part's `not_offered` names it and why."""
        from unittest import mock
        from tests.test_hotkeys import GAME, FakeBackend
        from windhover.ui.pages.settings import HOTKEYS
        why = "Not available here: a reason."
        patch = mock.patch.object(FakeBackend, "not_offered", {"hideout": why}, create=True)
        patch.start()
        self.addCleanup(patch.stop)
        app, w = self.open("Settings")
        page = w.settings_page
        row = page.key_grid.rows[0]
        self.assertEqual((row[0].text(), row[1], row[2].text()), ("Go to hideout", page.hideout_key, why))
        self.assertFalse(page.hideout_key.isEnabled())
        self.assertEqual(page.hotkey_text(), "F5")
        self.assertEqual(page.key_grid.pills[0].text(), "Not available")
        self.assertTrue(page.key_grid.pills[0].isVisibleTo(page.key_grid))
        self.assertFalse(page.key_pills["hideout"].isVisible())
        self.assertNotIn(HOTKEYS, page.unsaved_sections())
        page.exchange_key.setKeySequence(typed("F5"))      # free for another one
        self.assertTrue(page.save(), page.message.text())
        saved = self.saved()
        self.assertEqual((saved.hotkey_hideout, saved.hotkey_exchange, saved.hotkeys_off), ("F5", "F5", []))
        self.assertNotIn(HOTKEYS, page.unsaved_sections())
        self.backend.window = GAME
        app.hotkeys.manager.update_focus()
        self.assertEqual([v for _, v in self.backend.registered.values()].count(0x74), 1)
        self.assertNotIn("hideout", app.hotkeys.manager.hook_keys())
        self.assertFalse(app.hotkeys.manager.on_hook_hit("hideout"))
        self.assertEqual(self.backend.sent, [])

    def test_what_a_system_adds_about_a_hotkey(self):
        """1.0.19.4 (/hideout pasted on Linux): the keys part's `action_notes`; none on this one."""
        from unittest import mock
        from tests.test_hotkeys import FakeBackend
        app = self.make_app()
        self.assertEqual(app.hotkey_notes(), {})
        patch = mock.patch.object(FakeBackend, "action_notes", {"hideout": "A note."}, create=True)
        patch.start()
        self.addCleanup(patch.stop)
        app.open_main_window()
        app.main_window.show_page("Settings")
        row = app.main_window.settings_page.key_grid.rows[0]
        self.assertEqual(row[2].text(), "Sends the chat command /hideout. A note.")
        self.assertTrue(row[1].isEnabled())

    def test_every_hotkey_disabled_leaves_no_hotkey_at_all(self):
        from tests.test_hotkeys import GAME
        app, w = self.open("Settings")
        page = w.settings_page
        for pill in page.key_pills.values():
            pill.setChecked(False)
        self.assertTrue(page.save(), page.message.text())
        self.assertIsNone(app.hotkeys)
        self.backend.window = GAME
        self.assertEqual(self.backend.registered, {})
        off = self.saved().hotkeys_off
        self.assertEqual(off, sorted(page.key_pills))
        page._load_saved()                                # shown as saved after a reload
        self.assertFalse(any(p.isChecked() for p in page.key_pills.values()))
        self.assertEqual({p.text() for p in page.key_pills.values()}, {"Disabled"})

    def test_settings_lists_every_hotkey_and_the_count_matches(self):
        """v0.61.0 (the maintainer's prompt, Part 5): every hotkey has a row, Ctrl+Alt+B and
        rebindable with the same checks, loot mode's Ctrl+Alt+C fixed; the section's subtitle
        counts them; the Build page pointer is gone. v0.79.22: Ctrl+Alt+V is gone (Ctrl+Alt+B's
        clipboard fallback does its work), seven keys."""
        from windhover.hotkeys.bindings import ACTION_LABELS
        from windhover.ui.pages.settings import HOTKEYS, SECTIONS
        app, w = self.open("Settings")
        page = w.settings_page
        names = [label.text() for label, _edit, _hint in page.key_grid.rows]
        self.assertEqual(names, ["Go to hideout", "Price check", "Build comparison",
                                 "Log loot (loot mode)",
                                 "Show/hide overlay", "Regex picker", "Currency exchange"])
        sub = next(s for n, s, _h in SECTIONS if n == HOTKEYS)
        self.assertTrue(sub.startswith("Seven keys"), sub)
        self.assertEqual(len(names), 7)
        listed = set(page._key_edits()) | {"loot_copy"}     # every action has a row,
        self.assertEqual(set(ACTION_LABELS), listed)        # named as the checks name it
        self.assertEqual(sorted(names), sorted(ACTION_LABELS.values()))
        self.assertEqual(page.loot_key.text(), "Ctrl+Alt+C")
        self.assertTrue(page.loot_key.isReadOnly())
        self.assertFalse(any(b.text() == "Open the Build page"
                             for b in page.findChildren(type(page.save_button))))
        page.compare_key.setKeySequence(typed("F5"))   # the hideout key: refused
        self.assertFalse(page.save())
        page.compare_key.setKeySequence(typed("Ctrl+Alt+N"))
        self.assertTrue(page.save())
        self.assertEqual(app.hotkey_bindings()["build_compare"], "Ctrl+Alt+N")

    def test_settings_price_check_key(self):
        app, w = self.open("Settings")
        page = w.settings_page
        self.assertEqual(page.hotkey_text(page.price_key), "Ctrl+D")
        self.assertTrue(page.price_key_warning.isHidden())   # no Alt in it
        # 1.0.2.14: other apps' keys (a friend's Discord clip shortcut on the price key)
        self.assertIn("Discord's clip shortcut", page.other_apps_note.text())
        self.assertIn("Alt+C", page.other_apps_note.text())
        self.assertFalse(page.other_apps_note.isHidden())
        self.assertFalse(hasattr(page, "auto_close"))       # removed (decided 2026-12-05)
        page.price_key.setKeySequence(typed("Ctrl+Shift+D"))
        self.assertFalse(page.save())
        self.assertIn("Shift", page.message.text())
        page.price_key.setKeySequence(typed("F5"))   # the hideout key
        self.assertFalse(page.save())
        page.price_key.setKeySequence(typed("Ctrl+Alt+P"))
        # a key with Alt: the warning under the hint (1.0.0.41), but it may be saved
        self.assertFalse(page.price_key_warning.isHidden())
        self.assertIn("Inspect prompt", page.price_key_warning.text())
        self.assertTrue(page.save())
        self.assertEqual(self.saved().hotkey_price_check, "Ctrl+Alt+P")
        self.assertEqual(app.hotkey_bindings()["price_check"], "Ctrl+Alt+P")
        page.price_key.setKeySequence(typed("Ctrl+D"))
        self.assertTrue(page.price_key_warning.isHidden())

    def test_the_copy_release_switch_in_diagnostics(self):
        """1.0.0.43: Settings → Diagnostics' switch for when the copy lets go of the Alt it
        pressed (30 ms the default, settled in game); applies at once, nothing to Save."""
        from windhover.hotkeys import copy as copy_keys
        app, w = self.open("Settings")
        page = w.settings_page
        self.assertTrue(page.sections["Diagnostics"].isAncestorOf(page.copy_release))
        self.assertFalse(page.sections["Hotkeys"].isAncestorOf(page.copy_release))
        self.assertEqual(page.copy_release.currentData(), 30)
        self.assertEqual(copy_keys.RELEASE_SECONDS, 0.03)
        page.copy_release.setCurrentIndex(page.copy_release.findData(0))
        page.copy_release.activated.emit(page.copy_release.currentIndex())
        self.assertEqual(page.unsaved_sections(), [])
        self.assertEqual(self.saved().copy_release_ms, 0)
        self.assertEqual(copy_keys.RELEASE_SECONDS, 0)
        page.copy_release.setCurrentIndex(page.copy_release.findData(30))
        page.copy_release.activated.emit(page.copy_release.currentIndex())
        self.assertEqual(self.saved().copy_release_ms, 30)
        self.assertEqual(copy_keys.RELEASE_SECONDS, 0.03)

    def test_the_price_key_note_shows_once(self):
        """1.0.0.41: after the move from Ctrl+Alt+D, the first price window says so once,
        also when that press copied nothing; then never again (saved)."""
        from windhover.config.settings import PRICE_KEY_NOTE
        app = self.make_app()
        app.settings.price_key_moved = "note"
        app._price_copy_failed("Nothing was copied (the game didn't respond in time)")
        self.assertEqual(app.price_window.notes.text(), PRICE_KEY_NOTE)
        self.assertTrue(app.price_window.notes.isVisibleTo(app.price_window))
        self.assertEqual(self.saved().price_key_moved, "done")
        app.show_price_check(item_text("rare_ring"))
        self.assertNotIn(PRICE_KEY_NOTE, app.price_window.notes.text())
        app.settings.price_key_moved = "note"
        app.show_price_check(item_text("rare_ring"))
        self.assertEqual(app.price_window.view.notes[0], PRICE_KEY_NOTE)
        app.show_price_check(item_text("rare_ring"))
        self.assertNotIn(PRICE_KEY_NOTE, app.price_window.view.notes)

    def test_mods_ticked_option_applies_at_once(self):
        app, w = self.open("Settings")
        page = w.settings_page
        self.assertTrue(page.mods_ticked.isChecked())       # default: like EE2
        page.mods_ticked.setChecked(False)
        self.assertFalse(self.saved().price_mods_ticked)
        app.show_price_check(item_text("rare_ring"))
        self.assertTrue(app.price_window.isVisible())
        self.assertEqual(app.price_window.view.counts()[0], 0)

    def test_the_runes_switch_counts_only_for_the_item_shown(self):   # 1.0.15.51
        from tests.test_pseudo_totals import GLOVES, STATS
        app, w = self.open("Settings")
        app.trade_stats = lambda: STATS
        app.show_price_check(GLOVES)
        window = app.price_window
        window.runes_switch.click()
        self.assertIn("+232 total maximum Life", [r.text for r in window.view.rows])
        app._rematch_row(window.view.rows[-1], tick=True)   # "match…" on one of its lines
        self.assertFalse(window.view.runes)
        app.show_price_check(GLOVES)                        # the next price check
        self.assertTrue(window.runes_switch.isChecked())
        self.assertIn("+262 total maximum Life", [r.text for r in window.view.rows])
        self.assertFalse(hasattr(self.saved(), "price_total_runes"))

    def test_required_level_option_applies_at_once(self):
        """1.0.2.15: Settings → League and price checks ticks the Required Level chip by
        default; off by default, saved at once, used by the next price check."""
        app, w = self.open("Settings")
        page = w.settings_page
        self.assertFalse(page.req_level_ticked.isChecked())
        staff = (ITEM_FIXTURES.parent / "from_tooltip" / "rending_staff_soulrend.txt"
                 ).read_text(encoding="utf-8")
        app.show_price_check(staff)
        self.assertFalse(app.price_window.view.chip("req_level").enabled)
        page.req_level_ticked.setChecked(True)
        self.assertTrue(self.saved().price_req_level_ticked)
        app.show_price_check(staff)
        self.assertTrue(app.price_window.view.chip("req_level").enabled)
        chip = app.price_window.view.chip("req_level")   # 1.0.3.1: a ceiling by default
        self.assertEqual((chip.value, chip.max_value, chip.text),
                         (None, 44, "Required Level ≤ 44"))

    def test_trade_pacing_applies_at_once(self):
        """1.0.7.1 (for 1.0.8): Settings → League and price checks → Trade pacing, Standard by
        default with the user's note under it; a pick is saved and switches the trade
        limiter at once."""
        from PySide6.QtWidgets import QLabel
        from windhover.ui.pages.settings import TRADE_PACING_NOTE
        self.assertEqual(TRADE_PACING_NOTE, "Careful spaces out searches further. Use it if "
                                            "the trade site often blocks you for 10 minutes.")
        app, w = self.open("Settings")
        page = w.settings_page
        self.assertEqual([page.trade_pacing.itemText(i) for i in range(page.trade_pacing.count())],
                         ["Standard (default)", "Careful"])
        self.assertEqual(page.trade_pacing.currentData(), "standard")
        self.assertIn(TRADE_PACING_NOTE, [label.text() for label in page.findChildren(QLabel)])
        limiter, _ = app.trade_limiter()
        self.assertFalse(limiter.careful)
        page.trade_pacing.setCurrentIndex(1)
        page.trade_pacing.activated.emit(1)
        self.assertEqual(self.saved().trade_pacing, "careful")
        self.assertTrue(limiter.careful)
        page.trade_pacing.setCurrentIndex(0)
        page.trade_pacing.activated.emit(0)
        self.assertEqual(self.saved().trade_pacing, "standard")
        self.assertFalse(limiter.careful)

    def test_an_item_without_stats_but_with_area_level_says_the_filters_narrow_it(self):
        """1.0.2.15, the user's Djinn Barya: "Nothing to filter on this item besides its
        name and base" while its Area Level chip filters."""
        from PySide6.QtWidgets import QLabel
        from windhover.ui.price_window import NO_STATS_WITH_FILTERS, NOTHING_TO_FILTER
        app = self.make_app()
        barya = (ITEM_FIXTURES.parent / "from_tooltip" / "djinn_barya.txt"
                 ).read_text(encoding="utf-8")
        app.show_price_check(barya)
        w = app.price_window
        texts = [l.text() for l in w.scroll.widget().findChildren(QLabel)]
        self.assertIn(NO_STATS_WITH_FILTERS, texts)
        self.assertNotIn(NOTHING_TO_FILTER, texts)
        self.assertEqual(w.view.chip("area_level").value, 76)

    def test_price_window_position_is_remembered(self):
        app = self.make_app()
        w = app.price_window_widget()
        w.move(300, 250)
        w.moved.emit(w.pos())
        self.assertEqual((self.saved().price_window_x, self.saved().price_window_y), (300, 250))

    @tests.needs_item_names
    def test_trade_button_builds_the_link_from_the_window_state(self):
        import json
        import shutil
        from urllib.parse import parse_qs, urlsplit
        trade_data = self.settings_path.parent / "trade_data"
        trade_data.mkdir()
        shutil.copy(tests.FIXTURES / "pricing" / "trade_stats_subset.json",
                    trade_data / "stats.json")
        app = self.make_app()
        self.assertIsNone(app._trade_stats)                 # nothing loaded before a check
        app.show_price_check(item_text("rare_ring"))
        w = app.price_window
        next(r for r in w.row_widgets.values()
             if r.row.text == "+117 total maximum Life").box.click()   # untick Life
        sent = []

        class Recorder:
            def request(self, *a, **kw):
                sent.append(a)
                raise AssertionError("no request may be sent")
            send = request
        app._http = Recorder()
        url = app.trade_url()
        q = json.loads(parse_qs(urlsplit(url).query)["q"][0])["query"]
        self.assertTrue(urlsplit(url).path.endswith("/Standard"))
        self.assertEqual(q["type"], "Amethyst Ring")
        ids = {f["id"] for g in q["stats"] for f in g["filters"]}
        self.assertNotIn("pseudo.pseudo_total_life", ids)
        self.assertNotIn("explicit.stat_3299347043", ids)
        self.assertIn("explicit.stat_3917489142", ids)  # Rarity of Items stays ticked
        app.show_price_check(item_text("chaos"))
        self.assertEqual(app.trade_url(),
                         "https://www.pathofexile.com/trade2/exchange/poe2/Standard")
        self.assertEqual(sent, [])                         # the links never send anything

    def test_price_window_focus_is_not_away_time(self):
        app = self.make_app()
        app.show_price_check(item_text("rare_ring"))
        from PySide6.QtCore import QEvent
        app.price_window.event(QEvent(QEvent.Type.WindowActivate))
        self.assertTrue(app.tracker._overlay_focused)
        app.price_window.close_window()
        self.assertFalse(app.tracker._overlay_focused)

    def test_settings_tracking_fields_apply_on_save(self):
        app, w = self.open("Settings")
        page = w.settings_page
        mine = list(app.settings.my_characters)   # the character picker's, applied at once
        page.idle.setValue(15)
        old_live = app.live
        self.assertTrue(page.save())
        self.assertEqual((self.saved().my_characters, self.saved().idle_timeout_minutes),
                         (mine, 15))
        self.assertIsNot(app.live, old_live)             # tracking restarted with new settings

    def test_start_with_windows_and_overlay_options_apply_at_once(self):
        app, w = self.open("Settings")
        page = w.settings_page
        self.assertFalse(page.start_with_windows.isChecked())
        page.start_with_windows.setChecked(True)
        self.assertEqual(self.run_key.value, '"C:\\x y\\pythonw.exe" -m windhover')
        page.start_with_windows.setChecked(False)
        self.assertIsNone(self.run_key.value)
        page.overlay_visible.setChecked(False)
        self.assertFalse(app.window.isVisible())
        app.window.move(500, 500)
        [b for b in page.findChildren(type(page.save_button)) if b.text() == "Reset position"][0].click()
        self.assertEqual((app.window.x(), app.window.y()), (20, 200))

    def test_reset_position_moves_the_visible_overlay_and_the_collapsed_square(self):
        app, w = self.open("Settings")
        page = w.settings_page
        button = [b for b in page.findChildren(type(page.save_button))
                  if b.text() == "Reset position"][0]
        self.assertTrue(app.window.isVisible())
        for collapsed in (False, True):
            app.window.set_collapsed(collapsed)
            app.window.move(500, 400)
            button.click()
            self.assertEqual((app.window.x(), app.window.y()), (20, 200))
            self.assertEqual((self.saved().overlay_x, self.saved().overlay_y), (20, 200))
            self.assertEqual(app.window.collapsed, collapsed)
            self.assertIn("default place", page.reset_message.text())
            page.reset_message.setText("")

    def test_reads_and_about(self):
        app, w = self.open("About")
        from PySide6.QtWidgets import QLabel
        texts = " ".join(l.text() for l in w.findChildren(QLabel))
        self.assertIn("isn't affiliated with or endorsed by Grinding Gear Games", texts)
        self.assertIn("Start with Windows", texts)
        self.assertIn("Version", texts)

    def test_runs_bars_scale_to_a_typical_run_per_type(self):
        """v0.34.4: a bar is full at twice the median run of its type, so one very long run
        no longer shrinks the others; the longer one says so."""
        from windhover.ui.pages.runs import bar_scales, day_label
        from datetime import date

        def run(kind, minutes):
            return {"run_type": kind, "seconds": minutes * 60, "sub_area_seconds": 0}
        scales = bar_scales([run("map", 4), run("map", 5), run("map", 6), run("map", 50),
                             run("abyss", 9)])
        self.assertEqual(scales, {"map": 2 * 5.5 * 60, "abyss": 2 * 9 * 60})
        self.assertEqual(day_label(date(2026, 12, 4), date(2026, 12, 8)), "Friday 4 December")
        self.assertEqual(day_label(date(2025, 12, 4), date(2026, 12, 8)),
                         "Thursday 4 December 2025")
        s = __import__("tests.test_tracker", fromlist=["Script"]).Script()
        s.start(0)
        for i, minutes in enumerate((4, 5, 6, 50)):
            s.enter(60 * i, "HideoutCanal")
            s.enter(60 * i + 1, "MapBluff", seed=100 + i)
            s.enter(60 * i + 1 + minutes, "HideoutCanal")
        s.close(300)
        from windhover.storage import Store
        store = Store(self.db)
        store.save_session(s.tracker.last_session)
        store.close()
        app, w = self.open("Runs")
        page = w.runs_page
        page.league_filter.setCurrentIndex(0)
        page.load_step.click()
        rows = [r for r in page.table.model().rows if not r.group][1:]   # the earlier four
        tips = [r.extra["bar_tip"] for r in rows]
        self.assertEqual(sum(t.startswith("Longer than the bar.") for t in tips), 1)
        self.assertTrue(all("twice the median map run" in t for t in tips), tips)
        # this session's 1-minute Crypt is a map run too: median 5 min, full at 10 min
        self.assertEqual(sorted(round(r.fraction, 2) for r in rows), [0.4, 0.5, 0.6, 5.0])

    def test_runs_header_lines_up_with_its_cells(self):
        """v0.34.4: the heads are painted with the cells' padding (no extra header padding),
        in every theme."""
        from windhover.ui.run_table import PAD
        self._store_earlier_runs(2)
        app, w = self.open("Runs")
        page = w.runs_page
        for key in ("gold", "blue", "violet", "breach", "cyberpunk"):
            app.set_theme("main", key)
            self.qt.processEvents()
            head = page.table.horizontalHeader()
            self.assertEqual(head.contentsMargins().left(), 0, key)
            self.assertEqual(head.sectionViewportPosition(0), 0, key)
            self.assertEqual(head.x(), page.table.viewport().x(), key)
            self.assertEqual(PAD, 10)

    def test_settings_sliders_have_room_for_their_handles_and_hints_sit_on_the_key(self):
        """v0.34.4: the handle (16 px) isn't cut off; a one-line hotkey hint is top-aligned so
        its first line shares the field's baseline."""
        from PySide6.QtGui import QFontMetricsF
        from PySide6.QtWidgets import QWidget
        app, w = self.open("Settings")
        page = w.settings_page
        page.show_section("Overlay")
        self.qt.processEvents()
        for slider in (page.overlay_opacity, page.price_opacity, page.picker_size):
            self.assertGreaterEqual(slider.height(), 22)
        w.resize(1280, 820)
        page.show_section("Hotkeys")
        for _ in range(3):
            self.qt.processEvents()
        grid = next(g for g in page.sections["Hotkeys"].findChildren(QWidget)
                    if hasattr(g, "rows") and hasattr(g, "place"))
        grid.place(True)                             # hints beside the fields (wide)
        for label, edit, hint in grid.rows:
            self.assertTrue(hint.alignment() & Qt.AlignmentFlag.AlignTop, label.text())
            def base(lbl):   # the first line's baseline within the row
                return lbl.contentsMargins().top() + QFontMetricsF(lbl.font()).ascent()
            self.assertAlmostEqual(base(label), base(hint), delta=1, msg=label.text())

    def test_reads_page_keeps_every_fact_behind_details(self):
        """v0.34.2: one sentence per entry first, the full text (unchanged) behind Details."""
        from windhover.ui.pages.reads import READS, SUMMARIES
        app, w = self.open("What this tool reads")
        page = w.current_page()
        full = {what: text for _s, rows in READS for what, _v, _a, text in rows}
        self.assertEqual([e.what for e in page.entries], list(full))
        self.assertLessEqual(set(SUMMARIES), set(full))
        for entry in page.entries:
            shown = entry.details if entry.what in SUMMARIES else entry.summary
            self.assertEqual(shown.text(), full[entry.what])
            self.assertEqual(entry.is_open(), False)
        network = next(e for e in page.entries if e.what == "Network")
        network.toggle.click()
        self.assertTrue(network.details.isVisibleTo(page))
        page.all_details.click()                      # opens every one
        self.assertTrue(all(e.is_open() for e in page.entries if e.what in SUMMARIES))
        page.all_details.click()
        self.assertFalse(any(e.is_open() for e in page.entries))


@unittest.skipIf(QApplication is None, "PySide6 not installed")
class KeyFieldTextTests(unittest.TestCase):
    """macOS: Qt's key field calls Command "Ctrl" and Control "Meta"."""

    def test_ctrl_is_the_control_key_everywhere(self):
        from PySide6.QtGui import QKeySequence
        from windhover.hotkeys.bindings import check_binding
        from windhover.system.macos import desktop as mac
        from windhover.ui.pages.settings import key_field_text
        keys = ("Ctrl+D", "Ctrl+Alt+O", "F5", "")
        system_fakes.use(self, desktop=types.SimpleNamespace(QT_KEY_NAMES={}))   # Windows
        self.assertEqual([key_field_text(key) for key in keys], list(keys))
        system_fakes.use(self, desktop=mac)
        for key in keys:
            field = QKeySequence(key_field_text(key)).toString(
                QKeySequence.SequenceFormat.PortableText)
            self.assertNotIn("Ctrl", field)
            self.assertEqual(key_field_text(field), key)
        command_d = key_field_text("Ctrl+D")     # Command+D typed into the field
        self.assertIn("can't be used", check_binding(command_d, "price_check", {}))


@unittest.skipIf(QApplication is None, "PySide6 not installed")
class SingleInstanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def test_second_copy_asks_the_first_to_show_and_exits(self):
        import subprocess
        from windhover.single_instance import SingleInstance
        with tempfile.TemporaryDirectory() as d:
            lock, name = Path(d) / "app.lock", f"PipeTest-{uuid.uuid4().hex}"
            first = SingleInstance(lock, name)
            shown = []
            first.activated.connect(lambda: shown.append(True))
            self.assertTrue(first.acquire())
            try:
                # The second copy is a real separate process, as when the user starts it again.
                second = subprocess.Popen(
                    [sys.executable, "-c", _SECOND_COPY, str(lock), name],
                    cwd=str(Path(tests.__file__).resolve().parents[1]),
                    env=os.environ | {"QT_QPA_PLATFORM": "offscreen"},
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                _wait_for(lambda: second.poll() is not None, 15)
                out, err = second.communicate()
                self.assertEqual(out.split(), ["acquired=False", "notified=True"], err)
                _wait_for(lambda: bool(shown), 2)
                self.assertEqual(shown, [True])
            finally:
                first.release()
            third = SingleInstance(lock, name)
            self.assertTrue(third.acquire())             # free again after the first quits
            third.release()

    def test_release_with_a_second_copys_connection_still_open_never_crashes(self):
        import subprocess
        result = subprocess.run(
            [sys.executable, "-c", _RELEASE_WITH_A_CONNECTION_OPEN, _SECOND_COPY],
            cwd=str(Path(tests.__file__).resolve().parents[1]),
            env=os.environ | {"QT_QPA_PLATFORM": "offscreen"},
            capture_output=True, text=True, timeout=60)
        self.assertEqual(result.stdout.split(), ["shown=True", "survived"],
                         f"exit {result.returncode}: {result.stderr[-800:]}")
        self.assertEqual(result.returncode, 0)

    def test_notify_gives_up_when_nobody_listens(self):
        from windhover.single_instance import SingleInstance
        with tempfile.TemporaryDirectory() as d:
            s = SingleInstance(Path(d) / "app.lock", f"PipeTest-{uuid.uuid4().hex}")
            self.assertFalse(s.notify_running(timeout_ms=400))


class RoutingTransport:
    """Answers trade search / fetch / exchange digest requests by URL (the exchange price
    and a search run on worker threads, so the order between them isn't fixed). Applies the
    real request guards and records every request."""

    def __init__(self, search=None, fetch=None, digest=None):
        self.answers = {"/api/trade2/search/": search, "/api/trade2/fetch/": fetch,
                        "/api/currency-exchange/": digest}
        self.requests = []

    def send(self, method, url, headers, body):
        from windhover.pricing.http import ALLOWED_HOSTS, check_request
        check_request(url, headers, ALLOWED_HOSTS)
        self.requests.append(url)
        for part, answer in self.answers.items():
            if part in url:
                if answer is None:
                    raise AssertionError(f"unexpected request: {url}")
                return answer
        raise AssertionError(f"unexpected request: {url}")

    def count(self, part):
        return sum(part in url for url in self.requests)


class LeagueGapTests(UiTestCase):
    """v0.25.0 (Part C of 2026-12-07): between Forbidden Rites' end (2026-12-08 08:00 UTC)
    and the 1.0 launch (2026-12-11 19:00 UTC) no dated league runs. Nothing crashes and
    nothing is searched for a league that isn't there; each place says so and points to
    Settings → League."""
    GAP = "2026-12-09 12:00:00"

    def at(self, utc):
        from datetime import datetime as real
        from unittest import mock
        from tests.test_leagues import local
        fixed = local(utc)

        class Clock(real):
            @classmethod
            def now(cls, tz=None):
                return fixed
        patcher = mock.patch("windhover.ui.app.datetime", Clock)
        patcher.start()
        self.addCleanup(patcher.stop)

    def app_in_gap(self, league):
        from windhover.config.settings import Settings
        s = Settings.load(self.settings_path)
        s.league = league
        s.save(self.settings_path)
        self.at(self.GAP)
        app = self.make_app()
        app._http = RoutingTransport()                    # any request fails the test
        return app

    def wait_jobs(self, app):
        for _ in range(50):
            for job in list(app._jobs):
                self.assertTrue(job.wait(10_000))
            self.qt.processEvents()
            if not app._jobs:
                return

    def check_everything_refuses(self, app, expected):
        app.refresh()
        self.assertIn(expected.split(":")[0], app._overlay_status())
        app.show_price_check(item_text("chaos"))          # an exchange item: priced on the press
        self.wait_jobs(app)
        self.assertIn(expected, app.price_window.view.exchange.message)
        app.show_price_check(item_text("rare_ring"))
        w = app.price_window
        w.search_button.click()
        self.wait_jobs(app)
        self.assertIn(expected, w.results.notice.text())
        self.assertIsNone(app.trade_url())                # Trade ↗ opens nothing
        app._hotkey_action_done("exchange", True)
        self.wait_jobs(app)
        self.assertIn(expected, app.exchange_window.message.text())
        self.assertEqual(app._http.requests, [])

    @tests.needs_item_names
    def test_no_league_chosen(self):
        app = self.app_in_gap("")
        self.assertIsNone(app.current_league())
        self.assertIsNone(app.tracker.league)             # runs are stored without one
        self.check_everything_refuses(app, "No league chosen")
        self.assertIn("pick it in Settings", app._overlay_status())

    @tests.needs_item_names
    def test_an_ended_league(self):
        app = self.app_in_gap("Forbidden Rites")
        self.assertEqual(app.tracker.league, "Forbidden Rites")   # the user's choice stands
        self.check_everything_refuses(app, "Forbidden Rites has ended")

    @tests.needs_item_names
    def test_a_league_picked_before_its_start(self):
        app = self.app_in_gap("Conquerors of Wraeclast")
        self.check_everything_refuses(app, "Conquerors of Wraeclast starts")

    def test_settings_say_no_league_is_chosen(self):
        app = self.app_in_gap("")
        app.open_main_window()
        page = app.main_window.settings_page
        app.main_window.show_page("Settings")
        page.refresh()
        page.show_section("League and price checks")
        self.assertEqual(page.league.itemText(0), "No league chosen")
        self.assertIsNone(page.league.itemData(0))
        self.assertTrue(page.league_problem.isVisibleTo(page))
        # the section list says so too, whichever section is shown
        self.assertEqual(page.section_buttons["League and price checks"].note, "Check the league")
        page._league_picked(0)                             # the placeholder isn't a league
        self.assertEqual(app.settings.league, "")
        index = page.league.findData("Standard")
        page._league_picked(index)
        self.assertEqual(self.saved().league, "Standard")
        self.assertFalse(page.league_problem.isVisibleTo(page))
        self.assertEqual(page.section_buttons["League and price checks"].note, "")

    def test_settings_offer_the_trade_sites_leagues(self):
        import json
        folder = self.settings_path.parent / "trade_data"
        folder.mkdir()
        (folder / "leagues.json").write_text(json.dumps({"result": [
            {"id": "Early Access Standard", "realm": "poe2"}, {"id": "Standard", "realm": "poe2"}]}),
            encoding="utf-8")
        app = self.app_in_gap("Standard")
        self.assertIn("Early Access Standard", app.league_choices())
        self.assertEqual(app.league_problem(), "")
        app.set_league("Hardcore")                        # not on the site's list
        self.assertIn("doesn't have Hardcore", app.league_problem())

    def test_runs_follow_the_dated_league_when_none_is_chosen(self):
        app = self.app_in_gap("")
        app.refresh()
        self.assertIsNone(app.tracker.league)
        self.at("2026-12-11 19:00:01")                    # the app keeps running into 1.0
        app.refresh()
        self.assertEqual(app.tracker.league, "Conquerors of Wraeclast")
        self.assertNotIn("league", app._overlay_status().lower())


class UnknownAreasSettingsTests(UiTestCase):
    """v0.25.4: Settings lists the areas no rule covers; Copy writes the list once."""

    def test_settings_show_the_list_and_copy_writes_it_once(self):
        from datetime import datetime
        from windhover.logparser import events as ev
        app = self.make_app()
        app.open_main_window()
        page = app.main_window.settings_page
        app.main_window.show_page("Settings")
        page.refresh()
        self.assertEqual(page.unknown_list.text(), "None so far.")
        self.assertFalse(page.copy_unknown.isEnabled())
        t = datetime(2026, 12, 11, 21, 30)
        app.unknown_areas.note(ev.AreaEntered(t, 0, "Kalguur_Vault_1", 81, 7))
        app.unknown_areas.note(ev.LoadingScreenFinished(t, 0, "The Kalguuran Vault", 3.0))
        page.refresh()
        self.assertIn("Kalguur_Vault_1 · The Kalguuran Vault · level 81", page.unknown_list.text())
        written = []
        page.write = lambda hwnd, text: written.append(text) or True
        page.copy_unknown.click()
        self.assertEqual(written, [app.unknown_areas.text()])
        self.assertEqual(page.unknown_message.text(), "Copied.")
        self.assertTrue((self.settings_path.parent / "unknown_areas.json").is_file())


class PriceResultsTests(UiTestCase):
    """Step 4: the exchange price on the key press, inline results on the Search click."""
    CX = "Metadata/Items/Currency/"
    REF = CX + "CurrencyModValues"   # Divine Orb

    def market(self, item, units, divines):
        return {"league": "Standard", "market_pair": [item, self.REF],
                "volume_traded": {item: units, self.REF: divines},
                "lowest_ratio": {item: units, self.REF: divines},
                "highest_ratio": {item: units, self.REF: divines}}

    def digest(self):
        # 1 div = 10 chaos = 400 exalted
        return {"next_change_id": 0, "markets": [
            self.market(self.CX + "CurrencyRerollRare", 100, 10),
            self.market(self.CX + "CurrencyAddModToRare", 400, 1)]}

    def app_with(self, transport):
        import shutil
        trade_data = self.settings_path.parent / "trade_data"
        trade_data.mkdir(exist_ok=True)
        shutil.copy(tests.FIXTURES / "pricing" / "trade_stats_subset.json",
                    trade_data / "stats.json")
        app = self.make_app()
        app._http = transport
        return app

    def wait_jobs(self, app):
        for _ in range(50):
            for job in list(app._jobs):
                self.assertTrue(job.wait(10_000))
            self.qt.processEvents()
            if not app._jobs:
                return
        self.fail("price jobs didn't finish")

    def texts(self, widget):
        from PySide6.QtWidgets import QLabel
        self.qt.processEvents()   # rows added to a shown layout appear on the next pass
        return [label.text() for label in widget.findChildren(QLabel) if label.isVisible()]

    @tests.needs_item_names
    def test_exchange_item_gets_its_price_on_the_press(self):
        from tests.pricing_fakes import ok
        transport = RoutingTransport(digest=ok(self.digest()))
        app = self.app_with(transport)
        app.show_price_check(item_text("chaos"))          # Chaos Orb, stack of 20
        self.wait_jobs(app)
        ex = app.price_window.view.exchange
        self.assertEqual((ex.unit_price, ex.stack_value), ("1 c", "2.0 div"))
        self.assertIn("100 traded in that hour", ex.detail)
        self.assertIn("2.0 div", self.texts(app.price_window))
        self.assertEqual(transport.count("/api/currency-exchange/"), 1)
        self.assertEqual(transport.count("/api/trade2/"), 0)   # never a trade search
        app.show_price_check(item_text("chaos"))          # the next press: from memory
        self.wait_jobs(app)
        self.assertEqual(len(transport.requests), 1)

    def test_unrecognised_text_is_listed_and_can_be_saved(self):
        """v0.25.4: an invented 'Map Depth: 80' line on a waystone is listed at the
        bottom with a note; "Save item text" writes the text this press already read (no
        clipboard read, nothing sent) and turns itself off."""
        from unittest import mock
        text = item_text("rare_t15_waystone").replace(
            "Revives Available: 0 (augmented)", "Revives Available: 0 (augmented)\nMap Depth: 80")
        transport = RoutingTransport()
        app = self.app_with(transport)
        app.unrecognised_dir = self.settings_path.parent / "unrecognised"
        app.show_price_check(item_text("rare_ring"))
        w = app.price_window
        self.assertFalse(w.unrecognised_box.isVisibleTo(w))
        app.show_price_check(text)
        self.assertTrue(w.unrecognised_box.isVisibleTo(w))
        texts = self.texts(w)
        self.assertIn("Not recognised", texts)   # capitals: the font role
        self.assertTrue(any(t.startswith("Map Depth: 80") for t in texts))
        with mock.patch("windhover.hotkeys.clipboard.read_text",
                        side_effect=AssertionError("no clipboard read")):
            w.save_text_button.click()
        saved = list(app.unrecognised_dir.glob("*.txt"))
        self.assertEqual(len(saved), 1)
        self.assertEqual(saved[0].read_text(encoding="utf-8"), text)
        self.assertFalse(w.save_text_button.isEnabled())
        self.assertIn(saved[0].name, w.saved_label.text())
        w.save_text_button.setEnabled(True)               # a second save: its own file
        w.save_text_button.click()
        self.assertEqual(len(list(app.unrecognised_dir.glob("*.txt"))), 2)
        self.assertEqual(transport.requests, [])
        app.show_price_check(item_text("rare_ring"))      # the next item: hidden again
        self.assertFalse(w.unrecognised_box.isVisibleTo(w))

    @tests.needs_item_names
    def test_a_league_without_exchange_data_says_so_and_keeps_the_exchange_link(self):
        """v0.25.2: no market at all in the latest hour and the one before: two downloads,
        then 'No exchange data for this league yet', Exchange ↗ still there."""
        from tests.pricing_fakes import ok
        transport = RoutingTransport(digest=ok({"next_change_id": 0, "markets": []}))
        app = self.app_with(transport)
        app.show_price_check(item_text("chaos"))
        self.wait_jobs(app)
        ex = app.price_window.view.exchange
        self.assertEqual(ex.message, "No exchange data for this league yet. "
                                     "Exchange ↗ opens the exchange page.")
        self.assertEqual(transport.count("/api/currency-exchange/"), 2)
        self.assertIsNotNone(app.trade_url())             # the league's exchange page
        app._hotkey_action_done("exchange", True)         # the exchange window: no download
        self.wait_jobs(app)
        self.assertEqual(app.exchange_window.message.text(), "No exchange data for this league yet.")
        self.assertEqual(transport.count("/api/currency-exchange/"), 2)

    @tests.needs_item_names
    def test_search_click_shows_converted_rows_and_the_estimate(self):
        from tests.pricing_fakes import fixture, ok
        transport = RoutingTransport(ok(fixture("trade_search.json")),
                                     ok(fixture("trade_fetch.json")), ok(self.digest()))
        app = self.app_with(transport)
        app.show_price_check(item_text("rare_ring"))
        self.assertEqual(transport.requests, [])          # nothing before the click
        w = app.price_window
        w.search_button.click()
        self.assertEqual(w.search_button.text(), "Searching…")
        self.assertFalse(w.search_button.isEnabled())
        self.wait_jobs(app)
        self.assertEqual((transport.count("/search/"), transport.count("/fetch/"),
                          transport.count("currency-exchange")), (1, 1, 1))
        self.assertEqual(w.results.matched.text(), "Matched: 37")
        self.assertIn("median 6.5 ex · 4 listings", w.results.estimate.text())
        self.assertTrue(w.search_button.isEnabled())
        self.assertTrue(w.results.has_results)
        texts = " ".join(self.texts(w.results))
        self.assertIn("2 ex", texts)
        self.assertNotIn("ExampleSeller", texts)          # never seller names
        # a filter change dims the results; nothing is searched again by itself
        next(iter(w.row_widgets.values())).box.click()
        self.assertEqual(w.results.placeholder.text(), "Filters changed: press Search to update.")
        self.qt.processEvents()
        self.assertEqual(len(transport.requests), 3)

    def test_a_search_with_room_still_brings_only_the_first_page(self):
        """1.0.2.7 (docs/ee2-trade-study.md): one search and one fetch, even when the limit
        has room; v0.77.0 to 1.0.2.6 the next 10 followed by themselves. The next page comes
        from the user's click on "Load 10 more"."""
        from tests.pricing_fakes import fixture, ok
        from tests.test_pricing_base import REAL_FETCH, REAL_SEARCH
        transport = RoutingTransport(ok(fixture("trade_search.json"), REAL_SEARCH),
                                     ok(fixture("trade_fetch.json"), REAL_FETCH),
                                     ok(self.digest()))
        app = self.app_with(transport)
        app.show_price_check(item_text("rare_ring"))
        w = app.price_window
        w.search_button.click()
        self.wait_jobs(app)
        self.qt.processEvents()
        self.assertEqual((transport.count("/search/"), transport.count("/fetch/")), (1, 1))
        self.assertEqual(len(w.results.result_rows), 5)    # 5 per page in the fixture
        self.assertTrue(w.results.more_available)
        # 1.0.2.10: only what a click loads (the fixture's search has 12 ids, 10 fetched)
        self.assertEqual(w.results.more_button.text(), "Load 2 more")
        w.results.more_button.click()                      # the user's click
        self.wait_jobs(app)
        self.assertEqual(transport.count("/fetch/"), 2)
        self.assertTrue(any("/fetch/a11,a12?" in u for u in transport.requests))
        self.assertEqual(len(w.results.result_rows), 10)
        self.assertFalse(w.results.more_available)         # all 12 ids fetched
        self.assertIn("only the first 12 of 37", w.results.more_line.text())

    @tests.needs_item_names
    def test_without_room_the_rest_waits_for_the_users_click(self):
        """Nothing more is sent until the user clicks "Load 10 more" at the end of the list
        (v0.79.16; a scroll to the end before; since 1.0.2.7 also when the limit has room)."""
        from tests.pricing_fakes import fixture, ok
        transport = RoutingTransport(ok(fixture("trade_search.json")),
                                     ok(fixture("trade_fetch.json")), ok(self.digest()))
        app = self.app_with(transport)
        app.show_price_check(item_text("rare_ring"))
        w = app.price_window
        w.search_button.click()
        self.wait_jobs(app)
        self.assertEqual(transport.count("/fetch/"), 1)
        self.assertTrue(w.results.more_available)
        # 1.0.4.2: the fixture's fetch brought 5 of the 10 ids asked (a `gone`, a `null`,
        # three left out): said in one line, so the numbers add up
        self.assertEqual(w.results.more_line.text(), "Showing 5 of 37. 5 listings were sold "
                                                     "or taken down before they loaded.")
        self.assertEqual(w.results.more_button.text(), "Load 2 more")
        self.assertTrue(w.results.more_button.isVisibleTo(w))
        self.qt.processEvents()
        self.assertEqual(transport.count("/fetch/"), 1)   # nothing by itself
        w.results.more_button.click()                     # the user's click
        self.wait_jobs(app)
        self.assertEqual(transport.count("/fetch/"), 2)
        self.assertEqual(len(w.results.result_rows), 10)
        self.assertIn("median", w.results.estimate.text())
        w.results._want_more()                            # nothing left: nothing sent
        self.wait_jobs(app)
        self.assertEqual(transport.count("/fetch/"), 2)

    def rune_search(self, entries, unticked=True):
        """The app after a Search from a made-up pair of gloves (Armour 255 without its rune,
        min 229) that brought `entries`."""
        from tests.pricing_fakes import ok
        from tests.test_without_runes import GAUNTLETS
        ids = [e["id"] for e in entries]
        transport = RoutingTransport(ok({"id": "Ab3dEf9Gh", "complete": True, "result": ids,
                                         "total": len(ids)}),
                                     ok({"result": entries[:10]}), ok(self.digest()))
        app = self.app_with(transport)
        app.show_price_check(GAUNTLETS)
        if unticked:
            app.price_window.runes_switch.click()
        app.price_window.search_button.click()
        self.wait_jobs(app)
        self.qt.processEvents()
        return app, app.price_window.results, transport

    def rune_entries(self):
        from tests.test_rune_listings import plain, strong, weak
        return ([weak(f"w{i}", 1) for i in range(3)] + [strong(f"s{i}", 5) for i in range(3)]
                + [plain(f"p{i}", 6 + i) for i in range(4)] + [weak("w9", 2), plain("p9", 9)])

    @tests.needs_item_names
    def test_listings_only_with_their_rune(self):   # 1.0.15.36
        app, results, transport = self.rune_search(self.rune_entries())
        self.assertIn("7 of 10 listings, 3 only with their rune", results.estimate.text())
        self.assertEqual(results.panel.big.text(), "≈ 6 c")       # not 5, with them
        self.assertEqual(results.panel.dots.values[0], 0.5)        # 5 c: nor on the strip
        cheap = results.row_widgets()[0]
        self.assertIn("with rune", cheap.labels[0].text())
        colours = [row.labels[1].palette().color(row.labels[1].foregroundRole()).name()
                   for row in (cheap, results.row_widgets()[3])]
        self.assertEqual(colours[0], app.price_window.window_theme.help)   # dimmed
        self.assertNotEqual(colours[0], colours[1])
        self.assertTrue(cheap.isEnabled())                         # still opens and compares
        self.assertIn("Armour: 224 without runes, 251 with them (min 229)",
                      results.tooltip._footer(cheap))
        normal = results.row_widgets()[3]
        self.assertNotIn("with rune", normal.labels[0].text())
        self.assertNotIn("rune", results.tooltip._footer(normal))
        self.assertEqual(transport.count("/fetch/"), 1)            # nothing more by itself
        transport.answers["/api/trade2/fetch/"] = self.fetch(self.rune_entries()[10:])
        results.more_button.click()                                # "Load 2 more"
        self.wait_jobs(app)
        self.assertEqual(sum(bool(r.with_rune) for r in results.result_rows), 4)
        self.assertIn("8 of 12 listings, 4 only with their rune", results.estimate.text())
        self.assertEqual(transport.count("/fetch/"), 2)

    def fetch(self, entries):
        from tests.pricing_fakes import ok
        return ok({"result": entries})

    def test_all_listings_only_with_their_rune(self):   # 1.0.15.36
        app, results, transport = self.rune_search(self.rune_entries()[:3])
        self.assertEqual(results.estimate.text(), "No estimate: 0 of 3 listings, 3 only with "
                                                  "their rune · few listings")
        self.assertFalse(results.panel.big.isVisibleTo(results))
        self.assertEqual(len(results.row_widgets()), 3)
        self.assertEqual((transport.count("/search/"), transport.count("/fetch/")), (1, 1))

    @tests.needs_item_names
    def test_with_the_runes_switch_on_every_listing_counts(self):   # 1.0.15.36
        _, results, _ = self.rune_search(self.rune_entries(), unticked=False)
        self.assertFalse(any(r.with_rune for r in results.result_rows))
        self.assertIn("10 listings", results.estimate.text())
        self.assertNotIn("rune", results.estimate.text())

    def test_missing_listings_are_said_under_the_list(self):
        """1.0.4.2 (the maintainer's screenshot: "Showing 8 of 246" after a fetch of 10):
        the ids that brought no listing are said in one calm line, the count follows Load
        more, and a full answer says nothing extra."""
        from tests.pricing_fakes import fixture, ok
        from windhover.ui.result_view import missing_note
        self.assertEqual(missing_note(0), "")
        self.assertEqual(missing_note(1), "1 listing was sold or taken down before it loaded.")
        self.assertEqual(missing_note(2),
                         "2 listings were sold or taken down before they loaded.")
        page = fixture("trade_fetch.json")
        entry = page["result"][0]
        ten = {"result": [dict(entry, id=f"a{n}") for n in range(1, 9)] + [None, None]}
        last = {"result": [None, dict(entry, id="a12")]}
        transport = RoutingTransport(ok(fixture("trade_search.json")), ok(ten),
                                     ok(self.digest()))
        app = self.app_with(transport)
        app.show_price_check(item_text("rare_ring"))
        w = app.price_window
        w.search_button.click()
        self.wait_jobs(app)
        self.assertEqual(len(w.results.result_rows), 8)
        self.assertEqual(w.results.more_line.text(), "Showing 8 of 37. 2 listings were sold "
                                                     "or taken down before they loaded.")
        self.assertEqual(w.results.more_button.text(), "Load 2 more")   # a11, a12
        transport.answers["/api/trade2/fetch/"] = ok(last)   # a11 sold meanwhile
        w.results.more_button.click()
        self.wait_jobs(app)
        self.assertTrue(any("/fetch/a11,a12?" in u for u in transport.requests))
        self.assertEqual(len(w.results.result_rows), 9)
        self.assertEqual(w.results.more_line.text(),
                         "Showing 9: the trade site sends only the first 12 of 37. Narrow "
                         "the search for the rest. 3 listings were sold or taken down "
                         "before they loaded.")

    def test_more_never_loads_for_changed_filters_or_another_item(self):
        from tests.pricing_fakes import fixture, ok
        transport = RoutingTransport(ok(fixture("trade_search.json")),
                                     ok(fixture("trade_fetch.json")), ok(self.digest()))
        app = self.app_with(transport)
        app.show_price_check(item_text("rare_ring"))
        w = app.price_window
        w.search_button.click()
        self.wait_jobs(app)
        next(iter(w.row_widgets.values())).box.click()     # filters changed
        self.assertFalse(w.results.more_available)
        w.results._want_more()
        app.show_price_check(item_text("rare_helmet"))      # another item
        self.assertFalse(app.load_more_listings())
        self.wait_jobs(app)
        self.assertEqual(transport.count("/fetch/"), 1)

    def test_a_rate_limit_while_loading_more_is_shown_not_retried(self):
        from tests.pricing_fakes import fixture, ok
        from tests.test_pricing_base import REAL_FETCH
        limited = ok({"error": {"code": 3}}, dict(REAL_FETCH, **{"Retry-After": "60"}),
                     status=429)
        transport = RoutingTransport(ok(fixture("trade_search.json")),
                                     ok(fixture("trade_fetch.json")), ok(self.digest()))
        app = self.app_with(transport)
        app.show_price_check(item_text("rare_ring"))
        w = app.price_window
        w.search_button.click()
        self.wait_jobs(app)
        transport.answers["/api/trade2/fetch/"] = limited
        w.results._want_more()
        self.wait_jobs(app)
        self.assertEqual(transport.count("/fetch/"), 2)
        # 1.0.2.4: the label under Search says why; the line just counts, no button
        self.assertIn("will wait 1 minute", w.budget.text())
        self.assertNotIn("Couldn't load more", w.results.more_line.text())
        self.assertFalse(w.results.more_available)
        w.results._want_more()                             # the user tries again at once
        self.assertFalse(app.load_more_listings())
        self.wait_jobs(app)
        self.assertEqual(transport.count("/fetch/"), 2)    # refused here, nothing sent

    def test_an_item_nobody_knows_is_never_searched_as_anything(self):
        """Review finding H: a new item of a class and base in none of the lists, with
        nothing ticked, was searched as "any item": the cheapest listings of anything looked
        like its price."""
        import json
        from unittest import mock
        from tests.pricing_fakes import fixture, ok
        from windhover.items import parse_item
        app = self.app_with(RoutingTransport(ok(fixture("trade_search.json")),
                                             ok(fixture("trade_fetch.json")), ok(self.digest())))
        (self.settings_path.parent / "trade_data" / "items.json").write_text(json.dumps(
            {"result": [{"id": "accessory", "label": "Accessories",
                         "entries": [{"type": "Topaz Ring"}]}]}), encoding="utf-8")
        text = item_text("rare_ring")
        base = parse_item(text).base_type
        unknown = text.replace("Item Class: Rings", "Item Class: Harpoons").replace(
            base, "Barbed Harpoon")
        app.show_price_check(unknown)
        w = app.price_window
        self.assertTrue(w.view.base_unknown)
        for widget in w.row_widgets.values():
            if widget.box.isChecked():
                widget.box.click()
        self.assertFalse(any(r.enabled for r in w.view.rows))
        sent = len(app._http.requests)
        w.search_button.click()
        self.assertIsNone(app._search_job)
        self.assertEqual(len(app._http.requests), sent)
        self.assertIn("doesn't know this item yet", w.results.notice.text())
        self.assertIn("update-trade", w.results.notice.text())
        with mock.patch("PySide6.QtGui.QDesktopServices.openUrl") as opened:
            w.results.show_notice("")
            app.open_trade()                       # Trade ↗: the same search in the browser
        opened.assert_not_called()
        self.assertIn("doesn't know this item yet", w.results.notice.text())
        next(x for x in w.row_widgets.values() if x.row.searchable).box.click()
        w.search_button.click()                    # a ticked mod: searched as before
        self.assertIsNotNone(app._search_job)
        self.assertEqual(w.results.notice.text(), "")
        self.wait_jobs(app)

    def _changed_meanwhile(self, more: bool):
        """A search (or "Load 10 more" after one) during which the first row is unticked."""
        from tests.pricing_fakes import fixture, ok
        search = fixture("trade_search.json")
        search["result"] = [f"{i:064x}" for i in range(1, 31)]   # more to load
        transport = RoutingTransport(ok(search), ok(fixture("trade_fetch.json")),
                                     ok(self.digest()))
        app = self.app_with(transport)
        app.show_price_check(item_text("rare_ring"))
        w = app.price_window
        w.search_button.click()
        if more:
            self.wait_jobs(app)
            self.assertTrue(app.load_more_listings())
        next(iter(w.row_widgets.values())).box.click()
        self.wait_jobs(app)
        return app, w, transport

    def test_a_filter_changed_while_searching_dims_the_results(self):
        """Review finding PC-3: the old filters' listings and estimate looked current."""
        self._check_dimmed(*self._changed_meanwhile(more=False))

    def test_a_filter_changed_while_loading_more_dims_the_results(self):
        self._check_dimmed(*self._changed_meanwhile(more=True))

    def _check_dimmed(self, app, w, transport):
        r = w.results
        self.assertTrue(r.row_widgets())
        self.assertFalse(any(x.isEnabled() for x in r.row_widgets()))
        self.assertFalse(r.panel.isEnabled())
        self.assertEqual(r.placeholder.text(), "Filters changed: press Search to update.")
        self.assertFalse(r.more_available)      # the next ten would be the old search's
        self.assertTrue(w.search_button.isEnabled())
        sent = len(transport.requests)
        w.search_button.click()                 # one more press: the new filters
        self.wait_jobs(app)
        self.assertGreater(len(transport.requests), sent)
        self.assertTrue(all(x.isEnabled() for x in r.row_widgets()))

    def test_a_filter_changed_and_put_back_while_searching_leaves_the_results(self):
        from tests.pricing_fakes import fixture, ok
        app = self.app_with(RoutingTransport(ok(fixture("trade_search.json")),
                                             ok(fixture("trade_fetch.json")), ok(self.digest())))
        app.show_price_check(item_text("rare_ring"))
        w = app.price_window
        w.search_button.click()
        box = next(iter(w.row_widgets.values())).box
        box.click()
        box.click()
        self.wait_jobs(app)
        self.assertTrue(all(x.isEnabled() for x in w.results.row_widgets()))
        self.assertTrue(w.results.panel.isEnabled())

    def test_the_reason_nothing_more_came_is_shown_as_it_is(self):
        """Review finding L: the error's own words stood unescaped in a line read as HTML, so
        "<x>" vanished, and could take the "Try again" link with it."""
        from PySide6.QtGui import QTextDocumentFragment
        from tests.pricing_fakes import fixture, ok
        transport = RoutingTransport(ok(fixture("trade_search.json")),
                                     ok(fixture("trade_fetch.json")), ok(self.digest()))
        app = self.app_with(transport)
        app.show_price_check(item_text("rare_ring"))
        w = app.price_window
        w.search_button.click()
        self.wait_jobs(app)
        app._more_state("Couldn't load more: KeyError('<a href=x>') & <b>more")
        line = w.results.more_line.text()
        self.assertEqual(QTextDocumentFragment.fromHtml(line).toPlainText(),
                         "Couldn't load more: KeyError('<a href=x>') & <b>more Try again")
        self.assertIn(" <a href='more'>Try again</a>", line)

    def test_rows_are_shown_cheapest_first_by_our_rates(self):
        """v0.77.1: the fixture's site order is ~2 ex, 3 ex, 10 ex, 1 div, no price; with the
        test digest's rates the rows are shown by their converted price, the row without a
        price last; the Price head says how they are sorted."""
        from tests.pricing_fakes import fixture, ok
        from windhover import APP_NAME
        transport = RoutingTransport(ok(fixture("trade_search.json")),
                                     ok(fixture("trade_fetch.json")), ok(self.digest()))
        app = self.app_with(transport)
        app.show_price_check(item_text("rare_ring"))
        w = app.price_window
        w.search_button.click()
        self.wait_jobs(app)
        shown = [widget.row for widget in w.results.row_widgets()]
        known = [r.primary for r in shown if r.primary is not None]
        self.assertEqual(known, sorted(known))
        self.assertIsNone(shown[-1].primary)
        self.assertEqual(shown[-1].price, "no price")
        self.assertEqual(w.results.price_head.toolTip(),
                         f"Sorted by {APP_NAME}'s exchange rates; the trade site may order "
                         "them differently.")
        self.assertEqual(w.results.shown_listings(), [r.listing for r in shown])

    def test_only_the_load_more_button_asks_for_more_and_the_list_stays_put(self):
        """v0.79.16 (the first-install test): a scroll to the end never asks for more (new
        cheaper listings sort in above, so the end was never reached); the button at the
        end of the list does, once until the app offers it again; appended rows keep the
        scroll position."""
        from PySide6.QtWidgets import QAbstractSlider
        from windhover.ui.price_window import ResultsPanel
        from windhover.ui.result_view import ResultRow
        from windhover.pricing.trade import Listing
        panel = ResultsPanel()
        def listing(i):
            return Listing(f"x{i}", 1, "exalted", "~b/o", None, True, False, True, "", "Ring",
                           80, None, False)
        panel.show_results(300, [ResultRow("5 ex", "80", "now", listing(i), primary=5.0)
                                 for i in range(30)])
        panel.set_more("Showing 30 of 300", True, "Load 10 more")
        panel.list.setFixedHeight(80)
        panel.resize(400, 300)
        panel.show()
        self.qt.processEvents()
        wanted = []
        panel.more_wanted.connect(lambda: wanted.append(1))
        bar = panel.list.verticalScrollBar()
        self.assertGreater(bar.maximum(), 0)
        bar.triggerAction(QAbstractSlider.SliderAction.SliderToMaximum)   # the user's scroll
        self.assertEqual(wanted, [])
        self.assertTrue(panel.more_button.isVisibleTo(panel))
        self.assertEqual(panel.more_button.text(), "Load 10 more")
        self.assertIs(panel.more_bar.parentWidget(), panel.list_body)   # at the list's end
        rows_end = max(w.geometry().bottom() for w in panel.row_widgets())
        self.assertGreater(panel.more_bar.geometry().top(), rows_end)
        self.assertGreater(panel.list_height(), 30 * panel.row_widgets()[0].height())
        panel.more_button.click()
        self.assertEqual(wanted, [1])
        panel.more_button.click()                          # once until offered again
        self.assertEqual(wanted, [1])
        bar.setValue(bar.maximum() // 2)
        where = bar.value()
        cheaper = [listing(100 + i) for i in range(10)]
        panel.append_results([ResultRow("1 ex", "80", "now", c, primary=1.0) for c in cheaper])
        self.qt.processEvents()
        self.assertEqual(len(panel.row_widgets()), 40)
        self.assertIn(panel.row_widgets()[0].row.listing, cheaper)   # sorted in above
        self.assertEqual(bar.value(), where)               # the list stays where it was
        panel.set_more("All 40 listings shown", False)
        self.assertFalse(panel.more_button.isVisibleTo(panel))
        panel.hide()
        panel.deleteLater()

    def test_one_trade_job_at_a_time_across_the_app(self):
        # v0.48.3 (review R-2): while Find upgrades searches, the price window's Search and
        # Update trade data say a search is running and send nothing; and the other way round
        from tests.pricing_fakes import fixture, ok
        transport = RoutingTransport(ok(fixture("trade_search.json")),
                                     ok(fixture("trade_fetch.json")), digest=ok(self.digest()))
        app = self.app_with(transport)
        app.show_price_check(item_text("rare_ring"))
        w = app.price_window
        service = app.upgrade_service()
        service.search_job = object()                      # an upgrade search running
        w.search_button.click()
        self.assertEqual(w.results.notice.text(),
                         "A Find upgrades search is running: try again when it has finished.")
        self.assertIsNone(app._search_job)
        self.assertIn("Find upgrades search is running", app.start_trade_data_update())
        self.assertFalse(app.trade_data_task.running)
        self.assertEqual(transport.requests, [])          # nothing was sent
        service.search_job = None
        w.search_button.click()                            # free again: this one runs
        self.assertIsNotNone(app._search_job)
        failed = []
        self.assertFalse(service.search(None, lambda t: None, lambda r: None, failed.append))
        self.assertEqual(failed, ["A price check search is running: try again when it has "
                                  "finished."])
        self.assertIn("price check search is running", app.start_trade_data_update())
        self.wait_jobs(app)
        self.assertEqual(transport.count("/search/"), 1)

    def test_rate_limited_search_shows_the_notice_and_is_not_retried(self):
        from tests.pricing_fakes import ok
        from tests.test_pricing_base import REAL_SEARCH
        limited = ok({"error": {"code": 3, "message": "Rate limit exceeded"}},
                     dict(REAL_SEARCH, **{"Retry-After": "60", "x-rate-limit-ip-state":
                                          "6:10:60,6:60:0,6:300:0,6:21600:0"}), status=429)
        transport = RoutingTransport(search=limited)
        app = self.app_with(transport)
        app.show_price_check(item_text("rare_ring"))
        w = app.price_window
        w.search_button.click()
        self.wait_jobs(app)
        # 1.0.2.4: one message (the label under Search) and one countdown (the button)
        self.assertIn("will wait 1 minute before searching again", w.budget.text())
        self.assertEqual(w.budget.property("level"), "red")
        self.assertEqual(w.results.notice.text(), "")
        self.assertEqual(w.results.placeholder.text(), "")   # not "try again" yet
        self.assertFalse(w.search_button.isEnabled())
        self.assertRegex(w.search_button.text(), r"^Wait (1:00|5\d s)$")
        self.assertEqual(transport.count("/search/"), 1)
        w.search_button.click()                            # pressed again at once: disabled
        app.run_search()                                   # and even if it were called
        self.wait_jobs(app)
        self.assertEqual(transport.count("/search/"), 1)  # nothing sent
        log = (self.settings_path.parent / "trade_rate_limits.log").read_text(encoding="utf-8")
        self.assertIn('"retry-after":"60"', log)       # the headers are kept for checking
        self.assertIn('"by":"price check: Search"', log)   # what sent it (1.0.2.5)
        # the block ends: Search is back, and only now "Press Search to try again."
        self.end_block(app, 61)
        self.assertTrue(w.search_button.isEnabled())
        self.assertEqual(w.search_button.text(), "Search")
        self.assertEqual(w.results.placeholder.text(), "Press Search to try again.")
        # 1.0.7.1 Standard: the fullest published limit (the server's 6)
        self.assertEqual(w.budget.text(), "6 of 30 searches in 5 min")
        app.set_trade_pacing("careful")   # 1.0.2.8: Careful's 10-minute count
        self.assertEqual(w.budget.text(), "1 of 30 requests in 10 min")
        self.assertEqual(w.budget.property("level"), "neutral")
        self.assertEqual(transport.count("/search/"), 1)  # nothing sent by itself

    @staticmethod
    def end_block(app, seconds):
        """Moves the trade limiter's clock past a block set on the real monotonic clock
        and runs what the 1 s timer does."""
        import time
        limiter, _ = app.trade_limiter()
        limiter._clock = lambda: time.monotonic() + seconds
        app.update_budget()

    def test_the_friends_429_one_message_one_countdown(self):
        """1.0.2.4, the friend's screen of 2026-12-17: a 429 without rate-limit headers and a
        600 s block showed "next search in 585 s" in the label and "no search is sent for
        597 s" below it, the latter frozen. Now one calm message without numbers, the
        countdown on the disabled button only, and it moves. 1.0.7.1: on Trade pacing:
        Standard (the default) the message ends with the hint to try Careful."""
        import re
        import time
        from tests.pricing_fakes import ok
        from windhover.ui.result_view import block_text
        limited = ok({"error": {"code": 3, "message": "Rate limit exceeded"}},
                     {"Retry-After": "600"}, status=429)
        transport = RoutingTransport(search=limited)
        app = self.app_with(transport)
        app.show_price_check(item_text("rare_ring"))
        w = app.price_window
        w.search_button.click()
        self.wait_jobs(app)
        self.assertEqual(w.budget.text(), block_text(600, True))
        self.assertIn("Other trade tools running at the same time share this limit.",
                      w.budget.text())
        shown = " ".join(t for t in (w.budget.text(), w.results.notice.text(),
                                     w.results.placeholder.text()) if t)
        self.assertIsNone(re.search(r"\d+ ?s\b|\d+:\d\d", shown))   # no other countdown
        self.assertRegex(w.search_button.text(), r"^Wait (10:00|9:5\d)$")
        limiter, _ = app.trade_limiter()
        limiter._clock = lambda: time.monotonic() + 15
        app.update_budget()                                  # the 1 s timer
        self.assertRegex(w.search_button.text(), r"^Wait 9:4\d$")
        self.assertEqual(w.budget.text(), block_text(600, True))  # the message stays the same
        self.assertTrue(app._pace_timer.isActive())
        # another price check during the block: the same message, Search disabled
        app.show_price_check(item_text("rare_helmet"))
        self.assertEqual(w.budget.text(), block_text(600, True))
        self.assertFalse(w.search_button.isEnabled())
        app.run_search()
        self.wait_jobs(app)
        self.assertEqual(transport.count("/search/"), 1)
        # closed and reopened during the block: the same
        w.close_window()
        self.assertFalse(app._pace_timer.isActive())
        app.show_price_check(item_text("rare_ring"))
        self.assertFalse(w.search_button.isEnabled())
        self.assertEqual(transport.count("/search/"), 1)
        # no "try again" under an item that was never refused
        self.end_block(app, 601)
        self.assertTrue(w.search_button.isEnabled())
        self.assertEqual(w.results.placeholder.text(), "")

    def test_the_servers_count_holds_search_with_the_calm_countdown(self):
        """1.0.2.6: the search answer said 4 of 5 in 10 s (other programs on the connection
        search too): Search is disabled with its countdown, the label says why without a
        number, and nothing is sent until the window is taken to have cleared."""
        import re
        from tests.test_pricing_base import REAL_SEARCH
        from windhover.ui.result_view import PAUSE_TEXT
        transport = RoutingTransport()
        app = self.app_with(transport)
        app.show_price_check(item_text("rare_ring"))
        w = app.price_window
        limiter, _ = app.trade_limiter()
        limiter.update("search", 200, dict(REAL_SEARCH, **{
            "x-rate-limit-ip-state": "4:10:0,5:60:0,9:300:0,57:21600:0"}))
        app.update_budget()
        self.assertEqual(w.budget.text(), PAUSE_TEXT)
        self.assertIn("Other trade tools running at the same time share this limit.",
                      w.budget.text())
        self.assertIsNone(re.search(r"\d", w.budget.text()))
        self.assertFalse(w.search_button.isEnabled())
        self.assertRegex(w.search_button.text(), r"^Wait (10|11) s$")
        self.assertTrue(app._pace_timer.isActive())
        app.run_search()
        self.wait_jobs(app)
        self.assertEqual(transport.requests, [])
        self.end_block(app, 12)                         # the window is taken to be clear
        self.assertTrue(w.search_button.isEnabled())
        self.assertEqual(w.search_button.text(), "Search")
        self.assertEqual(transport.requests, [])        # nothing by itself

    def test_the_10_minute_window_spaces_searches_with_the_calm_countdown(self):
        """1.0.2.8: 27 trade requests in the last 10 minutes, the last 5 s ago: Search waits
        40 s after our last request (30 per 10 min at most), disabled with its countdown;
        the label says why and shows the count; nothing is sent until the wait is over."""
        import time
        from windhover.ui.result_view import SPACING_TEXT
        transport = RoutingTransport()
        app = self.app_with(transport)
        app.set_trade_pacing("careful")   # 1.0.7.1: 1.0.7's pacing
        app.show_price_check(item_text("rare_ring"))
        w = app.price_window
        limiter, _ = app.trade_limiter()
        now = time.monotonic()
        limiter._all.extend(now - 395 + i * 15 for i in range(27))   # the last 5 s ago
        app.update_budget()
        self.assertEqual(w.budget.text(), SPACING_TEXT + " 27 of 30 requests in 10 min.")
        self.assertEqual(w.budget.property("level"), "amber")
        self.assertFalse(w.search_button.isEnabled())
        self.assertRegex(w.search_button.text(), r"^Wait 3[45] s$")
        self.assertTrue(app._pace_timer.isActive())
        app.run_search()
        self.wait_jobs(app)
        self.assertEqual(transport.requests, [])
        self.end_block(app, 36)                         # 40 s after the last request
        self.assertTrue(w.search_button.isEnabled())
        self.assertEqual(w.search_button.text(), "Search")
        self.assertEqual(w.budget.text(), "27 of 30 requests in 10 min")
        self.assertEqual(w.budget.property("level"), "amber")
        self.assertEqual(transport.requests, [])        # nothing by itself

    def test_the_10_minute_count_in_the_budget_line_and_the_cap(self):
        """1.0.2.8: the count shows from the first request; at 30, "Load N more" leaves and
        Search waits until the oldest request is 10 minutes old; a refusal names the
        spacing, not the server's count."""
        import time
        from tests.pricing_fakes import fixture, ok
        from windhover.pricing.ratelimit import RateLimited
        from windhover.ui.result_view import SPACING_TEXT
        transport = RoutingTransport(ok(fixture("trade_search.json")),
                                     ok(fixture("trade_fetch.json")), ok(self.digest()))
        app = self.app_with(transport)
        app.set_trade_pacing("careful")   # 1.0.7.1: 1.0.7's pacing
        app.show_price_check(item_text("rare_ring"))
        w = app.price_window
        w.search_button.click()
        self.wait_jobs(app)
        self.assertEqual(w.budget.text(), "1 of 2 searches in 5 s")   # the busier rule
        self.end_block(app, 6)                          # that rule's 5 s are over
        self.assertEqual(w.budget.text(), "2 of 30 requests in 10 min")   # search + fetch
        self.assertEqual(w.budget.property("level"), "neutral")
        self.assertTrue(w.results.more_available)
        limiter, _ = app.trade_limiter()
        now = limiter._clock()
        limiter._all.extendleft(now - 500 + i * 10 for i in range(28))  # 30 in all
        limiter._all = type(limiter._all)(sorted(limiter._all))
        app.update_budget()
        self.assertEqual(w.budget.text(), SPACING_TEXT + " 30 of 30 requests in 10 min.")
        self.assertFalse(w.search_button.isEnabled())
        self.assertRegex(w.search_button.text(), r"^Wait 1:5\d$")   # the oldest two leave (2 requests)
        self.assertFalse(w.results.more_available)      # no Load more at the cap
        self.assertFalse(app.load_more_listings())
        self.wait_jobs(app)
        self.assertEqual((transport.count("/search/"), transport.count("/fetch/")), (1, 1))
        # a Search refused by the window (e.g. Find upgrades' or a loot search's notice)
        text = app._problem_text(RateLimited(35, restricted=False, hold="spaced"))
        self.assertTrue(text.startswith(SPACING_TEXT + " Nothing was sent"), text)

    def test_other_tools_requests_show_in_the_budget_line(self):
        """1.0.2.9: a Search's answer shows 16 searches from elsewhere on the connection
        (the 6-hour count rose by 17 since our last search, the 300 s count holds them):
        the label counts them and says how many came from other tools; Search is spaced."""
        import time
        from tests.pricing_fakes import fixture, ok
        from tests.test_pricing_base import REAL_FETCH, REAL_SEARCH
        from windhover.ui.result_view import SPACING_TEXT
        search = ok(fixture("trade_search.json"), dict(REAL_SEARCH, **{
            "x-rate-limit-ip-state": "1:10:0,1:60:0,18:300:0,57:21600:0"}))
        fetch = ok(fixture("trade_fetch.json"), dict(REAL_FETCH, **{
            "x-rate-limit-ip-state": "1:4:0,1:12:0,2:300:0,91:21600:0"}))
        transport = RoutingTransport(search, fetch, ok(self.digest()))
        app = self.app_with(transport)
        app.set_trade_pacing("careful")   # 1.0.7.1: 1.0.7's pacing
        limiter, _ = app.trade_limiter()
        now = time.monotonic()
        for kind, at, long_count in (("search", now - 120, 40), ("fetch", now - 119.5, 90)):
            limiter._all.append(at)            # our Search two minutes ago and its answer
            limiter._bucket(kind).own.append(at)
            limiter._bucket(kind).long_seen = (long_count, at)
        for i in range(6):                     # and a few more requests of ours
            limiter._all.append(now - 100 + i)
        limiter._all = type(limiter._all)(sorted(limiter._all))
        app.show_price_check(item_text("rare_ring"))
        w = app.price_window
        w.search_button.click()
        self.wait_jobs(app)
        self.assertEqual(limiter.window_usage().others, 16)
        self.assertEqual(w.budget.text(), SPACING_TEXT + " 26 of 30 requests in 10 min (16 "
                                                         "from other tools).")
        self.assertEqual(w.budget.property("level"), "amber")
        self.assertFalse(w.search_button.isEnabled())
        self.assertRegex(w.search_button.text(), r"^Wait (39|40) s$")

    def test_another_hosts_limit_keeps_its_own_notice(self):
        """1.0.2.4: only the trade site's block moves the message to the label; a short
        wait refused by another limiter (e.g. the exchange host's) still says why at once."""
        from windhover.pricing.ratelimit import RateLimited
        app = self.app_with(RoutingTransport())
        app.show_price_check(item_text("rare_ring"))
        w = app.price_window
        app._search_failed(app._price_generation, RateLimited(3, restricted=False))
        self.assertIn("nearly used up", w.results.notice.text())   # 1.0.2.6 wording
        self.assertEqual(w.results.placeholder.text(), "Press Search to try again.")
        self.assertTrue(w.search_button.isEnabled())

    def test_load_more_sends_nothing_during_a_block(self):
        """1.0.2.4: a search's block also holds "Load N more": the button leaves and a
        click sends nothing; it comes back when the block is over."""
        from tests.pricing_fakes import fixture, ok
        transport = RoutingTransport(ok(fixture("trade_search.json")),
                                     ok(fixture("trade_fetch.json")), ok(self.digest()))
        app = self.app_with(transport)
        app.show_price_check(item_text("rare_ring"))
        w = app.price_window
        w.search_button.click()
        self.wait_jobs(app)
        self.assertTrue(w.results.more_available)
        limiter, _ = app.trade_limiter()
        limiter.update("search", 429, {"retry-after": "300"})   # e.g. another tool's 429
        app.update_budget()
        self.assertFalse(w.results.more_available)
        self.assertFalse(w.results.more_button.isVisibleTo(w))
        self.assertFalse(app.load_more_listings())
        w.results._want_more()
        self.wait_jobs(app)
        self.assertEqual(transport.count("/fetch/"), 1)
        self.assertEqual(len(w.results.result_rows), 5)     # the listings stay
        self.end_block(app, 301)
        self.assertTrue(w.results.more_available)
        self.assertEqual(transport.count("/fetch/"), 1)     # nothing by itself

    def test_a_429_without_rate_limit_headers_says_so(self):
        """v0.22.1: the refusal of 2026-12-07 (no X-Rate-Limit headers, Retry-After 600)."""
        from tests.pricing_fakes import ok
        limited = ok({"error": {"code": 3, "message": "Rate limit exceeded"}},
                     {"Retry-After": "600"}, status=429)
        transport = RoutingTransport(search=limited)
        app = self.app_with(transport)
        app.show_price_check(item_text("rare_ring"))
        w = app.price_window
        w.search_button.click()
        self.wait_jobs(app)
        self.assertIn("will wait 10 minutes", w.budget.text())
        self.assertIn("Your browser may still work", w.budget.text())
        self.assertEqual(w.results.notice.text(), "")
        app.run_search()
        self.wait_jobs(app)
        self.assertEqual(transport.count("/search/"), 1)   # nothing more sent

    def test_a_query_too_complex_says_untick_rows_and_sends_nothing_more(self):
        """v0.23.1: the site's "Query is too complex." (count groups add filters); never
        retried and no filter dropped by itself."""
        from windhover.ui.app import TOO_COMPLEX
        from tests.pricing_fakes import ok
        refused = ok({"error": {"code": 2, "message": "Query is too complex."}}, status=400)
        transport = RoutingTransport(search=refused)
        app = self.app_with(transport)
        app.show_price_check(item_text("rare_ring"))
        w = app.price_window
        ticked = [r.key for r in w.view.rows if r.enabled]
        w.search_button.click()
        self.wait_jobs(app)
        self.assertEqual(w.results.notice.text(), TOO_COMPLEX)
        self.assertEqual(transport.count("/search/"), 1)
        self.assertEqual(transport.count("/fetch/"), 0)
        self.assertEqual([r.key for r in w.view.rows if r.enabled], ticked)   # nothing unticked

    def _refusing(self, message, status=400):
        from tests.pricing_fakes import ok
        return ok({"error": {"code": 2, "message": message}}, status=status)

    def _end_holds(self, app, seconds=61):
        """The refused queries' minute, and the first refusals, moved into the past."""
        app._refused_until = {k: v - seconds for k, v in app._refused_until.items()}
        app._stat_first_refused = {k: v - seconds for k, v in app._stat_first_refused.items()}
        client = app.trade_client()   # 1.0.6.2: the trade client holds them too
        client._refused = {k: v - seconds for k, v in client._refused.items()}
        app.update_budget()

    def test_the_trade_clients_hold_is_said_calmly_in_the_price_window(self):
        """1.0.6.2: the client holds a refused search for every caller; should the window's
        own hold not know it (here: forgotten), Search still sends nothing and says so
        calmly, never "Search failed" or "Press Search to try again"."""
        from windhover.pricing.trade import REFUSED_HOLD_SECONDS, REPEAT_TEXT
        from windhover.ui import app as app_module
        self.assertEqual(app_module.REFUSED_HOLD_SECONDS, REFUSED_HOLD_SECONDS)
        self.assertEqual(app_module.REPEAT_TEXT, REPEAT_TEXT)
        transport = RoutingTransport(search=self._refusing("Query is too complex."))
        app = self.app_with(transport)
        app.show_price_check(item_text("rare_ring"))
        w = app.price_window
        w.search_button.click()
        self.wait_jobs(app)
        self.assertEqual(transport.count("/search/"), 1)
        app._refused_until.clear()                    # only the client's hold is left
        app.run_search()
        self.wait_jobs(app)
        self.assertEqual(transport.count("/search/"), 1)
        self.assertTrue(w.results.notice.text().startswith(REPEAT_TEXT.split("{")[0]))
        self.assertEqual(w.results.notice.property("level"), "amber")
        self.assertNotIn("Search failed", w.results.notice.text())
        self.assertEqual(w.results.placeholder.text(), "")

    def test_a_refused_league_holds_the_next_items_search_too(self):
        """Review finding F: with a league the site no longer has, every item checked was
        one more refused request."""
        transport = RoutingTransport(search=self._refusing("Resource not found", 404))
        app = self.app_with(transport)
        app.show_price_check(item_text("rare_ring"))
        w = app.price_window
        w.search_button.click()
        self.wait_jobs(app)
        self.assertIn("HTTP 404: Resource not found", w.results.notice.text())
        self.assertIn("update-trade", w.results.notice.text())      # one click away
        self.assertEqual(w.results.notice.property("level"), "amber")
        app.show_price_check(item_text("rare_gloves"))              # another item
        self.assertFalse(w.search_button.isEnabled())
        self.assertRegex(w.search_button.text(), r"^Wait (5\d s|1:00)$")
        app.run_search()
        self.wait_jobs(app)
        self.assertEqual(transport.count("/search/"), 1)            # nothing more sent
        self.assertIn("in this league", w.results.notice.text())
        self._end_holds(app)
        self.assertTrue(w.search_button.isEnabled())
        w.search_button.click()
        self.wait_jobs(app)
        self.assertEqual(transport.count("/search/"), 2)

    def test_an_unknown_stat_is_named_highlighted_and_held_for_a_minute(self):
        """fix/unknown-stat (a friend's three "Unknown stat provided" in 6 s on 1.0.2, a
        valid stat refused for about half a minute): the mod is named and its row
        highlighted, never unticked; the same query can't go again for 60 s whatever is
        clicked (Search shows the countdown); unticking it makes a new search at once;
        refused again more than 10 minutes after the first time, the notice offers Update
        trade data, only on its click."""
        from unittest import mock
        from tests.pricing_fakes import fixture, ok
        from windhover.ui.app import REPEAT_TEXT, UNKNOWN_STAT_AGAIN, UNKNOWN_STAT_TEXT
        transport = RoutingTransport()
        app = self.app_with(transport)
        app.show_price_check(item_text("rare_ring"))
        w = app.price_window
        row = next(r for r in w.view.rows if r.enabled and r.stat_id
                   and r.stat_id.startswith("explicit."))
        refused = self._refusing(f"Unknown stat provided: {row.stat_id}")
        transport.answers["/api/trade2/search/"] = refused
        w.search_button.click()
        self.wait_jobs(app)
        self.assertEqual((transport.count("/search/"), transport.count("/fetch/")), (1, 0))
        self.assertEqual(w.results.notice.text(), UNKNOWN_STAT_TEXT.format(name=row.text))
        self.assertEqual(w.results.notice.property("level"), "amber")   # calm, not red
        self.assertEqual(w.results.placeholder.text(), "")   # no "Press Search to try again"
        self.assertTrue(row.enabled)                         # never unticked by itself
        self.assertTrue(w.row_widgets[row.key].box.isChecked())
        self.assertTrue(row.refused)
        self.assertIn("not accepted by the trade site just now",
                      w.row_widgets[row.key].text.text())
        self.assertFalse(w.search_button.isEnabled())
        self.assertRegex(w.search_button.text(), r"^Wait (59 s|1:00)$")
        app.run_search()                                     # whatever is clicked
        self.wait_jobs(app)
        self.assertEqual(transport.count("/search/"), 1)
        self.assertTrue(w.results.notice.text().startswith(REPEAT_TEXT.split("{")[0]))
        app.show_price_check(item_text("rare_ring"))         # the same item again: held too
        self.assertFalse(w.search_button.isEnabled())
        row = next(r for r in w.view.rows if r.key == row.key)
        # untick it and search now: a new search goes at once
        transport.answers.update({"/api/trade2/search/": ok(fixture("trade_search.json")),
                                  "/api/trade2/fetch/": ok(fixture("trade_fetch.json")),
                                  "/api/currency-exchange/": ok(self.digest())})
        w.row_widgets[row.key].box.setChecked(False)
        self.assertTrue(w.search_button.isEnabled())
        self.assertEqual(w.search_button.text(), "Search")
        w.search_button.click()
        self.wait_jobs(app)
        self.assertEqual(transport.count("/search/"), 2)
        # ticked again: the refused query is still held; after the minute it may go
        w.row_widgets[row.key].box.setChecked(True)
        self.assertFalse(w.search_button.isEnabled())
        self._end_holds(app)
        self.assertTrue(w.search_button.isEnabled())
        transport.answers["/api/trade2/search/"] = refused   # within 10 minutes: no offer
        w.search_button.click()
        self.wait_jobs(app)
        self.assertEqual(transport.count("/search/"), 3)
        self.assertNotIn("Update trade data", w.results.notice.text())
        self._end_holds(app, 601)                            # more than 10 minutes later
        w.search_button.click()
        self.wait_jobs(app)
        self.assertEqual(transport.count("/search/"), 4)
        self.assertTrue(w.results.notice.text().endswith(UNKNOWN_STAT_AGAIN))
        self.assertEqual(w.results.notice.textFormat(), Qt.TextFormat.RichText)
        with mock.patch.object(app, "start_trade_data_update", return_value=None) as update:
            self.qt.processEvents()
            self.assertEqual(update.call_count, 0)           # never by itself
            w.results.notice.linkActivated.emit("update-trade")
        self.assertEqual(update.call_count, 1)
        self.assertEqual(transport.count("/search/"), 4)

    def test_any_refusal_shows_the_sites_words_and_holds_that_search(self):
        """fix/unknown-stat: every 4xx counts toward GGG's invalid-request threshold. The
        site's words, calmly; no "Press Search to try again"; nothing unticked; the same
        query held for a minute. "Too complex" keeps its own words and a changed search
        goes; any other refusal may be the league's (1.0.15.15) and holds a changed one too."""
        from windhover.pricing.http import HttpResponse
        from windhover.ui.app import REJECTED_TEXT, TOO_COMPLEX
        cases = ((self._refusing("Invalid query"),
                  REJECTED_TEXT.format(said="HTTP 400: Invalid query")),
                 (self._refusing("No <b>such</b> league"),   # the site's words stay text
                  REJECTED_TEXT.format(said="HTTP 400: No &lt;b&gt;such&lt;/b&gt; league")),
                 (HttpResponse(403, {}, b"<html>Just a moment...</html>"),
                  REJECTED_TEXT.format(said="HTTP 403")),
                 (self._refusing("Query is too complex."), TOO_COMPLEX))
        transport = RoutingTransport()
        app = self.app_with(transport)
        for answer, said in cases:
            with self.subTest(said=said):
                transport.answers["/api/trade2/search/"] = answer
                transport.requests.clear()
                self._end_holds(app)
                app.show_price_check(item_text("rare_ring"))
                w = app.price_window
                ticked = [r.key for r in w.view.rows if r.enabled]
                w.search_button.click()
                self.wait_jobs(app)
                self.assertEqual(w.results.notice.text(), said)
                self.assertEqual(w.results.notice.textFormat(),
                                 Qt.TextFormat.PlainText if said == TOO_COMPLEX
                                 else Qt.TextFormat.RichText)
                self.assertEqual(w.results.notice.property("level"), "amber")   # calm
                self.assertNotIn("try again", w.results.placeholder.text().lower())
                self.assertEqual([r.key for r in w.view.rows if r.enabled], ticked)
                self.assertFalse(w.search_button.isEnabled())
                app.run_search()
                self.wait_jobs(app)
                self.assertEqual(transport.count("/search/"), 1)
                w.row_widgets[ticked[0]].box.setChecked(False)   # a changed search
                if said != TOO_COMPLEX:
                    self.assertFalse(w.search_button.isEnabled())
                    self._end_holds(app)
                self.assertTrue(w.search_button.isEnabled())
                w.search_button.click()
                self.wait_jobs(app)
                self.assertEqual(transport.count("/search/"), 2)

    def test_icons_load_only_on_hover_one_at_a_time_then_from_the_cache(self):
        import dataclasses
        import threading
        from PySide6.QtCore import QBuffer, QIODevice
        from PySide6.QtGui import QColor, QPixmap
        from windhover.pricing.http import ALLOWED_HOSTS, HttpResponse, check_request
        from windhover.ui.price_window import ResultRowWidget
        pix = QPixmap(40, 40)
        pix.fill(QColor("#806040"))
        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        pix.save(buf, "PNG")
        png = bytes(buf.data())
        release = threading.Event()

        class IconTransport:
            def __init__(self):
                self.requests = []

            def send(self, method, url, headers, body):
                check_request(url, headers, ALLOWED_HOSTS)
                self.requests.append(url)
                if "Slow" in url:
                    release.wait(10)
                return HttpResponse(200, {}, png)

        transport = IconTransport()
        app = self.app_with(transport)
        app.show_price_check(item_text("rare_ring"))
        w = app.price_window
        tip = w.results.tooltip
        base = "https://web.poecdn.com/gen/image/abc/def/{}.png"

        def row(name):
            from tests.pricing_fakes import fixture
            from windhover.pricing.trade import parse_fetch
            from windhover.ui.result_view import result_rows
            from datetime import datetime, timezone
            listing = parse_fetch(fixture("trade_fetch.json"))[0]
            listing = dataclasses.replace(listing, item=dict(listing.item, icon=base.format(name),
                                                             w=1, h=1))
            widget = ResultRowWidget(result_rows([listing], datetime.now(timezone.utc))[0], tip)
            w.results.rows.addWidget(widget)
            widget.show()
            return widget

        a, slow, b, c = row("Ring"), row("Slow"), row("Belt"), row("Boots")
        self.qt.processEvents()
        self.assertEqual(transport.requests, [])           # nothing without a hover
        a.enterEvent(None)
        self.assertEqual(tip.icon.text(), "…")             # loading
        self.wait_jobs(app)
        self.assertIsNotNone(tip.icon.pixmap)
        a.leaveEvent(None)
        a.enterEvent(None)                                 # again: from the disk cache
        self.assertIsNotNone(tip.icon.pixmap)
        self.assertEqual(transport.requests, [base.format("Ring")])
        # one download at a time: a newer hover replaces the one waiting
        slow.enterEvent(None)
        b.enterEvent(None)
        c.enterEvent(None)
        release.set()
        self.wait_jobs(app)
        self.assertEqual(transport.requests[1:], [base.format("Slow"), base.format("Boots")])
        self.assertIsNotNone(tip.icon.pixmap)      # Boots, still hovered
        # a hover that ended before its turn starts nothing
        release.clear()
        a2 = row("Gloves")
        slow2 = row("Slow2")
        self.qt.processEvents()
        slow2.enterEvent(None)
        a2.enterEvent(None)
        a2.leaveEvent(None)
        release.set()
        self.wait_jobs(app)
        self.assertNotIn(base.format("Gloves"), transport.requests)
        self.assertTrue((self.settings_path.parent / "icon_cache").is_dir())
        # sockets: the item's icon, then each socketed rune's own icon, one at a time,
        # the same rune once; the next hover of it sends nothing
        del transport.requests[:]
        sock = row("Mitts")
        sock.row.listing.item.update(
            sockets=[{"type": "rune"}] * 3,
            socketedItems=[{"socket": 0, "icon": base.format("RuneA"), "typeLine": "A"},
                           {"socket": 1, "icon": base.format("RuneB"), "typeLine": "B"},
                           {"socket": 2, "icon": base.format("RuneA"), "typeLine": "A"}])
        sock.enterEvent(None)
        self.wait_jobs(app)
        self.assertEqual(transport.requests, [base.format(n) for n in ("Mitts", "RuneA", "RuneB")])
        rings = lambda: [r for rs in tip.content.rings.values() for r in rs]
        self.assertEqual(len(rings()), 3)
        self.assertTrue(all(r.pixmap is not None for r in rings()))
        sock.leaveEvent(None)
        sock.enterEvent(None)
        self.assertEqual(len(transport.requests), 3)
        self.assertTrue(all(r.pixmap is not None for r in rings()))

    def test_format_check_switch_saves_cleaned_fetches_only_when_on(self):
        import json
        from tests.pricing_fakes import fixture, ok
        transport = RoutingTransport(ok(fixture("trade_search.json")),
                                     ok(fixture("trade_fetch.json")), ok(self.digest()))
        app = self.app_with(transport)
        app.samples_dir = self.settings_path.parent / "samples"
        app.show_price_check(item_text("rare_ring"))
        app.price_window.search_button.click()
        self.wait_jobs(app)
        self.assertFalse((app.samples_dir / "trade_fetch").exists())   # off by default
        app.set_save_trade_samples(True)
        self.assertTrue(self.saved().save_trade_samples)
        app.trade_client().cache.clear()
        app.price_window.search_button.click()
        self.wait_jobs(app)
        files = list((app.samples_dir / "trade_fetch").glob("*.json"))
        self.assertEqual(len(files), 1)
        text = files[0].read_text(encoding="utf-8")
        self.assertNotIn("ExampleSeller", text)
        self.assertEqual(json.loads(text)["league"], "Standard")

    def test_a_search_remembers_picture_links_and_nothing_else(self):
        """v0.34.0: each listing's picture link, by base type (a unique by its name), for the
        Build page; never the seller, price or anything else of the listing."""
        import json
        from tests.pricing_fakes import fixture, ok
        fetch = fixture("trade_fetch.json")
        icon = "https://web.poecdn.com/gen/image/abc/def/Ring.png"
        for entry in fetch["result"]:
            if entry:                       # a listing gone meanwhile is null
                entry["item"]["icon"] = icon
        transport = RoutingTransport(ok(fixture("trade_search.json")), ok(fetch),
                                     ok(self.digest()))
        app = self.app_with(transport)
        app.show_price_check(item_text("rare_ring"))
        app.price_window.search_button.click()
        self.wait_jobs(app)
        text = (self.settings_path.parent / "icon_links.json").read_text(encoding="utf-8")
        data = json.loads(text)
        self.assertIn(icon, data["base"].values())
        self.assertNotIn("ExampleSeller", text)
        self.assertEqual(set(data), {"version", "samples_read", "unique", "base"})
        self.assertFalse(any("/gen/image/abc" in str(r)
                             for r in transport.requests))       # the picture wasn't fetched

    def test_the_budget_shows_from_half_and_counts_down_only_while_visible(self):
        """v0.23.0: the busiest window next to Search; a pause counts down once a second
        while the window is visible; when it ends nothing is sent, the user presses Search."""
        from tests.pricing_fakes import Clock
        from tests.test_pricing_base import REAL_SEARCH
        transport = RoutingTransport()
        app = self.app_with(transport)
        app.set_trade_pacing("careful")   # 1.0.7.1: 1.0.7's pacing
        app.show_price_check(item_text("rare_ring"))
        w = app.price_window
        self.assertFalse(w.budget.isVisible())          # nothing used: nothing shown
        self.assertFalse(app._pace_timer is not None and app._pace_timer.isActive())
        self.assertIsNone(app._trade)                   # the budget builds no client
        limiter, _config = app.trade_limiter()
        clock = Clock(1000.0)
        limiter._clock = clock
        limiter.update("search", 200, dict(REAL_SEARCH, **{
            "x-rate-limit-ip-state": "1:10:0,1:60:0,18:300:0,18:21600:0"}))
        app.update_budget()
        self.assertTrue(w.budget.isVisible())
        self.assertEqual(w.budget.text(), "18 of 30 searches in 5 min")
        self.assertEqual(w.budget.property("level"), "neutral")
        self.assertTrue(app._pace_timer.isActive())
        # held back by our stop at 80 %: red, the countdown on the disabled button
        from windhover.ui.result_view import PAUSE_TEXT
        limiter.update("search", 200, dict(REAL_SEARCH, **{
            "x-rate-limit-ip-state": "1:10:0,1:60:0,24:300:0,24:21600:0"}))
        app.update_budget()
        self.assertEqual(w.budget.property("level"), "red")
        self.assertEqual(w.budget.text(), PAUSE_TEXT)
        # (hits the 60 s window didn't count are at least 61 s old: they leave in 240 s)
        self.assertEqual(w.search_button.text(), "Wait 4:00")
        self.assertFalse(w.search_button.isEnabled())
        clock.t += 100
        app.update_budget()                             # what the 1 s timer does
        self.assertEqual(w.search_button.text(), "Wait 2:20")
        # closed: the timer stops
        w.close_window()
        self.assertFalse(app._pace_timer.isActive())
        # 1.0.2.9: the second answer's 6-hour count rose by 6 without a request of ours:
        # 6 from other tools, recent by its 300 s count, in the 10-minute window
        self.assertEqual(limiter.window_usage().others, 6)
        # reopened after the pause and the 10 minutes: nothing was sent by itself
        clock.t += 600
        app.show_price_check(item_text("rare_ring"))
        self.assertFalse(w.budget.isVisible())
        self.assertFalse(app._pace_timer.isActive())    # nothing to count: stopped
        self.assertEqual(transport.requests, [])
        self.assertTrue(w.search_button.isEnabled())

    def test_a_waiting_search_shows_its_countdown_on_the_button(self):
        import time
        app = self.app_with(RoutingTransport())
        app.show_price_check(item_text("rare_ring"))
        w = app.price_window
        app._search_job = object()                      # as while run_search's job runs
        w.set_search_state(True)
        app._search_wait_until = time.monotonic() + 3.5
        app.update_budget()
        self.assertEqual(w.search_button.text(), "Waiting 4 s…")
        self.assertTrue(app._pace_timer.isActive())
        app._search_wait_until = time.monotonic() - 0.1
        app.update_budget()
        self.assertEqual(w.search_button.text(), "Searching…")
        app._search_job = None

    def test_a_restriction_survives_a_restart(self):
        app = self.app_with(RoutingTransport())
        limiter, _ = app.trade_limiter()
        limiter.update("fetch", 429, {"retry-after": "600"})
        self.assertTrue((self.settings_path.parent / "trade_rate_state.json").is_file())
        app.quit()
        transport = RoutingTransport()
        again = self.app_with(transport)
        again.show_price_check(item_text("rare_ring"))
        self.assertEqual(again.price_window.budget.property("level"), "red")
        self.assertIn("will wait 10 minutes", again.price_window.budget.text())
        self.assertFalse(again.price_window.search_button.isEnabled())
        again.run_search()
        self.wait_jobs(again)
        self.assertEqual(transport.requests, [])        # held back after the restart too

    def test_holding_back_near_the_limit_is_not_called_a_rate_limit(self):
        from windhover.pricing.ratelimit import RateLimited
        from windhover.ui.app import OverlayApp
        text = OverlayApp._problem_text(RateLimited(240, restricted=False))
        self.assertNotIn("rate-limited", text)
        self.assertIn("limit for this connection is nearly used up", text)   # 1.0.2.6
        self.assertIn("Other trade tools running at the same time share this limit.", text)
        self.assertIn("Nothing was sent", text)
        self.assertIn("at most 240 s", text)

    def test_a_result_for_an_earlier_item_is_dropped(self):
        from tests.pricing_fakes import fixture, ok
        transport = RoutingTransport(ok(fixture("trade_search.json")),
                                     ok(fixture("trade_fetch.json")), ok(self.digest()))
        app = self.app_with(transport)
        app.show_price_check(item_text("rare_ring"))
        app.price_window.search_button.click()
        app.show_price_check(item_text("rare_ring"))      # the next press before it answers
        self.assertFalse(app.price_window.search_button.isEnabled())   # one search at a time
        self.wait_jobs(app)
        w = app.price_window
        self.assertFalse(w.results.has_results)           # the old item's listings aren't shown
        self.assertEqual(w.results.matched.text(), "Matched: —")
        self.assertTrue(w.search_button.isEnabled())

    def test_catalogue_item_without_a_known_id_sends_nothing(self):
        import json
        transport = RoutingTransport()
        app = self.app_with(transport)
        static = {"result": [{"id": "Omens", "entries": [
            {"id": "omen-of-testing", "text": "Omen of Testing"}]}]}
        (self.settings_path.parent / "trade_data" / "static.json").write_text(
            json.dumps(static), encoding="utf-8")
        app.show_price_check("Item Class: Omen\nRarity: Currency\nOmen of Testing\n--------\n"
                             "Stack Size: 1/10\n--------\nItem Level: 80\n")
        self.wait_jobs(app)
        ex = app.price_window.view.exchange
        self.assertFalse(ex.known)
        self.assertIn("No exchange price known yet", ex.message)
        self.assertTrue(app.price_window.search_button.isHidden())   # no trade search
        self.assertEqual(transport.requests, [])


class GameDataUpdateTests(UiTestCase):
    """Settings → Update trade data / Update item names, and the price window's "Update now".
    Only ever started by those clicks; the network is faked."""
    OMEN = ("Item Class: Omen\nRarity: Currency\nOmen of Testing\n--------\n"
            "Stack Size: 1/10\n--------\nItem Level: 80\n")

    def setUp(self):
        super().setUp()
        from unittest import mock
        from windhover.pricing import names_update
        patcher = mock.patch.object(names_update, "PACE", "1000:1:0")   # no 2 s waits here
        patcher.start()
        self.addCleanup(patcher.stop)

    def wait_task(self, task):
        _wait_for(lambda: not task.running, 20)
        self.assertFalse(task.running)

    def omen_app(self):
        import json
        app = self.make_app()
        folder = self.settings_path.parent / "trade_data"
        folder.mkdir(exist_ok=True)
        (folder / "static.json").write_text(json.dumps({"result": [{"id": "Omens", "entries": [
            {"id": "omen-of-testing", "text": "Omen of Testing"}]}]}), encoding="utf-8")
        return app

    def test_update_now_in_the_price_window_names_the_item(self):
        from unittest import mock
        from PySide6.QtWidgets import QPushButton
        from tests.test_currency_names_tool import NamesRouter
        from windhover.pricing import names_update
        app = self.omen_app()
        app._http = RoutingTransport()   # the price clients: must stay unused
        app.show_price_check(self.OMEN)
        w = app.price_window
        self.assertIn("Item names may be outdated. Update now?", w.names_hint_label.text())
        self.assertFalse(app.names_task.running)          # nothing starts by itself
        router = NamesRouter(repoe={"Metadata/Items/Currency/OmenTest": {
            "name": "Omen of Testing", "release_state": "released"}})   # found by its name
        with mock.patch.object(names_update, "names_transport", return_value=router):
            button = next(b for b in w.findChildren(QPushButton) if b.text() == "Update now")
            button.click()
            self.assertTrue(app.names_task.running)
            self.wait_task(app.names_task)
        self.assertTrue(app.names_task.ok, app.names_task.text)
        self.assertIn("Item names updated", w.names_hint_label.text())
        saved = app.updated_names_path
        self.assertTrue(saved.is_file())                   # userdata, never data/
        self.assertEqual(app.names_file(), saved)
        self.assertEqual(app.exchange_ids().find("Omen of Testing"),
                         "Metadata/Items/Currency/OmenTest")
        self.assertEqual(app._http.requests, [])           # the price clients sent nothing
        hosts = {url.split("/")[2] for url, _ in router.requests}
        self.assertEqual(hosts, {"web.poecdn.com", "www.poe2wiki.net", "repoe-fork.github.io"})

    def test_no_contact_no_update(self):
        from dataclasses import replace
        app = self.make_app()
        app.settings = replace(app.settings, trade_contact="")
        self.assertIn("Set a contact", app.start_names_update())
        self.assertIn("Set a contact", app.start_trade_data_update())
        self.assertFalse(app.names_task.running or app.trade_data_task.running)

    def test_update_trade_data_saves_five_lists_and_reloads_them(self):
        from windhover.pricing.ratelimit import RateLimiter
        from tests.pricing_fakes import FakeTransport, ok
        from tests.test_trade_data_tool import FILTERS, ITEMS, LEAGUES, STATIC, STATS
        app = self.make_app()
        transport = FakeTransport(ok(FILTERS), ok(STATS), ok(ITEMS), ok(STATIC),
                                  ok(LEAGUES))
        app._http = transport
        app.trade_client().limiter = RateLimiter({})       # no waits in the test
        app._trade_stats = object()                        # loaded before: reloaded after
        self.assertIsNone(app.start_trade_data_update())
        self.wait_task(app.trade_data_task)
        self.assertTrue(app.trade_data_task.ok, app.trade_data_task.text)
        self.assertEqual(len(transport.requests), 5)
        self.assertTrue((self.settings_path.parent / "trade_data" / "leagues.json").is_file())
        self.assertIn("Trade site leagues: Forbidden Rites, HC Forbidden Rites, Standard.",
                      app.trade_data_task.text)
        self.assertIsNone(app._trade_stats)

    def test_settings_rows_follow_the_task(self):
        from windhover.ui.pages.settings import SettingsPage
        app = self.make_app()
        page = SettingsPage(app)
        row = page.names_update
        self.assertTrue(row.button.isEnabled())
        self.assertTrue(row.progress.isHidden())
        app.names_task.ok, app.names_task.text = True, "3 new names."
        app.names_task.changed.emit()
        self.assertEqual(row.message.text(), "3 new names.")


if __name__ == "__main__":
    unittest.main()
