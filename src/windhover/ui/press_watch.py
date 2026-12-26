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

A fast mouse reports up to 8000 times a second. So the hidden window has a thread of its own
that sleeps until something comes, lets it gather for BATCH_S and reads all of it in one call
(GetRawInputBuffer); only a press or a release goes on to the app's thread. The mouse has one
raw input target per program, shared with outside_click.py (`listen`).
"""
import ctypes
import logging
import sys
import threading
import time
from ctypes import wintypes

from PySide6.QtCore import QObject, QTimer, Signal

from ..hotkeys.keyboard_hook import OWN_INPUT_MARKER
from . import outside_click
from .outside_click import (ANY_BUTTON_DOWN, RAWINPUTDEVICE, RAWINPUTHEADER, RAWMOUSE,
                            RIDEV_INPUTSINK, RIDEV_REMOVE, RIM_TYPEMOUSE, USAGE_PAGE_GENERIC)

log = logging.getLogger("windhover.runeshape")

USAGE_KEYBOARD = 0x06
RIM_TYPEKEYBOARD = 1
RI_KEY_BREAK = 1
QUIET_S = 0.3
"""Presses this soon after the prices appeared don't close them."""
LEARN_S = 1.5
"""A key held since before repeats for the first time within Windows' longest delay (1 s)."""
SETTLE_MS = 200
BATCH_S = 0.05
MODIFIERS = frozenset((0x10, 0x11, 0x12, 0x5B, 0x5C, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5))
"""Shift, Ctrl, Alt, the Windows keys."""
NO_KEY = 0xFF
"""Not a key of its own (part of a longer code), or too many keys at once."""


class RAWKEYBOARD(ctypes.Structure):
    _fields_ = [("MakeCode", wintypes.USHORT), ("Flags", wintypes.USHORT),
                ("Reserved", wintypes.USHORT), ("VKey", wintypes.USHORT),
                ("Message", wintypes.UINT), ("ExtraInformation", wintypes.ULONG)]


class _DATA(ctypes.Union):
    _fields_ = [("mouse", RAWMOUSE), ("keyboard", RAWKEYBOARD)]


class RAWINPUT(ctypes.Structure):
    _fields_ = [("header", RAWINPUTHEADER), ("data", _DATA)]


class PressWatch(QObject):
    """`pressed` once per new press, never which (see the module text)."""
    pressed = Signal()
    _came = Signal(object, object)

    def __init__(self, window=None, clock=time.monotonic):
        super().__init__()
        self._window = window if window is not None else RawWindow()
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


# ---- the hidden window (the only Windows calls here; tests replace them) ----

if sys.platform == "win32":
    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _user32.CreateWindowExW.argtypes = (
        wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_int,
        ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.HMENU,
        wintypes.HINSTANCE, wintypes.LPVOID)
    _user32.CreateWindowExW.restype = wintypes.HWND
    _user32.DestroyWindow.argtypes = (wintypes.HWND,)
    _user32.PostMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM,
                                     wintypes.LPARAM)
    _user32.MsgWaitForMultipleObjects.argtypes = (wintypes.DWORD, ctypes.c_void_p, wintypes.BOOL,
                                                  wintypes.DWORD, wintypes.DWORD)
    _user32.GetQueueStatus.argtypes = (wintypes.UINT,)
    _user32.RegisterRawInputDevices.argtypes = (ctypes.POINTER(RAWINPUTDEVICE), wintypes.UINT,
                                                wintypes.UINT)
    _user32.RegisterRawInputDevices.restype = wintypes.BOOL
    _user32.GetRawInputBuffer.argtypes = (ctypes.c_void_p, ctypes.POINTER(wintypes.UINT),
                                          wintypes.UINT)
    _user32.GetRawInputBuffer.restype = wintypes.UINT
HWND_MESSAGE = -3
"""The parent of a window that only gets messages: never drawn, never in front."""
WM_NULL = 0
QS_POSTMESSAGE, QS_RAWINPUT = 0x0008, 0x0400
INFINITE = 0xFFFFFFFF
_RECORD = ctypes.sizeof(RAWINPUT)
_FLAGS = RAWINPUT.data.offset + RAWMOUSE.usButtonFlags.offset
BUFFER_RECORDS = 1024


