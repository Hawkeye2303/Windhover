"""Close the price window (and the regex picker) on a mouse click outside it, also while
it never had focus (decided by the maintainer 2026-12-06, option a: Windows raw mouse input).

The price window never takes focus unless the user types into a field, so a click into the
game gives it no event. While (and only while) the window is open, it registers for Windows
raw mouse input with RIDEV_INPUTSINK (also delivered while another window is in front):
- mouse only (usage page 1, usage 2); never the keyboard; no hook; nothing is blocked or
  changed: every click still goes where it went;
- of each WM_INPUT only the button flags are looked at: on a LEFT button press the cursor
  position is compared with the window's rectangle; a press outside closes it. Right,
  middle and side buttons never close it (decided by the maintainer 2026-12-06: skills stay
  usable with the window open). Movement is never used;
- nothing is stored, logged or sent anywhere;
- removed (RIDEV_REMOVE) when the window closes.
Windows keeps one raw mouse target per process, so the open windows share it: the one
opened last gets the presses, and when it closes the target goes back to the one still
open (the price window under the picker), or is removed when none is.
Peers (v0.29.0): the price window and the build comparison window share a group. A press
inside one of them is not "outside" for the other, and a press outside all open peers closes
every one of them (the target tells the others), so neither window ever closes the other.
Shared (v0.45.0): the build comparison's windows (the current one and up to five pinned
cards) share one watcher, registered to one of them; `extra` gives the others' rectangles,
so a press on any of them is inside, never one watcher per window.
Runeshape (1.0.15.49): while the Runeshape prices show, a press of any button closes them
(press_watch.py, `listen`). It shares the one target too: its hidden window is the target
while none of these windows is open; else the window that is tells it.
The stdlib ctypes calls here: RegisterRawInputDevices, GetRawInputData, GetCursorPos,
GetWindowRect. The only other raw input in the project is press_watch.py's.
macOS: the same windows, the same rules, with macos_mouse.PressMonitor instead of raw input. It
reports only left presses in other apps, so `on_press` stands for the whole nativeEvent path
(no position to compare) and nothing is registered to a window.
"""
import ctypes
import sys
from ctypes import wintypes

from .macos_mouse import PressMonitor

WM_INPUT = 0x00FF
RID_INPUT = 0x10000003
RIM_TYPEMOUSE = 0
RIDEV_REMOVE = 0x00000001
RIDEV_INPUTSINK = 0x00000100
USAGE_PAGE_GENERIC = 0x01
USAGE_MOUSE = 0x02
LEFT_BUTTON_DOWN = 0x0001
"""RI_MOUSE_LEFT_BUTTON_DOWN: the only press that closes the window (right 0x0004, middle
0x0010, side buttons 0x0040/0x0100 are left to the game)."""
ANY_BUTTON_DOWN = 0x0001 | 0x0004 | 0x0010 | 0x0040 | 0x0100
"""For `listen` only."""


class RAWINPUTDEVICE(ctypes.Structure):
    _fields_ = [("usUsagePage", wintypes.USHORT), ("usUsage", wintypes.USHORT),
                ("dwFlags", wintypes.DWORD), ("hwndTarget", wintypes.HWND)]


class RAWINPUTHEADER(ctypes.Structure):
    _fields_ = [("dwType", wintypes.DWORD), ("dwSize", wintypes.DWORD),
                ("hDevice", wintypes.HANDLE), ("wParam", wintypes.WPARAM)]


class RAWMOUSE(ctypes.Structure):
    _fields_ = [("usFlags", wintypes.USHORT), ("_pad", wintypes.USHORT),
                ("usButtonFlags", wintypes.USHORT), ("usButtonData", wintypes.USHORT),
                ("ulRawButtons", wintypes.ULONG), ("lLastX", wintypes.LONG),
                ("lLastY", wintypes.LONG), ("ulExtraInformation", wintypes.ULONG)]


class RAWINPUT(ctypes.Structure):
    _fields_ = [("header", RAWINPUTHEADER), ("mouse", RAWMOUSE)]


if sys.platform == "win32":
    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _user32.RegisterRawInputDevices.argtypes = (ctypes.POINTER(RAWINPUTDEVICE), wintypes.UINT,
                                                wintypes.UINT)
    _user32.RegisterRawInputDevices.restype = wintypes.BOOL
    _user32.GetRawInputData.argtypes = (wintypes.HANDLE, wintypes.UINT, ctypes.c_void_p,
                                        ctypes.POINTER(wintypes.UINT), wintypes.UINT)
    _user32.GetRawInputData.restype = wintypes.UINT
    _user32.GetCursorPos.argtypes = (ctypes.POINTER(wintypes.POINT),)
    _user32.GetCursorPos.restype = wintypes.BOOL
    _user32.GetWindowRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
    _user32.GetWindowRect.restype = wintypes.BOOL
else:   # pragma: no cover
    _user32 = None


_open: list["OutsideClicks"] = []
"""The windows watching for outside presses, in the order they opened; the last one is
the process's raw mouse target."""
_monitor = PressMonitor(lambda: _pressed_in_another_app()) if sys.platform == "darwin" else None
"""macOS' presses: runs while a window is in `_open`."""
_listener = None
"""(hidden window, callback) while the Runeshape prices show, else None."""


def _pressed_in_another_app() -> None:
    """macOS: a left press outside all of our windows. As `is_outside_press`: the target
    closes, and with it its open peers."""
    if not _open:
        return
    target = _open[-1]
    for peer in [w for w in _open if w is not target and target.group is not None
                 and w.group == target.group and w.hwnd is not None]:
        if peer.on_outside is not None:
            peer.on_outside()
    if target.on_press is not None:
        target.on_press()


