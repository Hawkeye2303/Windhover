"""How the app and its in-game windows behave on macOS (macOS port). On other
systems all of it does nothing (but `on_a_real_screen`, which answers for Windows too).

Qt's defaults on macOS suit a normal app, not one over a game:
- a Qt.Tool window is hidden whenever its app isn't the one in front: always, here;
- `raise_()` also brings the whole app to the front, and so does a click on one of its windows:
  either would take the keyboard from the game;
- a window belongs to one Space, so it isn't seen over a game in full screen;
- a program with only background windows is slowed down by App Nap, and with it the check for
  the game being in front.
The themes name Windows' fonts: `FONTS` says what macOS has in their place.
"""
import os
import sys
from ctypes import c_bool, c_long, c_uint64, c_ulong, c_void_p

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QFont, QGuiApplication
from PySide6.QtWidgets import QWidget

from .. import macos

ENVIRONMENT = {
    "QT_MAC_SET_RAISE_PROCESS": "0",                       # raise_() leaves the front app alone
    "QT_MAC_DISABLE_FOREGROUND_APPLICATION_TRANSFORM": "1",   # no Dock icon, no front at start
}
"""Qt's own switches for the points above; read by Qt when QApplication is made."""
FONTS = {"Segoe UI": "Helvetica Neue", "Bahnschrift": "Helvetica Neue", "Consolas": "Menlo"}
"""Used wherever a theme (its last choice: ui/themes.py) or a style sheet asks for the first."""
_ACCESSORY = 1                 # NSApplicationActivationPolicyAccessory
_NONACTIVATING = 1 << 7        # NSWindowStyleMaskNonactivatingPanel
_EVERY_SPACE = 1 | 1 << 4 | 1 << 8
"""NSWindowCollectionBehavior: CanJoinAllSpaces, Stationary, FullScreenAuxiliary. Set as a
whole: Qt's MoveToActiveSpace beside CanJoinAllSpaces is an error."""
_USER_INITIATED = 0x00EFFFFF   # NSActivityUserInitiatedAllowingIdleSystemSleep

_activity = None
"""macOS' token of `started`'s activity, kept as long as the app runs."""


def _native() -> bool:
    """On macOS' real screen (never offscreen: the tests)."""
    return sys.platform == "darwin" and QGuiApplication.platformName() == "cocoa"


def on_a_real_screen() -> bool:
    """The windows are real ones, on Windows or macOS, so a click outside them can be watched
    (ui/outside_click.py); not an offscreen test's."""
    return QGuiApplication.platformName() in ("windows", "cocoa")


def prepare(platform: str = sys.platform, environ=os.environ) -> None:
    """Before QApplication is made."""
    if platform == "darwin":
        for name, value in ENVIRONMENT.items():
            environ.setdefault(name, value)


def started() -> None:
    """Right after QApplication was made: a menu bar app (no Dock icon; only such an app's
    windows show over another app's full screen), never slowed down by App Nap."""
    global _activity
    if not _native():
        return
    for windows, mac in FONTS.items():
        QFont.insertSubstitution(windows, mac)
    with macos.pool():
        app = macos.send(macos.cls("NSApplication"), "sharedApplication")
        macos.send(app, "setActivationPolicy:", _ACCESSORY, returns=c_bool, takes=(c_long,))
        info = macos.send(macos.cls("NSProcessInfo"), "processInfo")
        token = macos.send(info, "beginActivityWithOptions:reason:", _USER_INITIATED,
                           macos.nsstring("Hotkeys while the game is in front"),
                           takes=(c_uint64, c_void_p))
        _activity = macos.send(token, "retain")


def bring_app_to_front() -> None:
    """The user opened one of our normal windows: `raise_()` alone no longer does it."""
    if not _native():
        return
    with macos.pool():
        macos.send(macos.send(macos.cls("NSApplication"), "sharedApplication"),
                   "activateIgnoringOtherApps:", True, returns=None, takes=(c_bool,))


class _OverTheGame(QObject):
    """Sets up a window's native side each time it is shown (Qt sends Show before the window
    is on the screen, and may have made a new native window since the last time)."""

    def eventFilter(self, watched, event) -> bool:   # noqa: N802
        if event.type() == QEvent.Type.Show and watched is self.parent():
            set_up_panel(int(watched.winId()))
        return False


def set_up_panel(view: int) -> None:
    """`view`: the window's winId, an NSView on macOS."""
    with macos.pool():
        window = macos.send(view, "window")
        if not macos.is_a(window, "NSPanel"):   # only a panel can be non-activating
            return
        mask = macos.send(window, "styleMask", returns=c_ulong)
        if not mask & _NONACTIVATING:
            macos.send(window, "setStyleMask:", mask | _NONACTIVATING, returns=None,
                       takes=(c_ulong,))
            # AppKit tells the window server about this style only when a panel is made, and Qt
            # has no way to ask for it then; its own later switch, where it exists:
            if macos.responds(window, "_setPreventsActivation:"):
                macos.send(window, "_setPreventsActivation:", True, returns=None, takes=(c_bool,))
        macos.send(window, "setHidesOnDeactivate:", False, returns=None, takes=(c_bool,))
        macos.send(window, "setCollectionBehavior:", _EVERY_SPACE, returns=None, takes=(c_ulong,))


def over_the_game(window: QWidget) -> None:
    """For each in-game window, in its __init__: it stays over the game (in full screen too),
    and neither showing nor clicking it takes the keyboard from the game."""
    if not _native():
        return
    window.setAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow)
    window.installEventFilter(_OverTheGame(window))
