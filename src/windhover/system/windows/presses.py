"""Windows' raw keyboard and mouse input to a hidden window of our own, only while the Runeshape
prices show (ui/press_watch.py, which has the rules and decides what a new press is).

A fast mouse reports up to 8000 times a second. So the hidden window has a thread of its own
that sleeps until something comes, lets it gather for BATCH_S and reads all of it in one call
(GetRawInputBuffer); only a press or a release goes on to the app's thread.
"""
import ctypes
import logging
import threading
from ctypes import wintypes

from .mouse import (ANY_BUTTON_DOWN, RAWINPUTDEVICE, RAWINPUTHEADER, RAWMOUSE, RIDEV_INPUTSINK,
                    RIDEV_REMOVE, RIM_TYPEMOUSE, USAGE_PAGE_GENERIC)

log = logging.getLogger("windhover.runeshape")

USAGE_KEYBOARD = 0x06
RIM_TYPEKEYBOARD = 1
RI_KEY_BREAK = 1
BATCH_S = 0.05


class RAWKEYBOARD(ctypes.Structure):
    _fields_ = [("MakeCode", wintypes.USHORT), ("Flags", wintypes.USHORT),
                ("Reserved", wintypes.USHORT), ("VKey", wintypes.USHORT),
                ("Message", wintypes.UINT), ("ExtraInformation", wintypes.ULONG)]


class _DATA(ctypes.Union):
    _fields_ = [("mouse", RAWMOUSE), ("keyboard", RAWKEYBOARD)]


class RAWINPUT(ctypes.Structure):
    _fields_ = [("header", RAWINPUTHEADER), ("data", _DATA)]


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

    def __init__(self, listen, unlisten):
        """Windows has one raw mouse target per program: ui/outside_click.py shares it out."""
        self._listen, self._unlisten = listen, unlisten
        self.hwnd = None
        self._keys = False
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def open(self, send, button) -> None:
        """send([(key, down, extra) or None for a mouse button]) on the window's thread;
        button() on the app's, for a press another window of ours was told of."""
        self._stop, ready = threading.Event(), threading.Event()
        self._thread = threading.Thread(target=self._run, args=(send, self._stop, ready),
                                        name="runeshape presses", daemon=True)
        self._thread.start()
        ready.wait(1.0)
        if not self.hwnd:
            log.warning("runeshape: no window for presses")
            return
        self._keys = self._register(RIDEV_INPUTSINK, self.hwnd)
        mouse = self._listen(self.hwnd, button)
        if not (self._keys and mouse):
            log.warning("runeshape: raw input refused (keyboard %s, mouse %s)", self._keys, mouse)

    def close(self) -> None:
        if self._thread is None:
            return
        if self._keys:
            self._register(RIDEV_REMOVE, None)
        self._unlisten()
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
