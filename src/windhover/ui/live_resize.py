"""Dragging a window's edge smoothly (1.0.17.2; docs/ui.md "Resizing by dragging").

While you drag, Windows gives the window a new size many times a second, and every step lays
out and paints the page. The hand-drawn decorations (Breach's flesh, spines and stone edges,
the plates) take far longer than one step to draw, so they are not drawn again during a drag:
their last picture is put back at 1:1 from the corners it belongs to (`draw_corners`: never
stretched), and they are drawn once for the final size when the drag has ended.

`LiveResize(window)` is made by a window you can resize (the main window, the first-start
setup). A step counts only when Windows made it (a *spontaneous* resize event: a drag, a
snap); the app's own `resize()` is drawn in full at once, as before. The end is a one-shot
`SETTLE_MS` after the last step; if the window's edge is still held then (Windows says so
for our own thread: `GetGUIThreadInfo`, no key or mouse state is read), it looks again after
`HELD_MS`, so holding still in the middle of a drag costs nothing. No timer runs otherwise.

The kept pictures (`kept`) live only as long as the drag; a change of the theme or the
screen's scale drops them too.
"""
import sys

from PySide6.QtCore import QCoreApplication, QEvent, QObject, QPointF, QRectF, QSize, QTimer, Signal
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtWidgets import QWidget

SETTLE_MS = 120
"""This long after the last step the drag counts as over (unless the edge is still held)."""
HELD_MS = 250
"""How often a held edge is looked at while the mouse rests in the middle of a drag."""


def edge_held() -> bool:
    """Whether this thread is in Windows' own move or resize loop (an edge is held)."""
    if sys.platform != "win32":
        return False
    from ..hotkeys.win32 import in_move_size
    return in_move_size()


class LiveResize(QObject):
    """One window's drag: `on` while it is being resized, `kept` the pictures reused then."""
    ended = Signal()

    def __init__(self, window: QWidget):
        super().__init__(window)
        self.window = window
        window._live_resize = self
        self.on = False
        self.kept: dict = {}
        self._later: dict = {}
        self._handle = None
        self.timer = QTimer(self, singleShot=True)
        self.timer.timeout.connect(self._look)

    def step(self, event) -> None:
        """The window's resizeEvent calls this first."""
        handle = self.window.windowHandle()
        if handle is not self._handle:   # a new native window: heard first (eventFilter)
            self._handle = handle
            if handle is not None:
                handle.installEventFilter(self)
        if not event.spontaneous() or not self.window.isVisible():
            self.finish()   # our own resize(): drawn in full at once
            return
        self.on = True
        self.timer.start(SETTLE_MS)
        # What the new size changed inside the page (a row that wraps now, a table's height)
        # is laid out before the paint, not after it: else every step paints the page twice.
        QCoreApplication.sendPostedEvents(None, QEvent.Type.LayoutRequest)

    def eventFilter(self, handle, event) -> bool:   # noqa: N802
        """The native window's new size, before the window lays its page out for it (Qt does
        that before `resizeEvent`): the first step is a cheap one too. The app's own
        `resize()` has changed the window's size already when it comes here, and a late
        message about an older size isn't the native window's size any more."""
        if (event.type() == QEvent.Type.Resize and self.window.isVisible()
                and event.size() == handle.size() != self.window.size()):
            self.on = True
            self.timer.start(SETTLE_MS)
        return False

    def later(self, key, work) -> None:
        """Work put off until the drag is over: once, however many steps asked for it."""
        self._later[key] = work

    def _look(self) -> None:
        if edge_held():
            self.timer.start(HELD_MS)
        else:
            self.finish()

    def finish(self) -> None:
        """The drag is over: the kept pictures go, everything is drawn for the final size."""
        self.timer.stop()
        if not self.on:
            return
        self.on = False
        self.kept.clear()
        later, self._later = self._later, {}
        for work in later.values():
            work()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.LayoutRequest)
        self.ended.emit()
        self.window.update()   # and with it every page part over it

    def keep(self, key, state, make):
        """The picture kept under `key`, made on its first use in this drag, and again when
        `state` (what it shows: the theme, and the screen's scale) is another one."""
        found = self.kept.get(key)
        if found is None or found[0] != state:
            found = self.kept[key] = (state, make())
        return found[1]


def live(widget: QWidget) -> LiveResize | None:
    """The drag `widget`'s window is in, or None."""
    found = getattr(widget.window(), "_live_resize", None)
    return found if found is not None and found.on else None


def covers(old: QSize, size: QSize) -> bool:
    """Whether a picture of size `old` can stand in for `size` (each quarter comes from its
    own corner, so half the new size is enough)."""
    return 2 * old.width() >= size.width() and 2 * old.height() >= size.height()


def draw_corners(p: QPainter, pm: QPixmap, old: QSize, size: QSize, x0: float = 0) -> None:
    """`pm`, drawn for `old`, on a widget of `size`: each quarter at 1:1 from its own corner.
    Nothing is scaled; only the pattern in the middle of each side shifts."""
    dpr = pm.devicePixelRatio()
    w, h = size.width(), size.height()
    left, top = w // 2, h // 2
    for x, cw, sx in ((0, left, 0), (left, w - left, old.width() - (w - left))):
        for y, ch, sy in ((0, top, 0), (top, h - top, old.height() - (h - top))):
            p.drawPixmap(QPointF(x0 + x, y), pm, QRectF(sx * dpr, sy * dpr, cw * dpr, ch * dpr))
