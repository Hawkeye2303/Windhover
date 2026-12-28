"""How the in-game windows behave on X11. Offscreen (the tests) all of it does nothing.

A window manager keeps a full-screen game above every ordinary window, also those "on top". So the
in-game windows go around it (override-redirect). Such a window never gets the keyboard by itself;
when the player clicks a field in it Qt gives it the keyboard, and nobody would hand it back: the
window that had it is noted, and gets it again when ours is hidden.
"""
import os

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QFont, QGuiApplication
from PySide6.QtWidgets import QApplication

FONTS = {"Consolas": "monospace"}
"""Used where a theme asks for the first; for the others Qt's own replacement does."""


def on_a_real_screen() -> bool:
    return QGuiApplication.platformName() == "xcb"


def prepare(environ=os.environ) -> None:
    """Qt over X11 also in a Wayland session: these windows need it."""
    environ.setdefault("QT_QPA_PLATFORM", "xcb")


def started() -> None:
    if on_a_real_screen():
        for windows, linux in FONTS.items():
            QFont.insertSubstitution(windows, linux)


def bring_app_to_front() -> None:
    pass   # `raise_()` and `activateWindow()` do


class _KeyboardBack(QObject):
    """Gives the keyboard back to the window that had it before ours."""

    def __init__(self, window, x=None):
        super().__init__(window)
        self._x = x
        self.before = 0

    @property
    def x(self):
        if self._x is None:
            from .x11 import X11
            self._x = X11.shared()
        return self._x

    def eventFilter(self, window, event) -> bool:   # noqa: N802
        kind = event.type()
        if window is self.parent():
            if kind in (QEvent.Type.Show, QEvent.Type.Enter):   # before any click in it
                has = self.x.focus()
                if has > 1 and not self._ours(has):             # 0 and 1: no window
                    self.before = has
            elif kind == QEvent.Type.Hide and self.before and self._ours(self.x.focus()):
                self.x.set_focus(self.before)
        return False

    @staticmethod
    def _ours(window: int) -> bool:
        return any(int(w.internalWinId() or 0) == window for w in QApplication.topLevelWidgets())


def over_the_game(window) -> None:
    if not on_a_real_screen():
        return
    window.setWindowFlag(Qt.WindowType.BypassWindowManagerHint, True)
    window.installEventFilter(_KeyboardBack(window))