class RawWindow:
    """The hidden window with its thread and its two registrations, from `open` to `close`."""

    def __init__(self):
        self.hwnd = None
        self._keys = False
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def open(self, send, button) -> None:
        """send([(key, down, extra) or None for a mouse button]) on the window's thread;
        button() on the app's, for a press another window of ours was told of."""
        if sys.platform != "win32":
            return
        self._stop, ready = threading.Event(), threading.Event()
        self._thread = threading.Thread(target=self._run, args=(send, self._stop, ready),
                                        name="runeshape presses", daemon=True)
        self._thread.start()
        ready.wait(1.0)
        if not self.hwnd:
            log.warning("runeshape: no window for presses")
            return
        self._keys = self._register(RIDEV_INPUTSINK, self.hwnd)
        mouse = outside_click.listen(self.hwnd, button)
        if not (self._keys and mouse):
            log.warning("runeshape: raw input refused (keyboard %s, mouse %s)", self._keys, mouse)

    def close(self) -> None:
        if self._thread is None:
            return
        if self._keys:
            self._register(RIDEV_REMOVE, None)
        outside_click.unlisten()
        self._stop.set()
        if self.hwnd:
            _user32.PostMessageW(self.hwnd, WM_NULL, 0, 0)   # ends its wait
        self._thread.join(1.0)
        self.hwnd, self._keys, self._thread = None, False, None

    @staticmethod
    def _register(flags: int, hwnd) -> bool:
        device = RAWINPUTDEVICE(USAGE_PAGE_GENERIC, USAGE_KEYBOARD, flags, hwnd)
        return bool(_user32.RegisterRawInputDevices(ctypes.byref(device), 1,
                                                    ctypes.sizeof(RAWINPUTDEVICE)))

    # on the window's own thread

    def _run(self, send, stop: threading.Event, ready: threading.Event) -> None:
        hwnd = self.hwnd = _user32.CreateWindowExW(0, "Message", None, 0, 0, 0, 0, 0,
                                                   HWND_MESSAGE, None, None, None)
        ready.set()
        if not hwnd:
            return
        buffer = (RAWINPUT * BUFFER_RECORDS)()
        while not stop.is_set():
            _user32.MsgWaitForMultipleObjects(0, None, False, INFINITE,
                                              QS_RAWINPUT | QS_POSTMESSAGE)
            if stop.wait(BATCH_S):   # let it gather; at once when the prices close
                break
            _user32.GetQueueStatus(QS_RAWINPUT)   # what comes from here on wakes it again
            events = read_presses(buffer)
            if events:
                send(events)
        _user32.DestroyWindow(hwnd)


def read_presses(buffer) -> list:
    """What has come: (key, down, extra) for each key, None for each press of a mouse button.
    Movement, the wheel and buttons let go are dropped, and the buffer is cleared."""
    events = []
    size = wintypes.UINT()
    while True:
        size.value = ctypes.sizeof(buffer)
        count = _user32.GetRawInputBuffer(ctypes.byref(buffer), ctypes.byref(size),
                                          ctypes.sizeof(RAWINPUTHEADER))
        if count in (0, 0xFFFFFFFF):
            return events
        if not only_movement(buffer, count):
            at = ctypes.addressof(buffer)
            for _ in range(count):
                record = RAWINPUT.from_address(at)
                if record.header.dwType == RIM_TYPEMOUSE:
                    if record.data.mouse.usButtonFlags & ANY_BUTTON_DOWN:
                        events.append(None)
                elif record.header.dwType == RIM_TYPEKEYBOARD:
                    key = record.data.keyboard
                    events.append((key.VKey, not key.Flags & RI_KEY_BREAK, key.ExtraInformation))
                at += (record.header.dwSize + 7) & ~7   # NEXTRAWINPUTBLOCK
        ctypes.memset(ctypes.byref(buffer), 0, count * _RECORD)


def only_movement(buffer, count: int) -> bool:
    """Mouse reports alone, none with a button or the wheel: told from the three bytes of
    each that say so, all at once (a fast mouse sends 400 in a batch)."""
    data = memoryview(buffer).cast("B")[:count * _RECORD]
    size = RAWINPUTHEADER.dwSize.offset
    return (bytes(data[size::_RECORD]) == bytes([_RECORD]) * count   # a key's is shorter
            and not any(data[_FLAGS::_RECORD]) and not any(data[_FLAGS + 1::_RECORD]))
