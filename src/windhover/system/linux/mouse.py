"""A left click into another program while one of the small windows is open: XInput2's raw presses
(ui/outside_click.py, which starts and stops this and has the rules). Each is a copy: the click goes
where it always goes. Of a press only its button and the pointer's place are looked at, and a press on
a small window of ours isn't passed on. The main window is no such window, as on Windows: it is often
behind the game, where a click into the game is inside its rectangle too."""
from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication

from .x11 import X11


class PressMonitor:
    """`pressed()` at each left press outside our windows, between start() and stop()."""

    def __init__(self, pressed: Callable[[], None], x: X11 | None = None, areas=None):
        self.x = x if x is not None else X11.shared()
        self._pressed = pressed
        self._areas = areas or self._our_areas
        self.running = False

    def start(self) -> bool:
        """Idempotent. False if the X server refused."""
        if not self.running and self.x.watch_left(True):
            self.x.left_pressed.connect(self._came)
            self.running = True
        return self.running

    def stop(self) -> None:
        if self.running:
            self.running = False
            self.x.left_pressed.disconnect(self._came)
            self.x.watch_left(False)

    def _came(self, x: int, y: int) -> None:
        if not any(left <= x < left + w and top <= y < top + h
                   for left, top, w, h in self._areas()):
            self._pressed()

    def _our_areas(self) -> list[tuple[int, int, int, int]]:
        """Where our small windows and their lists are; not those that let every click through."""
        found = [self.x.area(int(w.winId())) for w in QGuiApplication.topLevelWindows()
                 if w.isVisible() and not w.flags() & Qt.WindowType.WindowTransparentForInput
                 and (w.flags() & Qt.WindowType.BypassWindowManagerHint
                      or w.type() in (Qt.WindowType.Popup, Qt.WindowType.ToolTip))]
        return [area for area in found if area is not None]


_monitor: PressMonitor | None = None


def watch(hwnd: int, elsewhere: Callable[[], None]) -> bool:
    global _monitor
    if _monitor is None:
        _monitor = PressMonitor(elsewhere)
    return _monitor.start()


def unwatch() -> None:
    if _monitor is not None:
        _monitor.stop()


def press_in(message_address: int) -> None:
    return None                       # they all come through `elsewhere`


def cursor() -> tuple[int, int]:
    return 0, 0                       # never asked: `press_in` reports none


def rect_of(hwnd: int) -> None:
    return None                       # Qt's own answer does