def listen(hwnd: int, pressed) -> bool:
    """`pressed()` on a press of any mouse button, until `unlisten`. False if Windows refused."""
    global _listener
    if not _open and not OutsideClicks._register(RIDEV_INPUTSINK, hwnd):
        return False
    _listener = (hwnd, pressed)
    return True


def unlisten() -> None:
    global _listener
    if _listener is not None:
        _listener = None
        if not _open:
            OutsideClicks._register(RIDEV_REMOVE, None)


class OutsideClicks:
    """Raw mouse button presses for one window while it's open (see the module text)."""

    def __init__(self, group: str | None = None):
        self.hwnd: int | None = None
        self._buffer = RAWINPUT()
        self.contains = None
        """Optional (x, y) -> bool in screen pixels: the window's own shape (the round
        regex picker); None = its rectangle."""
        self.group = group
        """Windows of one group are peers (see the module text); None = on its own."""
        self.on_outside = None
        """Called when a peer got a press outside all of the group's open windows: this
        window should close too (the callback schedules it; nothing else happens here)."""
        self.on_press = None
        """macOS: called at a left press outside while this window is the target (on Windows
        its nativeEvent asks `is_outside_press`)."""
        self.extra = None
        """Optional () -> [(left, top, right, bottom)] in screen pixels: more windows that
        share this watcher (the comparison's pinned cards); a press on one is inside."""

    @property
    def active(self) -> bool:
        """Open and the current raw mouse target (only that window gets the presses)."""
        return self.hwnd is not None and bool(_open) and _open[-1] is self

    def start(self, hwnd: int) -> bool:
        """Register for raw mouse input to this window (idempotent). False if Windows refused."""
        if self.hwnd == hwnd and self.active:
            return True
        if not hwnd or (_user32 is None and _monitor is None
                        and type(self)._register is OutsideClicks._register):
            return False
        if self._register(RIDEV_INPUTSINK, hwnd):
            self.hwnd = hwnd
            if self in _open:
                _open.remove(self)
            _open.append(self)
            return True
        return False

    def stop(self) -> None:
        """This window closed: hand the target back to the window still open, or remove it."""
        if self.hwnd is None:
            return
        was_target = self.active
        self.hwnd = None
        if self in _open:
            _open.remove(self)
        if not was_target:
            return
        if _open:
            top = _open[-1]
            top._register(RIDEV_INPUTSINK, top.hwnd)
        elif _listener is not None:
            self._register(RIDEV_INPUTSINK, _listener[0])
        else:
            self._register(RIDEV_REMOVE, None)

    def is_outside_press(self, message_address: int) -> bool:
        """A native message for the window: True for a left button press outside it."""
        if not self.active:
            return False
        msg = wintypes.MSG.from_address(message_address)
        if msg.message != WM_INPUT:
            return False
        if not self._button_pressed(msg.lParam):
            return False
        x, y = self._cursor()
        peers = [w for w in _open if w is not self and self.group is not None
                 and w.group == self.group and w.hwnd is not None]
        if self._inside(x, y) or any(w._inside(x, y) for w in peers):
            return False
        for peer in peers:   # outside every open window of the group: they all close
            if peer.on_outside is not None:
                peer.on_outside()
        return True

    def _inside(self, x: int, y: int) -> bool:
        if self.extra is not None and any(left <= x < right and top <= y < bottom
                                          for left, top, right, bottom in self.extra()):
            return True
        if self.contains is not None:
            return self.contains(x, y)
        left, top, right, bottom = self._window_rect()
        return left <= x < right and top <= y < bottom

    # ---- the Windows calls (tests replace these) ----

    @staticmethod
    def _register(flags: int, hwnd) -> bool:
        if _monitor is not None:
            if flags == RIDEV_REMOVE:
                _monitor.stop()
                return True
            return _monitor.start()
        device = RAWINPUTDEVICE(USAGE_PAGE_GENERIC, USAGE_MOUSE, flags, hwnd)
        return bool(_user32.RegisterRawInputDevices(ctypes.byref(device), 1,
                                                    ctypes.sizeof(RAWINPUTDEVICE)))

    def _button_pressed(self, handle) -> bool:
        """Only the button flags of the raw mouse record are used: a left button press."""
        size = wintypes.UINT(ctypes.sizeof(self._buffer))
        got = _user32.GetRawInputData(handle, RID_INPUT, ctypes.byref(self._buffer),
                                      ctypes.byref(size), ctypes.sizeof(RAWINPUTHEADER))
        if got in (0, 0xFFFFFFFF) or self._buffer.header.dwType != RIM_TYPEMOUSE:
            return False
        flags = self._buffer.mouse.usButtonFlags
        if flags & ANY_BUTTON_DOWN and _listener is not None:
            _listener[1]()
        return bool(flags & LEFT_BUTTON_DOWN)

    @staticmethod
    def _cursor() -> tuple[int, int]:
        point = wintypes.POINT()
        _user32.GetCursorPos(ctypes.byref(point))
        return point.x, point.y

    def _window_rect(self) -> tuple[int, int, int, int]:
        return self.rect_of(self.hwnd)

    @staticmethod
    def rect_of(hwnd) -> tuple[int, int, int, int]:
        """A window's rectangle in screen pixels (GetWindowRect)."""
        rect = wintypes.RECT()
        _user32.GetWindowRect(hwnd, ctypes.byref(rect))
        return rect.left, rect.top, rect.right, rect.bottom
