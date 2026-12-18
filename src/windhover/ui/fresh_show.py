"""Showing a hidden in-game window without its previous picture (1.0.6.5).

The price, build comparison, exchange and loot windows and the item tooltip are frameless,
translucent windows: on Windows, layered windows that Qt fills with UpdateLayeredWindow.
Windows keeps the last picture a hidden layered window was given, and ShowWindow puts that
picture on the screen at once; Qt paints the new content only on its next event pass. So a
window closed on one item and opened on the next could show the previous item for a frame
(the maintainer's report for 1.0.7, "the price window flashes the previous item").

`show_fresh` shows such a window fully transparent (`setWindowOpacity(0)`: Qt passes the
opacity to UpdateLayeredWindow at once, and every later paint uses it), and puts the
opacity back after the first paint of the new content has reached the screen (one event
pass after the paint event). A one-shot fallback puts it back after `FALLBACK_MS` in any
case, so a window can never stay invisible. Already visible: a plain show (no blink).

Nothing here takes focus or moves or resizes the window: only its opacity changes, and the
window's own opacity setting (Settings → Appearance) is its style's alpha, not this.

The waiter holds its window only weakly (1.0.7): its pending fallback call must never keep a
closed window, and the app it belongs to, alive until it fires (`tests/test_jobs.py`).
"""
import weakref

from PySide6.QtCore import QEvent, QObject, QTimer
from PySide6.QtWidgets import QWidget

FALLBACK_MS = 200
"""The longest a shown window stays transparent when no paint event is seen."""


class _Reveal(QObject):
    """Waits for the window's first paint, then gives it its opacity back."""

    def __init__(self, window: QWidget):
        super().__init__(window)
        self._window = weakref.ref(window)
        self.done = False
        window._fresh_reveal = self   # the wrapper (and its attributes) lives with the window
        window.installEventFilter(self)
        QTimer.singleShot(FALLBACK_MS, self, self.reveal)

    @property
    def window(self) -> QWidget | None:
        ref = getattr(self, "_window", None)   # None: torn down with its window
        return ref() if ref is not None else None

    def eventFilter(self, watched, event) -> bool:   # noqa: N802
        window = self.window
        if window is not None and watched is window and event.type() == QEvent.Type.Paint:
            window.removeEventFilter(self)
            # after this paint's flush: the queued call runs once the event pass is over
            QTimer.singleShot(0, self, self.reveal)
        return False

    def reveal(self) -> None:
        window = self.window
        if window is None or getattr(self, "done", True):
            return
        self.done = True
        window.removeEventFilter(self)
        window.setWindowOpacity(1.0)
        if getattr(window, "_fresh_reveal", None) is self:
            window._fresh_reveal = None
        self.deleteLater()


def show_fresh(window: QWidget) -> None:
    """Show `window` (filled already) so that only its new content is ever seen."""
    if window.isVisible():
        window.show()
        return
    old = getattr(window, "_fresh_reveal", None)   # an earlier show's, not finished yet
    if old is not None:
        old.reveal()
    window.setWindowOpacity(0.0)
    _Reveal(window)
    window.show()


def revealing(window: QWidget) -> bool:
    """True while the window is shown transparent, waiting for its first paint."""
    reveal = getattr(window, "_fresh_reveal", None)
    return reveal is not None and not getattr(reveal, "done", True)
