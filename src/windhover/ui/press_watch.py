"""A new press of any key or mouse button while the Runeshape prices show (1.0.15.49; it
closes them): Windows' raw keyboard and mouse input to a hidden window of our own.

Before, Windows was asked four times a second for each key's state (GetAsyncKeyState). It
gives "pressed since the last call" only to the program that asks first, so a very short tap
could be lost, for us or for the game. Raw input is no hook and takes nothing from anyone:
the press goes where it always goes, and a copy of each event comes here.

- Registered (RIDEV_INPUTSINK: also while the game is in front) from the moment the prices
  are in until they close; then unregistered and the hidden window destroyed.
- Windows sends every key press and release, mouse button and mouse movement. Of a mouse
  report only the button-down flags are looked at, movement is dropped at once. Of a key only
  what is needed to tell a new press from a held key: the keys that are down, in memory,
  until the prices close. Nobody is told which key it was; nothing is stored or logged.
- What is no new press: Shift, Ctrl, Alt and the Windows key alone; a held key and its
  repeats; letting go; this tool's own shortcuts and the keys it sends itself; everything in
  the first 0.3 s (QUIET_S).

Windows doesn't say which keys were already down when it starts. Such a key shows itself by
repeating much faster than a new press can (a new one starts to repeat after 0.25 s at the
earliest), so in the first moments (LEARN_S) a press counts only when it hasn't repeated for
SETTLE_MS. A key that one of our shortcuts uses waits as long, for the shortcut to come.

The window and its thread are in system/windows/presses.py. The mouse has one raw input target
per program, shared with outside_click.py (`listen`).
"""
import time

from PySide6.QtCore import QObject, QTimer, Signal

from ..hotkeys.own_input import OWN_INPUT_MARKER
from . import outside_click

QUIET_S = 0.3
"""Presses this soon after the prices appeared don't close them."""
LEARN_S = 1.5
"""A key held since before repeats for the first time within Windows' longest delay (1 s)."""
SETTLE_MS = 200
MODIFIERS = frozenset((0x10, 0x11, 0x12, 0x5B, 0x5C, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5))
"""Shift, Ctrl, Alt, the Windows keys."""
NO_KEY = 0xFF
"""Not a key of its own (part of a longer code), or too many keys at once."""


def watch_for(backend) -> "PressWatch | None":
    """None where the system can't tell of presses: then the prices close in the other ways."""
    make = getattr(backend, "press_window", None)
    return PressWatch(make(outside_click.listen, outside_click.unlisten)) if make else None


class PressWatch(QObject):
    """`pressed` once per new press, never which (see the module text)."""
    pressed = Signal()
    _came = Signal(object, object)

    def __init__(self, window, clock=time.monotonic):
        super().__init__()
        self._window = window
        """`press_window` of the system's keys (system/parts.py)."""
        self._clock = clock
        self.own_keys = lambda: ()
        """The key codes of this tool's shortcuts that are active now."""
        self._began = 0.0
        self._down: set[int] = set()
        self._waiting: dict[int, object] = {}
        self._session: object = None
        self._came.connect(self._events)   # from the window's thread to the app's

    def start(self) -> None:
        """From now on; what is pressed in the first QUIET_S, or held already, is no press."""
        self.stop()
        self._began = self._clock()
        session = self._session = object()
        self._window.open(lambda events: self._came.emit(session, events), self.button)

    def stop(self) -> None:
        self._session = None
        self._window.close()
        self._down.clear()
        self._waiting.clear()

    def own_shortcut(self) -> None:
        """One of this tool's shortcuts was pressed: its key was no press of its own."""
        self._waiting.clear()

    # from the window

    def _events(self, session, events) -> None:
        for event in events if session is self._session else ():   # else: closed since
            self.key(*event) if event else self.button()

    def button(self) -> None:
        if self._clock() - self._began >= QUIET_S:
            self._wait(NO_KEY, 0)

    def key(self, vk: int, down: bool, extra: int) -> None:
        if vk in MODIFIERS or vk >= NO_KEY or extra == OWN_INPUT_MARKER:
            return
        if not down:
            self._down.discard(vk)
            return
        if vk in self._down:              # a repeat
            self._waiting.pop(vk, None)   # so soon: it was held before the watch began
            return
        self._down.add(vk)
        since = self._clock() - self._began
        if since < QUIET_S or vk in self._waiting:
            return
        self._wait(vk, SETTLE_MS if since < LEARN_S or vk in self.own_keys() else 0)

    def _wait(self, vk: int, ms: int) -> None:
        """Reported from the event loop, never from within a window's message."""
        token = self._waiting[vk] = object()
        QTimer.singleShot(ms, self, lambda: self._settled(vk, token))

    def _settled(self, vk: int, token: object) -> None:
        if self._waiting.get(vk) is token:
            self._waiting.clear()
            self.pressed.emit()
